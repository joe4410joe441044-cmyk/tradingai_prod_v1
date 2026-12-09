from datetime import datetime, timezone
import json
from types import SimpleNamespace

import pytest

from backend.execution.hyro_mcp_http_transport import HyroMcpHttpError
from backend.prop_trading.hyro_bounded_trial_runner import BoundedTrialError
from scripts import cc_hyro_pretrade_structure_probe as probe_script


class FakeReport:
    def __init__(self, name):
        self.name = name

    def as_safe_dict(self):
        return {
            "tool": self.name,
            "classification": "STRUCTURED_CONTENT_OBJECT",
            "payloadObjectAvailable": True,
            "objectFieldTypes": [["positions", "array"]],
            "unknownFieldCount": 0,
            "arrays": [],
            "paginationKeys": [],
            "successKeys": [],
            "symbolBtcusdtPresent": "EMPTY",
        }


class FakeTransport:
    def __init__(
        self,
        *,
        public_id="trial-id",
        tools=("get_challenge",) + probe_script.PROBE_TOOLS,
        challenge=None,
        challenge_error=None,
        structure_error=None,
        result_format="STRUCTURED_AND_TEXT_EQUIVALENT",
    ):
        self.public_id = public_id
        self.tools = tools
        self.challenge = challenge
        self.challenge_error = challenge_error
        self.structure_error = structure_error
        self.result_format = result_format
        self.calls = []

    def initialize_and_list_tools(self):
        return SimpleNamespace(tools=[SimpleNamespace(name=name) for name in self.tools])

    def call_tool_object(self, name, arguments):
        self.calls.append({"method": "call_tool_object", "name": name, "arguments": arguments})
        if name != "get_challenge":
            raise AssertionError("unexpected call_tool_object")
        if self.challenge_error is not None:
            raise self.challenge_error
        payload = self.challenge if self.challenge is not None else {
            "publicId": self.public_id,
            "status": "active",
            "currentStage": {"type": "evaluation"},
        }
        return payload, self.result_format

    def call_tool_structure(self, name, arguments):
        self.calls.append({"method": "call_tool_structure", "name": name, "arguments": arguments})
        if self.structure_error == name:
            raise HyroMcpHttpError("HYRO_MCP_TOOL_REPORTED_ERROR")
        return FakeReport(name)

    def structure_calls(self):
        return [c for c in self.calls if c["method"] == "call_tool_structure"]


@pytest.mark.parametrize(
    "result_format",
    ["STRUCTURED_CONTENT", "CONTENT_TEXT_JSON_OBJECT", "STRUCTURED_AND_TEXT_EQUIVALENT"],
)
def test_probe_accepts_cli_formats_and_each_tool_called_once_value_free(result_format):
    transport = FakeTransport(result_format=result_format)
    state = probe_script.probe(transport, "trial-id")

    assert state["source"] == "HYRO_OFFICIAL_MCP_STRUCTURE_PROBE"
    assert state["outcome"] == "OK"
    assert state["target"] == {
        "identityVerified": True,
        "status": "active",
        "statusClass": "ACTIVE",
        "accountStateEligible": True,
        "stagePresent": True,
        "stageType": "evaluation",
    }
    assert state["challengeResultFormat"] == result_format
    assert tuple(state["tools"]) == probe_script.PROBE_TOOLS
    assert state["toolCallCount"] == probe_script.MAX_TOOL_CALLS == 4
    assert state["mutationCalls"] == 0
    assert state["orderCalls"] == 0
    assert state["orderAuthority"] == "BLOCKED"
    structure_calls = transport.structure_calls()
    assert [c["name"] for c in structure_calls] == list(probe_script.PROBE_TOOLS)
    assert all(
        c["arguments"] == probe_script._tool_arguments(c["name"], "trial-id")
        for c in structure_calls
    )
    instrument_call = next(c for c in structure_calls if c["name"] == "get_instruments")
    assert instrument_call["arguments"] == {
        "challengePublicId": "trial-id",
        "symbol": probe_script.STRUCTURE_SYMBOL,
    }
    assert "trial-id" not in json.dumps(state)
    assert "preview_order" not in json.dumps(state)


def test_probe_reports_non_active_without_blocking_read_diagnostics():
    transport = FakeTransport(
        challenge={
            "publicId": "trial-id",
            "status": "expired",
            "currentStage": {"type": "evaluation"},
        }
    )
    state = probe_script.probe(transport, "trial-id")

    assert state["target"]["identityVerified"] is True
    assert state["target"]["statusClass"] == "NON_ACTIVE"
    assert state["target"]["accountStateEligible"] is False
    assert state["orderAuthority"] == "BLOCKED"
    assert len(transport.structure_calls()) == len(probe_script.PROBE_TOOLS)


def test_probe_reports_unknown_status_state_distinctly():
    transport = FakeTransport(challenge={"publicId": "trial-id"})
    state = probe_script.probe(transport, "trial-id")

    assert state["target"]["status"] == "UNKNOWN"
    assert state["target"]["statusClass"] == "UNKNOWN"
    assert state["target"]["accountStateEligible"] is False
    assert state["target"]["stagePresent"] is False


def test_probe_rejects_identity_mismatch_before_reading_tools():
    transport = FakeTransport(public_id="different-id")
    with pytest.raises(BoundedTrialError, match="HYRO_STRUCTURE_PROBE_IDENTITY_MISMATCH"):
        probe_script.probe(transport, "trial-id")
    assert transport.structure_calls() == []


