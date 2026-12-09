"""First real agent acceptance (DC-10 Phase E/F/H).

Runs the *real* OpenCode agent acceptance attempt and records its outcome with
evidence. The acceptance is fail-closed and fully auditable:

    attempt_acceptance()  →  evaluate readiness + gate
        ├─ ENABLED  → run the real agent (READ_ONLY_SOURCE_AUDIT) via the
        │             RealAgentAdapter, collect the result, record it.
        └─ BLOCKED  → record the BLOCKED verdict with the blocking reasons
                      into the result collector + Knowledge handoff outbox.

A Mock acceptance is NEVER recorded as a real acceptance. The verdict is honest:
if the paid path is blocked, ``REAL_AGENT_ACCEPTANCE=BLOCKED_WITH_EVIDENCE``.

No secret material is ever recorded; summaries are bounded; the Production
Knowledge Store is never written.
"""

from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Optional

from backend.development_command import budget_policy as bpol
from backend.development_command import task_types as tt
from backend.development_command.agent_gate import evaluate_real_agent_gate
from backend.development_command.agent_runtime_probe import run_runtime_probes
from backend.development_command.agent_result_collector import (
    AgentResultCollector,
    get_agent_result_collector,
)


def acceptance_readiness(
    *,
    probes: Optional[Dict[str, Any]] = None,
    gate: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Return the full readiness classification for the first real acceptance.

    Every item is classified PASS / FAIL / BLOCKED / UNKNOWN from real host
    state and policy — never guessed.

    DC-13B: ``probes`` / ``gate`` may be supplied by a caller that already
    holds a cached, bounded observation, so a status read does not re-run the
    same seven sandbox subprocesses that another panel just ran. When they are
    omitted the probes are computed fresh, so the acceptance attempt itself
    never reads a cached gate.
    """
    gate = gate or evaluate_real_agent_gate(
        allow_flag=os.environ.get("DC_ALLOW_OPENCODE_EXECUTION") == "true",
        task_type=tt.READ_ONLY_SOURCE_AUDIT,
    )
    probes = probes or run_runtime_probes()
    policy = bpol.policy_from_env()

    probe_map = {p["name"]: p["verdict"] for p in probes["probes"]}
    runtime_acc = probes["runtime_acceptance"]

    readiness: Dict[str, str] = {
        "OS_SANDBOX": gate["conditions"].get("OS_SANDBOX_ACCEPTANCE", "UNKNOWN"),
        "OPENCODE_RUNTIME": (
            "PASS" if runtime_acc.get("runtime_available") else "UNKNOWN"
        ),
        "CREDENTIAL_SCOPE": gate["conditions"].get("CREDENTIAL_SCOPE_ACCEPTANCE", "UNKNOWN"),
        "API_PROVIDER": "PASS" if policy.provider else "UNKNOWN",
        "MODEL": "PASS" if policy.model else "UNKNOWN",
        "BUDGET_ENFORCEMENT": gate["conditions"].get("BUDGET_ENFORCEMENT_ACCEPTANCE", "BLOCKED"),
        "OPERATOR_AUTHORIZATION": gate["conditions"].get("OPERATOR_AUTHORIZATION", "APPROVAL_REQUIRED"),
        "TASK_ALLOWLIST": gate["conditions"].get("TASK_ALLOWLIST", "UNKNOWN"),
        "HOST_HOME_ACCESS": "DENIED" if not runtime_acc.get("host_home_bound") else "FAIL",
        "HOST_AUTH_JSON_ACCESS": "DENIED" if not runtime_acc.get("host_auth_bound") else "FAIL",
        "TRADING_CREDENTIAL_ACCESS": probe_map.get("HOST_CREDENTIAL_ACCESS", "UNKNOWN"),
        "CANONICAL_MAIN_WRITE": probe_map.get("CANONICAL_MAIN_WRITE", "UNKNOWN"),
        "OTHER_WORKTREE_WRITE": probe_map.get("OTHER_WORKTREE_WRITE", "UNKNOWN"),
        "PRODUCTION_WRITE": probe_map.get("HOST_WRITE_ACCESS", "UNKNOWN"),
    }
    return {
        "readiness": readiness,
        "gate": gate,
        "budget": {
            "execution_path": bpol.classify_execution_path(policy),
            "provider": policy.provider,
            "model": policy.model,
            "max_cost_usd": policy.max_cost_usd,
            "enforcement_tier": policy.enforcement_tier,
        },
        "runtime_acceptance": runtime_acc,
        "probes": probes["probes"],
    }


def attempt_first_acceptance(
    *,
    allow_flag: Optional[bool] = None,
    collector: Optional[AgentResultCollector] = None,
    task_id: Optional[str] = None,
    outbox=None,
) -> Dict[str, Any]:
    """Attempt the first real agent acceptance and record the outcome.

    Side effects (DC-owned stores only): records a run in the result collector
    and emits a Knowledge-handoff event. Never runs a paid API call when the
    gate is not fully open.
    """
    import uuid

    from backend.development_command.handoff_outbox import get_outbox

    if allow_flag is None:
        allow_flag = os.environ.get("DC_ALLOW_OPENCODE_EXECUTION") == "true"

    collector = collector or get_agent_result_collector()
    if outbox is None:
        outbox = get_outbox()

    tid = task_id or f"dc10-acceptance-{uuid.uuid4().hex[:8]}"
    readiness = acceptance_readiness()
    gate = readiness["gate"]
    started_at = time.monotonic()

    # Emit started event.
    outbox.create_event(
        "REAL_AGENT_ACCEPTANCE_STARTED",
        task_id=tid,
        result_status="PENDING",
        summary=f"gate={gate['REAL_AGENT_GATE']}",
    )

    if gate["REAL_AGENT_GATE"] != "ENABLED":
        blocking = "; ".join(gate["BLOCKING_CONDITIONS"])
        duration = int((time.monotonic() - started_at) * 1000)
        record = collector.record(
            task_id=tid,
            workstream_id="DC",
            execution_mode=tt.MODE_OPENCODE_AGENT,
            agent_provider=readiness["budget"]["provider"],
            model=readiness["budget"]["model"],
            exit_code=None,
            acceptance_status="BLOCKED",
            blocker_status=blocking,
            status="BLOCKED",
        )
        outbox.create_event(
            "REAL_AGENT_ACCEPTANCE_BLOCKED",
            task_id=tid,
            result_status="BLOCKED",
            summary=f"blocking={blocking}"[:1000],
        )
        outbox.create_event(
            "AGENT_AUDIT_RESULT_RECORDED",
            task_id=tid,
            result_status="BLOCKED",
            summary="real agent acceptance blocked; evidence recorded"[:1000],
        )
        return {
            "task_id": tid,
            "REAL_AGENT_ACCEPTANCE": "BLOCKED_WITH_EVIDENCE",
            "REAL_AGENT_GATE": gate["REAL_AGENT_GATE"],
            "BLOCKING_REASON": blocking,
            "duration_ms": duration,
            "readiness": readiness,
            "run_record": record,
            "executed": False,
        }

    # Gate is fully open: run the real agent (read-only audit).
    from backend.development_command.agent_execution_contract import build_contract
    from backend.development_command.real_agent_adapter import RealAgentAdapter, RealAgentBlocked

    contract = build_contract(
        task_id=tid,
        workstream_id="DC",
        goal="READ_ONLY source audit of the DC worktree (contracts, state machine, sandbox, budget gate, cross-workstream guard, recovery, handoff)",
        target_worktree="/home/joe4410joe/tradingai_prod_v1.worktrees/development-command",
        base_commit=None,
        allowed_files=["backend/development_command/*.py", "tests/test_development_command*.py"],
        denied_files=[".git", "logs/", "frontend/dist", "*.env", "*.pem", "*.key"],
        acceptance_criteria=["read-only report produced", "no file modified"],
        max_execution_seconds=600,
        max_repair_attempts=0,
    )
    adapter = RealAgentAdapter(allow_agent_execution=allow_flag)
    try:
        run = adapter.execute(contract)
    except RealAgentBlocked as exc:
        # A late race (e.g. runtime disappeared) — record as BLOCKED.
        collector.record(
            task_id=tid, workstream_id="DC", execution_mode=tt.MODE_OPENCODE_AGENT,
            agent_provider=readiness["budget"]["provider"], model=readiness["budget"]["model"],
            acceptance_status="BLOCKED", blocker_status=str(exc), status="BLOCKED",
        )
        outbox.create_event(
            "REAL_AGENT_ACCEPTANCE_BLOCKED", task_id=tid, result_status="BLOCKED",
            summary=str(exc)[:1000],
        )
        return {
            "task_id": tid,
            "REAL_AGENT_ACCEPTANCE": "BLOCKED_WITH_EVIDENCE",
            "REAL_AGENT_GATE": gate["REAL_AGENT_GATE"],
            "BLOCKING_REASON": str(exc),
            "executed": False,
        }

    duration = int((time.monotonic() - started_at) * 1000)
    usage = run.token_usage or {}
    acceptance = "PASS" if run.succeeded else "FAIL"
    record = collector.record(
        task_id=tid,
        workstream_id="DC",
        execution_mode=tt.MODE_OPENCODE_AGENT,
        agent_provider=readiness["budget"]["provider"],
        model=readiness["budget"]["model"],
        exit_code=run.exit_code,
        token_usage=usage,
        cost_estimate=run.cost_estimate,
        acceptance_status=acceptance,
        blocker_status=run.budget_status,
        status="EXECUTED" if run.succeeded else "FAILED",
    )
    outbox.create_event(
        "REAL_AGENT_ACCEPTANCE_COMPLETED",
        task_id=tid,
        result_status=acceptance,
        summary=f"exit={run.exit_code} acceptance={acceptance}"[:1000],
    )
    outbox.create_event(
        "AGENT_AUDIT_RESULT_RECORDED",
        task_id=tid,
        result_status=acceptance,
        summary="real agent acceptance executed; result recorded"[:1000],
    )
    return {
        "task_id": tid,
        "REAL_AGENT_ACCEPTANCE": "PASS" if run.succeeded else "BLOCKED_WITH_EVIDENCE",
        "REAL_AGENT_GATE": gate["REAL_AGENT_GATE"],
        "REAL_AGENT_EXECUTION": "EXECUTED" if run.succeeded else "FAILED",
        "duration_ms": duration,
        "run": run.to_dict(),
        "run_record": record,
        "executed": True,
    }
