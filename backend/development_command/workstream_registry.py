"""Workstream coordination registry (DC-09 Phase I).

Extends the Development Command's workstream model with the formal coordination
foundation for cross-workstream handoffs. It encodes the authoritative roles,
the coordination state machine (HANDOFF_READY → … → PRODUCTION_DEPLOYED), and
the CC→FF② handoff ledger (HANDOFF A–D received, FF② integration completion
still PENDING_EVIDENCE).

This module is a read-only *foundation*: it models roles and dependencies only.
It never mutates any other workstream's worktree, never writes to Production,
and never re-verifies another workstream's code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from backend.development_command.agent_execution_contract import (
    HANDOFF_ACCEPTED,
    HANDOFF_READY,
    INTEGRATION_AUTHORIZED,
    INTEGRATION_COMPLETED,
    INTEGRATION_IN_PROGRESS,
    PRODUCTION_DEPLOYED,
)

# Authoritative roles (DC-09 Phase I formal assignment).
WORKSTREAM_ROLES: Dict[str, str] = {
    "CC": "PROVIDER_AUTHORITY",
    "FF02": "MARKET_SELECTION_AND_ACCOUNT_UI",
    "DD": "PROP_RULE_AUTHORITY",
    "DDA": "MONEY_MANAGEMENT_AND_CAPITAL_AUTHORITY",
    "I": "AI_ADVISOR_KNOWLEDGE",
    "DC": "DEVELOPMENT_COORDINATION",
}

# CC→FF② handoff ledger. HANDOFF A–D are treated as RECEIVED (受領済み); FF②
# integration completion remains UNCONFIRMED.
CC_FF02_HANDOFFS: Dict[str, str] = {
    "HANDOFF_A": HANDOFF_ACCEPTED,
    "HANDOFF_B": HANDOFF_ACCEPTED,
    "HANDOFF_C": HANDOFF_ACCEPTED,
    "HANDOFF_D": HANDOFF_ACCEPTED,
    "FF02_INTEGRATION_COMPLETION": "PENDING_EVIDENCE",
}


@dataclass(frozen=True)
class CoordinationEntry:
    source_workstream: str
    target_workstream: str
    state: str
    note: str = ""
    evidence: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_workstream": self.source_workstream,
            "target_workstream": self.target_workstream,
            "state": self.state,
            "note": self.note,
            "evidence": self.evidence,
        }


@dataclass(frozen=True)
class WorkstreamRole:
    workstream_id: str
    role: str
    coordination_state: str = "UNKNOWN"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "workstream_id": self.workstream_id,
            "role": self.role,
            "coordination_state": self.coordination_state,
        }


def workstream_role(workstream_id: str) -> Optional[str]:
    return WORKSTREAM_ROLES.get(workstream_id)


def cc_ff02_coordination() -> List[CoordinationEntry]:
    """Return the CC→FF② coordination ledger (foundation, read-only)."""
    entries: List[CoordinationEntry] = []
    for name, state in CC_FF02_HANDOFFS.items():
        if name.startswith("HANDOFF_"):
            entries.append(
                CoordinationEntry(
                    source_workstream="CC",
                    target_workstream="FF02",
                    state=state,
                    note=f"{name} received from CC",
                )
            )
    entries.append(
        CoordinationEntry(
            source_workstream="CC",
            target_workstream="FF02",
            state=CC_FF02_HANDOFFS["FF02_INTEGRATION_COMPLETION"],
            note="FF② integration completion not yet confirmed",
            evidence="UNVERIFIED",
        )
    )
    return entries


def build_coordination_snapshot() -> Dict[str, Any]:
    """Full coordination snapshot: roles + CC→FF② handoffs + state machine."""
    roles = [
        WorkstreamRole(ws, role).to_dict()
        for ws, role in WORKSTREAM_ROLES.items()
    ]
    return {
        "workstream_roles": roles,
        "coordination_states": [
            HANDOFF_READY,
            HANDOFF_ACCEPTED,
            INTEGRATION_AUTHORIZED,
            INTEGRATION_IN_PROGRESS,
            INTEGRATION_COMPLETED,
            PRODUCTION_DEPLOYED,
        ],
        "ff02_knowledge": {
            "reference_id": "TRADINGAI-WORK-FF02-TO-KNOWLEDGE-HUB-INTEGRATION-REPORT-1",
            "evidence_path": "docs/dc/FF02_KNOWLEDGE_REFERENCE.md",
            "dependencies": [
                {"owner": "CC", "scope": "Native HyroTrader MCP, canonical account registry, identity and account observations, official instrument universe and order authority"},
                {"owner": "DD", "scope": "Official PROP rules, contract catalog, rule evaluation and pre-breach policy"},
                {"owner": "DDA", "scope": "Capital, risk budget, position sizing and margin sufficiency"},
            ],
            "evidence_status": {
                "Implemented": "PARTIAL_REPORTED",
                "Tested": "PENDING_EVIDENCE",
                "Independently audited": "PENDING_EVIDENCE",
                "Production deployed": "PENDING_RELEASE_EVIDENCE",
                "Operator observed": "PRODUCTION_UI_REPORTED",
                "Provider verified": "PENDING_EVIDENCE",
            },
            "unresolved": [
                "CC: canonical account registry, account identity and observation freshness, official HyroTrader universe",
                "CC + DDA: Available Margin Authority remains unresolved. Unknown capital or margin is fail-closed.",
                "DD + DDA: PROP and Money Management runtime authority",
                "FF02 + CC: shared KuCoin observation compatibility. KuCoin cannot substitute for the official HyroTrader universe.",
                "FF02: downstream account-scoped selection context and freshness presentation",
            ],
            "production_ui_policy": {
                "USER_UI_ACCEPTANCE_ENVIRONMENT": "PRODUCTION_ONLY",
                "PREVIEW_PURPOSE": "INTERNAL_AI_VERIFICATION_ONLY",
                "USER_PREVIEW_REVIEW_REQUIRED": "NO",
                "PRODUCTION_DEPLOYMENT": "EXPLICIT_APPROVAL_REQUIRED",
            },
        },
        "cc_ff02_handoffs": [e.to_dict() for e in cc_ff02_coordination()],
        "ff02_integration_completion": CC_FF02_HANDOFFS["FF02_INTEGRATION_COMPLETION"],
        "cross_workstream_mutation_policy": "DENIED_WITHOUT_HANDOFF",
    }
