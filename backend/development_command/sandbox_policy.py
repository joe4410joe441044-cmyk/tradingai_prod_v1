"""Sandbox policy: decide which backend to use and whether agent execution is
allowed (DC-04). Fail-closed by construction.

Configuration (environment):

``SANDBOX_BACKEND`` — one of ``auto``, ``bwrap``, ``podman``,
``readonly_snapshot``, ``none``. Default ``auto``.

``SANDBOX_REQUIRED`` — ``true``/``false``. When ``true``, agent execution is
only allowed on a backend with ``provides_full_isolation=True``. Default
``true``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from backend.development_command import sandbox as caps_mod
from backend.development_command.sandbox_backend import (
    BACKENDS,
    SandboxBackend,
    backend_by_name,
)


@dataclass
class SandboxVerdict:
    backend_name: str
    backend_available: bool
    full_write_isolation: bool
    required: bool
    agent_execution_allowed: bool
    blocking_conditions: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return {
            "backend": self.backend_name,
            "backend_available": self.backend_available,
            "full_write_isolation": self.full_write_isolation,
            "required": self.required,
            "agent_execution_allowed": self.agent_execution_allowed,
            "blocking_conditions": self.blocking_conditions,
            "notes": self.notes,
        }


def _env_backend() -> str:
    return os.environ.get("SANDBOX_BACKEND", "auto").strip() or "auto"


def _env_required() -> bool:
    return os.environ.get("SANDBOX_REQUIRED", "true").strip().lower() != "false"


def select_backend(name: str, caps) -> SandboxBackend:
    if name == "auto":
        for b in BACKENDS:
            if b.provides_full_isolation and b.available(caps):
                return b
        # No full-isolation backend available: fall back, but flag it.
        return backend_by_name("none")
    return backend_by_name(name)


def evaluate(
    caps=None,
    *,
    backend: Optional[str] = None,
    required: Optional[bool] = None,
) -> SandboxVerdict:
    caps = caps or caps_mod.detect_capabilities()
    name = backend if backend is not None else _env_backend()
    req = required if required is not None else _env_required()

    chosen = select_backend(name, caps)
    available = chosen.available(caps)

    blocking: List[str] = []
    notes: List[str] = []

    if not available:
        blocking.append("SANDBOX_BACKEND_UNAVAILABLE")
    if req and not chosen.provides_full_isolation:
        blocking.append("FULL_WRITE_ISOLATION_UNAVAILABLE")
    if not caps.user_namespaces_root_mappable and chosen.name in ("bwrap", "podman"):
        notes.append("user namespace root mapping denied (AppArmor restriction)")

    full_isolation = chosen.provides_full_isolation and available
    allowed = available and full_isolation and not blocking

    return SandboxVerdict(
        backend_name=chosen.name,
        backend_available=available,
        full_write_isolation=full_isolation,
        required=req,
        agent_execution_allowed=allowed,
        blocking_conditions=blocking,
        notes=notes + caps.notes,
    )


def assert_agent_execution_allowed(verdict: Optional[SandboxVerdict] = None) -> SandboxVerdict:
    v = verdict or evaluate()
    if not v.agent_execution_allowed:
        raise RuntimeError(
            "OPENCODE_AGENT execution is not allowed: "
            + "; ".join(v.blocking_conditions or ["blocked"])
            + "."
        )
    return v
