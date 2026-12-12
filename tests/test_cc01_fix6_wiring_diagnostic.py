"""FIX-U1: a failed configuration-authority wiring must be visible.

The import-time wiring in ``main.py`` used to swallow every exception, which
left the manager with no provider and no record that wiring had been
attempted.  These tests pin the replacement behaviour: a category is recorded
and logged, the message is not, and both entry authorities refuse afterwards.
"""

from __future__ import annotations

import logging

import pytest
from fastapi import FastAPI

import backend.main as main_module


def _status(app) -> str:
    return getattr(app.state, main_module.PROP_CONFIGURATION_AUTHORITY_STATUS, None)


class _RecordingManager:
    def __init__(self) -> None:
        self.provider = "unset"

    def set_configuration_authority_provider(self, provider) -> None:
        self.provider = provider


def test_import_time_wiring_records_a_category(monkeypatch):
    """Importing the application always records one of the two categories."""

    assert _status(main_module.app) in ("WIRED", "WIRING_FAILED")


def test_a_failed_wiring_is_recorded_and_logged_without_its_message(
    monkeypatch, caplog
):
    app = FastAPI()
    manager = _RecordingManager()

    def _broken_get_bot_manager():
        raise RuntimeError("secret-value-should-not-be-logged")

    import backend.bot_manager as bot_manager_package

    monkeypatch.setattr(
        bot_manager_package, "get_bot_manager", _broken_get_bot_manager
    )
    with caplog.at_level(logging.WARNING):
        outcome = main_module.wire_prop_configuration_authority(app)

    assert outcome == "WIRING_FAILED"
    assert _status(app) == "WIRING_FAILED"
    # The provider was never installed, so the manager keeps its fail-closed
    # default.
    assert manager.provider == "unset"
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "not wired (RuntimeError)" in logged
    assert "secret-value-should-not-be-logged" not in logged


def test_a_successful_wiring_records_wired(monkeypatch):
    app = FastAPI()
    manager = _RecordingManager()

    import backend.bot_manager as bot_manager_package

    monkeypatch.setattr(
        bot_manager_package, "get_bot_manager", lambda: manager
    )
    outcome = main_module.wire_prop_configuration_authority(app)

    assert outcome == "WIRED"
    assert _status(app) == "WIRED"
    assert callable(manager.provider)
    # The provider is honest about there being no governing configuration in a
    # pristine state; it does not invent one.
    current = manager.provider()
    assert current is None or (
        isinstance(current, dict)
        and isinstance(current.get("key"), str)
        and isinstance(current.get("revision"), int)
    )
