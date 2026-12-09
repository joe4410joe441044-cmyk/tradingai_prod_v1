from types import SimpleNamespace

import pytest

from backend.prop_trading.hyro_bounded_trial_runner import BoundedTrialError
from scripts import cc_hyro_instrument_contract_probe as probe


class FakeTransport:
    def __init__(self, instrument, cursor=""):
        self.instrument = instrument
        self.cursor = cursor
        self.calls = []

    def initialize_and_list_tools(self):
        return SimpleNamespace(tools=[SimpleNamespace(name=name) for name in probe.ALLOWED_TOOLS])

    def call_tool_object(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        if name == "get_challenge":
            return {
                "publicId": arguments["challengePublicId"],
                "status": "active",
                "currentStage": {"type": "evaluation"},
            }, "CONTENT_TEXT_JSON_OBJECT"
        if name == "get_instruments":
            return {
                "list": [self.instrument], "nextPageCursor": self.cursor,
            }, "CONTENT_TEXT_JSON_OBJECT"
        raise AssertionError(name)


def test_nested_contract_is_recorded_without_ids_or_raw_payload():
    transport = FakeTransport({
        "symbol": "BTCUSDT",
        "lotSizeFilter": {
            "qtyStep": "0.001", "minOrderQty": "0.001",
            "maxOrderQty": "2", "maxMktOrderQty": "1",
            "minNotionalValue": "5",
        },
        "priceFilter": {"tickSize": "0.1"},
        "credential": "must-not-leak",
    })
    state = probe.probe(transport, "hidden-trial")

    assert state["outcome"] == "OK"
    assert state["containersPresent"] == ["lotSizeFilter", "priceFilter"]
    assert state["constraints"]["qtyStep"] == {
        "status": "OBSERVED", "path": "lotSizeFilter.qtyStep",
        "value": "0.001", "duplicateEquivalentPaths": [],
    }
    assert state["constraints"]["maxMarketOrderQty"]["value"] == "1"
    assert state["constraints"]["minNotional"]["value"] == "5"
    assert state["constraints"]["tickSize"]["value"] == "0.1"
    serialized = str(state)
    assert "hidden-trial" not in serialized
    assert "must-not-leak" not in serialized
    assert state["toolCallCount"] == 2
    assert state["previewCalls"] == state["orderCalls"] == state["mutationCalls"] == 0


def test_direct_equivalent_fields_are_supported_for_diagnosis_only():
    state = probe.probe(FakeTransport({
        "symbol": "BTCUSDT", "qtyStep": "0.01", "minOrderQty": "0.01",
        "maxOrderQty": "3", "minNotional": "10", "tickSize": "0.1",
    }), "hidden-trial")
    assert state["constraints"]["qtyStep"]["path"] == "qtyStep"
    assert state["semanticContractStatus"] == "REQUIRES_OFFICIAL_MAPPING_REVIEW"


@pytest.mark.parametrize(
    "instrument,cursor,code",
    [
        ({"symbol": "ETHUSDT"}, "", "HYRO_INSTRUMENT_DIAGNOSTIC_SYMBOL_AMBIGUOUS"),
        ({"symbol": "BTCUSDT"}, "more", "HYRO_INSTRUMENT_DIAGNOSTIC_PAGE_INCOMPLETE"),
    ],
)
def test_identity_and_page_completion_fail_closed(instrument, cursor, code):
    with pytest.raises(BoundedTrialError, match=code):
        probe.probe(FakeTransport(instrument, cursor), "hidden-trial")


def test_invalid_or_conflicting_values_are_not_adopted():
    state = probe.probe(FakeTransport({
        "symbol": "BTCUSDT",
        "qtyStep": "0.01",
        "lotSizeFilter": {"qtyStep": "0.02", "minOrderQty": "not-a-number"},
    }), "hidden-trial")
    assert state["constraints"]["qtyStep"]["status"] == "AMBIGUOUS"
    assert state["constraints"]["minOrderQty"] == {
        "status": "INVALID", "paths": ["lotSizeFilter.minOrderQty"],
    }
