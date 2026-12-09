"""Tests for the Development Command task controller (DC-02)."""

import pytest

from backend.development_command import task_types as tt
from backend.development_command.execution_adapter import (
    BlockedExecution,
    OpenCodeExecutionAdapter,
    audit_opencode,
    detect_opencode,
)
from backend.development_command.executor import TaskController, TaskControllerConfig
from backend.development_command.handoff_outbox import HandoffOutbox
from backend.development_command.results import (
    CollectedResult,
    classify_error,
    redact,
    summarize,
)
from backend.development_command.task_store import TaskStore


class FakeAdapter:
    """Deterministic adapter for controller-level tests."""

    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def execute(self, spec, target, task_id, timeout, proc_holder=None):
        self.calls.append({"spec": spec.name, "task_id": task_id})
        if self.error is not None:
            raise self.error
        return self.result or CollectedResult(0, "ok", "", timed_out=False)


def make_controller(tmp_path, adapter, auto_retry_limit=1, timeout=600):
    store = TaskStore(tmp_path / "tasks.sqlite3")
    outbox = HandoffOutbox(tmp_path / "handoff.sqlite3")
    config = TaskControllerConfig(
        auto_retry_limit=auto_retry_limit,
        task_timeout_seconds=timeout,
        memory_min_available_bytes=1,  # disable memory guard in tests
    )
    return TaskController(store=store, adapter=adapter, config=config, outbox=outbox)


# ---------------------------------------------------------------------------
# Task Registry & Queue
# ---------------------------------------------------------------------------

def test_registry_persistence_across_instances(tmp_path):
    path = tmp_path / "tasks.sqlite3"
    s1 = TaskStore(path)
    t = s1.create_task("GIT_STATUS_AUDIT")
    s1.enqueue(t["task_id"])
    s1.close()

    s2 = TaskStore(path)
    assert s2.get_task(t["task_id"])["status"] == tt.STATUS_QUEUED
    s2.close()


def test_queue_state_transitions(tmp_path):
    ctl = make_controller(tmp_path, FakeAdapter())
    t = ctl.submit("GIT_STATUS_AUDIT")
    assert t["status"] == tt.STATUS_QUEUED

    out = ctl.run_one()
    assert out["status"] == tt.STATUS_COMPLETED
    assert out["exit_code"] == 0
    assert out["result_status"] == tt.RESULT_EXECUTION_SUCCESS


def test_double_run_prevention(tmp_path):
    store = TaskStore(tmp_path / "tasks.sqlite3")
    a = store.create_task("GIT_STATUS_AUDIT")
    b = store.create_task("WORKTREE_INVENTORY")
    store.enqueue(a["task_id"])
    store.enqueue(b["task_id"])

    first = store.claim_next_queued()
    assert first["task_id"] == a["task_id"]
    # A task is already RUNNING -> no second claim.
    assert store.claim_next_queued() is None
    # Finishing the first releases the single consumer.
    store.finish(first["task_id"], to_status=tt.STATUS_COMPLETED, exit_code=0)
    second = store.claim_next_queued()
    assert second["task_id"] == b["task_id"]


def test_invalid_task_type_rejected(tmp_path):
    store = TaskStore(tmp_path / "tasks.sqlite3")
    with pytest.raises(ValueError):
        store.create_task("rm -rf /")


def test_cancel(tmp_path):
    ctl = make_controller(tmp_path, FakeAdapter())
    t = ctl.submit("WORKTREE_INVENTORY")
    ctl.store.claim_next_queued()
    updated = ctl.cancel(t["task_id"])
    assert updated["status"] == tt.STATUS_CANCELLED


def test_restart_recovery(tmp_path):
    store = TaskStore(tmp_path / "tasks.sqlite3")
    t = store.create_task("GIT_STATUS_AUDIT")
    store.enqueue(t["task_id"])
    store.claim_next_queued()  # now RUNNING (simulate crash mid-run)
    recovered = store.recover_stale_running()
    assert recovered == 1
    assert store.get_task(t["task_id"])["status"] == tt.STATUS_RECOVERY_PENDING


# ---------------------------------------------------------------------------
# Error classification & failure recovery
# ---------------------------------------------------------------------------

def test_classify_insufficient_balance():
    assert classify_error(1, "402 Payment Required: insufficient balance", False) == tt.ERROR_INSUFFICIENT_BALANCE


