"""Dedicated OpenCode agent runtime (DC-08 Phase B/C).

Builds the minimal bubblewrap mount layout under which the OpenCode CLI can
run, and (optionally) executes it. Design rules:

* The host home directory is **never** bound, and the host
  ``~/.local/share/opencode/auth.json`` / ``~/.config/opencode`` are **never**
  bound. Credentials are supplied only through an explicit, scoped
  ``credential_ref`` (a dedicated store the operator provisions) that is
  mounted to the sandbox-local location, never the host path.
* Only the minimal read-only set (opencode binary, its libraries, system
  libraries, CA cert store, resolv/hosts/nsswitch) is exposed.
* A writable scratch + ``/tmp`` are provided; everything else is read-only or
  absent.

This module does **not** perform paid API calls on its own; ``run`` defaults to
non-network probes (``--version`` / ``--help``) and any real model call is the
caller's responsibility (and must pass the budget + gate first).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

OPENCODE_BIN = "/home/joe4410joe/.opencode/bin/opencode"

# Minimal read-only system paths opencode needs to start (no home, no creds).
_RUNTIME_LIBS = (
    "/lib",
    "/lib64",
    "/usr/lib",
    "/usr/lib/x86_64-linux-gnu",
    "/lib/x86_64-linux-gnu",
)

# Read-only standard executables (shell + coreutils for probes).
_RUNTIME_BIN = (
    "/bin",
    "/usr/bin",
)

# CA cert store for TLS to the model API.
_CA_PATHS = (
    "/etc/ssl/certs",
    "/etc/ssl/ca-certificates.crt",
)

# Name-resolution files required for outbound network.
_NET_RESOLVE = (
    "/etc/resolv.conf",
    "/etc/hosts",
    "/etc/nsswitch.conf",
)


def _which(name: str) -> Optional[str]:
    return shutil.which(name)


@dataclass
class AgentRuntimeConfig:
    """Configuration for the dedicated agent runtime."""

    opencode_bin: str = OPENCODE_BIN
    work_dir: str = "/tmp/opencode/dc-agent-runtime"
    # Explicit scoped credential reference (a dedicated store). None => no
    # credentials inside the sandbox (fail-closed).
    credential_ref: Optional[str] = None
    # Extra read-only bind dirs (e.g. a ro source tree) as (host, sandbox).
    extra_ro_binds: List[Tuple[str, str]] = field(default_factory=list)
    # Extra read-write bind dirs as (host, sandbox).
    extra_rw_binds: List[Tuple[str, str]] = field(default_factory=list)
    timeout_seconds: int = 30

    def to_dict(self) -> Dict[str, Any]:
        return {
            "opencode_bin": self.opencode_bin,
            "work_dir": self.work_dir,
            "credential_ref": self.credential_ref,
            "timeout_seconds": self.timeout_seconds,
        }


@dataclass
class RuntimeResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out

    def to_dict(self) -> Dict[str, Any]:
        return {
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "timed_out": self.timed_out,
        }


class AgentRuntime:
    """Builds and runs the bwrap layout for the OpenCode CLI."""

    def __init__(self, config: Optional[AgentRuntimeConfig] = None):
        self.config = config or AgentRuntimeConfig()

    def _bwrap(self) -> Optional[str]:
        return _which("bwrap") or _which("bubblewrap")

    def available(self) -> bool:
        return self._bwrap() is not None and self._opencode_exists()

    def _opencode_exists(self) -> bool:
        return Path(self.config.opencode_bin).exists()

    def build_argv(self, *cmd: str) -> Optional[List[str]]:
        """Return the bwrap argv prefix + ``cmd``, or None when unavailable.

        The layout is deliberately minimal and credential-safe:
        - opencode binary + libs: read-only bind to their host paths
        - CA store + resolve files: read-only
        - work dir + /tmp: writable (scratch only)
        - no host home, no auth.json, no host config dir (fail-closed creds)
        - a scoped credential_ref (if configured) is mounted to a sandbox-local
          path, NOT the host location.
        """
        bwrap = self._bwrap()
        if bwrap is None or not self._opencode_exists():
            return None

        argv: List[str] = [
            bwrap,
            "--die-with-parent",
            "--new-session",
            "--unshare-all",
            "--clearenv",
            "--proc", "/proc",
            "--dev", "/dev",
            "--tmpfs", "/tmp",
            "--setenv", "HOME", self.config.work_dir,
            "--setenv", "PATH", "/usr/bin:/bin",
            "--setenv", "LANG", "C.UTF-8",
        ]

        # opencode binary (read-only).
        argv += ["--ro-bind", self.config.opencode_bin, self.config.opencode_bin]

        # Read-only system libs + bin + CA + resolve files.
        for p in _RUNTIME_LIBS:
            if Path(p).exists():
                argv += ["--ro-bind", p, p]
        for p in _RUNTIME_BIN:
            if Path(p).exists():
                argv += ["--ro-bind", p, p]
        for p in _CA_PATHS:
            if Path(p).exists():
                argv += ["--ro-bind", p, p]
        for p in _NET_RESOLVE:
            if Path(p).exists():
                argv += ["--ro-bind", p, p]

        # Writable scratch (create if missing).
        Path(self.config.work_dir).mkdir(parents=True, exist_ok=True)
        argv += ["--bind", self.config.work_dir, self.config.work_dir]

        # Explicit scoped credential reference (sandbox-local mount, never host path).
        if self.config.credential_ref:
            cred = Path(self.config.credential_ref)
            if cred.exists():
                target = os.path.join(
                    self.config.work_dir, ".local", "share", "opencode", "auth.json"
                )
                Path(target).parent.mkdir(parents=True, exist_ok=True)
                argv += ["--ro-bind", str(cred), target]

        # Extra binds.
        for host, sandbox in self.config.extra_ro_binds:
            if Path(host).exists():
                argv += ["--ro-bind", host, sandbox]
        for host, sandbox in self.config.extra_rw_binds:
            if Path(host).exists():
                argv += ["--bind", host, sandbox]

        argv += list(cmd)
        return argv

    def run(self, *cmd: str) -> RuntimeResult:
        """Run ``cmd`` inside the sandbox (no shell)."""
        argv = self.build_argv(*cmd)
        if argv is None:
            return RuntimeResult(-1, "", "agent runtime unavailable (bwrap or opencode missing)", False)
        try:
            proc = subprocess.Popen(
                argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
        except Exception as exc:  # noqa: BLE001
            return RuntimeResult(-1, "", str(exc), False)
        try:
            out, err = proc.communicate(timeout=self.config.timeout_seconds)
            return RuntimeResult(proc.returncode, out or "", err or "", False)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
            out, err = proc.communicate()
            return RuntimeResult(-9, out or "", err or "", True)

    def version_probe(self) -> RuntimeResult:
        return self.run(self.config.opencode_bin, "--version")

    def help_probe(self) -> RuntimeResult:
        return self.run(self.config.opencode_bin, "--help")
