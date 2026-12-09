"""Target tests for the bounded read-only Hyro universe observation runner."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.prop_trading.hyro_bounded_trial_runner import BoundedTrialError
from scripts.cc_hyro_universe_observation_runner import (
    OBSERVATION_TOOLS,
    ReadOnlyTransport,
    build_observation,
    main,
    write_state,
)

NOW = datetime(2026, 11, 27, 23, 55, 53, tzinfo=timezone.utc)
TRIAL_ID = "secret-trial-id-0001"


def _instrument(symbol: str, *, status: str = "trading",
                contract_type: str = "linearPerpetual") -> dict:
    return {
        "symbol": symbol,
        "status": status,
        "contractType": contract_type,
        "lotSizeFilter": {
            "qtyStep": "0.001",
            "minOrderQty": "0.001",
            "maxOrderQty": "100",
            "minNotionalValue": "5",
        },
        "priceFilter": {"tickSize": "0.1"},
        "contractMultiplier": "1",
        "maxLeverage": "10",
    }


class _Discovery:
    def __init__(self, names):
        self.tools = [SimpleNamespace(name=name) for name in names]


class _FakeInner:
    external_network_calls = 0

    def __init__(self, handlers):
        self.handlers = handlers
        self.calls = []

    def initialize_and_list_tools(self):
        return _Discovery(OBSERVATION_TOOLS)

    def call_tool_object(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        handler = self.handlers[name]
        return handler(dict(arguments))


def _page(rows, cursor=""):
    return ({"list": list(rows), "nextPageCursor": cursor}, None)


def _default_handlers(*, provider_rows=None, registered_row=None,
                      positions=None, orders=None):
    provider_rows = provider_rows if provider_rows is not None else [
        _instrument("BTCUSDT"), _instrument("ETHUSDT"),
    ]
    registered_row = registered_row if registered_row is not None else _instrument("BTCUSDT")
    positions = positions if positions is not None else []
    orders = orders if orders is not None else []

    def instruments(arguments):
        if "symbol" not in arguments:
            return _page(provider_rows)
        if arguments["symbol"] == "BTCUSDT":
            return _page([registered_row])
        return _page([])

    return {
        "get_challenge": lambda _a: ({
            "publicId": TRIAL_ID,
            "status": "active",
            "currentStage": {"publicId": "stage-secret-1", "type": "EVALUATION"},
        }, None),
        "get_stage_metrics": lambda _a: ({
            "equityMetrics": {
                "equity": "10000", "currentLoss": "0", "currentDrawdown": "0",
            },
            "violations": [],
        }, None),
        "get_instruments": instruments,
        "list_positions": lambda _a: _page(positions),
        "list_open_orders": lambda _a: _page(orders),
    }


def _observe(handlers):
    inner = _FakeInner(handlers)
    transport = ReadOnlyTransport(inner)
    payload = build_observation(transport, TRIAL_ID, clock=lambda: NOW)
    return inner, transport, payload


def test_read_only_transport_rejects_preview_and_mutation_before_inner():
    inner = _FakeInner(_default_handlers())
    transport = ReadOnlyTransport(inner)

    with pytest.raises(BoundedTrialError):
        transport.call_tool_object("preview_order", {})
    with pytest.raises(BoundedTrialError):
        transport.call_tool_object("place_order", {})
    with pytest.raises(BoundedTrialError):
        transport.call_tool_object("get_stage_trades", {})

    assert inner.calls == []
    assert transport.preview_calls == 1
    assert transport.mutation_calls == 1


def test_observation_compares_provider_and_symbol_scopes_and_never_claims_ready():
    inner, transport, payload = _observe(_default_handlers())

    assert payload["safeStatus"] == "OBSERVED_COMPLETE"
    assert payload["ffContractStatus"] == "ABSENT_PROPOSAL_ONLY"
    assert payload["autopilotReady"] is False
    assert payload["universe"]["providerSymbols"] == ["BTCUSDT", "ETHUSDT"]
    assert payload["universe"]["registeredSymbols"] == ["BTCUSDT"]
    assert payload["universe"]["btcPresentInProviderList"] is True
    assert payload["universe"]["providerComplete"] is False
    assert payload["universe"]["symbolOmittedAccepted"] is True
    assert payload["account"]["completeness"]["positions"] == "COMPLETE"
    assert payload["account"]["completeness"]["flatClaim"] == "FLAT_CONFIRMED"
    assert payload["marketData"]["liveEligibility"] == "UNKNOWN_BLOCKED"
    assert payload["decisionOnly"]["orderSent"] is False
    assert payload["decisionOnly"]["mutations"] == {"place": 0, "cancel": 0, "close": 0}
    assert payload["safety"]["previewCallCount"] == 0
    assert payload["safety"]["mutationCallCount"] == 0
    assert set(name for name, _args in inner.calls) <= set(OBSERVATION_TOOLS)
    assert transport.preview_calls == 0
    assert transport.mutation_calls == 0


def test_failed_positions_read_is_unknown_not_flat():
    handlers = _default_handlers()
    handlers["list_positions"] = lambda _a: ({"data": []}, None)
    _inner, _transport, payload = _observe(handlers)

    assert payload["account"]["completeness"]["positions"] == "UNKNOWN"
    assert payload["account"]["completeness"]["flatClaim"] == "UNKNOWN_NOT_ASSERTED"
    assert payload["account"]["complete"] is False
    assert "POSITIONS_UNCONFIRMED" in payload["account"]["reasons"]


def test_repeated_cursor_is_not_a_complete_list():
    handlers = _default_handlers()
    handlers["list_open_orders"] = lambda _a: _page([], cursor="same-cursor")
    _inner, _transport, payload = _observe(handlers)

    assert payload["account"]["completeness"]["openOrders"] == "UNKNOWN"
    assert payload["account"]["completeness"]["flatClaim"] == "FLAT_CONFIRMED"
    assert "OPEN_ORDERS_UNCONFIRMED" in payload["account"]["reasons"]


def test_no_symbol_call_failure_is_unknown_not_empty():
    handlers = _default_handlers()

    def instruments(arguments):
        if "symbol" not in arguments:
            return ({"data": []}, None)
        return _page([_instrument("BTCUSDT")])

    handlers["get_instruments"] = instruments
    _inner, _transport, payload = _observe(handlers)

    provider = payload["universe"]["providerScopeCall"]
    assert provider["status"] == "UNKNOWN_UNIVERSE"
    assert provider["symbols"] == []
    assert payload["universe"]["symbolOmittedAccepted"] is False
    assert payload["universe"]["registeredSymbols"] == ["BTCUSDT"]


def test_non_trading_and_unknown_contract_rows_are_rejected():
    handlers = _default_handlers(provider_rows=[
        _instrument("BTCUSDT"),
        _instrument("ETHUSDT", status="closed"),
        _instrument("SOLUSDT", contract_type="spot"),
    ])
    _inner, _transport, payload = _observe(handlers)

    provider = payload["universe"]["providerScopeCall"]
    assert payload["universe"]["providerSymbols"] == ["BTCUSDT"]
    assert "ETHUSDT" not in payload["universe"]["providerSymbols"]
    assert "SOLUSDT" not in payload["universe"]["providerSymbols"]
    assert provider["rejections"]["ETHUSDT"] == ["UNIVERSE_STATUS_NOT_TRADING"]
    assert provider["rejections"]["SOLUSDT"] == ["UNIVERSE_CONTRACT_TYPE_UNRECOGNISED"]


def test_result_is_json_safe_atomic_owner_only_and_has_no_raw_ids(tmp_path):
    _inner, _transport, payload = _observe(_default_handlers())
    payload["decimalProbe"] = Decimal("1.25")
    payload["timeProbe"] = NOW

    first = write_state(payload, directory=tmp_path, stamp="fixed")
    second = write_state(payload, directory=tmp_path, stamp="fixed")

    assert first != second
    assert first.stat().st_mode & 0o777 == 0o600
    assert not list(tmp_path.glob(".*.tmp"))
    text = first.read_text(encoding="utf-8")
    restored = json.loads(text)
    assert restored["decimalProbe"] == "1.25"
    assert restored["timeProbe"] == "2026-11-27T23:55:53Z"
    assert TRIAL_ID not in text
    assert "stage-secret-1" not in text
    assert restored["target"]["trialFingerprint"] == (
        __import__("hashlib").sha256(TRIAL_ID.encode("utf-8")).hexdigest()[:16]
    )


def test_main_requires_a_tty_and_does_not_start_network(
    monkeypatch, capsys,
):
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    monkeypatch.setattr("sys.stderr.isatty", lambda: False)

    assert main([]) == 2
    assert "TTY_REQUIRED" in capsys.readouterr().err
