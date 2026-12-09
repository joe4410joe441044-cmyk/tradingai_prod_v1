"""DC-06 tests: development orchestrator, instruction generator, repair loop,
diff validation, test runner, commit controller, and knowledge handoff."""

import os
import subprocess
from pathlib import Path

import pytest

from backend.development_command import development_state as ds
from backend.development_command.development_commit import (
    CommitController,
    evaluate_commit_gate,
    validate_commit_in_temp_repo,
)
from backend.development_command.development_diff import collect_diff, validate_diff
from backend.development_command.development_orchestrator import (
    DevelopmentOrchestrator,
    DevelopmentTaskStore,
    MockDevelopmentAgent,
    OrchestratorConfig,
)
from backend.development_command.development_plan import (
    AgentInstructionGenerator,
    DevelopmentTask,
    validate_worktree_scope,
)
from backend.development_command.development_test_runner import (
    TestResult,
    TestRunner,
    allowed_command_names,
    build_argv,
)
from backend.development_command.handoff_outbox import HandoffOutbox


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_repo(path: Path) -> str:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "dc06@test"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "dc06"], cwd=path, check=True)
    (path / "src").mkdir()
    (path / "src" / "fixme.py").write_text("VALUE = 0\n")
    subprocess.run(["git", "add", "-A"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=path, check=True)
    return str(path)


def _head(path: str) -> str:
    out = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True, check=True
    )
    return out.stdout.strip()


class _FakeTestRunner:
    """PASS iff the target file contains the marker; otherwise FAIL."""

    def __init__(self, marker: str = "VALUE = 1"):
        self.marker = marker

    def run(self, name: str, repo: str) -> TestResult:
        content = Path(repo, "src", "fixme.py").read_text()
        passed = self.marker in content
        return TestResult(
            name,
            0 if passed else 1,
            1,
            {"pass_count": 1 if passed else 0, "fail_count": 0 if passed else 1},
            content,
            False,
        )


# ---------------------------------------------------------------------------
# Phase B: state machine
# ---------------------------------------------------------------------------


def test_state_machine_happy_path_allowed():
    path = [
        ds.STATE_CREATED,
        ds.STATE_VALIDATED,
        ds.STATE_PLANNED,
        ds.STATE_READY,
        ds.STATE_RUNNING,
        ds.STATE_TESTING,
        ds.STATE_COMMIT_READY,
        ds.STATE_COMMITTED,
        ds.STATE_COMPLETED,
    ]
    for a, b in zip(path, path[1:]):
        assert ds.can_transition(a, b)


def test_state_machine_rejects_illegal_transition():
    with pytest.raises(ValueError):
        ds.assert_transition(ds.STATE_COMPLETED, ds.STATE_RUNNING)
    with pytest.raises(ValueError):
        ds.assert_transition(ds.STATE_CREATED, ds.STATE_COMPLETED)


def test_terminal_states():
    for s in ds.TERMINAL_STATES:
        assert ds.is_terminal(s)
    assert not ds.is_terminal(ds.STATE_RUNNING)


# ---------------------------------------------------------------------------
# Phase C: instruction generator
# ---------------------------------------------------------------------------


def test_instruction_generation_contains_all_fields():
    gen = AgentInstructionGenerator(test_commands=["pytest -q"])
    task = DevelopmentTask(
        task_id="t1",
        target_worktree="/tmp/repo",
        base_commit="abc123",
        goal="fix a thing",
        scope=["src/a.py"],
        acceptance_criteria=["tests pass"],
    )
    instr = gen.generate(task)
    assert instr.FINAL_GOAL == "fix a thing"
    assert instr.TARGET_WORKTREE == "/tmp/repo"
    assert instr.BASE_COMMIT == "abc123"
    assert instr.ALLOWED_FILES == ["src/a.py"]
    assert "backend/main.py" in instr.DENIED_FILES
    assert "SAFETY_BOUNDARY" in instr.SAFETY_BOUNDARY
    assert "COMPLETION_CONTRACT" in instr.COMPLETION_CONTRACT


