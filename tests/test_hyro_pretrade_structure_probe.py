from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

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
    def __init__(self, *, public_id="trial-id", tools=("get_challenge",) + probe_script.PROBE_TOOLS):
        self.public_id = public_id
        self.tools = tools
        self.calls = []

    def initialize_and_list_tools(self):
        return SimpleNamespace(tools=[SimpleNamespace(name=name) for name in self.tools])

    def call_tool_object(self, name, arguments):
        self.calls.append({"method": "call_tool_object", "name": name, "arguments": arguments})
        if name == "get_challenge":
            return {
                "publicId": self.public_id,
                "status": "active",
                "currentStage": {"type": "evaluation"},
            }
        return {}

    def call_tool_structure(self, name, arguments):
        self.calls.append({"method": "call_tool_structure", "name": name, "arguments": arguments})
        return FakeReport(name)


def test_probe_calls_challenge_and_each_tool_once_value_free():
    transport = FakeTransport()
    state = probe_script.probe(transport, "trial-id")

    assert state["source"] == "HYRO_OFFICIAL_MCP_STRUCTURE_PROBE"
    assert state["target"] == {
        "identityVerified": True,
        "status": "active",
        "stageType": "evaluation",
    }
    assert tuple(state["tools"]) == probe_script.PROBE_TOOLS
    assert state["toolCallCount"] == probe_script.MAX_TOOL_CALLS == 4
    assert state["mutationCalls"] == 0
    assert state["orderCalls"] == 0
    structure_calls = [c for c in transport.calls if c["method"] == "call_tool_structure"]
    assert [c["name"] for c in structure_calls] == list(probe_script.PROBE_TOOLS)
    assert all(c["arguments"] == {"challengePublicId": "trial-id"} for c in structure_calls)
    assert "trial-id" not in json.dumps(state)
    assert "preview_order" not in json.dumps(state)


def test_probe_rejects_identity_mismatch_before_reading_tools():
    transport = FakeTransport(public_id="different-id")
    with pytest.raises(BoundedTrialError, match="HYRO_STRUCTURE_PROBE_IDENTITY_MISMATCH"):
        probe_script.probe(transport, "trial-id")
    assert all(c["method"] != "call_tool_structure" for c in transport.calls)


def test_probe_rejects_missing_advertised_tool():
    transport = FakeTransport(tools=("get_challenge", "list_positions"))
    with pytest.raises(BoundedTrialError, match="HYRO_STRUCTURE_PROBE_TOOL_MISSING"):
        probe_script.probe(transport, "trial-id")
    assert transport.calls == []


def test_write_probe_state_is_owner_only_and_value_free(tmp_path, monkeypatch):
    monkeypatch.setattr(probe_script, "REPO_ROOT", tmp_path)
    state = {
        "source": "HYRO_OFFICIAL_MCP_STRUCTURE_PROBE",
        "observedAt": datetime.now(timezone.utc).isoformat(),
        "target": {"identityVerified": True, "status": "active", "stageType": "evaluation"},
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
