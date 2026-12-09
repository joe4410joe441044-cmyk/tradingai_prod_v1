"""Commit controller for development tasks (DC-06 Phase E2).

Committing a development task is gated by five independent conditions:
WORKTREE_AUTHORIZED, BASE_COMMIT_MATCH, DIFF_SCOPE, TEST_ACCEPTANCE, and
OPERATOR_POLICY. The controller performs a real ``git commit`` but is only ever
pointed at an authorized DC worktree or a disposable temp repository — never at
canonical main or any other workstream.

For DC-06, the *automatic* commit path is validated against a dedicated temp git
repository (``validate_commit_in_temp_repo``). The real DC worktree commit path
is present but requires ``operator_authorized=True`` to activate.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.development_command.development_diff import _run_git

# Worktrees a development task may target (key -> canonical path). Canonical
# main is intentionally absent: automatic commits are never allowed there.
AUTHORIZED_WORKTREES: Dict[str, str] = {
    "DC": "/home/joe4410joe/tradingai_prod_v1.worktrees/development-command",
}

DENIED_COMMIT_WORKTREES = frozenset(
    {
        "/home/joe4410joe/tradingai_prod_v1",
    }
)


def is_authorized_worktree(repo: str) -> bool:
    if repo in DENIED_COMMIT_WORKTREES:
        return False
    return repo in set(AUTHORIZED_WORKTREES.values()) or _is_temp_repo(repo)


def _is_temp_repo(repo: str) -> bool:
    # Temp repos created by our own validation helper live under the system
    # temp dir. We treat them as authorized only for validation commits.
    tmp = Path(tempfile.gettempdir()).resolve()
    try:
        return tmp in Path(repo).resolve().parents
    except OSError:
        return False


def _head(repo: str) -> Optional[str]:
    code, out, _ = _run_git(repo, ["rev-parse", "HEAD"])
    return out.strip() if code == 0 else None


def evaluate_commit_gate(
    *,
    repo: str,
    base_commit: Optional[str],
    diff_validation: Dict[str, Any],
    test_result: Dict[str, Any],
    operator_authorized: bool,
) -> Dict[str, Any]:
    """Evaluate the five commit-gate conditions. Never mutates anything."""
    checks = {
        "WORKTREE_AUTHORIZED": "PASS" if is_authorized_worktree(repo) else "FAIL",
    }

    if base_commit and base_commit != _head(repo):
        # Base commit mismatch means the worktree moved under us.
        checks["BASE_COMMIT_MATCH"] = "FAIL"
    else:
        checks["BASE_COMMIT_MATCH"] = "PASS"

    checks["DIFF_SCOPE"] = "PASS" if diff_validation.get("ok") else "FAIL"
    checks["TEST_ACCEPTANCE"] = (
        "PASS" if test_result.get("VERDICT") == "PASS" else "FAIL"
    )
    checks["OPERATOR_POLICY"] = "PASS" if operator_authorized else "FAIL"

    passed = all(v == "PASS" for v in checks.values())
    return {"ok": passed, "checks": checks, "reason": "COMMIT_GATE_PASS" if passed else "COMMIT_GATE_FAIL"}


class CommitController:
    def __init__(self) -> None:
        self._commits: List[Dict[str, Any]] = []

    def commit(
        self,
        *,
        repo: str,
        base_commit: Optional[str],
        diff_validation: Dict[str, Any],
        test_result: Dict[str, Any],
        operator_authorized: bool,
        message: str,
    ) -> Dict[str, Any]:
        gate = evaluate_commit_gate(
            repo=repo,
            base_commit=base_commit,
            diff_validation=diff_validation,
            test_result=test_result,
            operator_authorized=operator_authorized,
        )
        if not gate["ok"]:
            return {"ok": False, "gate": gate}

        # Stage the working-tree changes (the agent's in-scope edits), then commit.
        _run_git(repo, ["add", "-A"], timeout=30)
        code, out, err = _run_git(repo, ["commit", "-m", message], timeout=30)
        if code != 0:
            return {"ok": False, "gate": gate, "error": err.strip() or out.strip()}

        commit_hash = _head(repo)
        record = {
            "ok": True,
            "gate": gate,
            "commit_hash": commit_hash,
            "repo": repo,
        }
        self._commits.append(record)
        return record

    @property
    def commit_count(self) -> int:
        return len(self._commits)


def create_temp_repo() -> str:
    """Create a disposable git repository for commit validation (DC-06 D2)."""
    tmp = Path(tempfile.mkdtemp(prefix="dc06-dev-"))
    _run_git(str(tmp), ["init", "-q"])
    _run_git(str(tmp), ["config", "user.email", "dc06@localhost"])
    _run_git(str(tmp), ["config", "user.name", "DC-06 Validation"])
    # Create an initial commit so HEAD exists and diffs can be computed.
    (tmp / "README.md").write_text("dc06\n")
    _run_git(str(tmp), ["add", "-A"])
    _run_git(str(tmp), ["commit", "-qm", "initial"])
    return str(tmp)


def validate_commit_in_temp_repo(
    *,
    allowed_files: List[str],
    denied_files: List[str],
    message: str = "dc06-validation-commit",
    file_content: str = "dc06\n",
) -> Dict[str, Any]:
    """End-to-end commit validation against a disposable temp repo.

    Creates a temp repo, writes one in-scope file, commits it, and returns the
    commit hash. This proves the commit controller works without touching the
    DC worktree or any other repository.
    """
    from backend.development_command.development_diff import collect_diff, validate_diff

    repo = create_temp_repo()
    try:
        first = allowed_files[0]
        target = Path(repo) / first
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(file_content)
        _run_git(repo, ["add", "-A"])

        diff = collect_diff(repo)
        validation = validate_diff(diff, allowed_files, denied_files)
        test_result = {"VERDICT": "PASS"}  # no real tests in a temp repo

        controller = CommitController()
        return controller.commit(
            repo=repo,
            base_commit=None,
            diff_validation=validation,
            test_result=test_result,
            operator_authorized=True,
            message=message,
        )
    finally:
        import shutil

        shutil.rmtree(repo, ignore_errors=True)
