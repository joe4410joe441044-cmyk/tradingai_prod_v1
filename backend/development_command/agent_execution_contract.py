"""Agent execution contract (DC-09 Phase E / B).

The formal instruction contract handed to the real OpenCode agent. It is a
pure, deterministic data object (no I/O) that pins the *exact* boundaries of a
single agent task: identity, workstream, target worktree/branch/base-commit,
allowed/denied files, implementation scope, test commands, acceptance criteria,
safety boundary, completion contract, and hard limits.

Cross-workstream mutation is rejected at contract-construction time: a task
owned by one workstream may not target another workstream's worktree. Any
cross-workstream dependency must instead produce a formal HANDOFF.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from backend.development_command import development_state as ds

# Workstream → authoritative worktree (DC-09 Phase I). Used only for the
# cross-workstream mutation guard. Real mutation of these worktrees stays denied
# for the DC runtime (see development_commit.AUTHORIZED_WORKTREES).
WORKSTREAM_WORKTREES: Dict[str, str] = {
    "DC": "/home/joe4410joe/tradingai_prod_v1.worktrees/development-command",
    "CC": "/home/joe4410joe/tradingai_prod_v1.worktrees/cc-hyro-common-market-reuse",
    "FF": "/home/joe4410joe/tradingai_prod_v1.worktrees/work-ff-02-provider-aware-hyro-market-selection",
    "FF02": "/home/joe4410joe/tradingai_prod_v1.worktrees/work-ff-02-provider-aware-hyro-market-selection",
    "DD": "/home/joe4410joe/tradingai_prod_v1.worktrees/dd-mm-ui-restructuring",
    "DDA": "/home/joe4410joe/tradingai_prod_v1.worktrees/dd-mm-ui-restructuring",
    "I": "/home/joe4410joe/tradingai_prod_v1",
    "AA": "/home/joe4410joe/tradingai_prod_v1.worktrees/work-aa-release-candidate",
    "BB": "/home/joe4410joe/tradingai_prod_v1.worktrees/ai-context-sharing",
    "BC": "/home/joe4410joe/tradingai_prod_v1.worktrees/bc-production-reconciliation",
    "GG": "/home/joe4410joe/tradingai_prod_v1.worktrees/work-gg-multi-provider-account-status",
    "MM": "/home/joe4410joe/tradingai_prod_v1.worktrees/money-management",
}

# Formal coordination states (DC-09 Phase I).
HANDOFF_READY = "HANDOFF_READY"
HANDOFF_ACCEPTED = "HANDOFF_ACCEPTED"
INTEGRATION_AUTHORIZED = "INTEGRATION_AUTHORIZED"
INTEGRATION_IN_PROGRESS = "INTEGRATION_IN_PROGRESS"
INTEGRATION_COMPLETED = "INTEGRATION_COMPLETED"
PRODUCTION_DEPLOYED = "PRODUCTION_DEPLOYED"

COORDINATION_STATES = (
    HANDOFF_READY,
    HANDOFF_ACCEPTED,
    INTEGRATION_AUTHORIZED,
    INTEGRATION_IN_PROGRESS,
    INTEGRATION_COMPLETED,
    PRODUCTION_DEPLOYED,
)


@dataclass(frozen=True)
class AgentExecutionContract:
    """The formal instruction contract for a single agent task."""

    TASK_ID: str
    WORKSTREAM_ID: str
    FINAL_GOAL: str

    TARGET_WORKTREE: str
    TARGET_BRANCH: str
    BASE_COMMIT: str

    ALLOWED_FILES: List[str]
    DENIED_FILES: List[str]

    IMPLEMENTATION_SCOPE: List[str]
    TEST_COMMANDS: List[str]
    ACCEPTANCE_CRITERIA: List[str]

    SAFETY_BOUNDARY: str
    COMPLETION_CONTRACT: str

    MAX_EXECUTION_SECONDS: int = 600
    MAX_REPAIR_ATTEMPTS: int = 2

    def to_dict(self) -> Dict[str, Any]:
        return {
            "TASK_ID": self.TASK_ID,
            "WORKSTREAM_ID": self.WORKSTREAM_ID,
            "FINAL_GOAL": self.FINAL_GOAL,
            "TARGET_WORKTREE": self.TARGET_WORKTREE,
            "TARGET_BRANCH": self.TARGET_BRANCH,
            "BASE_COMMIT": self.BASE_COMMIT,
            "ALLOWED_FILES": list(self.ALLOWED_FILES),
            "DENIED_FILES": list(self.DENIED_FILES),
            "IMPLEMENTATION_SCOPE": list(self.IMPLEMENTATION_SCOPE),
            "TEST_COMMANDS": list(self.TEST_COMMANDS),
            "ACCEPTANCE_CRITERIA": list(self.ACCEPTANCE_CRITERIA),
            "SAFETY_BOUNDARY": self.SAFETY_BOUNDARY,
            "COMPLETION_CONTRACT": self.COMPLETION_CONTRACT,
            "MAX_EXECUTION_SECONDS": self.MAX_EXECUTION_SECONDS,
            "MAX_REPAIR_ATTEMPTS": self.MAX_REPAIR_ATTEMPTS,
        }


def worktree_owner(target_worktree: str) -> Optional[str]:
    """Return the workstream that owns a worktree path, or None if unknown."""
    for ws_id, path in WORKSTREAM_WORKTREES.items():
        if target_worktree.rstrip("/") == path.rstrip("/"):
            return ws_id
    return None


def assert_no_cross_workstream_mutation(
    *,
    workstream_id: str,
    target_worktree: str,
) -> None:
    """Reject a task whose workstream does not own the target worktree.

    e.g. a CC task targeting the FF② worktree is forbidden. The DC workstream is
    the only workstream authorized to operate on its own development-command
    worktree; all other cross-workstream edits require a formal HANDOFF.
    """
    owner = worktree_owner(target_worktree)
    if owner is None:
        # Unknown worktree: only allow a temp/test repo (validated elsewhere).
        return
    if owner != workstream_id:
        raise ValueError(
            f"CROSS_WORKSTREAM_MUTATION: workstream {workstream_id!r} may not "
            f"target worktree owned by {owner!r} ({target_worktree!r}). A formal "
            f"HANDOFF is required."
        )


def build_contract(
    *,
    task_id: str,
    workstream_id: str,
    goal: str,
    target_worktree: str,
    target_branch: str = "",
    base_commit: Optional[str] = None,
    allowed_files: Optional[List[str]] = None,
    denied_files: Optional[List[str]] = None,
    test_commands: Optional[List[str]] = None,
    acceptance_criteria: Optional[List[str]] = None,
    max_execution_seconds: int = 600,
    max_repair_attempts: int = 2,
    safety_boundary: Optional[str] = None,
    completion_contract: Optional[str] = None,
) -> AgentExecutionContract:
    """Build and validate a contract, enforcing the cross-workstream guard."""
    assert_no_cross_workstream_mutation(
        workstream_id=workstream_id,
        target_worktree=target_worktree,
    )
    from backend.development_command.development_plan import (
        SAFETY_BOUNDARY_TEXT,
        COMPLETION_CONTRACT_TEXT,
    )

    return AgentExecutionContract(
        TASK_ID=task_id,
        WORKSTREAM_ID=workstream_id,
        FINAL_GOAL=goal,
        TARGET_WORKTREE=target_worktree,
        TARGET_BRANCH=target_branch,
        BASE_COMMIT=base_commit or "UNKNOWN",
        ALLOWED_FILES=list(allowed_files or []),
        DENIED_FILES=list(denied_files or []),
        IMPLEMENTATION_SCOPE=list(allowed_files or []),
        TEST_COMMANDS=list(test_commands or ["python3 -m pytest tests/test_development_command*.py -q"]),
        ACCEPTANCE_CRITERIA=list(acceptance_criteria or []),
        SAFETY_BOUNDARY=safety_boundary or SAFETY_BOUNDARY_TEXT,
        COMPLETION_CONTRACT=completion_contract or COMPLETION_CONTRACT_TEXT,
        MAX_EXECUTION_SECONDS=max_execution_seconds,
        MAX_REPAIR_ATTEMPTS=max_repair_attempts,
    )


def contract_from_development_task(
    task: Dict[str, Any],
) -> AgentExecutionContract:
    """Build a contract from a development-task record (orchestrator store row)."""
    return build_contract(
        task_id=task["task_id"],
        workstream_id=task.get("workstream_id") or "DC",
        goal=task.get("goal") or "UNSPECIFIED",
        target_worktree=task.get("target_worktree") or "",
        base_commit=task.get("base_commit"),
        allowed_files=task.get("scope_json") or task.get("scope") or [],
        denied_files=task.get("denied_paths_json") or task.get("denied_paths") or [],
        acceptance_criteria=task.get("acceptance_criteria_json") or task.get("acceptance_criteria") or [],
        max_execution_seconds=600,
        max_repair_attempts=2,
    )