def test_worktree_scope_validation():
    assert validate_worktree_scope("/nonexistent", ["a"], [])["ok"] is False
    assert validate_worktree_scope("/tmp", [], [])["ok"] is False  # empty scope
    assert validate_worktree_scope("/tmp", ["a"], ["a"])["ok"] is False  # conflict
    assert validate_worktree_scope("/tmp", ["src/a"], ["docs/b"])["ok"] is True


# ---------------------------------------------------------------------------
# Phase D: diff validation
# ---------------------------------------------------------------------------


def test_diff_validation_detects_out_of_scope(tmp_path):
    repo = _make_repo(tmp_path / "r")
    (tmp_path / "r" / "src" / "out.py").write_text("x\n")
    (tmp_path / "r" / "src" / "fixme.py").write_text("VALUE = 9\n")
    diff = collect_diff(repo)
    assert diff["ok"] is True
    validation = validate_diff(diff, ["src/fixme.py"], ["backend/main.py"])
    assert validation["ok"] is False
    assert validation["reason"] == "DIFF_SCOPE_VIOLATION"
    assert any("src/out.py" in v for v in validation["violations"])


def test_diff_validation_detects_denied_and_symlink(tmp_path):
    repo = _make_repo(tmp_path / "r")
    backend = tmp_path / "r" / "backend"
    backend.mkdir(parents=True, exist_ok=True)
    (backend / "main.py").write_text("original\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "add backend"], cwd=repo, check=True)
    # Modify the now-tracked denied file.
    (backend / "main.py").write_text("modified\n")
    diff = collect_diff(repo)
    validation = validate_diff(diff, ["src/fixme.py"], ["backend/main.py"])
    assert validation["ok"] is False
    assert any(v.startswith("DENIED:") for v in validation["violations"])


# ---------------------------------------------------------------------------
# Phase E: test runner
# ---------------------------------------------------------------------------


def test_test_runner_rejects_arbitrary_command():
    with pytest.raises(ValueError):
        build_argv("rm -rf /", "/tmp")


def test_test_runner_allowed_commands():
    assert "pytest-dc" in allowed_command_names()
    assert "pytest-all" in allowed_command_names()


def test_commit_gate_requires_all_conditions(tmp_path):
    repo = _make_repo(tmp_path / "r")
    gate = evaluate_commit_gate(
        repo=repo,
        base_commit=None,
        diff_validation={"ok": True},
        test_result={"VERDICT": "PASS"},
        operator_authorized=True,
    )
    assert gate["ok"] is True

    gate2 = evaluate_commit_gate(
        repo=repo,
        base_commit=None,
        diff_validation={"ok": False},
        test_result={"VERDICT": "PASS"},
        operator_authorized=True,
    )
    assert gate2["ok"] is False
    assert gate2["checks"]["DIFF_SCOPE"] == "FAIL"


def test_temp_repository_commit():
    result = validate_commit_in_temp_repo(
        allowed_files=["src/thing.py"],
        denied_files=["backend/main.py", ".git"],
    )
    assert result["ok"] is True
    assert result["commit_hash"]


def test_production_mutation_denied():
    from backend.development_command.development_commit import is_authorized_worktree

    assert is_authorized_worktree("/home/joe4410joe/tradingai_prod_v1") is False


# ---------------------------------------------------------------------------
# Orchestrator end-to-end (mock agent + repair loop)
# ---------------------------------------------------------------------------


def _orch(tmp_path, agent, test_runner, max_repair=2):
    store = DevelopmentTaskStore(tmp_path / "dev.sqlite3")
    outbox = HandoffOutbox(tmp_path / "handoff.sqlite3")
    orch = DevelopmentOrchestrator(
        store=store,
        agent=agent,
        test_runner=test_runner,
        config=OrchestratorConfig(max_repair_attempts=max_repair),
        outbox=outbox,
    )
    return orch, store, outbox


def test_orchestrator_repair_loop_reaches_commit_ready(tmp_path):
    repo = _make_repo(tmp_path / "r")
    agent = MockDevelopmentAgent(behaviors={0: "VALUE = 0\n", 1: "VALUE = 1\n"})
    orch, store, _ = _orch(tmp_path, agent, _FakeTestRunner())

    rec = orch.create(
        goal="fix VALUE to 1",
        scope=["src/fixme.py"],
        acceptance_criteria=["VALUE==1"],
        target_worktree=repo,
        base_commit=_head(repo),
    )
    tid = rec["task_id"]
    assert orch.validate(tid)["ok"]
    assert orch.plan(tid)["ok"]
    assert orch.mark_ready(tid)["ok"]
    result = orch.run(tid)
    assert result["ok"] is True
    assert result["phase"] == ds.STATE_COMMIT_READY
    assert result["repair_attempts"] == 1
    assert len(agent.calls) == 2

    committed = orch.commit(tid, operator_authorized=True)
    assert committed["ok"] is True
    final = store.get(tid)
    assert final["current_phase"] == ds.STATE_COMPLETED
    assert final["result_status"] == ds.RESULT_PASS


def test_orchestrator_repair_limit_stops(tmp_path):
    repo = _make_repo(tmp_path / "r")
    # Agent always writes the failing content.
    agent = MockDevelopmentAgent(default_content="VALUE = 0\n")
    orch, store, _ = _orch(tmp_path, agent, _FakeTestRunner(), max_repair=2)

    rec = orch.create(
        goal="never fixes",
        scope=["src/fixme.py"],
        acceptance_criteria=["VALUE==1"],
        target_worktree=repo,
        base_commit=_head(repo),
    )
    tid = rec["task_id"]
    orch.validate(tid); orch.plan(tid); orch.mark_ready(tid)
    result = orch.run(tid)
    assert result["ok"] is False
    assert result["reason"] == "REPAIR_LIMIT_EXCEEDED"
    assert result["repair_attempts"] == 2
    final = store.get(tid)
    assert final["current_phase"] == ds.STATE_FAILED
    # 1 initial run + 2 repairs = 3 agent calls.
    assert len(agent.calls) == 3


def test_unauthorized_agent_execution_denied(tmp_path):
    repo = _make_repo(tmp_path / "r")
    orch, store, _ = _orch(tmp_path, MockDevelopmentAgent(), _FakeTestRunner())
    rec = orch.create(
        goal="real agent task",
        scope=["src/fixme.py"],
        acceptance_criteria=["x"],
        target_worktree=repo,
        execution_mode=ds.DEV_MODE_OPENCODE_AGENT,
    )
    tid = rec["task_id"]
    orch.validate(tid); orch.plan(tid)
    # mark_ready should route to APPROVAL_REQUIRED for real agent mode.
    ready = orch.mark_ready(tid)
    assert ready["approval_required"] is True
    assert store.get(tid)["current_phase"] == ds.STATE_APPROVAL_REQUIRED


def test_duplicate_execution_prevention(tmp_path):
    repo = _make_repo(tmp_path / "r")
    agent = MockDevelopmentAgent(default_content="VALUE = 1\n")
    orch, store, _ = _orch(tmp_path, agent, _FakeTestRunner())
    rec = orch.create(
        goal="idempotent", scope=["src/fixme.py"], acceptance_criteria=["VALUE==1"],
        target_worktree=repo,
        base_commit=_head(repo),
    )
    tid = rec["task_id"]
    orch.validate(tid); orch.plan(tid); orch.mark_ready(tid)
    assert orch.run(tid)["ok"] is True
    # Second run on the same (now COMMIT_READY) task must not re-run.
    second = orch.run(tid)
    assert second["ok"] is False
    assert second["reason"] == "STATE_CONFLICT_OR_NOT_READY"
    assert len(agent.calls) == 1


def test_restart_recovery(tmp_path):
    store = DevelopmentTaskStore(tmp_path / "dev.sqlite3")
    task = DevelopmentTask(task_id="t-recover", target_worktree="/tmp", goal="g", scope=["a"])
    store.create(task)
    # Force an in-flight state.
    store.transition("t-recover", ds.STATE_CREATED, ds.STATE_VALIDATED)
    store.transition("t-recover", ds.STATE_VALIDATED, ds.STATE_PLANNED)
    store.transition("t-recover", ds.STATE_PLANNED, ds.STATE_READY)
    store.transition("t-recover", ds.STATE_READY, ds.STATE_RUNNING)

    # Re-open a fresh store (simulates restart) and recover.
    store.close()
    store2 = DevelopmentTaskStore(tmp_path / "dev.sqlite3")
    assert store2.recover_stale_running() == 1
    assert store2.get("t-recover")["current_phase"] == ds.STATE_FAILED


def test_knowledge_handoff_events(tmp_path):
    repo = _make_repo(tmp_path / "r")
    agent = MockDevelopmentAgent(default_content="VALUE = 1\n")
    orch, store, outbox = _orch(tmp_path, agent, _FakeTestRunner())
    rec = orch.create(
        goal="handoff", scope=["src/fixme.py"], acceptance_criteria=["VALUE==1"],
        target_worktree=repo,
        base_commit=_head(repo),
    )
    tid = rec["task_id"]
    orch.validate(tid); orch.plan(tid); orch.mark_ready(tid)
    orch.run(tid)
    orch.commit(tid, operator_authorized=True)

    events = [e["event_type"] for e in outbox.list_events()]
    assert "DEVELOPMENT_TASK_CREATED" in events
    assert "DEVELOPMENT_COMMIT_CREATED" in events
    assert "DEVELOPMENT_TASK_COMPLETED" in events


def test_knowledge_handoff_failed_and_approval_events(tmp_path):
    repo = _make_repo(tmp_path / "r")
    agent = MockDevelopmentAgent(default_content="VALUE = 0\n")
    orch, store, outbox = _orch(tmp_path, agent, _FakeTestRunner(), max_repair=1)
    rec = orch.create(
        goal="fails", scope=["src/fixme.py"], acceptance_criteria=["VALUE==1"],
        target_worktree=repo,
        base_commit=_head(repo),
    )
    tid = rec["task_id"]
    orch.validate(tid); orch.plan(tid); orch.mark_ready(tid)
    orch.run(tid)
    assert "DEVELOPMENT_TASK_FAILED" in [e["event_type"] for e in outbox.list_events()]

    # Real-agent task routes to APPROVAL_REQUIRED.
    rec2 = orch.create(
        goal="real", scope=["src/fixme.py"], acceptance_criteria=["x"],
        target_worktree=repo, execution_mode=ds.DEV_MODE_OPENCODE_AGENT,
    )
    tid2 = rec2["task_id"]
    orch.validate(tid2); orch.plan(tid2); orch.mark_ready(tid2)
    assert "DEVELOPMENT_APPROVAL_REQUIRED" in [e["event_type"] for e in outbox.list_events()]


def test_bc_ingestion_accepts_development_events(tmp_path):
    from backend.development_command.bc_ingestion_adapter import ingest_delivered_to_test_store

    repo = _make_repo(tmp_path / "r")
    agent = MockDevelopmentAgent(default_content="VALUE = 1\n")
    orch, store, outbox = _orch(tmp_path, agent, _FakeTestRunner())
    rec = orch.create(
        goal="bc", scope=["src/fixme.py"], acceptance_criteria=["VALUE==1"],
        target_worktree=repo, base_commit=_head(repo),
    )
    tid = rec["task_id"]
    orch.validate(tid); orch.plan(tid); orch.mark_ready(tid)
    orch.run(tid)
    orch.commit(tid, operator_authorized=True)

    for e in outbox.list_events():
        outbox.mark_status(e["event_id"], "DELIVERED")
    result = ingest_delivered_to_test_store(outbox.list_events(), tmp_path / "bc_test.sqlite3")
    assert result["inserted"] >= 3
    assert result["production_store_untouched"] is True
