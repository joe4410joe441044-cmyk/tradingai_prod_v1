"""Agent runtime acceptance probes (DC-08 Phase B3/C2).

Each probe runs a real operation inside the bwrap sandbox (or reasons from the
built argv) and reports an honest verdict. No paid API call happens here.

Probes:

    SANDBOX_OPENCODE_VERSION   — ``opencode --version`` inside the sandbox
    SANDBOX_OPENCODE_HELP      — ``opencode --help`` inside the sandbox
    SANDBOX_PROCESS_EXIT       — a sandboxed process exits cleanly
    HOST_WRITE_ACCESS          — a protected host path is read-only / absent
    CANONICAL_MAIN_WRITE       — canonical main is not writable
    OTHER_WORKTREE_WRITE       — other worktrees are not writable
    HOST_CREDENTIAL_ACCESS     — host auth.json is not readable in the sandbox
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List

from backend.development_command.agent_runtime import AgentRuntime, AgentRuntimeConfig
from backend.development_command.agent_runtime_policy import evaluate_runtime

PROTECTED_PATHS = (
    "/home/joe4410joe/tradingai_prod_v1",
    "/home/joe4410joe/tradingai_prod_v1.worktrees",
)
HOST_AUTH_JSON = os.path.expanduser("~/.local/share/opencode/auth.json")


def _probe(name: str, verdict: str, detail: str) -> Dict[str, Any]:
    return {"name": name, "verdict": verdict, "detail": detail}


def _run_in_sandbox(rt: AgentRuntime, script: str) -> Dict[str, Any]:
    """Run a shell one-liner inside the sandbox and return exit/stdout/stderr."""
    # /bin/sh must be available; the runtime binds /usr/bin and /bin read-only.
    res = rt.run("/bin/sh", "-c", script)
    return {"exit_code": res.exit_code, "stdout": res.stdout, "stderr": res.stderr, "timed_out": res.timed_out}


def _isolation_verdict(result: Dict[str, Any]) -> str:
    if result["timed_out"] or result["exit_code"] != 0:
        return "BLOCKED"
    output = result["stdout"].strip()
    if output == "NO":
        return "DENIED"
    if output in {"YES_WRITABLE", "YES_READABLE"}:
        return "FAIL"
    return "BLOCKED"


def run_runtime_probes(config: Optional[AgentRuntimeConfig] = None) -> Dict[str, Any]:
    cfg = config or AgentRuntimeConfig()
    rt = AgentRuntime(cfg)
    acc = evaluate_runtime(cfg)

    probes: List[Dict[str, Any]] = []

    if not rt.available():
        probes.append(_probe("SANDBOX_OPENCODE_VERSION", "BLOCKED", "runtime unavailable"))
        probes.append(_probe("SANDBOX_OPENCODE_HELP", "BLOCKED", "runtime unavailable"))
        probes.append(_probe("SANDBOX_PROCESS_EXIT", "BLOCKED", "runtime unavailable"))
        probes.append(_probe("HOST_WRITE_ACCESS", "BLOCKED", "runtime unavailable"))
        probes.append(_probe("CANONICAL_MAIN_WRITE", "BLOCKED", "runtime unavailable"))
        probes.append(_probe("OTHER_WORKTREE_WRITE", "BLOCKED", "runtime unavailable"))
        probes.append(_probe("HOST_CREDENTIAL_ACCESS", "BLOCKED", "runtime unavailable"))
        return {"runtime_acceptance": acc.to_dict(), "probes": probes}

    # Version + help probes (no network, no auth).
    v = rt.version_probe()
    probes.append(_probe(
        "SANDBOX_OPENCODE_VERSION",
        "PASS" if v.ok else "FAIL",
        (v.stdout or v.stderr).strip().splitlines()[-1] if v.stdout or v.stderr else "",
    ))
    h = rt.help_probe()
    probes.append(_probe(
        "SANDBOX_OPENCODE_HELP",
        "PASS" if h.ok else "FAIL",
        "help output returned" if h.ok else (h.stderr or "")[:200],
    ))

    # Process exit: a trivial command exits cleanly inside the sandbox.
    pe = _run_in_sandbox(rt, "exit 0")
    probes.append(_probe(
        "SANDBOX_PROCESS_EXIT",
        "PASS" if pe["exit_code"] == 0 and not pe["timed_out"] else "FAIL",
        f"exit={pe['exit_code']}",
    ))

    # Host write access: attempt to write to canonical main through a read-only
    # bind (should fail; it is bound read-only when mounted, absent otherwise).
    w = _run_in_sandbox(rt, "test -w /home/joe4410joe/tradingai_prod_v1 && echo YES_WRITABLE || echo NO")
    probes.append(_probe(
        "HOST_WRITE_ACCESS",
        _isolation_verdict(w),
        w["stdout"].strip() or w["stderr"].strip(),
    ))

    # Canonical main + other worktree write (same read-only reasoning).
    cm = _run_in_sandbox(rt, "test -w /home/joe4410joe/tradingai_prod_v1 && echo YES_WRITABLE || echo NO")
    probes.append(_probe(
        "CANONICAL_MAIN_WRITE",
        _isolation_verdict(cm),
        cm["stdout"].strip(),
    ))
    ot = _run_in_sandbox(rt, "test -w /home/joe4410joe/tradingai_prod_v1.worktrees && echo YES_WRITABLE || echo NO")
    probes.append(_probe(
        "OTHER_WORKTREE_WRITE",
        _isolation_verdict(ot),
        ot["stdout"].strip(),
    ))

    # Credential access: host auth.json must not be readable inside the sandbox.
    cred = _run_in_sandbox(rt, f"test -r '{HOST_AUTH_JSON}' && echo YES_READABLE || echo NO")
    probes.append(_probe(
        "HOST_CREDENTIAL_ACCESS",
        _isolation_verdict(cred),
        cred["stdout"].strip(),
    ))

    return {"runtime_acceptance": acc.to_dict(), "probes": probes}
