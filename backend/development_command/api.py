"""Development Command read-only API router.

Exposes GET endpoints under /api/development-command. No POST/mutation routes.
This is intentionally read-only: it only reports static registry data plus Git
metadata. It never mutates the trading runtime, Knowledge Hub store, or Git.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.development_command import agent_runtime_policy, registry, task_types
from backend.development_command import production_observation, runtime_evidence
from backend.development_command import runtime_reconciliation
from backend.development_command import runtime_sweep
from backend.development_command import sandbox_probe
from backend.development_command.development_orchestrator import get_development_orchestrator
from backend.development_command.handoff_outbox import get_outbox
from backend.development_command.executor import get_task_controller
from backend.development_command.probe_cache import ProbeCache, ProbeComputeTimeout

router = APIRouter(prefix="/api/development-command", tags=["development-command"])

# ---------------------------------------------------------------------------
# DC-13B: bounded caching for expensive read-only probes.
#
# These endpoints only *report* host/runtime state; they never authorize a paid
# agent run (that path evaluates the gate freshly, task-scoped). Each probe used
# to run per request, per panel, per browser tab, and a single page load fanned
# out ~16 such calls, so the synchronous handlers queued past the browser
# request budget. Caching one real observation for a short TTL keeps the
# reported facts real while bounding the cost; every payload carries
# ``probeAgeSeconds`` so a replayed observation is visible, not hidden.
#
# A failure is never cached, so an error can never be replayed as success.
# ---------------------------------------------------------------------------
AGENT_AUDIT_TTL = 60.0
RUNTIME_PROBE_TTL = 60.0
SANDBOX_ACCEPTANCE_TTL = 60.0
RUNTIME_EVIDENCE_TTL = 60.0
REAL_AGENT_GATE_TTL = 30.0

_agent_audit_cache = ProbeCache(AGENT_AUDIT_TTL)
_runtime_probe_cache = ProbeCache(RUNTIME_PROBE_TTL)
_sandbox_acceptance_cache = ProbeCache(SANDBOX_ACCEPTANCE_TTL)
_runtime_evidence_cache = ProbeCache(RUNTIME_EVIDENCE_TTL)
_real_agent_gate_cache = ProbeCache(REAL_AGENT_GATE_TTL)


def _probe_age(cached) -> float:
    return round(cached.age_seconds, 3)


def clear_probe_caches() -> None:
    """Drop every cached observation (tests / operator refresh)."""
    for cache in (
        _agent_audit_cache,
        _runtime_probe_cache,
        _sandbox_acceptance_cache,
        _runtime_evidence_cache,
        _real_agent_gate_cache,
    ):
        cache.invalidate()


def _runtime_probes_cached():
    """The shared sandbox runtime probe (7 subprocess runs, ~4s cold)."""
    from backend.development_command.agent_runtime_probe import run_runtime_probes

    return _runtime_probe_cache.get(run_runtime_probes)


def _runtime_evidence_cached():
    """One bounded sweep shared by the evidence, reconciliation and handoff reads."""
    return _runtime_evidence_cache.get(runtime_evidence.collect_runtime_evidence)


def _real_agent_gate_cached():
    from backend.development_command import agent_gate

    return _real_agent_gate_cache.get(agent_gate.evaluate_real_agent_gate)



@router.get("/overview")
def overview():
    data = registry.build_overview()
    observation = production_observation.production_observation()
    declared = {item["workstreamId"]: item.get("productionStatus", "UNKNOWN") for item in data["workstreams"]}
    dc, = observation["workstreams"]
    if data["knowledgeHub"].get("store"):
        data["knowledgeHub"]["store"] = "CONFIGURED"
    data["productionObservation"] = {
        **observation,
        "workstreams": [{**dc, "declared_status": declared.get("DC", "UNKNOWN")}],
    }
    counts = get_task_controller().store.count_by_status()
    data["taskCounts"] = {
        "active": counts.get(task_types.STATUS_RUNNING, 0),
        "pending": sum(counts.get(status, 0) for status in (
            task_types.STATUS_CREATED, task_types.STATUS_QUEUED,
            task_types.STATUS_APPROVAL_REQUIRED, task_types.STATUS_RECOVERY_PENDING,
        )),
        "completed": counts.get(task_types.STATUS_COMPLETED, 0),
        "blocked": counts.get(task_types.STATUS_BLOCKED, 0),
    }
    data["agentRuntimeStatus"] = agent_runtime_policy.evaluate_runtime().to_dict()["runtime_acceptance"]
    return data


@router.get("/workstreams")
def workstreams():
    return {"workstreams": registry.get_workstreams()}


@router.get("/integrations")
def integrations():
    return {"integrations": registry.get_integrations()}


@router.get("/knowledge")
def knowledge():
    return registry.get_knowledge_status()


@router.get("/chatgpt-bridge")
def chatgpt_bridge():
    return registry.get_chatgpt_bridge()


# ---------------------------------------------------------------------------
# DC-03: read-only observability endpoints
# ---------------------------------------------------------------------------

@router.get("/integrations/runtime-sweep")
def integrations_runtime_sweep():
    """Read-only cross-tab runtime sweep (source contract verified; runtime UNKNOWN)."""
    return runtime_sweep.sweep_integrations()


@router.get("/integrations/runtime-evidence")
def integrations_runtime_evidence():
    """Live read-only GET sweep of the running runtime (auth never bypassed)."""
    try:
        cached = _runtime_evidence_cached()
    except ProbeComputeTimeout:
        return {
            "generatedAt": None,
            "status": "PENDING",
            "counts": {},
            "integrations": [],
            "probeAgeSeconds": None,
            "note": "runtime sweep still in progress; no result fabricated",
        }
    return {**cached.value, "probeAgeSeconds": _probe_age(cached), "probeStale": cached.stale}


@router.get("/integrations/runtime-reconciliation")
def integrations_runtime_reconciliation():
    """Cause classification + handoff candidates for non-PASS integrations.

    Reuses the bounded evidence sweep instead of repeating it: the previous
    implementation swept the running runtime a second time for every page load.
    """
    try:
        cached = _runtime_evidence_cached()
    except ProbeComputeTimeout:
        return {"counts": {}, "reconciled": [], "handoffCandidates": [], "status": "PENDING"}
    evidence = cached.value
    result = runtime_reconciliation.reconcile(evidence=evidence)
    return {**result, "probeAgeSeconds": _probe_age(cached), "probeStale": cached.stale}



@router.get("/bc-ingestion/status")
def bc_ingestion_status():
    """Read-only status of the DC→BC test ingestion (never Production store)."""
    from backend.development_command.bc_ingestion_adapter import _default_test_store_path
    from backend.knowledge_hub.knowledge_store import KnowledgeStore

    path = _default_test_store_path()
    if not path.exists():
        return {
            "testStorePath": str(path),
            "exists": False,
            "recordCount": 0,
            "productionStoreUntouched": True,
        }
    store = KnowledgeStore.open(path)
    try:
        count = len(store.list_records(limit=20))
    finally:
        store.close()
    return {
        "testStorePath": str(path),
        "exists": True,
        "recordCount": count,
        "productionStoreUntouched": True,
    }


@router.get("/sandbox-acceptance")
def sandbox_acceptance():
    """OS-level sandbox acceptance probes (honest PASS/BLOCKED, no mock)."""
    try:
        cached = _sandbox_acceptance_cache.get(sandbox_probe.run_acceptance)
    except ProbeComputeTimeout:
        return {
            "os_isolation": "UNKNOWN",
            "probes": [],
            "status": "PENDING",
            "note": "sandbox probes still in progress; no verdict fabricated",
        }
    return {**cached.value, "probeAgeSeconds": _probe_age(cached), "probeStale": cached.stale}


@router.get("/agent-status")
def agent_status():
    """Agent execution gate + sandbox isolation status (read-only)."""
    try:
        cached = _agent_audit_cache.get(get_task_controller().audit)
    except ProbeComputeTimeout:
        return {
            "status": "PENDING",
            "note": "agent audit still in progress; no verdict fabricated",
        }
    return {**cached.value, "probeAgeSeconds": _probe_age(cached), "probeStale": cached.stale}


@router.get("/agent-runtime/status")
def agent_runtime_status():
    """Dedicated OpenCode runtime + credential-scope status (read-only)."""
    try:
        cached = _runtime_probes_cached()
    except ProbeComputeTimeout:
        return {
            "runtime_acceptance": {"runtime_acceptance": "PENDING"},
            "probes": [],
            "status": "PENDING",
            "note": "runtime probes still in progress; no verdict fabricated",
        }
    return {**cached.value, "probeAgeSeconds": _probe_age(cached), "probeStale": cached.stale}



@router.get("/budget/status")
def budget_status():
    """API budget policy + allocation summary (read-only, no secrets)."""
    from backend.development_command import budget_policy as bpol
    from backend.development_command.budget_controller import BudgetController

    policy = bpol.policy_from_env()
    verdict = bpol.evaluate(policy)
    ctl = BudgetController()
    summary = ctl.summary(limit=200)
    return {
        "policy": policy.to_dict(),
        "verdict": verdict,
        "execution_path": bpol.classify_execution_path(policy),
        "summary": summary,
    }


@router.get("/workstream-coordination")
def workstream_coordination():
    """Read-only coordination snapshot: roles + CC→FF② handoffs (foundation)."""
    from backend.development_command.workstream_registry import build_coordination_snapshot

    return build_coordination_snapshot()


@router.get("/agent-runs")
def agent_runs(task_id: str = None, limit: int = 200):
    """Read-only execution history of real agent runs (no secrets)."""
    from backend.development_command.agent_result_collector import get_agent_result_collector

    collector = get_agent_result_collector()
    return {"runs": collector.list_runs(task_id=task_id, limit=limit)}


@router.get("/real-agent-acceptance/status")
def real_agent_acceptance_status():
    """Read-only first-real-agent-acceptance readiness (no paid call).

    Uses the shared bounded observations for the sandbox probes and the gate so
    this read does not re-run the same subprocess work as the runtime/agent
    panels. A paid run is never authorized from here.
    """
    from backend.development_command.real_agent_acceptance import acceptance_readiness

    try:
        probes = _runtime_probes_cached()
        gate_cached = _real_agent_gate_cached()
    except ProbeComputeTimeout:
        return {
            "REAL_AGENT_STATUS": "PENDING",
            "REAL_AGENT_GATE": "UNKNOWN",
            "readiness": {},
            "budget": {},
            "blocking": [],
            "status": "PENDING",
            "note": "readiness probes still in progress; no verdict fabricated",
        }
    gate = gate_cached.value
    readiness = acceptance_readiness(probes=probes.value, gate=gate)
    return {
        "REAL_AGENT_STATUS": (
            "APPROVAL_REQUIRED" if gate["REAL_AGENT_GATE"] != "ENABLED" else "ENABLED"
        ),
        "REAL_AGENT_GATE": gate["REAL_AGENT_GATE"],
        "readiness": readiness["readiness"],
        "budget": readiness["budget"],
        "blocking": gate["BLOCKING_CONDITIONS"],
        "probeAgeSeconds": _probe_age(probes),
        "gateAgeSeconds": _probe_age(gate_cached),
        "probeStale": probes.stale or gate_cached.stale,
    }



@router.get("/operator-approval/status")
def operator_approval_status(task_id: str = None):
    """Read-only DC-11 operator approval + real agent status (no paid call)."""
    from backend.development_command.operator_approval import operator_approval_status as _status

    return _status(task_id=task_id)


@router.get("/operator-approval/{task_id}")
def operator_approval_detail(task_id: str):
    """Read-only approval state for one task (no secrets)."""
    from backend.development_command.operator_approval import (
        approval_for_task,
        approval_status_dict,
    )

    record = approval_for_task(task_id)
    return approval_status_dict(record)


@router.get("/handoff")
def handoff(status: str = None, limit: int = 500):
    """Knowledge Hub handoff outbox + delivery status (DC-owned stores only)."""
    from backend.development_command.handoff_delivery import HandoffDeliveryStore

    outbox = get_outbox()
    delivery = HandoffDeliveryStore()
    return {
        "counts": outbox.summary_counts(),
        "events": outbox.list_events(status=status, limit=limit),
        "delivery": {
            "store": str(delivery._path),
            "deliveredCount": delivery.count(),
            "note": "DC-owned staging store only; Production Knowledge Store is never written",
        },
    }


# ---------------------------------------------------------------------------
# DC-06: read-only development-task observability
# ---------------------------------------------------------------------------

@router.get("/development-tasks")
def development_tasks(phase: str = None, limit: int = 200):
    """Read-only listing of development tasks (orchestrator lifecycle)."""
    orch = get_development_orchestrator()
    tasks = orch.store.list_tasks(phase=phase, limit=limit)
    counts: dict = {}
    for t in tasks:
        counts[t["current_phase"]] = counts.get(t["current_phase"], 0) + 1
    return {"tasks": tasks, "counts": counts}


@router.get("/development-tasks/{task_id}")
def development_task_detail(task_id: str):
    """Read-only detail of one development task."""
    orch = get_development_orchestrator()
    task = orch.store.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail={"status": "NOT_FOUND"})
    return task
