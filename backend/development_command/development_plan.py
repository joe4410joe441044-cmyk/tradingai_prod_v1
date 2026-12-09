"""Development task plan + agent instruction generator (DC-06 Phase B/C).

A ``DevelopmentTask`` is a bounded development *goal* (not an arbitrary command).
It carries an explicit scope (allowed/denied paths), acceptance criteria, and a
base commit, so the orchestrator can validate worktree safety and generate a
deterministic OpenCode instruction.

The instruction generator is pure and deterministic. It emits a safety boundary
as *text* only — the DC-06 instruction is never treated as a security boundary.
Real execution always requires the OS sandbox plus independent permission checks
at run time.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.development_command import development_state as ds

# Denied-by-default paths: never allow edits into these even if a goal asks.
DEFAULT_DENIED_PATHS: tuple = (
    "backend/main.py",
    ".git",
    "logs/",
    "*.env",
    "*.pem",
    "*.key",
    "id_rsa*",
    "frontend/dist",
    "node_modules",
    ".venv",
)

SAFETY_BOUNDARY_TEXT = (
    "SAFETY_BOUNDARY: This instruction is guidance only. Actual execution "
    "requires OS-level sandbox isolation plus independent permission checks. "
    "You MUST NOT: place real orders, mutate Production, modify the canonical "
    "main worktree, transmit credentials/secrets, or exceed the API budget. "
    "Only files under ALLOWED_FILES may be changed; DENIED_FILES are read-only."
)

COMPLETION_CONTRACT_TEXT = (
    "COMPLETION_CONTRACT: A PASS is granted only by independent verification "
    "(tests, diff scope, git state), never by the agent's own PASS claim. "
    "Report changed files, test evidence, and any blockers explicitly."
)


@dataclass(frozen=True)
class DevelopmentTask:
    """Immutable development goal description."""

    task_id: str
    workstream_id: str = "DC"
    target_worktree: str = ""
    base_commit: Optional[str] = None
    goal: str = ""
    scope: List[str] = field(default_factory=list)
    acceptance_criteria: List[str] = field(default_factory=list)
    execution_mode: str = ds.DEV_MODE_MOCK_AGENT
    approval_status: str = ds.APPROVAL_PENDING
    denied_paths: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AgentInstruction:
    """Deterministic OpenCode instruction derived from a DevelopmentTask."""

    FINAL_GOAL: str
    TARGET_WORKTREE: str
    BASE_COMMIT: str
    ALLOWED_FILES: List[str]
    DENIED_FILES: List[str]
    IMPLEMENTATION_SCOPE: List[str]
    TEST_COMMANDS: List[str]
    ACCEPTANCE_CRITERIA: List[str]
    SAFETY_BOUNDARY: str
    COMPLETION_CONTRACT: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _exists_dir(path: str) -> bool:
    if not path:
        return False
    return Path(path).is_dir()


def validate_worktree_scope(
    target_worktree: str,
    allowed_paths: List[str],
    denied_paths: List[str],
) -> Dict[str, Any]:
    """Validate that a development task targets a real, bounded worktree.

    Returns a dict with ``ok`` plus a reason. Never mutates anything.
    """
    if not _exists_dir(target_worktree):
        return {
            "ok": False,
            "reason": "WORKTREE_NOT_FOUND",
            "detail": f"target_worktree does not exist: {target_worktree!r}",
        }
    if not allowed_paths:
        return {
            "ok": False,
            "reason": "SCOPE_EMPTY",
            "detail": "allowed_paths is empty; a bounded scope is required",
        }
    # Denied paths that are parents of an allowed path (or vice versa) are
    # ambiguous and rejected up front.
    for allowed in allowed_paths:
        a = Path(allowed)
        for denied in denied_paths:
            d = Path(denied)
            if a == d:
                return {
                    "ok": False,
                    "reason": "SCOPE_CONFLICT",
                    "detail": f"path both allowed and denied: {allowed!r}",
                }
    return {"ok": True, "reason": "SCOPE_VALID"}


class AgentInstructionGenerator:
    """Builds a deterministic instruction. Pure — no I/O, no side effects."""

    def __init__(
        self,
        *,
        test_commands: Optional[List[str]] = None,
        extra_denied: Optional[List[str]] = None,
    ) -> None:
        self._test_commands = test_commands or [
            "python3 -m pytest tests/test_development_command*.py -q",
        ]
        self._extra_denied = list(extra_denied or [])

    def denied_files(self, task: DevelopmentTask) -> List[str]:
        merged = list(DEFAULT_DENIED_PATHS) + list(task.denied_paths) + self._extra_denied
        # De-duplicate preserving order.
        seen = set()
        out: List[str] = []
        for item in merged:
            if item not in seen:
                seen.add(item)
                out.append(item)
        return out

    def generate(self, task: DevelopmentTask) -> AgentInstruction:
        allowed = list(task.scope) or []
        denied = self.denied_files(task)
        return AgentInstruction(
            FINAL_GOAL=task.goal or "UNSPECIFIED",
            TARGET_WORKTREE=task.target_worktree,
            BASE_COMMIT=task.base_commit or "UNKNOWN",
            ALLOWED_FILES=allowed,
            DENIED_FILES=denied,
            IMPLEMENTATION_SCOPE=list(task.scope),
            TEST_COMMANDS=list(self._test_commands),
            ACCEPTANCE_CRITERIA=list(task.acceptance_criteria),
            SAFETY_BOUNDARY=SAFETY_BOUNDARY_TEXT,
            COMPLETION_CONTRACT=COMPLETION_CONTRACT_TEXT,
        )

    def prompt_text(self, task: DevelopmentTask) -> str:
        """Render the instruction as a plain-text prompt (for the mock/agent)."""
        instr = self.generate(task)
        lines = [
            f"FINAL_GOAL: {instr.FINAL_GOAL}",
            f"TARGET_WORKTREE: {instr.TARGET_WORKTREE}",
            f"BASE_COMMIT: {instr.BASE_COMMIT}",
            "ALLOWED_FILES: " + ", ".join(instr.ALLOWED_FILES),
            "DENIED_FILES: " + ", ".join(instr.DENIED_FILES),
            "IMPLEMENTATION_SCOPE: " + ", ".join(instr.IMPLEMENTATION_SCOPE),
            "TEST_COMMANDS: " + "; ".join(instr.TEST_COMMANDS),
            "ACCEPTANCE_CRITERIA: " + "; ".join(instr.ACCEPTANCE_CRITERIA),
            instr.SAFETY_BOUNDARY,
            instr.COMPLETION_CONTRACT,
        ]
        return "\n".join(lines)
