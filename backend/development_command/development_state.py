"""Development task state machine (DC-06 Phase B).

Defines the development-task lifecycle as an explicit, persisted state machine.
Every transition is compare-and-set (enforced in the orchestrator's store) so a
task cannot be double-run or illegally advanced. This is a *development goal*
lifecycle layered above the low-level task controller (``executor.py``), which
still owns individual command/agent executions.

Canonical flow:

    CREATED -> VALIDATED -> PLANNED -> READY -> RUNNING -> TESTING
      -> REPAIRING -> RUNNING (retry) -> ... -> COMMIT_READY
      -> COMMITTED -> COMPLETED

Abnormal terminal states: BLOCKED, FAILED, CANCELLED, APPROVAL_REQUIRED.
"""

from __future__ import annotations

from typing import Dict, FrozenSet

# ---------------------------------------------------------------------------
# Phase (state) vocabulary
# ---------------------------------------------------------------------------
STATE_CREATED = "CREATED"
STATE_VALIDATED = "VALIDATED"
STATE_PLANNED = "PLANNED"
STATE_READY = "READY"
STATE_RUNNING = "RUNNING"
STATE_TESTING = "TESTING"
STATE_REPAIRING = "REPAIRING"
STATE_COMMIT_READY = "COMMIT_READY"
STATE_COMMITTED = "COMMITTED"
STATE_COMPLETED = "COMPLETED"

# Abnormal states.
STATE_BLOCKED = "BLOCKED"
STATE_FAILED = "FAILED"
STATE_CANCELLED = "CANCELLED"
STATE_APPROVAL_REQUIRED = "APPROVAL_REQUIRED"

TERMINAL_STATES: FrozenSet[str] = frozenset(
    {
        STATE_COMPLETED,
        STATE_BLOCKED,
        STATE_FAILED,
        STATE_CANCELLED,
        STATE_APPROVAL_REQUIRED,
    }
)

ALL_STATES: FrozenSet[str] = frozenset(
    {
        STATE_CREATED,
        STATE_VALIDATED,
        STATE_PLANNED,
        STATE_READY,
        STATE_RUNNING,
        STATE_TESTING,
        STATE_REPAIRING,
        STATE_COMMIT_READY,
        STATE_COMMITTED,
        STATE_COMPLETED,
        STATE_BLOCKED,
        STATE_FAILED,
        STATE_CANCELLED,
        STATE_APPROVAL_REQUIRED,
    }
)

# ---------------------------------------------------------------------------
# Transition table (from_state -> allowed to_states)
# ---------------------------------------------------------------------------
TRANSITIONS: Dict[str, FrozenSet[str]] = {
    STATE_CREATED: frozenset(
        {STATE_VALIDATED, STATE_BLOCKED, STATE_CANCELLED, STATE_APPROVAL_REQUIRED}
    ),
    STATE_VALIDATED: frozenset(
        {STATE_PLANNED, STATE_BLOCKED, STATE_CANCELLED, STATE_APPROVAL_REQUIRED}
    ),
    STATE_PLANNED: frozenset(
        {STATE_READY, STATE_BLOCKED, STATE_CANCELLED, STATE_APPROVAL_REQUIRED}
    ),
    STATE_READY: frozenset(
        {STATE_RUNNING, STATE_BLOCKED, STATE_CANCELLED, STATE_APPROVAL_REQUIRED}
    ),
    STATE_RUNNING: frozenset(
        {STATE_TESTING, STATE_REPAIRING, STATE_FAILED, STATE_BLOCKED, STATE_CANCELLED}
    ),
    STATE_TESTING: frozenset(
        {STATE_COMMIT_READY, STATE_REPAIRING, STATE_FAILED, STATE_BLOCKED, STATE_CANCELLED}
    ),
    STATE_REPAIRING: frozenset(
        {STATE_RUNNING, STATE_FAILED, STATE_BLOCKED, STATE_CANCELLED}
    ),
    STATE_COMMIT_READY: frozenset(
        {STATE_COMMITTED, STATE_FAILED, STATE_BLOCKED, STATE_CANCELLED}
    ),
    STATE_COMMITTED: frozenset({STATE_COMPLETED, STATE_FAILED}),
    # Terminal states allow no forward transitions.
    STATE_COMPLETED: frozenset(),
    STATE_BLOCKED: frozenset(),
    STATE_FAILED: frozenset(),
    STATE_CANCELLED: frozenset(),
    STATE_APPROVAL_REQUIRED: frozenset(),
}

# ---------------------------------------------------------------------------
# Execution modes for development tasks
# ---------------------------------------------------------------------------
DEV_MODE_MOCK_AGENT = "MOCK_AGENT"
DEV_MODE_OPENCODE_AGENT = "OPENCODE_AGENT"
DEV_MODE_DIRECT_READONLY = "DIRECT_READONLY"

DEV_MODES: FrozenSet[str] = frozenset(
    {
        DEV_MODE_MOCK_AGENT,
        DEV_MODE_OPENCODE_AGENT,
        DEV_MODE_DIRECT_READONLY,
    }
)

# Approval status vocabulary.
APPROVAL_PENDING = "PENDING"
APPROVAL_GRANTED = "GRANTED"
APPROVAL_DENIED = "DENIED"

# Result status vocabulary (independent acceptance, not agent self-report).
RESULT_PENDING = "PENDING"
RESULT_PASS = "PASS"
RESULT_PARTIAL = "PARTIAL"
RESULT_FAIL = "FAIL"
RESULT_BLOCKED = "BLOCKED"


def is_terminal(state: str) -> bool:
    return state in TERMINAL_STATES


def can_transition(from_state: str, to_state: str) -> bool:
    if from_state not in TRANSITIONS:
        raise ValueError(f"Unknown state: {from_state!r}")
    if to_state not in ALL_STATES:
        raise ValueError(f"Unknown state: {to_state!r}")
    return to_state in TRANSITIONS[from_state]


def assert_transition(from_state: str, to_state: str) -> None:
    if not can_transition(from_state, to_state):
        raise ValueError(f"Illegal transition: {from_state} -> {to_state}")
