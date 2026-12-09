"""Result collection, secret redaction, and error classification.

Successful exit is separated from task acceptance. A non-zero exit code is
classified into a bounded set so retry/recovery policies can be applied
correctly (e.g. HTTP 402 => INSUFFICIENT_BALANCE => stop retrying).

DC-03 adds agent-aware collection: token usage, cost estimate (kept distinct
from any actual billed amount), execution mode, and a bounded acceptance
verdict (PASS/PARTIAL/FAIL/BLOCKED/UNKNOWN). A raw PASS from the agent's own
text is never promoted to a system PASS — acceptance requires exit code,
expected artifact presence, and independent verification.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional

from backend.development_command import task_types as tt

STDOUT_SUMMARY_MAX = 64 * 1024
STDERR_SUMMARY_MAX = 64 * 1024
RESULT_MAX = 256 * 1024

_SECRET_PATTERNS = [
    re.compile(r"(sk-[A-Za-z0-9_\-]{16,})", re.IGNORECASE),
    re.compile(r"(Bearer\s+[A-Za-z0-9._\-]{16,})", re.IGNORECASE),
    re.compile(r"(AKIA[0-9A-Z]{16})"),
    re.compile(r"(ghp_[A-Za-z0-9]{20,})"),
    re.compile(r"(AIza[0-9A-Za-z_\-]{20,})"),
    re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----)"),
]
_REDACT = "[REDACTED]"


def redact(text: Optional[str]) -> Optional[str]:
    if not text:
        return text
    for pat in _SECRET_PATTERNS:
        text = pat.sub(_REDACT, text)
    return text


def summarize(text: Optional[str], limit: int) -> str:
    if not text:
        return ""
    text = redact(text)
    if len(text) > limit:
        return text[:limit] + "\n…[truncated]"
    return text


def classify_error(exit_code, stderr: str, timed_out: bool):
    if timed_out:
        return tt.ERROR_TIMEOUT
    if exit_code is None:
        return tt.ERROR_UNKNOWN
    if exit_code == 0:
        return None
    if exit_code < 0:
        return tt.ERROR_PROCESS_CRASH
    hay = stderr.lower() if stderr else ""
    if ("402" in hay) or ("insufficient" in hay and "balance" in hay) or ("payment required" in hay):
        return tt.ERROR_INSUFFICIENT_BALANCE
    if ("401" in hay) or ("403" in hay) or ("authentication" in hay) or ("unauthorized" in hay):
        return tt.ERROR_AUTHENTICATION
    if ("429" in hay) or ("rate limit" in hay) or ("too many requests" in hay):
        return tt.ERROR_RATE_LIMIT
    if ("out of memory" in hay) or ("memoryerror" in hay) or ("cannot allocate" in hay):
        return tt.ERROR_RESOURCE_LIMIT
    return tt.ERROR_AGENT


def build_result_status(exit_code, error_class) -> str:
    if error_class is None and exit_code == 0:
        return tt.RESULT_EXECUTION_SUCCESS
    if error_class is None:
        return tt.RESULT_TASK_ACCEPTANCE_UNKNOWN
    return tt.RESULT_TASK_ACCEPTANCE_FAIL


def parse_opencode_json_usage(stdout: str) -> Dict[str, Any]:
    """Best-effort extraction of token usage / cost from ``opencode run --format json``.

    Only returns what the CLI actually emitted; estimates and actuals are kept
    separate so we never fabricate a billed amount.
    """
    result: Dict[str, Any] = {
        "tokens_input": None,
        "tokens_output": None,
        "tokens_total": None,
        "cost_estimate": None,
        "cost_estimate_source": None,
    }
    if not stdout:
        return result
    try:
        data = json.loads(stdout)
    except Exception:
        # JSON Lines: inspect each line for a summary/usage object.
        candidates = []
        for line in stdout.splitlines():
            line = line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                candidates.append(json.loads(line))
            except Exception:
                continue
        data = None
        for c in candidates:
            if isinstance(c, dict) and (
                "usage" in c or "tokens" in c or "cost" in c or "summary" in c
            ):
                data = c
                break
    if isinstance(data, dict):
        summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        result["tokens_input"] = usage.get("input") or summary.get("tokens_input")
        result["tokens_output"] = usage.get("output") or summary.get("tokens_output")
        result["tokens_total"] = usage.get("total") or summary.get("tokens_total")
        cost = data.get("cost") or summary.get("cost") or summary.get("costUSD")
        if cost is not None:
            result["cost_estimate"] = cost
            result["cost_estimate_source"] = "CLI_REPORTED"
    return result


def compute_acceptance(
    exit_code,
    error_class,
    execution_mode: str,
    expected_artifact_present: Optional[bool] = None,
    independent_verification: Optional[bool] = None,
) -> str:
    """Map execution outcome to a bounded acceptance verdict.

    An exit code of 0 alone is NOT a PASS: for agent tasks we also require
    independent verification (or at least an expected artifact) before a PASS.
    """
    if error_class is not None or exit_code != 0:
        if error_class == tt.ERROR_RESOURCE_LIMIT:
            return tt.ACCEPTANCE_BLOCKED
        return tt.ACCEPTANCE_FAIL
    if execution_mode == tt.MODE_OPENCODE_AGENT:
        if independent_verification is True:
            return tt.ACCEPTANCE_PASS
        if expected_artifact_present is True:
            return tt.ACCEPTANCE_PARTIAL
        if independent_verification is False:
            return tt.ACCEPTANCE_FAIL
        return tt.ACCEPTANCE_UNKNOWN
    # Direct read-only: exit 0 with clean output is an execution success.
    return tt.ACCEPTANCE_PASS


class CollectedResult:
    def __init__(
        self,
        exit_code,
        stdout: str,
        stderr: str,
        timed_out: bool,
        commit_hash=None,
        token_usage: Optional[Dict[str, Any]] = None,
        cost_estimate: Optional[float] = None,
        execution_mode: Optional[str] = None,
    ):
        self.exit_code = exit_code
        self.stdout = stdout or ""
        self.stderr = stderr or ""
        self.timed_out = timed_out
        self.commit_hash = commit_hash
        self.execution_mode = execution_mode or tt.MODE_DIRECT_READONLY
        self.error_class = classify_error(exit_code, self.stderr, timed_out)
        self.result_status = build_result_status(self.exit_code, self.error_class)

        usage = token_usage if token_usage is not None else parse_opencode_json_usage(self.stdout)
        self.token_usage = usage
        self.cost_estimate = cost_estimate if cost_estimate is not None else usage.get("cost_estimate")

    @property
    def succeeded(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and self.error_class is None

    def acceptance(self, expected_artifact_present=None, independent_verification=None) -> str:
        return compute_acceptance(
            self.exit_code,
            self.error_class,
            self.execution_mode,
            expected_artifact_present,
            independent_verification,
        )

    def payload(self) -> Dict[str, object]:
        return {
            "exit_code": self.exit_code,
            "stdout_summary": summarize(self.stdout, STDOUT_SUMMARY_MAX),
            "stderr_summary": summarize(self.stderr, STDERR_SUMMARY_MAX),
            "result": summarize(self.stdout, RESULT_MAX) or summarize(self.stderr, RESULT_MAX),
            "error_class": self.error_class,
            "result_status": self.result_status,
            "acceptance_status": self.acceptance(),
            "execution_mode": self.execution_mode,
            "token_usage": self.token_usage,
            "cost_estimate": self.cost_estimate,
            "commit_hash": self.commit_hash,
        }
