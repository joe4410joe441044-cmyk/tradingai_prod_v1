"""Synthetic verification for the observed Hyro trade-read payload contract.

The observed (value-free) structure probe established one container shape for
``list_positions``, ``list_open_orders`` and ``get_instruments``::

    {"list": [...], "nextPageCursor": "<string>"}

These tests use only fabricated, secret-free values.  They verify that the
parser accepts the observed shape, rejects unknown shapes, distinguishes an
empty page from an unknown contract, handles pagination, surfaces the exact
instrument fields that are still unconfirmed, and never calls an order tool.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.execution.hyro_read_payload import next_cursor, rows
from backend.prop_trading.hyro_bounded_trial_runner import (
    BoundedTrialCoordinator,
    BoundedTrialError,
)

NOW = datetime(2026, 11, 21, tzinfo=timezone.utc)
TRIAL, STAGE = "trial-fixture", "stage-fixture"

OBSERVED_FULL_INSTRUMENT = {
    "symbol": "BTCUSDT",
    "contractType": "LinearPerpetual",
    "status": "Trading",
    "lotSizeFilter": {
        "qtyStep": "0.001",
        "minOrderQty": "0.001",
        "maxOrderQty": "2",
        "maxMktOrderQty": "1",
        "minNotionalValue": "5",
    },
    "priceFilter": {"tickSize": "0.1"},
}
OBSERVED_MINIMAL_INSTRUMENT = {
    "symbol": "BTCUSDT",
    "contractType": "LinearPerpetual",
    "status": "Trading",
}
FLAT_POSITION = {
    "symbol": "BTCUSDT", "size": "0", "positionIdx": 0, "leverage": "1",
}


def observed(payload_rows, cursor=""):
    return {"list": list(payload_rows), "nextPageCursor": cursor}


class ObservedTransport:
    """Fabricated transport that returns only the observed container shape."""

    def __init__(
        self,
        *,
        instruments=None,
        positions_pages=None,
        open_orders_pages=None,
        position_symbol_rows=None,
        open_orders_description=(
            "List resting / untriggered orders with nextPageCursor "
            "(requires the `trade` scope)"
        ),
        calls=None,
    ):
        self.instruments = (
            [OBSERVED_FULL_INSTRUMENT] if instruments is None else instruments
        )
        self.positions_pages = positions_pages or [observed([])]
        self.open_orders_pages = open_orders_pages or [observed([])]
        self.position_symbol_rows = position_symbol_rows
        self.open_orders_description = open_orders_description
        self.calls = calls if calls is not None else []
        self._position_page = 0
        self._symbol_page = 0
        self._order_page = 0

    def initialize_and_list_tools(self):
        read = {
            "get_challenge": ["challengePublicId"],
            "get_stage_metrics": ["stagePublicId"],
        }
        trade = {
            "get_instruments": ["challengePublicId"],
            "preview_order": ["challengePublicId", "symbol", "side", "orderType", "qty"],
            "place_order": ["challengePublicId", "symbol", "side", "orderType", "qty"],
            "list_open_orders": ["challengePublicId"],
            "list_positions": ["challengePublicId"],
            "cancel_order": ["challengePublicId", "symbol"],
            "close_position": ["challengePublicId", "symbol"],
        }
        tools = [
            SimpleNamespace(
                name=name, description="read only",
                input_schema={"type": "object", "required": required},
            )
            for name, required in read.items()
        ]
        tools += [
            SimpleNamespace(
                name=name,
                description=(
                    self.open_orders_description
                    if name == "list_open_orders"
                    else "requires the `trade` scope"
                ),
                input_schema={"type": "object", "required": required},
            )
            for name, required in trade.items()
        ]
        return SimpleNamespace(tools=tools)

    def call_tool_object(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        if name == "get_challenge":
            return {
                "publicId": TRIAL,
                "status": "active",
                "currentStage": {"publicId": STAGE, "type": "EVALUATION"},
            }, "CONTENT_TEXT_JSON_OBJECT"
        if name == "get_stage_metrics":
            return {
                "equityMetrics": {"currentDrawdown": "0", "currentLoss": "0"},
                "violations": [],
            }, "CONTENT_TEXT_JSON_OBJECT"
        if name == "get_instruments":
            return {"list": list(self.instruments), "nextPageCursor": ""}, "X"
        if name == "list_open_orders":
            page = self.open_orders_pages[min(self._order_page, len(self.open_orders_pages) - 1)]
            self._order_page = min(self._order_page + 1, len(self.open_orders_pages) - 1)
            return page, "X"
        if name == "list_positions":
            if arguments.get("symbol"):
                pages = self.position_symbol_rows or [observed([])]
                page = pages[min(self._symbol_page, len(pages) - 1)]
                self._symbol_page = min(self._symbol_page + 1, len(pages) - 1)
                return page, "X"
            page = self.positions_pages[min(self._position_page, len(self.positions_pages) - 1)]
            self._position_page = min(self._position_page + 1, len(self.positions_pages) - 1)
            return page, "X"
        if name == "preview_order":
            return {
                "estimatedFillPrice": "50000",
                "notional": "50",
                "initialMargin": "50",
                "allInCost": "0.2",
            }, "X"
        raise AssertionError(f"unexpected tool {name}")


def coordinator(transport):
    return BoundedTrialCoordinator(
        transport=transport,
        trial_public_id=TRIAL,
        confirmed_expiry=None,
        clock=lambda: NOW,
        driver_factory=lambda _preflight: pytest.fail("driver must not be built"),
    )


def read(transport):
    return coordinator(transport).collect_read_only()


def order_tool_names(transport):
    return [
        name for name, _args in transport.calls
        if name in {
            "place_order", "cancel_order", "cancel_all_orders", "close_position",
            "set_trading_stop", "set_protective_order", "set_leverage",
        }
    ]


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "hyro_observed_read_contract_20261121.json"


def test_saved_contract_fixture_is_secret_free_and_matches_parser():
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    assert fixture["containerKey"] == "list"
    assert fixture["paginationKey"] == "nextPageCursor"
    assert fixture["successKeys"] == []
    for name in ("list_positions", "list_open_orders"):
        assert rows(fixture["contracts"][name]["samplePayload"]) == []
    instruments = fixture["contracts"]["get_instruments"]
    parsed = rows(instruments["fabricatedIllustration"])
    assert [row["symbol"] for row in parsed] == ["BTCUSDT"]
    assert instruments["confirmedConstraintFields"] == []
    assert instruments["unconfirmedConstraintFields"] == [
        "qtyStep", "minOrderQty", "maxOrderQty", "minNotional",
    ]
    serialized = FIXTURE_PATH.read_text(encoding="utf-8").lower()
    for forbidden in ("token", "secret", "authorization", "publicid", "trialid"):
        assert forbidden not in serialized


def test_shared_parser_accepts_observed_list_container_and_keeps_empty_distinct():
    assert rows(observed([{"symbol": "BTCUSDT"}])) == [{"symbol": "BTCUSDT"}]
    assert rows(observed([])) == []
    assert rows({"list": None}) is None
    assert rows({"unknown": []}) is None
    assert rows({"list": [1, 2]}) is None
    assert rows({"data": [{"symbol": "BTCUSDT"}]}) == [{"symbol": "BTCUSDT"}]
    assert next_cursor(observed([], cursor="c1")) == "c1"
    assert next_cursor({"list": []}) is None


def test_observed_empty_pages_with_complete_cursor_are_confirmed_flat_and_read():
    transport = ObservedTransport()
    snapshot = read(transport)
    assert snapshot.reasons == ()
    assert snapshot.blockers == {}
    assert snapshot.data["positions"] == []
    assert snapshot.data["openOrders"] == []
    assert snapshot.data["completeness"]["positions"] == {
        "retrieval": "CONFIRMED", "pages": 2, "emptyMeansFlat": True,
    }
    assert snapshot.data["completeness"]["openOrders"]["retrieval"] == "CONFIRMED"
    assert snapshot.data["completeness"]["openOrders"]["normal"] == "CONFIRMED"
    assert snapshot.data["completeness"]["openOrders"]["conditional"] == "CONFIRMED"
    assert snapshot.instrument_gate is not None
    assert snapshot.data["preview"]["estimatedNotional"] == "50"
    assert snapshot.data["instrument"] == {
        "symbol": "BTCUSDT", "contractType": "LinearPerpetual", "status": "Trading",
        "quantityUnit": "BASE_ASSET", "notionalUnit": "QUOTE_ASSET",
        "priceUnit": "QUOTE_PER_BASE_ASSET", "qtyStep": "0.001",
        "minOrderQty": "0.001", "maxOrderQty": "2",
        "maxMarketOrderQty": "1", "minNotional": "5", "tickSize": "0.1",
    }
    assert order_tool_names(transport) == []


def test_observed_minimal_instrument_surfaces_exact_missing_constraints():
    transport = ObservedTransport(instruments=[OBSERVED_MINIMAL_INSTRUMENT])
    snapshot = read(transport)
    assert snapshot.instrument_gate is None
    assert snapshot.data["preview"] is None
    assert snapshot.blockers["instrument"] == "HYRO_INSTRUMENT_LIMITS_UNCONFIRMED"
    assert snapshot.data["instrument"]["symbol"] == "BTCUSDT"
    assert snapshot.data["instrument"]["contractType"] == "LinearPerpetual"
    assert snapshot.data["instrument"]["missingFields"] == [
        "qtyStep", "minOrderQty", "maxOrderQty", "maxMarketOrderQty", "minNotional", "tickSize",
    ]
    assert snapshot.details["instrument"]["missingFields"] == [
        "qtyStep", "minOrderQty", "maxOrderQty", "maxMarketOrderQty", "minNotional", "tickSize",
    ]
    assert snapshot.data["completeness"]["instrument"]["constraints"] == "UNKNOWN"
    assert [name for name, _args in transport.calls if name == "preview_order"] == []
    assert order_tool_names(transport) == []


def test_observed_instrument_symbol_mismatch_blocks_identity():
    transport = ObservedTransport(instruments=[{**OBSERVED_FULL_INSTRUMENT, "symbol": "ETHUSDT"}])
    snapshot = read(transport)
    assert snapshot.blockers["instrument"] == "HYRO_INSTRUMENT_IDENTITY_UNCONFIRMED"
    assert snapshot.details["instrument"]["symbolMatch"] == "NO_BTCUSDT"
    assert snapshot.data["preview"] is None
    assert order_tool_names(transport) == []


def test_invalid_or_conflicting_nested_instrument_values_fail_closed():
    instrument = {
        **OBSERVED_FULL_INSTRUMENT,
        "qtyStep": "0.002",
        "lotSizeFilter": {
            **OBSERVED_FULL_INSTRUMENT["lotSizeFilter"],
            "minNotionalValue": "not-a-number",
        },
    }
    snapshot = read(ObservedTransport(instruments=[instrument]))
    assert snapshot.blockers["instrument"] == "HYRO_INSTRUMENT_LIMITS_UNCONFIRMED"
    assert set(snapshot.data["instrument"]["missingFields"]) == {"qtyStep", "minNotional"}
    assert snapshot.data["preview"] is None


def test_positions_pagination_is_followed_until_cursor_is_empty():
    transport = ObservedTransport(
        positions_pages=[observed([], cursor="c1"), observed([], cursor="")],
        position_symbol_rows=[observed([], cursor="")],
    )
    snapshot = read(transport)
    assert snapshot.data["completeness"]["positions"] == {
        "retrieval": "CONFIRMED", "pages": 3, "emptyMeansFlat": True,
    }
    assert snapshot.blockers == {}
    position_calls = [args for name, args in transport.calls if name == "list_positions"]
    assert any(args.get("cursor") == "c1" for args in position_calls)


def test_repeated_cursor_leaves_pagination_unknown_instead_of_flat():
    transport = ObservedTransport(
        positions_pages=[observed([], cursor="c1"), observed([], cursor="c1")],
    )
    snapshot = read(transport)
    assert snapshot.blockers["positions"] == "HYRO_POSITIONS_PAGING_UNCONFIRMED"
    assert snapshot.data["completeness"]["positions"]["retrieval"] == "UNKNOWN"
    assert snapshot.data["positions"] is None


def test_missing_cursor_on_observed_container_is_not_terminal_page():
    transport = ObservedTransport()
    original = transport.call_tool_object

    def no_cursor(name, arguments):
        if name == "list_positions":
            transport.calls.append((name, dict(arguments)))
            return {"list": []}, "X"
        return original(name, arguments)

    transport.call_tool_object = no_cursor
    snapshot = read(transport)
    assert snapshot.blockers["positions"] == "HYRO_POSITIONS_PAGING_UNCONFIRMED"
    assert snapshot.data["completeness"]["positions"]["retrieval"] == "UNKNOWN"


def test_unknown_container_is_not_promoted_to_empty():
    transport = ObservedTransport()
    original = transport.call_tool_object

    def bad(name, arguments):
        if name == "list_positions":
            transport.calls.append((name, dict(arguments)))
            return {"unexpected": []}, "X"
        return original(name, arguments)

    transport.call_tool_object = bad
    snapshot = read(transport)
    assert snapshot.blockers["positions"] == "HYRO_POSITIONS_CONTRACT_UNCONFIRMED"
    assert snapshot.data["positions"] is None
    assert snapshot.data["completeness"]["positions"]["retrieval"] == "UNKNOWN"


def test_open_orders_pagination_collects_all_pages_and_confirmed_scope():
    transport = ObservedTransport(
        open_orders_pages=[
            observed([{"symbol": "BTCUSDT", "orderId": "o1"}], cursor="c1"),
            observed([{"symbol": "BTCUSDT", "orderId": "o2"}], cursor=""),
        ],
    )
    snapshot = read(transport)
    assert snapshot.blockers["openOrders"] == "HYRO_PREFLIGHT_OPEN_ORDERS_PRESENT"
    assert [row["symbol"] for row in snapshot.data["openOrders"]] == ["BTCUSDT", "BTCUSDT"]
    assert snapshot.data["completeness"]["openOrders"] == {
        "retrieval": "CONFIRMED", "pages": 2,
        "normal": "CONFIRMED", "conditional": "CONFIRMED",
    }
    assert order_tool_names(transport) == []


def test_open_orders_complete_page_without_current_scope_contract_stays_unknown():
    transport = ObservedTransport(
        open_orders_description="requires the `trade` scope",
    )
    snapshot = read(transport)
    assert snapshot.data["openOrders"] == []
    assert snapshot.data["completeness"]["openOrders"] == {
        "retrieval": "CONFIRMED", "pages": 1,
        "normal": "CONFIRMED", "conditional": "UNKNOWN",
    }
    assert order_tool_names(transport) == []


def test_strict_preflight_instrument_unknown_raises_before_any_order_tool():
    transport = ObservedTransport(
        instruments=[OBSERVED_MINIMAL_INSTRUMENT],
        positions_pages=[observed([FLAT_POSITION])],
        position_symbol_rows=[observed([FLAT_POSITION])],
    )
    from datetime import timedelta

    subject = BoundedTrialCoordinator(
        transport=transport,
        trial_public_id=TRIAL,
        confirmed_expiry=NOW + timedelta(days=1),
        clock=lambda: NOW,
        driver_factory=lambda _preflight: pytest.fail("driver must not be built"),
    )
    with pytest.raises(BoundedTrialError, match="HYRO_INSTRUMENT_LIMITS_UNCONFIRMED"):
        subject.preflight()
    assert order_tool_names(transport) == []
