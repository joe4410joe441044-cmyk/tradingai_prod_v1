"""Real agent execution gate (DC-08 Phase F).

A single, multi-condition gate for paid OpenCode agent execution. Every
condition must be PASS before a real (paid) run is allowed. ``REAL_AGENT_GATE``
is ENABLED only when all conditions pass; any unverified condition yields
BLOCKED.

Conditions:

    OS_SANDBOX_ACCEPTANCE        — bubblewrap full write isolation available
    RUNTIME_ACCEPTANCE           — dedicated runtime can start opencode in sandbox
    CREDENTIAL_SCOPE_ACCEPTANCE  — no host home / host auth.json exposure
    BUDGET_ENFORCEMENT_ACCEPTANCE — hard-enforced cost cap (not estimation-only)
    OPERATOR_AUTHORIZATION       — operator approved (DC_ALLOW_OPENCODE_EXECUTION)
    TASK_ALLOWLIST               — task type is allowlisted and agent-mode

The legacy ``DC_ALLOW_OPENCODE_EXECUTION`` flag is *not* treated as a
standalone safety decision: flipping an environment variable alone can never
open the gate. OS isolation, runtime, credential scope, and budget enforcement
are evaluated from real host state / policy and cannot be spoofed by env.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

from backend.development_command import agent_runtime_policy as rtp
from backend.development_command import budget_policy as bpol
from backend.development_command import sandbox as sandbox_mod
from backend.development_command import sandbox_policy as policy_mod
from backend.development_command import task_types as tt


def _operator_authorized(allow_flag: Optional[bool]) -> bool:
    if allow_flag is not None:
        return bool(allow_flag)
    return os.environ.get("DC_ALLOW_OPENCODE_EXECUTION", "false") == "true"


def evaluate_real_agent_gate(
    *,
    allow_flag: Optional[bool] = None,
    task_type: Optional[str] = None,
    policy: Optional[bpol.BudgetPolicy] = None,
) -> Dict[str, Any]:
    """Evaluate every gate condition and return ENABLED/BLOCKED verdict.

    This is fail-closed and side-effect free (no paid API call). ``policy``, when
    supplied, overrides the environment-derived budget policy (used by the
    task-scoped approval path so an operator-approved budget can be evaluated).
    """
    caps = sandbox_mod.detect_capabilities()
    sandbox_verdict = policy_mod.evaluate(caps)

    runtime = rtp.evaluate_runtime()
    budget = bpol.evaluate(policy if policy is not None else bpol.policy_from_env())

    operator = _operator_authorized(allow_flag)
    task_allowed = task_type is None or tt.is_allowed_task_type(task_type)

    conditions: Dict[str, str] = {
        "OS_SANDBOX_ACCEPTANCE": (
            "PASS" if sandbox_verdict.agent_execution_allowed else "BLOCKED"
        ),
        "RUNTIME_ACCEPTANCE": (
            "PASS" if runtime.runtime_available else "BLOCKED"
        ),
        "CREDENTIAL_SCOPE_ACCEPTANCE": (
            "PASS" if runtime.accepted() else "BLOCKED"
        ),
        "BUDGET_ENFORCEMENT_ACCEPTANCE": budget["budget_enforcement_acceptance"],
        "OPERATOR_AUTHORIZATION": "PASS" if operator else "APPROVAL_REQUIRED",
        "TASK_ALLOWLIST": "PASS" if task_allowed else "FAIL",
    }

    blocking = [k for k, v in conditions.items() if v != "PASS"]
    enabled = not blocking

    return {
        "conditions": conditions,
        "REAL_AGENT_GATE": "ENABLED" if enabled else "BLOCKED",
        "BLOCKING_CONDITIONS": blocking,
        "BUDGET": {
            "tier": budget["tier"],
            "enforced": budget["enforced"],
            "has_cost_cap": budget["has_cost_cap"],
            "price_known": budget["price_known"],
            "blocking_conditions": budget["blocking_conditions"],
        },
        "RUNTIME": runtime.to_dict(),
        "SANDBOX_BACKEND": sandbox_verdict.backend_name,
        "FULL_WRITE_ISOLATION": caps.full_write_isolation,
    }


def evaluate_real_agent_gate_for_task(
    *,
    task_id: str,
    task_type: Optional[str] = None,
    approval_store=None,
) -> Dict[str, Any]:
    """Evaluate the gate for a specific task, honoring a stored operator approval.

    A task-scoped, one-time, unexpired ``APPROVAL_GRANTED`` record is the *only*
    thing that satisfies ``OPERATOR_AUTHORIZATION``. The legacy
    ``DC_ALLOW_OPENCODE_EXECUTION`` env flag can never open this task-scoped
    path. The approved budget policy (when present) is evaluated independently
    for budget enforcement. The result includes an ``OPERATOR_APPROVAL`` view.
    """
    from backend.development_command import operator_approval as oa

    record = oa.approval_for_task(task_id, store=approval_store)
    operator_approved = oa.is_granted(record)

    policy = None
    if record is not None and record.get("budget_policy"):
        policy = oa.budget_policy_from_approval(record)

    gate = evaluate_real_agent_gate(
        allow_flag=True if operator_approved else False,
        task_type=task_type,
        policy=policy,
    )
    gate["OPERATOR_APPROVAL"] = oa.approval_status_dict(record)
    return gate
