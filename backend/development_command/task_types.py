"""Task type definitions and safe read-only command builders.

Every task type is a fixed, server-side job spec. Requests may only select a
type from ``ALLOWED_TASK_TYPES``; they can never supply an arbitrary command,
an arbitrary file path, or an arbitrary model. Read-only types map to
deterministic, non-mutating subprocess invocations (no shell). Agent-execution
types (OPENCODE) are gated separately and default to BLOCKED.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Status vocabulary
# ---------------------------------------------------------------------------
STATUS_CREATED = "CREATED"
STATUS_QUEUED = "QUEUED"
STATUS_RUNNING = "RUNNING"
STATUS_COMPLETED = "COMPLETED"
STATUS_FAILED = "FAILED"
STATUS_BLOCKED = "BLOCKED"
STATUS_CANCELLED = "CANCELLED"
STATUS_APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
STATUS_RECOVERY_PENDING = "RECOVERY_PENDING"

TERMINAL_STATUSES = frozenset({
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_BLOCKED,
    STATUS_CANCELLED,
    STATUS_APPROVAL_REQUIRED,
})

# Execution modes.
MODE_DIRECT_READONLY = "DIRECT_READONLY"
MODE_OPENCODE_AGENT = "OPENCODE_AGENT"

# Result acceptance states (distinct from process exit success).
RESULT_EXECUTION_SUCCESS = "EXECUTION_SUCCESS"
RESULT_TASK_ACCEPTANCE_PASS = "TASK_ACCEPTANCE_PASS"
RESULT_TASK_ACCEPTANCE_FAIL = "TASK_ACCEPTANCE_FAIL"
RESULT_TASK_ACCEPTANCE_UNKNOWN = "TASK_ACCEPTANCE_UNKNOWN"

# DC-09: first real-agent acceptance task type (read-only, no mutation).
READ_ONLY_SOURCE_AUDIT = "READ_ONLY_SOURCE_AUDIT"

# DC-03 acceptance classification (bounded verdict for collected results).
ACCEPTANCE_PASS = "PASS"
ACCEPTANCE_PARTIAL = "PARTIAL"
ACCEPTANCE_FAIL = "FAIL"
ACCEPTANCE_BLOCKED = "BLOCKED"
ACCEPTANCE_UNKNOWN = "UNKNOWN"

# Execution mode labels.
MODE_LABEL_DIRECT_READONLY = "DIRECT_READONLY"
MODE_LABEL_OPENCODE_AGENT = "OPENCODE_AGENT"

# Error classification (Phase D).
ERROR_INSUFFICIENT_BALANCE = "INSUFFICIENT_BALANCE"
ERROR_AUTHENTICATION = "AUTHENTICATION_ERROR"
ERROR_RATE_LIMIT = "RATE_LIMIT"
ERROR_TIMEOUT = "TIMEOUT"
ERROR_RESOURCE_LIMIT = "RESOURCE_LIMIT"
ERROR_AGENT = "AGENT_ERROR"
ERROR_PROCESS_CRASH = "PROCESS_CRASH"
ERROR_UNKNOWN = "UNKNOWN_ERROR"
ERROR_CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class TaskTypeSpec:
    name: str
    mode: str
    argv_builder: Optional[Callable[[str], Tuple[List[str], str]]] = None
    agent_prompt: str = ""

    def build_argv(self, target: str) -> Tuple[List[str], str]:
        if self.argv_builder is None:
            raise ValueError(f"{self.name} has no direct read-only command")
        return self.argv_builder(target)


def _git(argv: List[str], target: str) -> Tuple[List[str], str]:
    return (["git", "--no-optional-locks", "-C", target, *argv], target)


def _test_discovery_argv(target: str) -> Tuple[List[str], str]:
    return (["find", target, "-name", "test_*.py", "-type", "f"], target)


ALLOWED_TASK_TYPES: Dict[str, TaskTypeSpec] = {
    "GIT_STATUS_AUDIT": TaskTypeSpec(
        name="GIT_STATUS_AUDIT",
        mode=MODE_DIRECT_READONLY,
        argv_builder=lambda t: _git(["status", "--short", "--branch"], t),
    ),
    "WORKTREE_INVENTORY": TaskTypeSpec(
        name="WORKTREE_INVENTORY",
        mode=MODE_DIRECT_READONLY,
        argv_builder=lambda t: _git(["worktree", "list", "--porcelain"], t),
    ),
    "SOURCE_CONTRACT_AUDIT": TaskTypeSpec(
        name="SOURCE_CONTRACT_AUDIT",
        mode=MODE_OPENCODE_AGENT,
        agent_prompt=(
            "READ-ONLY task. Inspect the repository at {target} and report the "
            "shared contracts between the frontend and backend (API endpoints, "
            "payload schemas, websocket message types). Do NOT modify any file. "
            "Return a concise structured report with file paths and evidence."
        ),
    ),
    "TEST_DISCOVERY": TaskTypeSpec(
        name="TEST_DISCOVERY",
        mode=MODE_DIRECT_READONLY,
        argv_builder=_test_discovery_argv,
    ),
    "RUNTIME_READONLY_AUDIT": TaskTypeSpec(
        name="RUNTIME_READONLY_AUDIT",
        mode=MODE_OPENCODE_AGENT,
        agent_prompt=(
            "READ-ONLY task. Inspect the runtime status projection code in the "
            "repository at {target} (backend/runtime, backend/api). Report which "
            "read-only status endpoints exist and what they return. Do NOT modify "
            "any file and do NOT call any mutating endpoint. Return a concise "
            "structured report with file paths."
        ),
    ),
    READ_ONLY_SOURCE_AUDIT: TaskTypeSpec(
        name=READ_ONLY_SOURCE_AUDIT,
        mode=MODE_OPENCODE_AGENT,
        agent_prompt=(
            "READ-ONLY source audit. Inspect the repository at {target} and report "
            "the current source contract (module layout, public endpoints, key "
            "files) WITHOUT modifying any file. SOURCE_MODIFICATION=DENIED and "
            "GIT_COMMIT=DENIED. Return a concise structured report with file paths "
            "and evidence."
        ),
    ),
}

_TARGET_ALLOWLIST: Dict[str, str] = {
    "DC": os.environ.get(
        "TRADINGAI_DC_WORKTREE",
        "/home/joe4410joe/tradingai_prod_v1.worktrees/development-command",
    ),
    "CANONICAL": "/home/joe4410joe/tradingai_prod_v1",
}

DEFAULT_TARGET_KEY = "DC"


def resolve_target(target: Optional[str]) -> str:
    if not target:
        return _TARGET_ALLOWLIST[DEFAULT_TARGET_KEY]
    if target in _TARGET_ALLOWLIST:
        return _TARGET_ALLOWLIST[target]
    if target in set(_TARGET_ALLOWLIST.values()):
        return target
    return _TARGET_ALLOWLIST[DEFAULT_TARGET_KEY]


def is_allowed_task_type(task_type: Optional[str]) -> bool:
    return task_type in ALLOWED_TASK_TYPES


def spec_for(task_type: str) -> TaskTypeSpec:
    return ALLOWED_TASK_TYPES[task_type]
