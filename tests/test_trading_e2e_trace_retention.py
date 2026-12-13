"""E2E trace durability: explicit opt-in, bounded size, rotation, retention.

The production incident: ``trading_e2e_trace.jsonl`` reached 183.9 GB because
durable tracing defaulted to always-on with no size cap, no rotation and no
retention.  These tests pin the replacement policy.
"""

import os
import time
from pathlib import Path

import pytest

from backend.runtime.trading_trace import (
    DEFAULT_TRACE_BACKUPS,
    DEFAULT_TRACE_MAX_BYTES,
    DEFAULT_TRACE_RETENTION_DAYS,
    TradingTraceStore,
    make_event,
    trace_durability_config,
)


def _event(index=0, stage="STRATEGY", status="BUY", trace_id=None, metadata=None):
    return make_event(
        trace_id=trace_id or "trading-e2e-retention",
        mode="PAPER",
        stage=stage,
        status=status,
        metadata=metadata or {},
        timestamp=f"2026-12-13T07:00:{index % 60:02d}Z",
    )


def test_durable_tracing_is_off_by_default():
    config = trace_durability_config({})
    assert config.enabled is False
    assert config.path is None
    assert DEFAULT_TRACE_MAX_BYTES > 0
    assert DEFAULT_TRACE_BACKUPS >= 1
    assert DEFAULT_TRACE_RETENTION_DAYS >= 1


def test_explicit_path_opts_in_with_bounded_policy():
    config = trace_durability_config({"TRADING_E2E_TRACE_PATH": "/tmp/t.jsonl"})
    assert config.enabled is True
    assert config.path == Path("/tmp/t.jsonl")
    assert config.max_bytes == DEFAULT_TRACE_MAX_BYTES
    assert config.backup_count == DEFAULT_TRACE_BACKUPS
    assert config.retention_days == DEFAULT_TRACE_RETENTION_DAYS


def test_explicit_switch_opts_in_without_path():
    config = trace_durability_config({"TRADING_E2E_TRACE_ENABLED": "true"})
    assert config.enabled is True
    assert config.path is not None


def test_explicit_disable_wins_over_path():
    config = trace_durability_config(
        {
            "TRADING_E2E_TRACE_ENABLED": "false",
            "TRADING_E2E_TRACE_PATH": "/tmp/t.jsonl",
        }
    )
    assert config.enabled is False
    assert config.path is None


@pytest.mark.parametrize("value", ["off", "none", "disabled", "0", ""])
def test_disabled_path_value_never_enables_the_stream(value):
    config = trace_durability_config({"TRADING_E2E_TRACE_PATH": value})
    assert config.enabled is False


def test_custom_limits_are_parsed():
    config = trace_durability_config(
        {
            "TRADING_E2E_TRACE_ENABLED": "1",
            "TRADING_E2E_TRACE_MAX_BYTES": "2048",
            "TRADING_E2E_TRACE_BACKUPS": "3",
            "TRADING_E2E_TRACE_RETENTION_DAYS": "2",
            "TRADING_E2E_TRACE_HOLD_SAMPLE_SECONDS": "30",
        }
    )
    assert config.max_bytes == 2048
    assert config.backup_count == 3
    assert config.retention_days == 2
    assert config.hold_sample_seconds == 30.0


def test_invalid_numbers_fall_back_to_defaults():
    config = trace_durability_config(
        {
            "TRADING_E2E_TRACE_ENABLED": "1",
            "TRADING_E2E_TRACE_MAX_BYTES": "not-a-number",
            "TRADING_E2E_TRACE_BACKUPS": "-3",
            "TRADING_E2E_TRACE_RETENTION_DAYS": "abc",
        }
    )
    assert config.max_bytes == DEFAULT_TRACE_MAX_BYTES
    assert config.backup_count == DEFAULT_TRACE_BACKUPS
    assert config.retention_days == DEFAULT_TRACE_RETENTION_DAYS


def test_disabled_durability_records_in_memory_only(tmp_path):
    store = TradingTraceStore(None)
    store.record(_event(0))
    assert len(store.events("trading-e2e-retention")) == 1
    assert store.durability_state()["durable"] is False
    assert store.durability_state()["path"] is None


def test_size_cap_rotates_and_keeps_bounded_backups(tmp_path):
    path = tmp_path / "trace.jsonl"
    store = TradingTraceStore(path, max_bytes=1200, backup_count=2)
    for index in range(40):
        store.record(_event(index, metadata={"payload": "x" * 40}))
    assert store.rotations >= 1
    files = sorted(p.name for p in tmp_path.iterdir())
    assert "trace.jsonl" in files
    # Never more than the configured backup budget plus the live file.
    rotated = [name for name in files if name.startswith("trace.jsonl.")]
    assert len(rotated) <= 2
    for name in files:
        assert (tmp_path / name).stat().st_size <= 1200


def test_rotation_without_backups_starts_a_fresh_stream(tmp_path):
    path = tmp_path / "trace.jsonl"
    store = TradingTraceStore(path, max_bytes=1200, backup_count=0)
    for index in range(20):
        store.record(_event(index, metadata={"payload": "y" * 40}))
    assert store.rotations >= 1
    # A rotation never keeps a backup, so only the fresh stream survives.
    assert [p.name for p in tmp_path.iterdir()] == ["trace.jsonl"]
    assert path.stat().st_size <= 1200


def test_retention_prunes_expired_rotations(tmp_path):
    path = tmp_path / "trace.jsonl"
    path.write_text('{"old":"live"}\n', encoding="utf-8")
    stale = tmp_path / "trace.jsonl.1"
    stale.write_text("{}\n", encoding="utf-8")
    old = time.time() - 10 * 86400
    os.utime(stale, (old, old))
    store = TradingTraceStore(path, max_bytes=1024, backup_count=2, retention_days=1)
    assert not stale.exists()
    assert path.exists()
    assert store.durability_state()["retentionDays"] == 1


def test_hold_sampling_suppresses_repeated_suppressed_cycles(tmp_path):
    path = tmp_path / "trace.jsonl"
    store = TradingTraceStore(path, hold_sample_seconds=3600)
    for index in range(10):
        store.record(_event(index, "STRATEGY", "HOLD"))
    # One sample is kept, the rest of the noise is dropped.
    assert len(store.events("trading-e2e-retention")) == 1
    # A real decision is never sampled out.
    store.record(_event(11, "STRATEGY", "BUY"))
    assert len(store.events("trading-e2e-retention")) == 2


def test_hold_sampling_is_off_by_default(tmp_path):
    store = TradingTraceStore(tmp_path / "trace.jsonl")
    for index in range(5):
        store.record(_event(index, "STRATEGY", "HOLD"))
    assert len(store.events("trading-e2e-retention")) == 5


def test_persistence_failure_stays_non_blocking(tmp_path):
    store = TradingTraceStore(tmp_path)  # a directory cannot be opened as a file
    store.record(_event(0))
    assert store.events("trading-e2e-retention")
    assert store.persistence_errors == 1
