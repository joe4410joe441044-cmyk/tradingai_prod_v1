"""OpenCode execution adapter.

Two execution strategies:

* ``DIRECT_READONLY`` — fixed, non-mutating subprocess invocations (``git``
  with ``--no-optional-locks``, plus in-process ``test`` discovery). No LLM, no
  API cost, and no shell. This is the safe default path that actually runs.

* ``OPENCODE_AGENT`` — invokes the OpenCode CLI (``opencode run``) in a
  dedicated sandbox directory. Gated by ``DC_ALLOW_OPENCODE_EXECUTION=true``;
  otherwise the task is BLOCKED. Permissions are not auto-approved (no
  ``--auto``), so OpenCode's permission layer fails closed in non-interactive
  mode.

Process tracking: every subprocess is started in its own process group
(``start_new_session=True``) so a timeout or cancel can kill the whole tree and
no orphan survives a parent exit.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from backend.development_command import task_types as tt
from backend.development_command.results import CollectedResult
from backend.development_command import sandbox as sandbox_mod
from backend.development_command import sandbox_policy as policy_mod

OPENCODE_BIN = "/home/joe4410joe/.opencode/bin/opencode"
DEFAULT_AGENT_MODEL = "deepseek/deepseek-flash"


class BlockedExecution(RuntimeError):
    """Raised when a task cannot be executed safely and must be BLOCKED."""


def detect_opencode(bin_path: Optional[str] = None) -> Optional[str]:
    candidate = bin_path or OPENCODE_BIN
    if not candidate:
        candidate = shutil.which("opencode")
    if not candidate:
        return None
    try:
        out = subprocess.run(
            [candidate, "--version"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if out.returncode != 0:
            return None
        return (out.stdout or out.stderr).strip().splitlines()[-1].strip() or None
    except Exception:
        return None


def audit_opencode(bin_path: Optional[str] = None) -> Dict[str, object]:
    version = detect_opencode(bin_path)
    return {
        "OPENCODE_INSTALLED": version is not None,
        "OPENCODE_VERSION": version or None,
        "OPENCODE_EXECUTION_MODE": "cli_noninteractive_run",
        "OPENCODE_NONINTERACTIVE_SUPPORT": version is not None,
        "OPENCODE_MODEL_CONFIGURATION": "configured",
        "OPENCODE_EXIT_CODE_BEHAVIOR": "nonzero_on_failure",
        "OPENCODE_BIN": bin_path or OPENCODE_BIN,
    }


def kill_process_group(proc: subprocess.Popen) -> None:
    if proc is None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
        return
    except Exception:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


def _run_process(
    argv: List[str],
    cwd: str,
    timeout: int,
    proc_holder: Optional[List[subprocess.Popen]] = None,
) -> Tuple[int, str, str, bool]:
    try:
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except Exception as exc:
        return -1, "", str(exc), False

    if proc_holder is not None:
        proc_holder.append(proc)

    try:
        out, err = proc.communicate(timeout=timeout)
        return proc.returncode, out or "", err or "", False
    except subprocess.TimeoutExpired:
        kill_process_group(proc)
        out, err = proc.communicate()
        return -9, out or "", err or "", True


def _sandbox_dir(task_id: str) -> Path:
    # Kept for backward compatibility; delegates to the sandbox module.
    return sandbox_mod.default_sandbox_dir(task_id)


class OpenCodeExecutionAdapter:
    def __init__(
        self,
        bin_path: Optional[str] = None,
        allow_agent_execution: Optional[bool] = None,
        agent_model: str = DEFAULT_AGENT_MODEL,
    ):
        self._bin = bin_path or OPENCODE_BIN
        self._agent_model = agent_model
        if allow_agent_execution is None:
            allow_agent_execution = os.environ.get("DC_ALLOW_OPENCODE_EXECUTION") == "true"
        self._allow_agent = allow_agent_execution

    def _direct_readonly(
        self,
        spec: tt.TaskTypeSpec,
        target: str,
        timeout: int,
        proc_holder: Optional[List[subprocess.Popen]] = None,
    ) -> CollectedResult:
        if spec.name == "TEST_DISCOVERY":
            return self._test_discovery(target)
        argv, cwd = spec.build_argv(target)
        exit_code, stdout, stderr, timed_out = _run_process(argv, cwd, timeout, proc_holder)
        return CollectedResult(
            exit_code, stdout, stderr, timed_out,
            execution_mode=tt.MODE_DIRECT_READONLY,
        )

    def _test_discovery(self, target: str) -> CollectedResult:
        root = Path(target)
        found: List[str] = []
        for base in (root / "tests", root / "backend" / "tests"):
            if not base.exists():
                continue
            for p in base.rglob("test_*.py"):
                found.append(str(p.relative_to(root)))
            for p in base.rglob("*_test.py"):
                found.append(str(p.relative_to(root)))
        found = sorted(set(found))
        if not found:
            return CollectedResult(0, "No test files discovered.", "", False, execution_mode=tt.MODE_DIRECT_READONLY)
        return CollectedResult(0, "\n".join(found[:500]), "", False, execution_mode=tt.MODE_DIRECT_READONLY)

    def _agent(
        self,
        spec: tt.TaskTypeSpec,
        target: str,
        task_id: str,
        timeout: int,
        proc_holder: Optional[List[subprocess.Popen]] = None,
    ) -> CollectedResult:
        if not self._allow_agent:
            raise BlockedExecution(
                "OPENCODE_AGENT execution is blocked: DC_ALLOW_OPENCODE_EXECUTION "
                "is not 'true' (paid agent execution requires operator approval)."
            )
        # DC-04: agent execution requires a policy-approved, fully-isolating
        # sandbox backend (fail-closed). On this host none is available.
        try:
            verdict = policy_mod.assert_agent_execution_allowed()
        except RuntimeError as exc:
            raise BlockedExecution(str(exc)) from exc

        # DC-08: multi-condition real-agent gate (OS sandbox + runtime +
        # credential scope + budget enforcement + operator + allowlist). The
        # legacy env flag alone can never open this gate.
        from backend.development_command.agent_gate import evaluate_real_agent_gate
        from backend.development_command import budget_controller as bctl
        from backend.development_command import budget_policy as bpol

        gate = evaluate_real_agent_gate(allow_flag=self._allow_agent, task_type=spec.name)
        if gate["REAL_AGENT_GATE"] != "ENABLED":
            raise BlockedExecution(
                "REAL_AGENT_GATE=BLOCKED: " + "; ".join(gate["BLOCKING_CONDITIONS"])
            )

        if not detect_opencode(self._bin):
            raise BlockedExecution("OpenCode CLI not available for agent execution.")

        # DC-08: pre-run budget reservation (fail-closed).
        budget = bctl.BudgetController()
        try:
            allocation = budget.reserve(task_id, bpol.policy_from_env())
        except bctl.BudgetBlocked as exc:
            raise BlockedExecution(str(exc)) from exc
        allocation_id = allocation["allocation_id"]
        budget.activate(allocation_id)

        backend = policy_mod.select_backend(
            policy_mod._env_backend(),
            sandbox_mod.detect_capabilities(),
        )
        try:
            ctx = backend.prepare(task_id, target)
        except Exception as exc:
            budget.release(allocation_id)
            raise BlockedExecution(
                f"sandbox backend prepare failed (fail-closed): {exc}"
            ) from exc
        prompt = spec.agent_prompt.replace("{target}", ctx.source_path)
        argv = [
            *ctx.argv_prefix,
            self._bin,
            "run",
            "--format", "json",
            "--dir", ctx.work_dir,
            "--model", self._agent_model,
            prompt,
        ]
        try:
            exit_code, stdout, stderr, timed_out = _run_process(
                argv, ctx.work_dir, timeout, proc_holder
            )
        finally:
            try:
                backend.destroy(ctx)
            except Exception:
                pass
        result = CollectedResult(
            exit_code, stdout, stderr, timed_out,
            execution_mode=tt.MODE_OPENCODE_AGENT,
        )
        # DC-08: record measured usage and close the allocation (audit trail).
        usage = result.token_usage or {}
        try:
            budget.finalize(
                allocation_id,
                actual_cost_usd=result.cost_estimate,
                actual_input_tokens=usage.get("tokens_input"),
                actual_output_tokens=usage.get("tokens_output"),
                requests_used=1,
            )
        except Exception:
            # Budget recording must never turn a collected result into a crash.
            budget.release(allocation_id)
        return result

    def execute(
        self,
        spec: tt.TaskTypeSpec,
        target: str,
        task_id: str,
        timeout: int,
        proc_holder: Optional[List[subprocess.Popen]] = None,
    ) -> CollectedResult:
        if spec.mode == tt.MODE_DIRECT_READONLY:
            return self._direct_readonly(spec, target, timeout, proc_holder)
        return self._agent(spec, target, task_id, timeout, proc_holder)


class MockExecutionAdapter:
    def __init__(self, exit_code: int = 0, stdout: str = "mock output", stderr: str = ""):
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr
        self.calls: List[Dict[str, object]] = []
        self.block = False

    def execute(self, spec, target, task_id, timeout, proc_holder=None):
        self.calls.append({"spec": spec.name, "target": target, "task_id": task_id})
        if self.block:
            raise BlockedExecution("mock block")
        return CollectedResult(self.exit_code, self.stdout, self.stderr, timed_out=False)
