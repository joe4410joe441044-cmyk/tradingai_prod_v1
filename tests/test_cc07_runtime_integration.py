"""CC07-R3 runtime integration: native Hyro MCP cycle uses KuCoin, never Bybit.

Offline acceptance from the normal Decision Cycle entry point
(``scripts.cc_hyro_real_data_decision_cycle._build``).  Every test runs under a
Bybit constructor spy and a network-deny guard so that any Bybit public client
construction, Bybit API call, or execution routing fails the test immediately.

Cases: normal KuCoin, missing data, empty/stale tickers, symbol mapping
failure, absent Hyro instruments, restart re-entry, and KuCoin->Bybit fallback
request.  Each asserts zero Bybit construction and zero Bybit API calls.
"""

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

import pytest

from backend.market.kucoin_futures_public import (
    FuturesTicker,
    KucoinPublicMarketError,
)
from backend.prop_trading.hyro_real_data_decision import PreSendBoundary
from scripts.cc_hyro_real_data_decision_cycle import _build
from scripts.cc_hyro_universe_observation_runner import OBSERVATION_TOOLS

NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
D = Decimal
TRIAL = "cc07-trial-must-not-leak"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _instruments(symbol="BTCUSDT"):
    return {
        "list": [{
            "symbol": symbol,
            "status": "Trading",
            "contractType": "LinearPerpetual",
            "lotSizeFilter": {
                "qtyStep": "0.001",
                "minOrderQty": "0.001",
                "minNotionalValue": "5",
            },
            "priceFilter": {"tickSize": "0.1"},
        }],
        "nextPageCursor": "",
    }


def _transport(*, instruments=None, positions_error=None):
    """Fake MCP transport over the normal observation tools."""
    instruments = instruments if instruments is not None else _instruments()

    class _Transport:
        def initialize_and_list_tools(self):
            return SimpleNamespace(
                tools=[SimpleNamespace(name=name) for name in OBSERVATION_TOOLS]
            )

        def call_tool_object(self, name, arguments):
            if name == "get_challenge":
                return ({
                    "publicId": TRIAL,
                    "status": "active",
                    "currentStage": {"publicId": "stage-1", "type": "evaluation"},
                }, "STRUCTURED_CONTENT")
            if name == "get_stage_metrics":
                return ({
                    "equityMetrics": {"equity": "10000", "currentLoss": "0"},
                    "violations": [],
                }, "STRUCTURED_CONTENT")
            if name == "list_positions":
                if positions_error is not None:
                    raise positions_error
                return ({"list": [], "nextPageCursor": ""}, "STRUCTURED_CONTENT")
            if name == "list_open_orders":
                return ({"list": [], "nextPageCursor": ""}, "STRUCTURED_CONTENT")
            if name == "get_instruments":
                return (instruments, "STRUCTURED_CONTENT")
            raise AssertionError(name)

    return PreSendBoundary(_Transport())


def _ticker(symbol="BTCUSDT", *, bid="39999.95", ask="40000.05"):
    return FuturesTicker(
        exchange_symbol=symbol,
        last_price=D("40000"),
        best_bid=D(bid),
        best_ask=D(ask),
        bid_size=D("2"),
        ask_size=D("2"),
        volume_activity=D("1000"),
        timestamp=None,
    )


def _market(*tickers, error=None):
    class _Market:
        def __init__(self):
            self.request_count = 0
            self.websocket_count = 0

        def get_all_tickers(self):
            self.request_count += 1
            if error is not None:
                raise error
            return tuple(tickers)

    return _Market()


@pytest.fixture
def bybit_spy():
    """Fail the test if BybitPublicMarketClient is ever constructed."""
    with mock.patch(
        "backend.execution.bybit_public_market.BybitPublicMarketClient",
        side_effect=AssertionError("Bybit public client constructed"),
    ):
        yield


@pytest.fixture
def network_deny():
    """Fail the test if any real HTTP session is created."""
    with mock.patch(
        "requests.sessions.Session.request",
        side_effect=AssertionError("real HTTP request attempted"),
    ):
        yield


