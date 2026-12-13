"""Durable pre-send journal contract for the Hyro execution boundary.

Isolated temporary directories only; no provider, no order, no network.
"""

import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path

import pytest

from backend.prop_trading.hyro_execution_journal import (
    JOURNAL_GLOB,
    PHASE_RECONCILED,
    PHASE_RESULT_RECORDED,
    PHASE_SEND_STARTED,
    HyroExecutionJournal,
    HyroExecutionJournalError,
)

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
BINDING = "0123456789abcdef0123456789abcdef"


def journal(tmp_path: Path) -> HyroExecutionJournal:
    return HyroExecutionJournal(tmp_path / "journal")


def start(value: HyroExecutionJournal, client_order_id: str = "hyro-abc") -> None:
    value.record_started(
        client_order_id=client_order_id,
        binding=BINDING,
        symbol="BTCUSDT",
        side="BUY",
        quantity="0.001",
        order_type="MARKET",
        recorded_at=NOW,
    )


def test_marker_is_exclusive_owner_only_and_phase_started(tmp_path):
    value = journal(tmp_path)
    start(value)
    path = value.path_for("hyro-abc")
    info = os.stat(path)
    assert stat.S_IMODE(info.st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["phase"] == PHASE_SEND_STARTED
    assert payload["binding"] == BINDING
    assert payload["clientOrderId"] == "hyro-abc"
    assert payload["fillState"] == "UNKNOWN"
    # Replaying the same client order id must never overwrite the marker.
    with pytest.raises(FileExistsError):
        start(value)


def test_result_recording_keeps_the_marker_and_updates_phase(tmp_path):
    value = journal(tmp_path)
    start(value)
    value.record_result(
        client_order_id="hyro-abc",
        order_state="SUBMITTED",
        order_accepted=True,
        venue_order_id="venue-1",
        safe_code="ACCEPTED",
        fill_state="CONFIRMED",
        recorded_at=NOW,
    )
    payload = value.read("hyro-abc")
    assert payload["phase"] == PHASE_RESULT_RECORDED
    assert payload["venueOrderId"] == "venue-1"
    assert payload["fillState"] == "CONFIRMED"
    assert value.path_for("hyro-abc").exists()
    assert value.is_unresolved(payload) is False
    assert value.blocker(binding=BINDING) is None


def test_result_without_fill_confirmation_stays_unresolved(tmp_path):
    value = journal(tmp_path)
    start(value)
    value.record_result(
        client_order_id="hyro-abc",
        order_state="SUBMITTED",
        order_accepted=True,
        venue_order_id="venue-1",
        safe_code="ACCEPTED",
        # The observed output contract cannot confirm fills yet.
        fill_state="UNKNOWN",
    )
    assert value.blocker(binding=BINDING) is not None
    assert len(value.unresolved_entries()) == 1


def test_pre_send_rejection_is_terminal_and_does_not_block(tmp_path):
    value = journal(tmp_path)
    start(value)
    value.record_result(
        client_order_id="hyro-abc",
        order_state="REJECTED",
        order_accepted=False,
        venue_order_id=None,
        safe_code="VENUE_REJECTED",
    )
    assert value.blocker(binding=BINDING) is None
    assert value.unresolved_entries() == ()


def test_started_without_result_blocks_and_binding_filter_applies(tmp_path):
    value = journal(tmp_path)
    start(value)
    assert value.blocker(binding=BINDING) is not None
    assert value.blocker(binding="ffffffffffffffffffffffffffffffff") is None


def test_corrupt_marker_is_unresolved_and_blocks(tmp_path):
    value = journal(tmp_path)
    directory = tmp_path / "journal"
    directory.mkdir(mode=0o700)
    (directory / f"cc_hyro_exec_hyro-abc_send_attempt.json").write_text(
        "{not-json", encoding="utf-8"
    )
    blocker = value.blocker(binding=BINDING)
    assert blocker is not None
    with pytest.raises(HyroExecutionJournalError):
        value.read("hyro-abc")


def test_reconcile_without_reader_leaves_everything_unresolved(tmp_path):
    value = journal(tmp_path)
    start(value)
    report = value.reconcile(None)
    assert report.status == "UNRESOLVED"
    assert report.unresolved_count == 1
    assert report.entries[0].code == "RECONCILIATION_READER_UNAVAILABLE"
    assert value.blocker(binding=BINDING) is not None


def test_reconcile_complete_observed_resolves_and_persists(tmp_path):
    value = journal(tmp_path)
    start(value)
    report = value.reconcile(
        lambda client_order_id: {
            "observed": True,
            "readComplete": True,
            "venueOrderId": "venue-1",
            "status": "OPEN",
        }
    )
    assert report.unresolved_count == 0
    assert report.entries[0].status == "RESOLVED"
    assert report.entries[0].code == "CONFIRMED_OPEN"
    payload = value.read("hyro-abc")
    assert payload["phase"] == PHASE_RECONCILED
    assert payload["reconciliation"] == "CONFIRMED_OPEN"
    assert value.blocker(binding=BINDING) is None


def test_reconcile_complete_absent_resolves_but_partial_does_not(tmp_path):
    value = journal(tmp_path)
    start(value)
    partial = value.reconcile(
        lambda client_order_id: {
            "observed": False,
            "readComplete": False,
        }
    )
    assert partial.unresolved_count == 1
    assert partial.entries[0].code == "RECONCILIATION_READ_PARTIAL"
    absent = value.reconcile(
        lambda client_order_id: {
            "observed": False,
            "readComplete": True,
        }
    )
    assert absent.unresolved_count == 0
    assert absent.entries[0].code == "CONFIRMED_ABSENT"


def test_reconcile_read_failure_keeps_entry_unresolved(tmp_path):
    value = journal(tmp_path)
    start(value)

    def boom(client_order_id):
        raise RuntimeError("provider read failed")

    report = value.reconcile(boom)
    assert report.unresolved_count == 1
    assert report.entries[0].code == "RECONCILIATION_READ_FAILED"
    assert value.blocker(binding=BINDING) is not None


def test_unsafe_client_order_id_is_rejected(tmp_path):
    value = journal(tmp_path)
    for bad in ("", "../escape", "a/b", "x" * 129):
        with pytest.raises(HyroExecutionJournalError):
            value.path_for(bad)
    with pytest.raises(HyroExecutionJournalError):
        HyroExecutionJournal(None).path_for("hyro-abc")


def test_journal_reports_none_and_glob_for_restart_scan(tmp_path):
    value = journal(tmp_path)
    assert value.entries() == ()
    assert value.blocker(binding=BINDING) is None
    start(value)
    assert len(value.entries()) == 1
    assert len(list((tmp_path / "journal").glob(JOURNAL_GLOB))) == 1


def test_symlinked_marker_is_not_trusted(tmp_path):
    value = journal(tmp_path)
    directory = tmp_path / "journal"
    directory.mkdir(mode=0o700)
    target = tmp_path / "outside.json"
    target.write_text(
        json.dumps({"binding": BINDING, "phase": PHASE_RESULT_RECORDED,
                    "orderAccepted": True, "fillState": "CONFIRMED"}),
        encoding="utf-8",
    )
    (directory / "cc_hyro_exec_hyro-abc_send_attempt.json").symlink_to(target)
    with pytest.raises(HyroExecutionJournalError):
        value.read("hyro-abc")
    # entries() treats the unsafe link as an unresolved corrupt marker.
    assert value.blocker(binding=BINDING) is not None

def test_directory_flush_failure_is_classified_not_raw_oserror(tmp_path, monkeypatch):
    """Audit N1: a parent-directory fsync failure must surface as a safe code.

    Callers only handle ``HyroExecutionJournalError``; a raw ``OSError`` would
    leave the pre-send marker behind with no safe code reaching the operator.
    """
    value = journal(tmp_path)
    calls = {"n": 0}
    real_fsync = os.fsync

    def flaky(fd):
        calls["n"] += 1
        if calls["n"] == 2:  # 1 = marker file, 2 = parent directory
            raise OSError(22, "Invalid argument")
        return real_fsync(fd)

    monkeypatch.setattr(os, "fsync", flaky)
    with pytest.raises(HyroExecutionJournalError) as excinfo:
        start(value)
    assert excinfo.value.safe_code == "HYRO_JOURNAL_WRITE_FAILED"
    # Fail closed: the marker exists, so the id can never be sent twice.
    assert value.blocker(binding=BINDING) is not None