def test_classify_auth():
    assert classify_error(1, "401 Unauthorized authentication failed", False) == tt.ERROR_AUTHENTICATION


def test_classify_rate_limit():
    assert classify_error(1, "429 Too Many Requests rate limit", False) == tt.ERROR_RATE_LIMIT


def test_classify_timeout():
    assert classify_error(None, "", True) == tt.ERROR_TIMEOUT


def test_classify_crash():
    assert classify_error(-9, "", False) == tt.ERROR_PROCESS_CRASH


def test_no_retry_on_insufficient_balance(tmp_path):
    adapter = FakeAdapter(result=CollectedResult(1, "", "402 insufficient balance", False))
    ctl = make_controller(tmp_path, adapter, auto_retry_limit=1)
    t = ctl.submit("GIT_STATUS_AUDIT")
    out = ctl.run_one()
    assert out["status"] == tt.STATUS_FAILED
    assert out["error_class"] == tt.ERROR_INSUFFICIENT_BALANCE
    assert out["attempt"] == 0
    assert len(adapter.calls) == 1  # no retry


def test_retry_then_fail_on_agent_error(tmp_path):
    adapter = FakeAdapter(result=CollectedResult(1, "", "some agent error", False))
    ctl = make_controller(tmp_path, adapter, auto_retry_limit=1)
    t = ctl.submit("GIT_STATUS_AUDIT")
    out = ctl.run_one()
    assert out["status"] == tt.STATUS_FAILED
    assert out["error_class"] == tt.ERROR_AGENT
    assert out["attempt"] == 1  # retried once
    assert len(adapter.calls) == 2


def test_timeout_is_retried(tmp_path):
    adapter = FakeAdapter(result=CollectedResult(-9, "", "", True))
    ctl = make_controller(tmp_path, adapter, auto_retry_limit=1)
    t = ctl.submit("GIT_STATUS_AUDIT")
    out = ctl.run_one()
    assert out["error_class"] == tt.ERROR_TIMEOUT
    assert out["attempt"] == 1


def test_blocked_when_agent_disallowed(tmp_path):
    adapter = FakeAdapter(error=BlockedExecution("no write isolation"))
    ctl = make_controller(tmp_path, adapter)
    t = ctl.submit("SOURCE_CONTRACT_AUDIT")
    out = ctl.run_one()
    assert out["status"] == tt.STATUS_BLOCKED


# ---------------------------------------------------------------------------
# Result collection / redaction / size caps
# ---------------------------------------------------------------------------

def test_redact_secrets():
    out = redact("key=sk-abcdefghijklmnop123456 and Bearer abcdefghijklmnopqrstuv")
    assert "sk-abcdefghijklmnop123456" not in out
    assert "abcdefghijklmnopqrstuv" not in out
    assert "[REDACTED]" in out


def test_summarize_truncates():
    out = summarize("x" * 10000, 100)
    assert len(out) <= 100 + len("\n…[truncated]")


def test_payload_is_safe():
    r = CollectedResult(1, "secret sk-abcdefghijklmnop123456", "402 insufficient balance", False)
    p = r.payload()
    assert "sk-abcdefghijklmnop123456" not in p["stdout_summary"]
    assert p["error_class"] == tt.ERROR_INSUFFICIENT_BALANCE


# ---------------------------------------------------------------------------
# OpenCode CLI detection + read-only real execution
# ---------------------------------------------------------------------------

def test_opencode_detection():
    assert detect_opencode() is not None
    audit = audit_opencode()
    assert audit["OPENCODE_INSTALLED"] is True


def test_real_readonly_git_status_audit(tmp_path):
    """A genuinely safe, free, read-only real execution."""
    adapter = OpenCodeExecutionAdapter()
    spec = tt.spec_for("GIT_STATUS_AUDIT")
    target = tt.resolve_target(None)
    result = adapter.execute(spec, target, "real-test", 30)
    assert result.succeeded
    assert "feature/development-command" in result.stdout


def test_agent_mode_blocked_by_default(tmp_path):
    adapter = OpenCodeExecutionAdapter(allow_agent_execution=False)
    spec = tt.spec_for("SOURCE_CONTRACT_AUDIT")
    with pytest.raises(BlockedExecution):
        adapter.execute(spec, tt.resolve_target(None), "blocked-test", 5)
