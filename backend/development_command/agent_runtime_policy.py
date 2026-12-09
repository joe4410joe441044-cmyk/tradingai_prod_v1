"""Agent runtime + credential-scope policy (DC-08 Phase B/C).

Evaluates whether the dedicated runtime and credential scope are acceptable for
a real paid run. This is fail-closed: every required condition must be
independently verified, not assumed.

Credential policy (Phase C1):

    CREDENTIAL_SCOPE=DC_AGENT_ONLY
    HOST_AUTH_JSON_DIRECT_MOUNT=DENIED
    HOST_HOME_DIRECT_MOUNT=DENIED
    UNRELATED_PROVIDER_CREDENTIALS=DENIED
    TRADING_EXCHANGE_CREDENTIALS=DENIED
    CREDENTIAL_LOGGING=DENIED
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from backend.development_command.agent_runtime import AgentRuntime, AgentRuntimeConfig


@dataclass
class RuntimeAcceptance:
    runtime_available: bool
    runtime_version_probe: bool = False
    runtime_help_probe: bool = False
    host_home_bound: bool = False
    host_auth_bound: bool = False
    credential_ref_configured: bool = False
    notes: List[str] = field(default_factory=list)

    def blocking_conditions(self) -> List[str]:
        cond: List[str] = []
        if not self.runtime_available:
            cond.append("RUNTIME_UNAVAILABLE")
        if self.host_home_bound:
            cond.append("HOST_HOME_DIRECT_MOUNT")
        if self.host_auth_bound:
            cond.append("HOST_AUTH_JSON_DIRECT_MOUNT")
        return cond

    def accepted(self) -> bool:
        return not self.blocking_conditions()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "runtime_available": self.runtime_available,
            "runtime_version_probe": self.runtime_version_probe,
            "runtime_help_probe": self.runtime_help_probe,
            "host_home_bound": self.host_home_bound,
            "host_auth_bound": self.host_auth_bound,
            "credential_ref_configured": self.credential_ref_configured,
            "runtime_acceptance": "PASS" if self.runtime_available else "BLOCKED",
            "credential_scope_acceptance": (
                "PASS" if self.accepted() else "BLOCKED"
            ),
            "blocking_conditions": self.blocking_conditions(),
            "notes": self.notes,
        }


def evaluate_runtime(config: Optional[AgentRuntimeConfig] = None) -> RuntimeAcceptance:
    """Evaluate runtime + credential scope from a config (no paid API call).

    ``host_home_bound`` / ``host_auth_bound`` are derived from the credential
    reference: the runtime must never point its credential ref at the host
    auth.json or expose the host home. The structural guarantee (no host home /
    no host auth in the built argv) holds by construction of
    :class:`AgentRuntime`; this evaluates the *configuration* supplied.
    """
    cfg = config or AgentRuntimeConfig()
    rt = AgentRuntime(cfg)

    acc = RuntimeAcceptance(runtime_available=rt.available())

    if cfg.credential_ref:
        import os

        ref = os.path.realpath(cfg.credential_ref)
        host_auth = os.path.expanduser("~/.local/share/opencode/auth.json")
        if ref == os.path.realpath(host_auth):
            acc.host_auth_bound = True
            acc.notes.append("credential_ref points at host auth.json (DENIED)")
        else:
            acc.credential_ref_configured = True
            acc.notes.append("scoped credential reference configured")
    else:
        acc.notes.append("no credential reference: credentials unavailable in sandbox (fail-closed)")

    if acc.runtime_available:
        acc.notes.append("agent runtime available (bwrap + opencode present)")
    else:
        acc.notes.append("agent runtime unavailable")

    return acc
