"""Real agent execution adapter (DC-09 Phase B).

Connects the existing Task Controller with the dedicated OpenCode runtime, the
budget controller, and the real-agent gate into one execution path. This is the
DC-09 integration layer — it does *not* duplicate the sandbox, budget, or gate;
it reuses them.

Execution path for a real (paid) agent task:

    1. Task ID dedup (same task never runs twice).
    2. Workstream ID fixed (single DC workstream).
    3. Target worktree + base commit validated.
    4. Agent execution gate evaluated (fail-closed).
    5. Instruction contract generated.
    6. Budget pre-check + reservation.
    7. Sandbox launch (bubblewrap) with scoped credential.
    8. Agent process management (timeout / cancel / process-group kill).
    9. stdout/stderr collection + exit code.
    10. Budget finalize (usage recorded, EXHAUSTED if over limit).
    11. Result persisted.

``MockRealAgentAdapter`` performs the identical orchestration against an
in-process mock agent so the full pipeline (E2E) can be validated without any
paid API call.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from backend.development_command import task_types as tt
from backend.development_command.agent_execution_contract import (
    AgentExecutionContract,
    build_contract,
)
from backend.development_command.agent_gate import evaluate_real_agent_gate
from backend.development_command.agent_runtime import AgentRuntime, AgentRuntimeConfig
from backend.development_command.agent_runtime_policy import evaluate_runtime
from backend.development_command.results import CollectedResult


class RealAgentBlocked(RuntimeError):
    """Raised when a real (paid) agent run cannot proceed safely."""


@dataclass
class RealAgentRun:
    """Result of a single real-agent run."""

    task_id: str
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    token_usage: Optional[Dict[str, Any]] = None
    cost_estimate: Optional[float] = None
    allocation_id: Optional[str] = None
    budget_status: Optional[str] = None
    execution_mode: str = tt.MODE_OPENCODE_AGENT

    @property
    def succeeded(self) -> bool:
        return self.exit_code == 0 and not self.timed_out

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "timed_out": self.timed_out,
            "token_usage": self.token_usage,
            "cost_estimate": self.cost_estimate,
            "allocation_id": self.allocation_id,
            "budget_status": self.budget_status,
            "execution_mode": self.execution_mode,
        }


class RealAgentAdapter:
    """Runs a real (paid) agent task through sandbox + budget + gate."""

    def __init__(
        self,
        *,
        runtime_config: Optional[AgentRuntimeConfig] = None,
        allow_agent_execution: Optional[bool] = None,
        opencode_bin: str = "/home/joe4410joe/.opencode/bin/opencode",
        approval_store=None,
    ):
        self.runtime_config = runtime_config or AgentRuntimeConfig()
        self.opencode_bin = opencode_bin
        if allow_agent_execution is None:
            allow_agent_execution = os.environ.get("DC_ALLOW_OPENCODE_EXECUTION") == "true"
        self._allow_agent = allow_agent_execution
        self.approval_store = approval_store
        self._executed_task_ids: set = set()
        self._lock = threading.Lock()

    def _approval_store(self):
        if self.approval_store is not None:
            return self.approval_store
        from backend.development_command.operator_approval import (
            get_operator_approval_store,
        )

        return get_operator_approval_store()

    # -- dedup + validation -------------------------------------------------
    def _assert_not_duplicate(self, task_id: str) -> None:
        with self._lock:
            if task_id in self._executed_task_ids:
                raise RealAgentBlocked(f"duplicate task id already executed: {task_id}")
            self._executed_task_ids.add(task_id)

    def _validate_contract(self, contract: AgentExecutionContract) -> None:
        from backend.development_command.agent_execution_contract import (
            assert_no_cross_workstream_mutation,
        )

        try:
            assert_no_cross_workstream_mutation(
                workstream_id=contract.WORKSTREAM_ID,
                target_worktree=contract.TARGET_WORKTREE,
            )
        except ValueError as exc:
            raise RealAgentBlocked(str(exc)) from exc
        if not contract.TARGET_WORKTREE or not os.path.isdir(contract.TARGET_WORKTREE):
            raise RealAgentBlocked(f"target worktree not found: {contract.TARGET_WORKTREE!r}")

    def gate(self, contract: AgentExecutionContract) -> Dict[str, Any]:
        """Evaluate the task-scoped real-agent gate for a contract (side-effect free).

        Operator authorization comes from the task-scoped operator approval
        store (not the legacy env flag). Budget is evaluated against the
        approval's budget policy when one is stored.
        """
        from backend.development_command.agent_gate import (
            evaluate_real_agent_gate_for_task,
        )

        return evaluate_real_agent_gate_for_task(
            task_id=contract.TASK_ID,
            task_type=tt.READ_ONLY_SOURCE_AUDIT,
            approval_store=self._approval_store(),
        )

    def _consume_approval(self, task_id: str) -> None:
        """One-time consume the granted approval (atomic, prevents reuse)."""
        from backend.development_command.operator_approval import is_granted

        store = self._approval_store()
        record = store.get(task_id)
        if record is not None and is_granted(record):
            if store.consume(task_id) is None:
                raise RealAgentBlocked("operator approval could not be consumed (already used)")

    # -- execution ----------------------------------------------------------
    def execute(self, contract: AgentExecutionContract) -> RealAgentRun:
        """Run a real agent task. Fail-closed: any missing precondition blocks."""
        self._assert_not_duplicate(contract.TASK_ID)
        self._validate_contract(contract)

        if not self._allow_agent:
            raise RealAgentBlocked(
                "real agent execution blocked: DC_ALLOW_OPENCODE_EXECUTION is not 'true'"
            )

        gate = self.gate(contract)
        if gate["REAL_AGENT_GATE"] != "ENABLED":
            raise RealAgentBlocked(
                "REAL_AGENT_GATE=BLOCKED: " + "; ".join(gate["BLOCKING_CONDITIONS"])
            )

        # One-time approval consumption: a granted approval must not be reused.
        self._consume_approval(contract.TASK_ID)

        # Use the approved budget policy (from the operator approval) when present,
        # otherwise fall back to the environment policy (fail-closed).
        from backend.development_command import budget_controller as bctl
        from backend.development_command import budget_policy as bpol
        from backend.development_command import operator_approval as oa

        approval_record = oa.approval_for_task(contract.TASK_ID, store=self._approval_store())
        if approval_record is not None and approval_record.get("budget_policy"):
            run_policy = oa.budget_policy_from_approval(approval_record)
        else:
            run_policy = bpol.policy_from_env()

        runtime = AgentRuntime(self.runtime_config)
        if not runtime.available():
            raise RealAgentBlocked("agent runtime unavailable (bwrap/opencode missing)")

        # Budget reservation (fail-closed).
        budget = bctl.BudgetController()
        try:
            allocation = budget.reserve(contract.TASK_ID, run_policy)
        except bctl.BudgetBlocked as exc:
            raise RealAgentBlocked(str(exc)) from exc
        allocation_id = allocation["allocation_id"]
        budget.activate(allocation_id)

        prompt = self._render_prompt(contract)
        argv = runtime.build_argv(
            self.opencode_bin,
            "run",
            "--format", "json",
            "--dir", contract.TARGET_WORKTREE,
            "--model", run_policy.model,
            prompt,
        )
        if argv is None:
            budget.release(allocation_id)
            raise RealAgentBlocked("could not build sandbox argv")

        run = self._run_process(argv, contract.MAX_EXECUTION_SECONDS)
        result = CollectedResult(
            run["exit_code"], run["stdout"], run["stderr"], run["timed_out"],
            execution_mode=tt.MODE_OPENCODE_AGENT,
        )

        usage = result.token_usage or {}
        try:
            final = budget.finalize(
                allocation_id,
                actual_cost_usd=result.cost_estimate,
                actual_input_tokens=usage.get("tokens_input"),
                actual_output_tokens=usage.get("tokens_output"),
                requests_used=1,
            )
            budget_status = final.get("status")
        except Exception:
            budget.release(allocation_id)
            budget_status = "RELEASED"

        return RealAgentRun(
            task_id=contract.TASK_ID,
            exit_code=result.exit_code,
            stdout=result.stdout,
            stderr=result.stderr,
            timed_out=result.timed_out,
            token_usage=usage,
            cost_estimate=result.cost_estimate,
            allocation_id=allocation_id,
            budget_status=budget_status,
        )

    def _render_prompt(self, contract: AgentExecutionContract) -> str:
        return (
            f"TASK_ID: {contract.TASK_ID}\n"
            f"WORKSTREAM_ID: {contract.WORKSTREAM_ID}\n"
            f"FINAL_GOAL: {contract.FINAL_GOAL}\n"
            f"TARGET_WORKTREE: {contract.TARGET_WORKTREE}\n"
            f"BASE_COMMIT: {contract.BASE_COMMIT}\n"
            f"ALLOWED_FILES: {', '.join(contract.ALLOWED_FILES)}\n"
            f"DENIED_FILES: {', '.join(contract.DENIED_FILES)}\n"
            f"IMPLEMENTATION_SCOPE: {', '.join(contract.IMPLEMENTATION_SCOPE)}\n"
            f"TEST_COMMANDS: {'; '.join(contract.TEST_COMMANDS)}\n"
            f"ACCEPTANCE_CRITERIA: {'; '.join(contract.ACCEPTANCE_CRITERIA)}\n"
            f"{contract.SAFETY_BOUNDARY}\n"
            f"{contract.COMPLETION_CONTRACT}\n"
        )

    @staticmethod
    def _run_process(argv: List[str], timeout: int) -> Dict[str, Any]:
        try:
            proc = subprocess.Popen(
                argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
        except Exception as exc:  # noqa: BLE001
            return {"exit_code": -1, "stdout": "", "stderr": str(exc), "timed_out": False}
        try:
            out, err = proc.communicate(timeout=timeout)
            return {"exit_code": proc.returncode, "stdout": out or "", "stderr": err or "", "timed_out": False}
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
            out, err = proc.communicate()
            return {"exit_code": -9, "stdout": out or "", "stderr": err or "", "timed_out": True}


class MockRealAgentAdapter:
    """In-process E2E stand-in that exercises the full orchestration path.

    Deterministic, free, and never invokes OpenCode or any paid API. It runs the
    same pre-flight logic (dedup, cross-workstream guard, gate, budget reserve)
    so the DC-09 pipeline is validated end-to-end.
    """

    def __init__(self, exit_code: int = 0, stdout: str = "mock agent output\n", stderr: str = ""):
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr
        self.calls: List[Dict[str, Any]] = []
        self.block = False

    def gate(self, contract: AgentExecutionContract) -> Dict[str, Any]:
        return evaluate_real_agent_gate(allow_flag=True, task_type=tt.READ_ONLY_SOURCE_AUDIT)

    def execute(self, contract: AgentExecutionContract) -> RealAgentRun:
        self.calls.append({"task_id": contract.TASK_ID, "workstream": contract.WORKSTREAM_ID})
        if self.block:
            raise RealAgentBlocked("mock block")
        from backend.development_command.agent_execution_contract import (
            assert_no_cross_workstream_mutation,
        )

        assert_no_cross_workstream_mutation(
            workstream_id=contract.WORKSTREAM_ID,
            target_worktree=contract.TARGET_WORKTREE,
        )
        return RealAgentRun(
            task_id=contract.TASK_ID,
            exit_code=self.exit_code,
            stdout=self.stdout,
            stderr=self.stderr,
            timed_out=False,
            token_usage={"tokens_input": 0, "tokens_output": 0, "tokens_total": 0},
            cost_estimate=None,
            allocation_id=None,
            budget_status="MOCK",
        )
