"""Live cross-tab runtime evidence collector (DC-04 Phase D).

Performs a read-only, GET-only sweep of the running TradingAI runtime against
the 10 DC-INT integrations. No POST, no state change, no auth bypass.

Contract status (source presence) and runtime status are kept separate:
- Source contract presence is verified by ``runtime_sweep``.
- Runtime status here is only what a live authenticated read actually shows.
  Endpoints requiring operator auth are reported UNKNOWN (we never guess or
  bypass credentials); frontend-only contracts are UNKNOWN (no API to probe).

Classification:
    PASS        all probes 2xx AND the expected contract field is present
    PARTIAL     endpoint reachable but field missing / upstream 4xx-5xx
    FAIL        probe returned a success status but contract explicitly absent
    UNKNOWN     auth required / unreachable / frontend-only / no probe
    NOT_APPLIED integration explicitly has no established contract
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout, as_completed
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.development_command.registry import load_registry, utc_now

DEFAULT_BASE_URL = os.environ.get("TRADINGAI_DC_RUNTIME_BASE_URL", "http://127.0.0.1:8001")
TIMEOUT_SECONDS = 6.0
# DC-13B: bound the sweep so one slow upstream cannot stall the whole page, but
# keep enough parallelism that a single slow upstream does not delay the rest
# (the probes are independent read-only GETs against distinct endpoints).
MAX_WORKERS = 8
DEADLINE_SECONDS = 10.0
DEADLINE_ERROR = "sweep deadline exceeded before this probe finished"


@dataclass(frozen=True)
class Probe:
    endpoint: str
    field: Optional[str] = None
    note: str = ""


# Read-only GET probe allowlist per integration. Only these endpoints are ever
# contacted; the collector never follows user-supplied URLs.
PROBES: Dict[str, List[Probe]] = {
    "DC-INT-001": [
        Probe("/api/money-management/status", "schemaVersion"),
        Probe("/api/bot/status", "status"),
    ],
    "DC-INT-002": [
        Probe("/api/money-management/status", "schemaVersion"),
        Probe("/api/bot/status", "status"),
    ],
    "DC-INT-003": [
        Probe("/api/prop-configuration/status", "ok"),
    ],
    "DC-INT-004": [],
    "DC-INT-005": [],
    "DC-INT-006": [
        Probe("/api/bot/status", "controlAuthority"),
    ],
    "DC-INT-007": [
        Probe("/api/bot/status", "status"),
    ],
    "DC-INT-008": [
        Probe("/api/parameter-settings/status", "status"),
        Probe("/api/bot/status", "status"),
    ],
    "DC-INT-009": [
        Probe("/api/market-recorder/status", "ok"),
    ],
    "DC-INT-010": [],
    "DC-INT-011": [
        Probe("/api/supervisor/provider/status", "availability"),
        Probe("/api/ai-advisor/runtime", "availability"),
    ],
    "DC-INT-012": [
        Probe("/api/knowledge-hub/g12/status", "status"),
    ],
}

# Known gaps: integrations with no established contract (registry NOT_APPLIED).
NOT_APPLIED = {
    "DC-INT-010": "No established Execution Records view; trade-history is independent",
}

# Fetch function type: (url) -> (status, body, error)
Fetcher = Callable[[str], Tuple[int, str, Optional[str]]]


def _http_fetch(url: str) -> Tuple[int, str, Optional[str]]:
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            return resp.status, resp.read().decode("utf-8", "replace"), None
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        return exc.code, body, None
    except Exception as exc:  # URLError, timeout, refused
        return 0, "", str(exc)


def _field_present(body: str, field: Optional[str]) -> bool:
    if not field:
        return True
    if not body:
        return False
    try:
        data = json.loads(body)
    except Exception:
        return False
    return field in data


def _sweep(
    endpoints: List[str],
    urls: List[str],
    fetch: Fetcher,
    deadline_seconds: float,
) -> Dict[str, Tuple[int, str, Optional[str]]]:
    """Fetch every endpoint with a bounded worker pool and a hard deadline.

    The same URL is asked only once per sweep: several integrations probe
    ``/api/bot/status`` (and ``/api/money-management/status``), so the burst a
    browser tab causes is 8 requests, not 13 identical ones. Fetching the
    duplicates again cannot change the answer, only the upstream load.

    An injected (test) fetcher is called sequentially with no deadline so the
    offline contract tests stay deterministic. The production HTTP fetcher is
    bounded: at most ``MAX_WORKERS`` requests in flight and a wall-clock
    deadline, after which unfinished probes are reported as unreachable rather
    than silently dropped.
    """
    if not urls:
        return {}
    unique_urls = list(dict.fromkeys(urls))
    by_url: Dict[str, Tuple[int, str, Optional[str]]] = {}

    if fetch is not _http_fetch:
        for url in unique_urls:
            by_url[url] = fetch(url)
    else:
        pool = ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(unique_urls)))
        try:
            futures = {pool.submit(fetch, url): url for url in unique_urls}
            try:
                for future in as_completed(futures, timeout=max(deadline_seconds, 0.1)):
                    url = futures[future]
                    try:
                        by_url[url] = future.result()
                    except Exception as exc:  # noqa: BLE001 - probe failure is data
                        by_url[url] = (0, "", str(exc))
            except FuturesTimeout:
                pass
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    responses = {
        endpoint: by_url.get(url, (0, "", DEADLINE_ERROR))
        for endpoint, url in zip(endpoints, urls)
    }
    return responses


def classify_probes(results: List[Dict[str, Any]], not_applied_reason: Optional[str]) -> Tuple[str, str]:
    if not_applied_reason:
        return "NOT_APPLIED", not_applied_reason
    if not results:
        return "UNKNOWN", "no runtime API probe (frontend-only contract)"
    codes = [r["http_status"] for r in results]
    if any(c in (0,) for c in codes):
        errs = [r.get("error", "") for r in results if r["http_status"] == 0]
        return "UNKNOWN", "runtime unreachable: " + ("; ".join(errs) or "connection failed")
    auth_required = [c for c in codes if c in (401, 403)]
    if len(auth_required) == len(codes):
        return "UNKNOWN", "operator auth required (not bypassed)"
    ok = [c for c in codes if 200 <= c < 300]
    if len(ok) == len(codes):
        if all(r["contract_field_present"] for r in results):
            return "PASS", "all probes 2xx with expected contract fields"
        return "PARTIAL", "2xx but expected contract field(s) missing"
    if auth_required:
        return "PARTIAL", "partially verified; some endpoints require operator auth (not bypassed)"
    if all(400 <= c < 600 for c in codes):
        return "PARTIAL", f"upstream responded non-2xx: {codes}"
    return "PARTIAL", f"mixed probe statuses: {codes}"


def collect_runtime_evidence(
    base_url: str = DEFAULT_BASE_URL,
    fetch: Optional[Fetcher] = None,
    deadline_seconds: float = DEADLINE_SECONDS,
) -> Dict[str, Any]:
    started = time.monotonic()
    fetch = fetch or _http_fetch
    registry = load_registry()
    integrations = registry.get("integrations", [])
    verified_at = utc_now()

    endpoints = list(dict.fromkeys([
        "/api/bot/status",
        "/api/auth/status",
        *(probe.endpoint for entry in integrations
          for probe in PROBES.get(entry.get("integrationId"), [])),
    ]))
    urls = [f"{base_url}{endpoint}" for endpoint in endpoints]
    responses = _sweep(endpoints, urls, fetch, deadline_seconds)
    elapsed_ms = int((time.monotonic() - started) * 1000)

    # Runtime instance identity + auth posture (read-only, best-effort).
    instance = {}
    auth_status = None
    try:
        code, body, err = responses["/api/bot/status"]
        if 200 <= code < 300:
            data = json.loads(body)
            instance = {
                "runtimeInstanceId": data.get("runtimeInstanceId"),
                "status": data.get("status"),
                "execution_mode": data.get("execution_mode"),
                "real_order_allowed": data.get("real_order_allowed"),
            }
    except Exception:
        pass
    try:
        code, body, err = responses["/api/auth/status"]
        if 200 <= code < 300:
            auth_status = (json.loads(body).get("status") if body else None) or "UNKNOWN"
    except Exception:
        pass

    rows: List[Dict[str, Any]] = []
    counts = {"PASS": 0, "PARTIAL": 0, "FAIL": 0, "UNKNOWN": 0, "NOT_APPLIED": 0}

    for entry in integrations:
        iid = entry.get("integrationId")
        probes = PROBES.get(iid, [])
        results: List[Dict[str, Any]] = []
        for p in probes:
            code, body, err = responses[p.endpoint]
            results.append(
                {
                    "endpoint": p.endpoint,
                    "http_status": code,
                    "contract_field": p.field,
                    "contract_field_present": _field_present(body, p.field),
                    "error": err,
                }
            )
        runtime_status, note = classify_probes(results, NOT_APPLIED.get(iid))
        counts[runtime_status] = counts.get(runtime_status, 0) + 1
        rows.append(
            {
                "INTEGRATION_ID": iid,
                "SOURCE_TAB": entry.get("source"),
                "TARGET_TAB": entry.get("target"),
                "RUNTIME_STATUS": runtime_status,
                "RUNTIME_NOTE": note,
                "TEST_STATUS": entry.get("testStatus", "UNKNOWN"),
                "PRODUCTION_STATUS": entry.get("productionStatus", "UNKNOWN"),
                "EVIDENCE": results,
                "LAST_VERIFIED": verified_at,
            }
        )

    return {
        "generatedAt": verified_at,
        "baseUrl": base_url,
        "runtimeInstance": instance,
        "authStatus": auth_status,
        "counts": counts,
        "integrations": rows,
        "sweep": {
            "elapsedMs": elapsed_ms,
            "deadlineSeconds": deadline_seconds,
            "probeTimeoutSeconds": TIMEOUT_SECONDS,
            "maxWorkers": MAX_WORKERS,
        },
        "note": (
            "Read-only GET sweep only. Bot START/STOP, MM config changes, and order "
            "placement are never performed. Unauthenticated endpoints are reported "
            "UNKNOWN; credentials are never guessed. Probes that miss the sweep "
            "deadline are reported UNKNOWN, never PASS."
        ),
    }
