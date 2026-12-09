"""DC-13B: Supervisor UI timeout repair regression tests.

These tests pin the two defects that produced the browser-side timeouts:

1. Expensive read-only probes were re-computed for every caller, so a single
   page load (which mounted ~16 panels) re-ran the same sandbox/HTTP work and
   the synchronous handlers queued past the browser request budget.
2. The runtime sweep fanned out one thread per endpoint with no overall
   deadline, so one slow upstream held the whole response open.

The repairs must not hide facts: a probe that misses its budget is reported
UNKNOWN/PENDING, never PASS, and a failed computation is never cached.
"""

from __future__ import annotations

import json
import threading
import time

import pytest

from backend.development_command import api
from backend.development_command import real_agent_acceptance
from backend.development_command import runtime_evidence as re
from backend.development_command import runtime_reconciliation as rr
from backend.development_command.probe_cache import ProbeCache


@pytest.fixture(autouse=True)
def _fresh_caches():
    api.clear_probe_caches()
    yield
    api.clear_probe_caches()


# ---------------------------------------------------------------------------
# ProbeCache: single flight, TTL, honest failure handling
# ---------------------------------------------------------------------------

def test_concurrent_callers_share_one_computation():
    cache = ProbeCache(ttl_seconds=60, wait_seconds=5)
    barrier = threading.Barrier(8)
    calls = []
    results = []
    lock = threading.Lock()

    def compute():
        calls.append(1)
        time.sleep(0.15)
        return {"value": "probe"}

    def worker():
        barrier.wait()
        cached = cache.get(compute)
        with lock:
            results.append(cached.value)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert len(calls) == 1
    assert results == [{"value": "probe"}] * 8


def test_value_is_reused_within_ttl_then_recomputed():
    clock = {"now": 0.0}
    cache = ProbeCache(ttl_seconds=30, wait_seconds=2, clock=lambda: clock["now"])
    calls = []

    def compute():
        calls.append(1)
        return len(calls)

    assert cache.get(compute).value == 1
    clock["now"] = 10.0
    assert cache.get(compute).value == 1
    assert len(calls) == 1
    clock["now"] = 31.0
    assert cache.get(compute).value == 2
    assert len(calls) == 2


def test_a_failed_computation_is_never_cached():
    cache = ProbeCache(ttl_seconds=60, wait_seconds=1)
    attempts = []

    def boom():
        attempts.append(1)
        raise RuntimeError("probe failed")

    for _ in range(3):
        with pytest.raises(RuntimeError):
            cache.get(boom)

    assert len(attempts) == 3
    assert cache.peek() is None


def test_a_caller_that_cannot_wait_gets_the_last_real_value_marked_stale():
    cache = ProbeCache(ttl_seconds=0.05, wait_seconds=0.05)
    cache.get(lambda: {"verdict": "BLOCKED"})
    time.sleep(0.1)  # let the stored observation expire

    release = threading.Event()

    def slow():
        release.wait(timeout=5)
        return {"verdict": "CHANGED"}

    holder = threading.Thread(target=lambda: cache.get(slow))
    holder.start()
    time.sleep(0.02)  # ensure the holder owns the compute lock
    try:
        cached = cache.get(lambda: {"verdict": "UNEXPECTED"})
        assert cached.value == {"verdict": "BLOCKED"}
        assert cached.stale is True
    finally:
        release.set()
        holder.join(timeout=5)


# ---------------------------------------------------------------------------
# Runtime sweep: bounded fan-out and hard deadline
# ---------------------------------------------------------------------------

def _stub_http(monkeypatch, handler):
    """Install a stub as the module's real fetcher so the pooled path is used."""
    monkeypatch.setattr(re, "_http_fetch", handler)
    return handler


def _ok_body(field, value):
    return json.dumps({field: value})


def test_sweep_deadline_bounds_a_slow_upstream(monkeypatch):
    def slow_fetch(url):  # noqa: ARG001
        time.sleep(0.5)
        return 200, _ok_body("status", "RUNNING"), None

    _stub_http(monkeypatch, slow_fetch)
    started = time.perf_counter()
    result = re.collect_runtime_evidence(deadline_seconds=0.2)
    elapsed = time.perf_counter() - started

    assert elapsed < 2.0, "the sweep must not wait for every slow probe"
    assert result["sweep"]["deadlineSeconds"] == 0.2
    # Nothing may be reported PASS from an unfinished probe.
    assert result["counts"]["PASS"] == 0
    assert all(row["RUNTIME_STATUS"] in ("UNKNOWN", "PARTIAL", "NOT_APPLIED")
               for row in result["integrations"])
    unfinished = [
        evidence
        for row in result["integrations"]
        for evidence in row["EVIDENCE"]
        if evidence["http_status"] == 0
    ]
    assert unfinished, "unfinished probes must be reported, not dropped"
    assert all(re.DEADLINE_ERROR == evidence["error"] for evidence in unfinished)


