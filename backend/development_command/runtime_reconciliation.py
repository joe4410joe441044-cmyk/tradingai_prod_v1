"""Cross-tab runtime reconciliation (DC-05 Phase D).

Classifies the cause of each non-PASS integration and produces handoff
candidates for the owning workstream. This is DC-side monitoring/judgment only:
it never mutates other workstreams' code and never alters Production.

The goal is NOT to force UNKNOWN → PASS. It is to (a) increase the number of
actually-verified integrations and (b) make the reason for every remaining
UNKNOWN explicit and attributable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from backend.development_command import runtime_evidence as re
from backend.development_command.registry import load_registry, utc_now

# Cause vocabulary for non-PASS integration statuses.
CAUSE_AUTH_REQUIRED = "AUTH_REQUIRED"
CAUSE_ENDPOINT_MISSING = "ENDPOINT_MISSING"
CAUSE_CONTRACT_MISMATCH = "CONTRACT_MISMATCH"
CAUSE_RUNTIME_NOT_ACTIVE = "RUNTIME_NOT_ACTIVE"
CAUSE_DATA_UNAVAILABLE = "DATA_UNAVAILABLE"
CAUSE_UNIMPLEMENTED = "UNIMPLEMENTED"
CAUSE_FRONTEND_ONLY = "FRONTEND_ONLY"
CAUSE_OTHER = "OTHER"


@dataclass
class ReconciliationRow:
    integration_id: str
    source: str
    target: str
    runtime_status: str
    cause: str
    owner_workstream: str
    detail: str
    evidence: List[str] = field(default_factory=list)
    handoff: Optional[Dict[str, str]] = None


def _classify(status: str, note: str, probes: List[Dict[str, Any]]) -> str:
    codes = [p.get("http_status") for p in probes]
    if status == "NOT_APPLIED":
        return CAUSE_UNIMPLEMENTED
    if status == "UNKNOWN":
        if "auth" in (note or "").lower():
            return CAUSE_AUTH_REQUIRED
        if not probes:
            return CAUSE_FRONTEND_ONLY
        if "unreachable" in (note or "").lower():
            return CAUSE_RUNTIME_NOT_ACTIVE
        return CAUSE_OTHER
    if status == "PARTIAL":
        if any(c in (401, 403) for c in codes):
            return CAUSE_AUTH_REQUIRED
        if any(c in (502, 503, 504) for c in codes):
            return CAUSE_DATA_UNAVAILABLE
        if any(c == 404 for c in codes):
            return CAUSE_ENDPOINT_MISSING
        return CAUSE_CONTRACT_MISMATCH
    return CAUSE_OTHER


def _build_handoff(row: ReconciliationRow) -> Optional[Dict[str, str]]:
    """Produce a handoff candidate only when the fix belongs to another workstream."""
    recommendations = {
        CAUSE_AUTH_REQUIRED: (
            "Expose an operator-authenticated read path, or a documented read-only "
            "health endpoint, so the integration can be verified without bypassing auth."
        ),
        CAUSE_DATA_UNAVAILABLE: (
            "Verify the upstream data source is running; the endpoint returned 5xx "
            "(service unavailable) at sweep time."
        ),
        CAUSE_RUNTIME_NOT_ACTIVE: (
            "Verify the owning runtime service is active; the endpoint was unreachable."
        ),
        CAUSE_UNIMPLEMENTED: (
            "Establish the missing contract (or record it as intentionally absent)."
        ),
        CAUSE_FRONTEND_ONLY: (
            "Document the in-memory/frontend contract; there is no runtime API to probe, "
            "so verification requires a component test, not an HTTP sweep."
        ),
        CAUSE_ENDPOINT_MISSING: (
            "The referenced endpoint returned 404; confirm the route is registered."
        ),
        CAUSE_CONTRACT_MISMATCH: (
            "The endpoint responded but the expected contract field is missing."
        ),
        CAUSE_OTHER: "Manual review required.",
    }
    # Only hand off when the owner is another (non-DC) workstream.
    owner = row.owner_workstream
    if owner in (None, "", "UNKNOWN", "DC"):
        owner = "UNKNOWN"
    return {
        "INTEGRATION_ID": row.integration_id,
        "OWNER_WORKSTREAM": owner,
        "PROBLEM": f"{row.source} ↔ {row.target}: {row.cause}",
        "EVIDENCE": row.detail,
        "RECOMMENDED_FIX": recommendations.get(row.cause, recommendations[CAUSE_OTHER]),
        "PRIORITY": "LOW" if row.cause == CAUSE_UNIMPLEMENTED else "MEDIUM",
    }


def reconcile(evidence: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    evidence = evidence if evidence is not None else re.collect_runtime_evidence()
    registry = load_registry()
    owner_by_id = {e["integrationId"]: e.get("ownerWorkstream") for e in registry.get("integrations", [])}

    rows: List[ReconciliationRow] = []
    for item in evidence.get("integrations", []):
        iid = item["INTEGRATION_ID"]
        status = item["RUNTIME_STATUS"]
        cause = _classify(status, item.get("RUNTIME_NOTE", ""), item.get("EVIDENCE", []))
        row = ReconciliationRow(
            integration_id=iid,
            source=item["SOURCE_TAB"],
            target=item["TARGET_TAB"],
            runtime_status=status,
            cause=cause,
            owner_workstream=owner_by_id.get(iid),
            detail=item.get("RUNTIME_NOTE", ""),
            evidence=item.get("EVIDENCE", []),
        )
        if status not in ("PASS",):
            row.handoff = _build_handoff(row)
        rows.append(row)

    counts = dict(evidence.get("counts", {}))
    handoffs = [r.handoff for r in rows if r.handoff]

    return {
        "generatedAt": utc_now(),
        "counts": counts,
        "reconciled": [
            {
                "INTEGRATION_ID": r.integration_id,
                "SOURCE_COMPONENT": r.source,
                "TARGET_COMPONENT": r.target,
                "RUNTIME_STATUS": r.runtime_status,
                "CAUSE": r.cause,
                "OWNER_WORKSTREAM": r.owner_workstream or "UNKNOWN",
                "EVIDENCE": r.evidence,
                "DETAIL": r.detail,
            }
            for r in rows
        ],
        "handoffCandidates": handoffs,
    }
