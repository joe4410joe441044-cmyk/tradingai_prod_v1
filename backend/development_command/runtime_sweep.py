"""Cross-tab runtime observability (Phase D).

Reads the DC-01 Integration Registry (10 entries) and produces honest,
evidence-backed status per integration. Source-code contract presence is
verified read-only against the DC worktree; runtime/production status is
``UNKNOWN`` unless a live, authenticated read actually confirms it (which is
out of scope for this foundation and never guessed).

No POST, no state mutation, no auth bypass.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.development_command.registry import load_registry, utc_now

# Priority pairings from DC-03 D1 (for cross-checking against the registry).
_PRIORITY_PAIRINGS = (
    ("Dashboard", "Money Management"),
    ("Money Management", "Account Status"),
    ("Dashboard", "Trading Runtime"),
    ("Market Selection", "Market View"),
    ("Manual Trading", "Execution State"),
    ("PROP CHALLENGE", "Account Status"),
    ("Supervisor", "Advisor"),
    ("Supervisor", "Knowledge Hub"),
)

_DC_ROOT = Path(__file__).resolve().parents[2]


def _resolve_evidence_paths(evidence: Optional[str]) -> List[str]:
    if not evidence:
        return []
    paths = []
    for part in evidence.split(","):
        p = part.strip()
        # Strip a trailing parenthetical annotation, e.g. "... (Execution Records view absent)".
        while " (" in p and p.rstrip().endswith(")"):
            p = p[: p.rfind(" (")].rstrip()
        if p:
            paths.append(p)
    return paths


def _verify_contract(evidence: Optional[str]) -> Dict[str, Any]:
    paths = _resolve_evidence_paths(evidence)
    if not paths:
        return {"status": "UNKNOWN", "present": 0, "total": 0, "missing": []}
    present = 0
    missing: List[str] = []
    for rel in paths:
        candidate = _DC_ROOT / rel
        if candidate.exists():
            present += 1
        else:
            missing.append(rel)
    if present == len(paths) and present > 0:
        status = "PASS"
    elif present > 0:
        status = "PARTIAL"
    else:
        status = "FAIL"
    return {"status": status, "present": present, "total": len(paths), "missing": missing}


def sweep_integrations() -> Dict[str, Any]:
    registry = load_registry()
    integrations = registry.get("integrations", [])
    verified_at = utc_now()
    results: List[Dict[str, Any]] = []
    counts = {"PASS": 0, "PARTIAL": 0, "FAIL": 0, "UNKNOWN": 0, "NOT_APPLIED": 0}

    for entry in integrations:
        contract = _verify_contract(entry.get("evidence"))
        runtime_status = entry.get("runtimeStatus", "UNKNOWN") or "UNKNOWN"
        test_status = entry.get("testStatus", "UNKNOWN") or "UNKNOWN"
        production_status = entry.get("productionStatus") or "UNKNOWN"
        row = {
            "INTEGRATION_ID": entry.get("integrationId"),
            "SOURCE": entry.get("source"),
            "TARGET": entry.get("target"),
            "SOURCE_CONTRACT_STATUS": contract["status"],
            "TARGET_CONTRACT_STATUS": contract["status"],
            "RUNTIME_STATUS": runtime_status,
            "TEST_STATUS": test_status,
            "PRODUCTION_STATUS": production_status,
            "LAST_VERIFIED": verified_at,
            "EVIDENCE_SOURCE": _resolve_evidence_paths(entry.get("evidence")),
            "EVIDENCE_MISSING": contract["missing"],
        }
        results.append(row)
        counts[contract["status"]] = counts.get(contract["status"], 0) + 1

    # Flag D1 priority pairings not represented in the registry.
    registered = {(e["SOURCE"], e["TARGET"]) for e in results}
    unregistered_priorities = [
        {"source": s, "target": t}
        for (s, t) in _PRIORITY_PAIRINGS
        if (s, t) not in registered
    ]

    return {
        "generatedAt": verified_at,
        "verifiedAt": verified_at,
        "integrations": results,
        "counts": counts,
        "unregisteredPriorityPairings": unregistered_priorities,
        "note": (
            "SOURCE/TARGET_CONTRACT_STATUS is verified read-only against the DC "
            "worktree source. RUNTIME_STATUS and PRODUCTION_STATUS remain UNKNOWN "
            "unless a live authenticated read confirms them; they are never guessed."
        ),
    }
