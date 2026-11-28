"""Focused safety tests for the bounded read-only Hyro acceptance wrapper."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.prop_trading.hyro_strategy_session import ObservationOnlyTransport
from scripts.cc_hyro_read_only_acceptance import (
    AcceptanceError,
    BoundedReadOnlyTransport,
    build_acceptance,
    write_acceptance_state,
)
from scripts.cc_hyro_universe_observation_runner import OBSERVATION_TOOLS


NOW = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
TRIAL_ID = "secret-trial-id-acceptance-0001"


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
        return self.handlers[name](dict(arguments))


def _page(rows, cursor=""):
    return ({"list": list(rows), "nextPageCursor": cursor}, None)


def _handlers(*, trial_id=TRIAL_ID, instruments=None, positions=None, orders=None):
    instruments = instruments if instruments is not None else [
        _instrument("BTCUSDT"), _instrument("ETHUSDT"),
    ]
    return {
        "get_challenge": lambda _a: ({
            "publicId": trial_id,
            "status": "active",
            "currentStage": {
                "publicId": "stage-secret-1", "type": "FREE_TRIAL",
            },
        }, None),
        "get_stage_metrics": lambda _a: ({
            "equityMetrics": {
                "equity": "10000", "currentLoss": "0", "currentDrawdown": "0",
            },
            "violations": [],
        }, None),
        "get_instruments": lambda _a: _page(instruments),
        "list_positions": lambda _a: _page(positions or []),
        "list_open_orders": lambda _a: _page(orders or []),
    }


def _transport(handlers, *, max_calls=32):
    inner = _FakeInner(handlers)
    return inner, BoundedReadOnlyTransport(
        ObservationOnlyTransport(inner), max_calls=max_calls,
    )


def test_acceptance_runs_read_only_and_fails_closed_to_no_symbol():
    inner, transport = _transport(_handlers())

    payload = build_acceptance(transport, TRIAL_ID, clock=lambda: NOW)

    assert payload["target"]["identityVerified"] is True
    assert payload["target"]["provider"] == "HYROTRADER"
    assert payload["target"]["accountType"] == "PROP"
    assert payload["target"]["executionMode"] == "EXTERNAL_SIMULATION"
    assert payload["target"]["executionVenue"] == "BYBIT_DEMO"
    assert payload["target"]["trialFingerprint"] != TRIAL_ID
    assert payload["universe"]["symbols"] == ["BTCUSDT", "ETHUSDT"]
    assert payload["universe"]["accountVerified"] is False
    assert payload["marketData"]["available"] is False
    assert payload["marketData"]["compatibilityStatus"] == "UNKNOWN"
    assert payload["providerSelection"]["selectedSymbol"] is None
    assert payload["providerSelection"]["status"] in {
        "NO_EXECUTABLE_SYMBOL", "NO_RANKABLE_MARKET", "UNAVAILABLE",
        "NO_ELIGIBLE_MARKET",
    }
    assert payload["microEdge"]["status"] in {
        "NO_EXECUTABLE_SYMBOL", "DATA_UNAVAILABLE",
    }
    assert payload["orderAuthority"] is False
    assert payload["safety"]["mutationCallCount"] == 0
    assert payload["safety"]["previewCallCount"] == 0
    assert payload["safety"]["bybitCredentialRead"] is False
    assert set(name for name, _args in inner.calls) <= set(OBSERVATION_TOOLS)
    assert "Authorization" not in json.dumps(payload)
    assert TRIAL_ID not in json.dumps(payload)


def test_bounded_transport_blocks_preview_and_mutation_before_inner():
    inner, transport = _transport(_handlers())

    for name in ("preview_order", "place_order", "get_stage_trades"):
        with pytest.raises(AcceptanceError):
            transport.call_tool_object(name, {})

    assert inner.calls == []
    assert transport.preview_calls == 1
    assert transport.mutation_calls == 1
    assert "get_stage_trades" in transport.rejected


def test_tool_call_limit_is_enforced():
    inner, transport = _transport(_handlers(), max_calls=1)
    transport.call_tool_object("get_challenge", {})
    with pytest.raises(AcceptanceError):
        transport.call_tool_object("get_challenge", {})
    assert len(inner.calls) == 1


def test_identity_mismatch_fails_safe():
    _inner, transport = _transport(_handlers(trial_id="another-trial"))

    with pytest.raises(AcceptanceError) as raised:
        build_acceptance(transport, TRIAL_ID, clock=lambda: NOW)

    assert raised.value.safe_code == "HYRO_ACCEPTANCE_IDENTITY_MISMATCH"


def test_acceptance_artifact_is_owner_only(tmp_path: Path):
    path = write_acceptance_state(
        {"status": "ACCEPTED_READ_ONLY", "token": None},
        directory=tmp_path, stamp="test",
    )

    assert path.parent == tmp_path
    assert path.stat().st_mode & 0o077 == 0
    assert json.loads(path.read_text(encoding="utf-8"))["status"] == "ACCEPTED_READ_ONLY"
