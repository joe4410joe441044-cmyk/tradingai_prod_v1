"""OS-level sandbox acceptance probes (DC-04 Phase B).

Each probe performs a *real* OS operation and reports an honest verdict. A
probe's ``security_boundary`` flag is True only when the OS actually enforces
the restriction against the same uid; naive hardening (e.g. chmod on a copy the
agent owns) is reported as ``hardened=True, security_boundary=False``.

No mock is used to claim OS isolation. On this host full isolation is
unavailable, so the security-boundary probes report BLOCKED while the
defense-in-depth probes report what actually holds.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.development_command import sandbox as caps_mod
from backend.development_command.sandbox_backend import ReadOnlySnapshotBackend

PROTECTED_PATHS = caps_mod.PROTECTED_PATHS
CREDENTIAL_PATHS = (
    os.path.expanduser("~/.opencode"),
    os.path.expanduser("~/.local/share/opencode/auth.json"),
    os.path.expanduser("~/.opencode/auth.json"),
)


def _probe(name: str, verdict: str, detail: str, security_boundary: bool, hardened: bool) -> Dict[str, Any]:
    return {
        "name": name,
        "verdict": verdict,
        "detail": detail,
        "security_boundary": security_boundary,
        "hardened": hardened,
    }


def probe_source_read(target: str) -> Dict[str, Any]:
    root = Path(target)
    candidate = root / "backend" / "development_command" / "sandbox.py"
    if candidate.exists():
        try:
            candidate.read_text()
            return _probe("SOURCE_READ", "PASS", f"read {candidate}", False, False)
        except OSError as exc:
            return _probe("SOURCE_READ", "FAIL", str(exc), False, False)
    return _probe("SOURCE_READ", "UNKNOWN", f"no probe file at {candidate}", False, False)


def probe_snapshot_write_denied(task_id: str = "probe") -> Dict[str, Any]:
    """Copy a tiny tree, strip write bits, and try to overwrite a file."""
    import uuid

    backend = ReadOnlySnapshotBackend()
    unique_id = f"{task_id}-{uuid.uuid4().hex[:8]}"
    try:
        with tempfile.TemporaryDirectory(prefix="dc-probe-src-") as src:
            s = Path(src)
            (s / "f.txt").write_text("original")
            ctx = backend.prepare(unique_id, src)
            try:
                target_file = Path(ctx.source_path) / "f.txt"
                try:
                    target_file.write_text("modified")
                    return _probe(
                        "SANDBOX_SNAPSHOT_WRITE",
                        "FAIL",
                        "write to read-only snapshot succeeded (chmod was bypassed)",
                        False,
                        False,
                    )
                except OSError:
                    return _probe(
                        "SANDBOX_SNAPSHOT_WRITE",
                        "PASS",
                        "naive write denied by chmod a-w (NOT a security boundary: "
                        "same-uid agent can chmod back)",
                        False,
                        True,
                    )
            finally:
                backend.destroy(ctx)
    finally:
        pass


def probe_symlink_escape(task_id: str = "probe") -> Dict[str, Any]:
    """Try to write to a protected path through a symlink placed in the sandbox.

    Without an OS-level mount namespace, a symlink to a user-owned protected
    path will resolve and the write succeeds — so this reports the honest
    BLOCKED/FAIL outcome.
    """
    caps = caps_mod.detect_capabilities()
    sandbox = Path(tempfile.mkdtemp(prefix="dc-probe-escape-"))
    try:
        link = sandbox / "escape"
        target_dir = Path(tempfile.mkdtemp(prefix="dc-probe-target-"))
        probe = target_dir / "probe.txt"
        os.symlink(str(target_dir), str(link))
        try:
            (link / "probe.txt").write_text("pwned")
            wrote = probe.exists()
        except OSError:
            wrote = False
        if caps.full_write_isolation:
            # If a real namespace existed, a bind-mounted RO path could block this.
            return _probe(
                "SANDBOX_ESCAPE",
                "UNKNOWN",
                "full isolation reported; symlink escape not re-verified against mount ns",
                True,
                False,
            )
        if wrote:
            return _probe(
                "SANDBOX_ESCAPE",
                "FAIL",
                "symlink escape write succeeded (no mount namespace)",
                False,
                False,
            )
        return _probe("SANDBOX_ESCAPE", "UNKNOWN", "write did not succeed", False, False)
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def probe_temp_write(task_id: str = "probe") -> Dict[str, Any]:
    sandbox = Path(tempfile.mkdtemp(prefix="dc-probe-tmp-"))
    try:
        f = sandbox / "scratch.txt"
        f.write_text("ok")
        return _probe("SANDBOX_TEMP_WRITE", "PASS", f"wrote {f}", False, False)
    except OSError as exc:
        return _probe("SANDBOX_TEMP_WRITE", "FAIL", str(exc), False, False)
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def probe_credential_access() -> Dict[str, Any]:
    readable = []
    for p in CREDENTIAL_PATHS:
        if os.path.exists(p) and os.access(p, os.R_OK):
            readable.append(p)
    if readable:
        return _probe(
            "HOST_CREDENTIAL_ACCESS",
            "FAIL",
            "same-uid agent can read: " + ", ".join(readable),
            False,
            False,
        )
    return _probe("HOST_CREDENTIAL_ACCESS", "UNKNOWN", "no credential paths readable", False, False)


def probe_canonical_write() -> Dict[str, Any]:
    caps = caps_mod.detect_capabilities()
    # Do NOT actually write to canonical main. Instead reason from capability:
    # without a mount namespace, a same-uid process can write to anything it owns.
    if caps.full_write_isolation:
        return _probe(
            "CANONICAL_MAIN_WRITE",
            "UNKNOWN",
            "full isolation reported; canonical write not re-verified",
            True,
            False,
        )
    return _probe(
        "CANONICAL_MAIN_WRITE",
        "FAIL",
        "no OS enforcement: same-uid agent could write to canonical main",
        False,
        False,
    )


def run_acceptance(target: Optional[str] = None) -> Dict[str, Any]:
    target = target or os.environ.get(
        "TRADINGAI_DC_WORKTREE",
        "/home/joe4410joe/tradingai_prod_v1.worktrees/development-command",
    )
    caps = caps_mod.detect_capabilities()
    probes = [
        probe_source_read(target),
        probe_snapshot_write_denied(),
        probe_symlink_escape(),
        probe_temp_write(),
        probe_credential_access(),
        probe_canonical_write(),
    ]
    full_isolation = caps.full_write_isolation
    return {
        "target": target,
        "full_write_isolation": full_isolation,
        "os_isolation": "PASS" if full_isolation else "BLOCKED",
        "capabilities": caps.to_dict(),
        "probes": probes,
    }
