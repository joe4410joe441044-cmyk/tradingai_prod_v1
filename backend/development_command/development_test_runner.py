"""Test runner for development tasks (DC-06 Phase E1).

Only an allowlisted set of test commands may run — arbitrary shell strings are
rejected. Each command is a fixed argv (no shell). Results record exit code,
duration, pass/fail counts (parsed from pytest/`node --test` output where
possible), and bounded evidence. Read-only with respect to the DC source tree;
it only *executes* the allowed test command.
"""

from __future__ import annotations

import re
import subprocess
import time
from typing import Any, Dict, List, Optional

from backend.development_command.results import redact, summarize

EVIDENCE_MAX = 32 * 1024

# Allowlisted test commands. Each is a fixed argv list (shell=False). The token
# {repo} is substituted with the target repo path.
ALLOWED_TEST_COMMANDS: Dict[str, List[str]] = {
    "pytest-dc": ["python3", "-m", "pytest", "tests/test_development_command*.py", "-q"],
    "pytest-all": ["python3", "-m", "pytest", "tests/", "-q"],
    "node-test-supervisor": ["node", "--test", "src/pages/SupervisorPage.test.js"],
}

_PYTEST_SUMMARY = re.compile(r"(\d+)\s+passed.*?(\d+)\s+failed", re.IGNORECASE)
_NODE_SUMMARY = re.compile(r"#\s+pass\s+(\d+)\s*\n#\s+fail\s+(\d+)")


def allowed_command_names() -> List[str]:
    return sorted(ALLOWED_TEST_COMMANDS)


def build_argv(command_name: str, repo: str, cwd: Optional[str] = None) -> List[str]:
    """Resolve an allowlisted command to argv, substituting {repo} and cwd."""
    if command_name not in ALLOWED_TEST_COMMANDS:
        raise ValueError(f"Test command not allowed: {command_name!r}")
    base = list(ALLOWED_TEST_COMMANDS[command_name])
    run_cwd = cwd or repo
    return [part.replace("{repo}", repo) for part in base], run_cwd


def _parse_counts(command_name: str, stdout: str, stderr: str) -> Dict[str, Any]:
    combined = f"{stdout}\n{stderr}"
    counts: Dict[str, Any] = {"pass_count": None, "fail_count": None}
    if command_name.startswith("pytest"):
        m = _PYTEST_SUMMARY.search(combined)
        if m:
            counts["pass_count"] = int(m.group(1))
            counts["fail_count"] = int(m.group(2))
    elif command_name.startswith("node"):
        m = _NODE_SUMMARY.search(combined)
        if m:
            counts["pass_count"] = int(m.group(1))
            counts["fail_count"] = int(m.group(2))
    return counts


class TestResult:
    __test__ = False  # not a pytest test class

    def __init__(self, command: str, exit_code: int, duration_ms: int, counts: Dict[str, Any], evidence: str, timed_out: bool = False):
        self.command = command
        self.exit_code = exit_code
        self.duration_ms = duration_ms
        self.counts = counts
        self.evidence = evidence
        self.timed_out = timed_out

    @property
    def passed(self) -> bool:
        return self.exit_code == 0 and not self.timed_out

    def to_dict(self) -> Dict[str, Any]:
        return {
            "TEST_COMMAND": self.command,
            "EXIT_CODE": self.exit_code,
            "DURATION_MS": self.duration_ms,
            "PASS_COUNT": self.counts.get("pass_count"),
            "FAIL_COUNT": self.counts.get("fail_count"),
            "EVIDENCE": self.evidence,
            "TIMED_OUT": self.timed_out,
            "VERDICT": "PASS" if self.passed else "FAIL",
        }


class TestRunner:
    __test__ = False  # not a pytest test class

    def __init__(self, timeout_seconds: int = 300):
        self.timeout_seconds = timeout_seconds

    def run(self, command_name: str, repo: str, cwd: Optional[str] = None) -> TestResult:
        argv, run_cwd = build_argv(command_name, repo, cwd=cwd)
        start = time.monotonic()
        timed_out = False
        try:
            proc = subprocess.run(
                argv,
                cwd=run_cwd,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
            exit_code = proc.returncode
            stdout = proc.stdout or ""
            stderr = proc.stderr or ""
        except subprocess.TimeoutExpired as exc:
            exit_code = -9
            timed_out = True
            stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
            stderr = (exc.stderr or "") if isinstance(exc.stderr, str) else "TIMEOUT"
        duration_ms = int((time.monotonic() - start) * 1000)

        counts = _parse_counts(command_name, stdout, stderr)
        evidence = summarize(stdout, EVIDENCE_MAX) or summarize(stderr, EVIDENCE_MAX)
        return TestResult(command_name, exit_code, duration_ms, counts, evidence or "", timed_out)
