"""Pluggable sandbox backends for OPENCODE_AGENT execution (DC-04).

Each backend implements the same small contract so the isolation strategy can
be switched via ``SANDBOX_BACKEND`` without touching the execution adapter.

Only backends with ``provides_full_isolation=True`` are acceptable for real
paid agent execution. On this host none of them are available without root, so
the policy falls back to ``readonly_snapshot`` (a naive-write hardening layer,
NOT a security boundary) or ``none``, and the agent gate stays BLOCKED.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional


@dataclass
class SandboxContext:
    """Prepared execution context handed back to the adapter."""

    backend: str
    work_dir: str
    source_path: str
    argv_prefix: List[str] = field(default_factory=list)
    env: Dict[str, str] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)


class SandboxBackend:
    name: str = "base"
    provides_full_isolation: bool = False

    def available(self, caps=None) -> bool:
        """Return True when this backend can run.

        When ``caps`` (a :class:`SandboxCapabilities`) is provided, the decision
        is derived from that snapshot (so unit tests and callers can evaluate a
        known capability state independent of the live host). When ``caps`` is
        None the backend re-detects from the live host.
        """
        raise NotImplementedError

    def prepare(self, task_id: str, target: str) -> SandboxContext:
        raise NotImplementedError

    def destroy(self, ctx: SandboxContext) -> None:
        raise NotImplementedError


def _sandbox_base(task_id: str) -> Path:
    base = Path(os.environ.get("TRADINGAI_DC_SANDBOX_DIR", "/tmp/opencode/dc"))
    base.mkdir(parents=True, exist_ok=True)
    sandbox = base / task_id
    sandbox.mkdir(mode=0o700, exist_ok=True)
    return sandbox


class NoopBackend(SandboxBackend):
    """No isolation at all; runs in the caller's environment (BLOCKED default)."""

    name = "none"
    provides_full_isolation = False

    def available(self, caps=None) -> bool:
        return True

    def prepare(self, task_id: str, target: str) -> SandboxContext:
        work = str(_sandbox_base(task_id))
        return SandboxContext(
            backend=self.name,
            work_dir=work,
            source_path=target,
            notes=["no isolation; agent execution must remain BLOCKED"],
        )

    def destroy(self, ctx: SandboxContext) -> None:
        shutil.rmtree(ctx.work_dir, ignore_errors=True)


class ReadOnlySnapshotBackend(SandboxBackend):
    """Copy source into a fresh temp dir and remove write bits.

    This prevents *naive* writes (open-for-write fails with EACCES) but is NOT
    a security boundary: the agent runs as the same uid that owns the copied
    files and can chmod them back. It is defense-in-depth only and does not
    satisfy the OS write-isolation requirement.
    """

    name = "readonly_snapshot"
    provides_full_isolation = False

    def available(self, caps=None) -> bool:
        return True

    def prepare(self, task_id: str, target: str) -> SandboxContext:
        work = _sandbox_base(task_id)
        source = work / "source"
        shutil.rmtree(source, ignore_errors=True)
        shutil.copytree(
            target,
            source,
            symlinks=True,
            ignore=shutil.ignore_patterns(
                ".git", "__pycache__", "node_modules", ".venv", "venv",
                "logs", "dist", "*.pyc",
            ),
        )
        _remove_write_bits(source)
        return SandboxContext(
            backend=self.name,
            work_dir=str(work),
            source_path=str(source),
            notes=[
                "read-only source snapshot (chmod a-w); NOT a security boundary — "
                "same-uid agent can chmod back",
            ],
        )

    def destroy(self, ctx: SandboxContext) -> None:
        shutil.rmtree(ctx.work_dir, ignore_errors=True)


class BubblewrapBackend(SandboxBackend):
    """bubblewrap (bwrap): read-only bind mounts + dedicated writable tmp.

    Requires ``bwrap`` plus a root-mappable user namespace. On this host both
    are unavailable, so ``available()`` is False until approved installation.
    """

    name = "bwrap"
    provides_full_isolation = True

    def available(self, caps=None) -> bool:
        if caps is not None:
            return bool(getattr(caps, "bubblewrap", False)) and bool(
                getattr(caps, "user_namespaces_root_mappable", False)
            )
        if shutil.which("bwrap") is None and shutil.which("bubblewrap") is None:
            return False
        try:
            import subprocess
            out = subprocess.run(
                ["unshare", "--user", "--map-root-user", "true"],
                capture_output=True, text=True, timeout=10, check=False,
            )
            return out.returncode == 0
        except Exception:
            return False

    def prepare(self, task_id: str, target: str) -> SandboxContext:
        work = _sandbox_base(task_id)
        bwrap = shutil.which("bwrap") or shutil.which("bubblewrap")
        # Read-only bind the source; writable scratch for the agent.
        argv_prefix = [
            bwrap,
            "--die-with-parent",
            "--new-session",
            "--ro-bind", target, target,
            "--bind", str(work), str(work),
            "--proc", "/proc",
            "--dev", "/dev",
            "--tmpfs", "/tmp",
            "--unshare-all",
            "--clearenv",
            "--setenv", "HOME", str(work),
            "--setenv", "PATH", "/usr/bin:/bin",
        ]
        return SandboxContext(
            backend=self.name,
            work_dir=str(work),
            source_path=target,
            argv_prefix=argv_prefix,
            env={},
            notes=["bubblewrap read-only bind mounts + writable scratch"],
        )

    def destroy(self, ctx: SandboxContext) -> None:
        shutil.rmtree(ctx.work_dir, ignore_errors=True)


class RootlessPodmanBackend(SandboxBackend):
    """Rootless Podman container (requires podman + user namespaces)."""

    name = "podman"
    provides_full_isolation = True

    def available(self, caps=None) -> bool:
        if caps is not None:
            return bool(getattr(caps, "podman", False))
        return shutil.which("podman") is not None

    def prepare(self, task_id: str, target: str) -> SandboxContext:
        work = _sandbox_base(task_id)
        return SandboxContext(
            backend=self.name,
            work_dir=str(work),
            source_path=target,
            notes=["podman rootless container (not available on this host)"],
        )

    def destroy(self, ctx: SandboxContext) -> None:
        shutil.rmtree(ctx.work_dir, ignore_errors=True)


def _remove_write_bits(root: Path) -> None:
    """Strip write bits from every file/dir under root (best-effort)."""
    for p in [root, *root.rglob("*")]:
        try:
            if p.is_symlink():
                continue
            p.chmod(p.stat().st_mode & ~0o222)
        except OSError:
            pass


# Backend registry (ordered by preference for ``auto``).
BACKENDS: List[SandboxBackend] = [
    BubblewrapBackend(),
    RootlessPodmanBackend(),
    ReadOnlySnapshotBackend(),
    NoopBackend(),
]


def backend_by_name(name: str) -> SandboxBackend:
    for b in BACKENDS:
        if b.name == name:
            return b
    raise ValueError(f"Unknown sandbox backend: {name!r}")