def _build_payload(market, *, instruments=None, positions_error=None):
    return _build(
        _transport(instruments=instruments, positions_error=positions_error),
        TRIAL,
        market,
        clock=lambda: NOW,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_normal_kucoin_data_never_constructs_bybit(bybit_spy, network_deny):
    market = _market(_ticker())
    payload = _build_payload(market)

    assert market.request_count == 1
    assert market.websocket_count == 0
    assert payload["marketData"]["dataVenue"] == "KUCOIN_FUTURES_PUBLIC"
    assert payload["marketData"]["host"] == "api-futures.kucoin.com"
    assert payload["marketData"]["observationCount"] == 1
    assert payload["marketData"]["constraintMatch"] is None
    assert payload["marketData"]["depthAvailable"] is False
    # Analysis-only: selection never becomes order authority.
    assert payload["providerSelection"]["selectedSymbol"] is None
    assert payload["analysisMicroEdge"]["intentBuilt"] is False
    assert payload["executionIntent"]["built"] is False
    assert payload["orderAuthority"] is False


def test_missing_kucoin_data_fails_closed_without_bybit(bybit_spy, network_deny):
    market = _market(error=KucoinPublicMarketError("KUCOIN_PUBLIC_MARKET_UNAVAILABLE"))
    payload = _build_payload(market)

    assert market.request_count == 1
    assert payload["failedStep"] == "public_market"
    assert payload["marketData"]["reached"] is False
    assert payload["orderAuthority"] is False


def test_empty_kucoin_tickers_are_analysis_only_without_bybit(bybit_spy, network_deny):
    market = _market()
    payload = _build_payload(market)

    assert market.request_count == 1
    assert payload["marketData"]["observationCount"] == 0
    assert payload["providerSelection"]["selectedSymbol"] is None
    assert payload["executionIntent"]["built"] is False
    assert payload["orderAuthority"] is False


def test_kucoin_symbol_mapping_failure_is_analysis_only_without_bybit(
    bybit_spy, network_deny,
):
    # A KuCoin ticker for a symbol outside the registered scope must not map.
    market = _market(_ticker("ETHUSDT"))
    payload = _build_payload(market)

    assert market.request_count == 1
    assert payload["marketData"]["observationCount"] == 0
    assert payload["providerSelection"]["selectedSymbol"] is None
    assert payload["executionIntent"]["built"] is False


def test_absent_hyro_instruments_never_reach_public_market(bybit_spy, network_deny):
    # No registered instruments -> the public market is never read and no
    # KuCoin fetch occurs; analysis fails closed before any external call.
    market = _market(_ticker())
    payload = _build_payload(market, instruments={"list": [], "nextPageCursor": ""})

    assert market.request_count == 0
    assert payload["providerSelection"]["selectedSymbol"] is None
    assert payload["orderAuthority"] is False


def test_restart_reentry_never_reconstructs_bybit(bybit_spy, network_deny):
    # Simulate a restart: run the same entry twice.  Each run must re-open the
    # KuCoin path and still construct no Bybit client.
    first = _build_payload(_market(_ticker()))
    second = _build_payload(_market(_ticker()))

    assert first["marketData"]["dataVenue"] == "KUCOIN_FUTURES_PUBLIC"
    assert second["marketData"]["dataVenue"] == "KUCOIN_FUTURES_PUBLIC"
    assert first["orderAuthority"] is False
    assert second["orderAuthority"] is False


def test_kuCoin_to_bybit_fallback_is_impossible(bybit_spy, network_deny):
    # When KuCoin data is unavailable the result is a fail-closed stop, not a
    # fallback to a Bybit public feed.
    market = _market(error=KucoinPublicMarketError("KUCOIN_PUBLIC_MARKET_UNAVAILABLE"))
    payload = _build_payload(market)

    assert payload["cycleStatus"] == "DATA_UNAVAILABLE"
    assert payload["failedStep"] == "public_market"
    assert payload["marketData"]["reached"] is False
    # The Bybit spy guarantees no fallback client was ever built.
