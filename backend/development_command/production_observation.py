"""Bounded, read-only observations from the running release and its build record."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

from backend.development_command.registry import utc_now

APP_ROOT = Path(__file__).resolve().parents[2]
PRODUCTION = Path("/home/joe4410joe/tradingai_prod_v1")
BUILD_ID = re.compile(r"index-[A-Za-z0-9_-]+\.js")
COMMIT = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
RELEASE = re.compile(r"[A-Za-z0-9_-]{1,100}")
OBSERVATION_TTL = 30
VERIFICATION_TTL = timedelta(hours=24)


def _safe(value, pattern):
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def _record(root):
    try:
        with (root / "dc-production-observation.json").open("rb") as handle:
            data = json.loads(handle.read(16384))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _matches(path, digest):
    expected = _safe(digest, DIGEST)
    if expected is None:
        return False
    try:
        with path.open("rb") as handle:
            return hashlib.file_digest(handle, "sha256").hexdigest() == expected
    except OSError:
        return False


def _service_state():
    try:
        result = subprocess.run(
            ["systemctl", "show", "tradingbot.service", "--property=ActiveState", "--value"],
            capture_output=True, text=True, timeout=1, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "UNKNOWN"
    state = result.stdout.strip()
    return state.upper() if result.returncode == 0 and state in {
        "active", "inactive", "activating", "deactivating", "failed", "reloading",
    } else "UNKNOWN"


def _verification(record, deployed):
    pending = {"status": "PENDING", "last_verified_at": None, "evidence_source": None}
    if not deployed:
        return {"status": "UNKNOWN", "last_verified_at": None, "evidence_source": None}
    status = record.get("api_verification")
    if status not in ("PASS", "FAIL"):
        return pending
    try:
        measured = datetime.fromisoformat(record.get("last_verified_at"))
        age = datetime.now(timezone.utc) - measured
        if age < timedelta(0):
            return pending
    except (TypeError, ValueError, OverflowError):
        return pending
    return {
        "status": status if age <= VERIFICATION_TTL else "PENDING",
        "last_verified_at": measured.isoformat(),
        "freshness": "FRESH" if age <= VERIFICATION_TTL else "STALE",
        "evidence_source": "PRODUCTION_API_SMOKE",
    }


def observe(root, backend_pointer, frontend_pointer, service_state):
    """Project only allowlisted evidence into the public response."""
    try:
        backend = backend_pointer.resolve(strict=True)
    except (OSError, RuntimeError):
        backend = None
    try:
        frontend = frontend_pointer.resolve(strict=True)
    except (OSError, RuntimeError):
        frontend = None
    active_backend = root == backend
    record = _record(root) if active_backend else {}
    backend_commit = _safe(record.get("backend_commit"), COMMIT)
    build_id = _safe(record.get("frontend_build_id"), BUILD_ID)

    backend_proven = active_backend and bool(backend_commit) and _matches(
        root / "backend/development_command/production_observation.py",
        record.get("backend_observation_sha256"),
    )
    frontend_proven = False
    if frontend and build_id:
        try:
            with (frontend / "index.html").open("rb") as handle:
                frontend_proven = f'/assets/{build_id}"'.encode() in handle.read(65536) and _matches(
                    frontend / "assets" / build_id, record.get("frontend_asset_sha256"),
                )
        except OSError:
            pass

    deployed = backend_proven and frontend_proven
    observed = "DEPLOYED" if deployed else "UNKNOWN"
    runtime = {
        "ACTIVE": "HEALTHY", "INACTIVE": "UNAVAILABLE", "FAILED": "UNAVAILABLE",
        "ACTIVATING": "DEGRADED", "DEACTIVATING": "DEGRADED", "RELOADING": "DEGRADED",
    }.get(service_state, "UNKNOWN") if active_backend else "UNKNOWN"
    verification = _verification(record, deployed)
    now = utc_now()
    source = "ACTIVE_RELEASE_AND_BUILD_DIGEST" if deployed else "INCOMPLETE_RELEASE_EVIDENCE"
    return {
        "active_backend_release": _safe(backend.parent.name, RELEASE) if active_backend else None,
        "active_frontend_release": _safe(frontend.parent.name, RELEASE) if frontend_proven else None,
        "backend_release_commit": backend_commit if backend_proven else None,
        "frontend_build_id": build_id if frontend_proven else None,
        "service_state": service_state if active_backend else "UNKNOWN",
        "last_observed_at": now,
        "workstreams": [{
            "workstream_id": "DC",
            "deployment_observation": {
                "status": observed,
                "backend": "DEPLOYED" if backend_proven else "UNKNOWN",
                "frontend": "DEPLOYED" if frontend_proven else "UNKNOWN",
            },
            "runtime_observation": {"status": runtime, "evidence_source": "BACKEND_SERVICE_STATE"},
            "verification_evidence": verification,
            "operator_acceptance": {"status": "PENDING" if deployed else "NOT_PERFORMED"},
            "last_observed_at": now,
            "evidence_source": source,
        }],
    }


@lru_cache(maxsize=1)
def _cached_observation(bucket):
    backend = PRODUCTION.with_name(PRODUCTION.name + ".backend-current")
    frontend = PRODUCTION.with_name(PRODUCTION.name + ".frontend-current")
    try:
        active = backend.resolve(strict=True) == APP_ROOT
    except (OSError, RuntimeError):
        active = False
    return observe(APP_ROOT, backend, frontend, _service_state() if active else "UNKNOWN")


def production_observation():
    return _cached_observation(int(time.monotonic() // OBSERVATION_TTL))
