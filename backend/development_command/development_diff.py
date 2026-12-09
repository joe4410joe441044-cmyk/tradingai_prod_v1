"""Diff collection and scope validation (DC-06 Phase D3).

Collects the working-tree diff of a development task and validates it against
the task's allowed/denied scope. Out-of-scope changes, unexpected untracked
files, and symlinks are reported so the orchestrator can fail-closed before
committing. Read-only: never mutates the repository.
"""

from __future__ import annotations

import fnmatch
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

DIFF_SIZE_LIMIT_BYTES = 1_000_000  # 1 MB hard cap on a single development diff.


def _run_git(repo: str, argv: List[str], timeout: int = 15) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            ["git", "--no-optional-locks", "-C", repo, *argv],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except Exception as exc:  # pragma: no cover - defensive
        return -1, "", str(exc)


def _head_commit(repo: str) -> Optional[str]:
    code, out, _ = _run_git(repo, ["rev-parse", "HEAD"])
    return out.strip() if code == 0 and out.strip() else None


def _matches(path: str, patterns: List[str]) -> bool:
    for pat in patterns:
        p = pat.rstrip("/")
        if p.endswith("*"):
            if fnmatch.fnmatch(path, p):
                return True
        if path == p or path.startswith(p + "/") or path.startswith(p):
            return True
        # Also match basename for things like "*.env".
        if fnmatch.fnmatch(os.path.basename(path), p):
            return True
    return False


def collect_diff(
    repo: str,
    base_commit: Optional[str] = None,
) -> Dict[str, Any]:
    """Collect the working-tree diff relative to ``base_commit`` (or HEAD)."""
    if not Path(repo).is_dir():
        return {"ok": False, "reason": "WORKTREE_NOT_FOUND", "repo": repo}
    base = base_commit or _head_commit(repo)
    if not base:
        return {"ok": False, "reason": "BASE_COMMIT_UNKNOWN", "repo": repo}

    # Changed tracked files vs base.
    code, changed, _ = _run_git(repo, ["diff", "--name-only", base])
    changed_files = [f for f in changed.splitlines() if f.strip()] if code == 0 else []

    # Untracked files (excluding gitignored).
    code, untracked, _ = _run_git(repo, ["ls-files", "--others", "--exclude-standard"])
    untracked_files = [f for f in untracked.splitlines() if f.strip()] if code == 0 else []

    # Diff size (byte count of the patch).
    code, patch, _ = _run_git(repo, ["diff", base])
    diff_bytes = len(patch.encode("utf-8")) if code == 0 else 0

    # Symlink detection among changed + untracked.
    symlinks: List[str] = []
    for f in changed_files + untracked_files:
        full = Path(repo) / f
        try:
            if full.is_symlink():
                symlinks.append(f)
        except OSError:
            symlinks.append(f)

    # Worktree status summary.
    code, status, _ = _run_git(repo, ["status", "--short", "--branch"])

    return {
        "ok": True,
        "repo": repo,
        "base_commit": base,
        "changed_files": changed_files,
        "untracked_files": untracked_files,
        "diff_bytes": diff_bytes,
        "symlinks": symlinks,
        "status": status.strip(),
    }


def validate_diff(
    diff: Dict[str, Any],
    allowed_paths: List[str],
    denied_paths: List[str],
    *,
    diff_size_limit: int = DIFF_SIZE_LIMIT_BYTES,
) -> Dict[str, Any]:
    """Validate a collected diff against allowed/denied scope.

    Returns ``ok`` plus a structured reason. Out-of-scope or denied changes are
    violations (fail-closed). Untracked files and symlinks are reported.
    """
    if not diff.get("ok"):
        return {"ok": False, "reason": diff.get("reason", "DIFF_UNAVAILABLE"), **diff}

    changed = diff.get("changed_files", [])
    untracked = diff.get("untracked_files", [])
    symlinks = diff.get("symlinks", [])

    violations: List[str] = []
    # Denied paths take precedence.
    for f in changed:
        if _matches(f, denied_paths):
            violations.append(f"DENIED:{f}")
    for f in changed:
        if not _matches(f, allowed_paths):
            violations.append(f"OUT_OF_SCOPE:{f}")

    if untracked:
        # Untracked files must also be within allowed scope.
        for f in untracked:
            if not _matches(f, allowed_paths) or _matches(f, denied_paths):
                violations.append(f"UNTRACKED_OUT_OF_SCOPE:{f}")

    if symlinks:
        violations.append(f"SYMLINK_PRESENT:{','.join(symlinks)}")

    if diff.get("diff_bytes", 0) > diff_size_limit:
        violations.append(
            f"DIFF_TOO_LARGE:{diff['diff_bytes']}>{diff_size_limit}"
        )

    if violations:
        return {
            **diff,
            "ok": False,
            "reason": "DIFF_SCOPE_VIOLATION",
            "violations": violations,
        }

    return {**diff, "ok": True, "reason": "DIFF_SCOPE_VALID"}
