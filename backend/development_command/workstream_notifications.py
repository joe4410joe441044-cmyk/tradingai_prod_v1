"""Workstream handoff notifications (DC-11 Phase H).

DC never mutates another workstream's code; instead it emits a formal,
auditable notice through the existing DC handoff outbox so the owning
workstream can triage it. Production Knowledge Store is never written.

This module is a thin, side-effect-scoped helper: it only writes to the
DC-owned ``logs/dc/handoff.sqlite3`` outbox.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.development_command.handoff_outbox import get_outbox

# DC-10 discovered a pre-existing failure in workstream I's test suite.
WORK_I_MANIFEST_HANDOFF_ID = "DC10-TO-WORK-I-KNOWLEDGE-MANIFEST"

WORK_I_MANIFEST_EVENT_TYPE = "WORK_I_KNOWLEDGE_MANIFEST_TEST_FAILURE"

_WORK_I_MANIFEST_TEST_CASES = [
    "AuthoritativeKnowledgeManifestTest::test_component_knowledge_and_traceable_source_ids_reach_prompt",
    "AuthoritativeKnowledgeManifestTest::test_grounded_multi_component_answer_is_accepted_with_traceability",
    "AuthoritativeKnowledgeManifestTest::test_production_manifest_loads_six_hash_pinned_approved_sources",
    "AuthoritativeKnowledgeManifestTest::test_static_spec_cannot_authorize_a_current_runtime_value",
]


def notify_work_i_manifest_failure(
    *,
    evidence_path: Optional[str] = None,
    outbox=None,
) -> Dict[str, Any]:
    """Emit the formal DC→I notice about the knowledge-manifest test failures.

    Returns the persisted outbox event. Idempotent (dedup key on event content).
    """
    box = outbox or get_outbox()

    summary = (
        "WORKSTREAM_I_NOTICE: 4 pre-existing failures in "
        "tests/test_ai_advisor_authoritative_knowledge.py "
        "(AuthoritativeKnowledgeManifestTest). DC_REGRESSION=NO; "
        "CROSS_WORKSTREAM_MUTATION=NO; OWNER_ACKNOWLEDGEMENT=PENDING. "
        "Failing tests: "
        + "; ".join(_WORK_I_MANIFEST_TEST_CASES)
        + ". Reproduce: python3 -m pytest "
        "tests/test_ai_advisor_authoritative_knowledge.py -q. "
        "DC did not modify workstream I code."
    )

    return box.create_event(
        WORK_I_MANIFEST_EVENT_TYPE,
        task_id=WORK_I_MANIFEST_HANDOFF_ID,
        workstream="DC",
        result_status="NOTIFIED",
        evidence_path=evidence_path,
        summary=summary,
    )