def test_sweep_uses_a_bounded_worker_pool(monkeypatch):
    in_flight = {"now": 0, "peak": 0}
    guard = threading.Lock()

    def tracked_fetch(url):  # noqa: ARG001
        with guard:
            in_flight["now"] += 1
            in_flight["peak"] = max(in_flight["peak"], in_flight["now"])
        time.sleep(0.05)
        with guard:
            in_flight["now"] -= 1
        return 200, _ok_body("status", "RUNNING"), None

    _stub_http(monkeypatch, tracked_fetch)
    re.collect_runtime_evidence(deadline_seconds=5.0)

    assert in_flight["peak"] <= re.MAX_WORKERS


def test_sweep_still_classifies_pass_with_a_fast_fetcher():
    def fetcher(url):
        if url.endswith("/api/bot/status"):
            return 200, _ok_body("status", "STOPPED"), None
        if url.endswith("/api/money-management/status"):
            return 200, _ok_body("schemaVersion", "money-management-http/v1"), None
        if url.endswith("/api/prop-configuration/status"):
            return 200, _ok_body("ok", True), None
        if url.endswith("/api/parameter-settings/status"):
            return 200, _ok_body("status", "OK"), None
        if url.endswith("/api/supervisor/provider/status"):
            return 200, _ok_body("availability", "AVAILABLE"), None
        return 401, "{}", None

    # An injected fetcher keeps the sequential (deadline-free) contract tests.
    result = re.collect_runtime_evidence(base_url="http://x", fetch=fetcher)
    by_id = {row["INTEGRATION_ID"]: row["RUNTIME_STATUS"] for row in result["integrations"]}
    assert by_id["DC-INT-001"] == "PASS"
    assert sum(result["counts"].values()) == 12


# ---------------------------------------------------------------------------
# Each distinct endpoint is probed once per sweep (no duplicate upstream load)
# ---------------------------------------------------------------------------

def test_sweep_queries_each_distinct_url_only_once():
    seen = []

    def fetcher(url):
        seen.append(url)
        if url.endswith("/api/bot/status"):
            return 200, _ok_body("status", "STOPPED"), None
        if url.endswith("/api/money-management/status"):
            return 200, _ok_body("schemaVersion", "money-management-http/v1"), None
        return 401, "{}", None

    result = re.collect_runtime_evidence(base_url="http://x", fetch=fetcher)

    assert len(seen) == len(set(seen)), "the same URL must not be fetched twice"
    # Five integrations probe /api/bot/status; it is still one HTTP request.
    assert sum(1 for url in seen if url.endswith("/api/bot/status")) == 1
    # The deduplicated answer is still applied to every integration that asks.
    bot_rows = [row for row in result["integrations"] if row["INTEGRATION_ID"] in ("DC-INT-001", "DC-INT-002")]
    assert bot_rows and all(row["RUNTIME_STATUS"] == "PASS" for row in bot_rows)
    assert all(row["EVIDENCE"] for row in result["integrations"] if row["EVIDENCE"])


# ---------------------------------------------------------------------------
# Reconciliation reuses the sweep instead of repeating it
# ---------------------------------------------------------------------------
def test_reconciliation_accepts_precomputed_evidence_and_never_resweeps(monkeypatch):
    evidence = re.collect_runtime_evidence(base_url="http://x", fetch=lambda url: (0, "", "unreachable"))

    def explode(*args, **kwargs):  # noqa: ARG001
        raise AssertionError("reconciliation must not re-sweep the runtime")

    monkeypatch.setattr(re, "collect_runtime_evidence", explode)
    result = rr.reconcile(evidence=evidence)
    assert len(result["reconciled"]) == 12
    assert result["counts"] == evidence["counts"]


# ---------------------------------------------------------------------------
# Readiness reuses the shared probes
# ---------------------------------------------------------------------------

def test_acceptance_readiness_accepts_precomputed_probes(monkeypatch):
    def explode(*args, **kwargs):  # noqa: ARG001
        raise AssertionError("readiness must not re-run the cheap-gate probes")

    monkeypatch.setattr(real_agent_acceptance, "run_runtime_probes", explode)

    probes = {"runtime_acceptance": {"runtime_available": True}, "probes": []}
    gate = {"conditions": {}, "REAL_AGENT_GATE": "BLOCKED", "BLOCKING_CONDITIONS": ["X"]}
    readiness = real_agent_acceptance.acceptance_readiness(probes=probes, gate=gate)
    assert readiness["gate"] is gate
    assert readiness["probes"] == []
    assert readiness["readiness"]["TRADING_CREDENTIAL_ACCESS"] == "UNKNOWN"