def test_probe_rejects_missing_advertised_tool():
    transport = FakeTransport(tools=("get_challenge", "list_positions"))
    with pytest.raises(BoundedTrialError, match="HYRO_STRUCTURE_PROBE_TOOL_MISSING"):
        probe_script.probe(transport, "trial-id")
    assert transport.calls == []


def test_probe_distinguishes_format_unknown_from_tool_error_and_unavailable():
    with pytest.raises(BoundedTrialError, match="HYRO_STRUCTURE_PROBE_CHALLENGE_INVALID"):
        probe_script.probe(
            FakeTransport(challenge=["not", "an", "object"]), "trial-id"
        )

    with pytest.raises(BoundedTrialError, match="HYRO_STRUCTURE_PROBE_CHALLENGE_TOOL_ERROR"):
        probe_script.probe(
            FakeTransport(challenge_error=HyroMcpHttpError("HYRO_MCP_TOOL_REPORTED_ERROR")),
            "trial-id",
        )

    with pytest.raises(BoundedTrialError, match="HYRO_STRUCTURE_PROBE_CHALLENGE_UNAVAILABLE"):
        probe_script.probe(
            FakeTransport(challenge_error=HyroMcpHttpError("HYRO_MCP_TRANSPORT_TIMEOUT")),
            "trial-id",
        )


def test_probe_read_tool_error_is_stage_tagged_and_not_retried():
    transport = FakeTransport(structure_error="list_positions")
    with pytest.raises(BoundedTrialError) as captured:
        probe_script.probe(transport, "trial-id")

    error = captured.value
    assert error.safe_code == "HYRO_STRUCTURE_PROBE_TOOL_ERROR"
    assert error.stage == "readTools"
    assert error.tool == "list_positions"
    assert [c["name"] for c in transport.structure_calls()] == ["list_positions"]


def test_probe_tool_error_preserves_completed_structure_and_safe_code():
    transport = FakeTransport(structure_error="get_instruments")
    with pytest.raises(BoundedTrialError) as captured:
        probe_script.probe(transport, "trial-id")

    error = captured.value
    assert error.safe_code == "HYRO_STRUCTURE_PROBE_TOOL_ERROR"
    assert error.stage == "readTools"
    assert error.tool == "get_instruments"
    assert [c["name"] for c in transport.structure_calls()] == [
        "list_positions", "list_open_orders", "get_instruments",
    ]

    state = probe_script.failure_state(error)
    assert state["outcome"] == "FAILED_SAFE"
    assert state["failedTool"] == "get_instruments"
    assert state["identityVerified"] is True
    assert state["completedTools"] == ["list_positions", "list_open_orders"]
    assert set(state["partialTools"]) == {"list_positions", "list_open_orders"}
    assert state["toolCalls"] == "get_challenge,list_positions,list_open_orders"
    assert state["toolCallCount"] == 3
    assert state["failureDetail"]["toolSafeCode"] == "HYRO_MCP_TOOL_REPORTED_ERROR"
    assert "trial-id" not in json.dumps(state)
    assert "preview_order" not in json.dumps(state)


def test_failure_state_is_value_free_and_stage_visible():
    error = probe_script._ProbeFailure(
        "HYRO_STRUCTURE_PROBE_IDENTITY_MISMATCH", "challenge"
    )
    state = probe_script.failure_state(error)

    assert state["outcome"] == "FAILED_SAFE"
    assert state["failureCode"] == "HYRO_STRUCTURE_PROBE_IDENTITY_MISMATCH"
    assert state["failureStage"] == "challenge"
    assert state["failedTool"] == "NONE"
    assert state["identityVerified"] is False
    assert state["accountStateEligible"] is False
    assert state["orderAuthority"] == "BLOCKED"
    assert state["mutationCalls"] == 0
    assert state["orderCalls"] == 0
    assert "trial-id" not in json.dumps(state)


def test_write_probe_state_is_owner_only_and_value_free(tmp_path, monkeypatch):
    monkeypatch.setattr(probe_script, "REPO_ROOT", tmp_path)
    state = {
        "source": "HYRO_OFFICIAL_MCP_STRUCTURE_PROBE",
        "observedAt": datetime.now(timezone.utc).isoformat(),
        "target": {
            "identityVerified": True,
            "status": "active",
            "statusClass": "ACTIVE",
            "accountStateEligible": True,
            "stagePresent": True,
            "stageType": "evaluation",
        },
        "tools": {},
        "toolCalls": "get_challenge",
        "toolCallCount": 1,
        "mutationCalls": 0,
        "orderCalls": 0,
    }
    path = probe_script.write_probe_state(state)
    assert path.parent == tmp_path / "tmp" / "chatgpt_reviews"
    assert path.name.startswith("cc_hyro_pretrade_structure_")
    assert (path.stat().st_mode & 0o777) == 0o600
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert loaded["mutationCalls"] == 0
    assert probe_script._sha256(path) == probe_script._sha256(path)


@pytest.mark.parametrize(
    ("value", "expected"),
    [("evaluation", "evaluation"), ("active", "active"), ("bad value!", "UNKNOWN"), (None, "UNKNOWN")],
)
def test_safe_enum_masks_unsafe_values(value, expected):
    assert probe_script._safe_enum(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("active", "ACTIVE"),
        ("ACTIVE", "ACTIVE"),
        ("expired", "NON_ACTIVE"),
        ("bad value!", "UNKNOWN"),
        (None, "UNKNOWN"),
    ],
)
def test_status_class_distinguishes_active_nonactive_unknown(value, expected):
    assert probe_script._status_class(value) == expected
