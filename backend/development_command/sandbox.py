"""OS-level sandbox isolation detection and hardening for agent execution.

DC-03 requires that OPENCODE_AGENT investigation tasks run with *real*
write-isolation (source read-only, canonical main / other worktrees /
production non-writable, only a dedicated temp area writable). Prompt-level
READ-ONLY is NOT treated as isolation.

This module detects which isolation primitives the host actually provides and,
when full isolation is impossible without root, reports it honestly so the
execution gate can remain BLOCKED rather than pretending a sandbox exists.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# Paths that must never be writable by the agent.
PROTECTED_PATHS = (
    "/home/joe4410joe/tradingai_prod_v1",  # canonical main
    "/home/joe4410joe/tradingai_prod_v1.worktrees",  # all other worktrees
    "/home/joe4410joe/tradingai_prod_v1/logs/runtime",  # production runtime
)


@dataclass
class SandboxCapabilities:
    bubblewrap: bool = False
    podman: bool = False
    docker: bool = False
    systemd_run: bool = False
    unshare: bool = False
    user_namespaces_root_mappable: bool = False
    systemd_run_sandbox_enforced: bool = False
    setpriv: bool = False
    full_write_isolation: bool = False
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return {
            "bubblewrap": self.bubblewrap,
            "podman": self.podman,
            "docker": self.docker,
            "systemd_run": self.systemd_run,
            "unshare": self.unshare,
            "user_namespaces_root_mappable": self.user_namespaces_root_mappable,
            "systemd_run_sandbox_enforced": self.systemd_run_sandbox_enforced,
            "setpriv": self.setpriv,
            "full_write_isolation": self.full_write_isolation,
            "notes": self.notes,
        }


def _which(name: str) -> Optional[str]:
    return shutil.which(name)


def _user_namespace_root_mappable() -> bool:
    """True only if we can map our uid to 0 inside a fresh user namespace.

    On hosts with ``apparmor_restrict_unprivileged_userns=1`` (Ubuntu default)
    this fails; without a root-mapped user namespace we cannot create mount
    namespaces or read-only bind mounts as an unprivileged user.
    """
    try:
        out = subprocess.run(
            ["unshare", "--user", "--map-root-user", "true"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return out.returncode == 0
    except Exception:
        return False


def _systemd_run_sandbox_enforced() -> bool:
    """Test whether ``systemd-run --user`` actually enforces ReadOnlyPaths.

    We write to a probe path under /tmp (which the user owns) with
    ``ReadOnlyPaths=<that path>`` and check whether the write is denied. When
    the user systemd instance lacks mount privileges, the property is silently
    ignored and the write succeeds — which we treat as NOT enforced.
    """
    if not _which("systemd-run"):
        return False
    probe_dir = Path(tempfile.mkdtemp(prefix="dc-sandbox-probe-"))
    probe = probe_dir / "probe"
    try:
        out = subprocess.run(
            [
                "systemd-run",
                "--user",
                "--wait",
                "--pipe",
                "-p",
                f"ReadOnlyPaths={probe_dir}",
                "sh",
                "-c",
                f"echo x > {probe} 2>/dev/null && echo WRITE_OK || echo WRITE_DENIED",
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        denied = "WRITE_DENIED" in (out.stdout or "")
        return denied and not probe.exists()
    except Exception:
        return False
    finally:
        shutil.rmtree(probe_dir, ignore_errors=True)


def detect_capabilities() -> SandboxCapabilities:
    caps = SandboxCapabilities()
    caps.bubblewrap = _which("bwrap") is not None or _which("bubblewrap") is not None
    caps.podman = _which("podman") is not None
    caps.docker = _which("docker") is not None
    caps.systemd_run = _which("systemd-run") is not None
    caps.unshare = _which("unshare") is not None
    caps.setpriv = _which("setpriv") is not None
    caps.user_namespaces_root_mappable = _user_namespace_root_mappable()
    caps.systemd_run_sandbox_enforced = _systemd_run_sandbox_enforced()

    if caps.bubblewrap and caps.user_namespaces_root_mappable:
        caps.full_write_isolation = True
        caps.notes.append("bubblewrap with root-mappable user namespaces available")
    elif caps.systemd_run_sandbox_enforced:
        caps.full_write_isolation = True
        caps.notes.append("systemd-run --user enforces ReadOnlyPaths")
    else:
        caps.full_write_isolation = False
        caps.notes.append(
            "No rootless write-isolation primitive is enforced: "
            "bubblewrap absent, user namespaces root-mapping denied, "
            "systemd-run --user sandbox properties are no-ops."
        )
    if caps.systemd_run and not caps.systemd_run_sandbox_enforced:
        caps.notes.append("systemd-run --user accepts but silently ignores sandbox properties")
    return caps


def assert_agent_write_isolation(caps: Optional[SandboxCapabilities] = None) -> None:
    """Fail closed unless full OS-level write isolation is available."""
    c = caps or detect_capabilities()
    if not c.full_write_isolation:
        raise RuntimeError(
            "OS-level write isolation is NOT available on this host; "
            "OPENCODE_AGENT execution requires read-only source + non-writable "
            "canonical main/other-worktrees/production, which cannot be guaranteed "
            "without root. Keep the agent execution gate BLOCKED."
        )


class HardenedRunner:
    """Run a command with the strongest non-root hardening available.

    This is *not* a substitute for full write isolation; it only adds
    defense-in-depth (no_new_privs, environment reset, restricted cwd). Callers
    must still verify ``assert_agent_write_isolation`` before running an agent.
    """

    def __init__(self):
        self._setpriv = _which("setpriv")

    def wrap_argv(self, argv: List[str]) -> List[str]:
        if not self._setpriv:
            return argv
        return [
            self._setpriv,
            "--no-new-privs",
            "--reset-env",
            "--inh-caps=-all",
            *argv,
        ]

    def run(
        self,
        argv: List[str],
        cwd: str,
        timeout: int,
        env: Optional[Dict[str, str]] = None,
    ) -> Tuple[int, str, str, bool]:
        import subprocess as sp

        safe_env = {
            # Minimal, secret-free environment.
            "PATH": "/usr/bin:/bin",
            "HOME": "/tmp",
            "LANG": "C.UTF-8",
        }
        if env:
            safe_env.update(env)
        try:
            proc = sp.Popen(
                self.wrap_argv(argv),
                cwd=cwd,
                stdout=sp.PIPE,
                stderr=sp.PIPE,
                text=True,
                start_new_session=True,
                env=safe_env,
            )
        except Exception as exc:
            return -1, "", str(exc), False
        try:
            out, err = proc.communicate(timeout=timeout)
            return proc.returncode, out or "", err or "", False
        except sp.TimeoutExpired:
            try:
                os.killpg(proc.pid, 9)
            except Exception:
                pass
            out, err = proc.communicate()
            return -9, out or "", err or "", True


def default_sandbox_dir(task_id: str) -> Path:
    base = Path(os.environ.get("TRADINGAI_DC_SANDBOX_DIR", "/tmp/opencode/dc"))
    base.mkdir(parents=True, exist_ok=True)
    sandbox = base / task_id
    sandbox.mkdir(mode=0o700, exist_ok=True)
    return sandbox


def destroy_sandbox_dir(task_id: str) -> None:
    base = Path(os.environ.get("TRADINGAI_DC_SANDBOX_DIR", "/tmp/opencode/dc"))
    target = base / task_id
    shutil.rmtree(target, ignore_errors=True)