def test_acceptance_readiness_still_computes_when_not_supplied(monkeypatch):
    calls = []

    def counted_probes():
        calls.append(1)
        return {"runtime_acceptance": {"runtime_available": False}, "probes": []}

    def counted_gate(**kwargs):  # noqa: ARG001
        calls.append(1)
        return {"conditions": {}, "REAL_AGENT_GATE": "BLOCKED", "BLOCKING_CONDITIONS": []}

    monkeypatch.setattr(real_agent_acceptance, "run_runtime_probes", counted_probes)
    monkeypatch.setattr(real_agent_acceptance, "evaluate_real_agent_gate", counted_gate)
    real_agent_acceptance.acceptance_readiness()
    assert len(calls) == 2


# ---------------------------------------------------------------------------
# API layer: one real observation per TTL, shared across panels
# ---------------------------------------------------------------------------

def _install_runtime_probe(monkeypatch, calls, verdict="BLOCKED"):
    from backend.development_command import agent_runtime_probe

    def probes(*args, **kwargs):  # noqa: ARG001
        calls.append(1)
        return {
            "runtime_acceptance": {"runtime_available": False, "runtime_acceptance": verdict},
            "probes": [{"name": "SANDBOX_PROCESS_EXIT", "verdict": verdict}],
        }

    monkeypatch.setattr(agent_runtime_probe, "run_runtime_probes", probes)
    return probes


def test_agent_runtime_status_is_computed_once_per_ttl(monkeypatch):
    calls = []
    _install_runtime_probe(monkeypatch, calls)

    first = api.agent_runtime_status()
    second = api.agent_runtime_status()

    assert len(calls) == 1
    assert first["probes"] == second["probes"]
    assert first["probeAgeSeconds"] is not None
    assert first["probeStale"] is False


def test_real_agent_acceptance_shares_the_runtime_probe_observation(monkeypatch):
    calls = []
    _install_runtime_probe(monkeypatch, calls)

    api.agent_runtime_status()
    result = api.real_agent_acceptance_status()

    assert len(calls) == 1, "readiness must reuse the shared runtime probes"
    assert result["REAL_AGENT_STATUS"] in ("APPROVAL_REQUIRED", "ENABLED")
    assert result["readiness"]["TRADING_CREDENTIAL_ACCESS"] == "UNKNOWN"
    assert result["probeAgeSeconds"] is not None


def test_runtime_evidence_and_reconciliation_share_one_sweep(monkeypatch):
    sweeps = []

    def fake_collect(*args, **kwargs):  # noqa: ARG001
        sweeps.append(1)
        return {
            "generatedAt": "now",
            "counts": {"PASS": 1},
            "integrations": [{
                "INTEGRATION_ID": "DC-INT-001",
                "SOURCE_TAB": "MM",
                "TARGET_TAB": "BOT",
                "RUNTIME_STATUS": "PASS",
                "RUNTIME_NOTE": "",
                "EVIDENCE": [],
            }],
        }

    monkeypatch.setattr(api.runtime_evidence, "collect_runtime_evidence", fake_collect)

    evidence = api.integrations_runtime_evidence()
    reconciled = api.integrations_runtime_reconciliation()

    assert len(sweeps) == 1
    assert evidence["counts"] == {"PASS": 1}
    assert reconciled["reconciled"][0]["INTEGRATION_ID"] == "DC-INT-001"


def test_agent_status_reuses_the_audit_observation(monkeypatch):
    calls = []
    controller = type("Controller", (), {
        "audit": lambda self: (calls.append(1) or {
            "OPENCODE_INSTALLED": True,
            "AGENT_EXECUTION_GATE": {"AGENT_EXECUTION_ALLOWED": False},
        }),
    })()

    monkeypatch.setattr(api, "get_task_controller", lambda: controller)
    first = api.agent_status()
    second = api.agent_status()

    assert len(calls) == 1
    assert first["OPENCODE_INSTALLED"] is True
    assert second["AGENT_EXECUTION_GATE"]["AGENT_EXECUTION_ALLOWED"] is False


def test_probe_failure_is_reported_not_cached(monkeypatch):
    attempts = []

    def failing():
        attempts.append(1)
        raise RuntimeError("bwrap crashed")

    cache = ProbeCache(ttl_seconds=60, wait_seconds=1)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            cache.get(failing)
    assert len(attempts) == 2
