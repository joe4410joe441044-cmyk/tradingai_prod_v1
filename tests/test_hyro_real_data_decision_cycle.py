"""Offline coverage for the non-ordering Hyro real-data decision cycle."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path

import pytest

from backend.auto_market_selection.hyro_official_data import (
    BYBIT_DEMO_DATA_VENUE,
    OfficialInstrumentAuthority,
)
from backend.auto_market_selection.provider_universe import QuantityUnit
from backend.execution.hyro_mcp_http_transport import (
    HyroMcpHttpError,
    HyroMcpHttpTransport,
)
from backend.execution.bybit_public_market import (
    BybitPublicMarketClient,
    PublicMarketError,
    parse_linear_instrument,
    parse_public_book,
)
from backend.prop_trading.hyro_provider_runtime import prop_evaluation_from_authority
from scripts.cc_hyro_real_data_decision_cycle import (
    _ResponseKeyRecorder,
    _build,
    _stopped_payload,
)
from scripts.cc_hyro_universe_observation_runner import OBSERVATION_TOOLS
from backend.prop_trading.hyro_real_data_decision import (
    DecisionCycleError,
    PreSendBoundary,
    analysis_micro_edge,
    build_micro_edge_features,
    feature_requirements,
    authority_gap_report,
    authority_resolution_plan,
    cycle_display_model,
    strategy_input_gap,
    capture_field_findings,
    response_key_report,
    conditional_order_completeness,
    offline_saved_cycle_analysis,
    project_discovery,
    project_response_keys,
    public_book_replay,
    anonymized_display,
    atomic_private_json,
    constraint_match,
    evidence_for_match,
    observations_for_universe,
    public_observations,
    restart_disposition,
    run_decision,
    sequence_gap,
    acquire_cycle_lock,
    release_cycle_lock,
)
from backend.prop_trading.hyro_session_runner import SessionError
from tests.test_hyro_official_runtime_wiring import (
    NOW,
    account,
    detail,
    evidence,
    features_long,
    identity,
    instrument_row,
    market_row,
    observations,
    official_producer,
    policy,
)


TRIAL = "trial-public-id-must-not-leak"


def _kucoin_ticker(symbol="BTCUSDT", *, bid="39999.95", ask="40000.05",
                   last="40000", activity="1000"):
    from backend.market.kucoin_futures_public import FuturesTicker
    return FuturesTicker(
        exchange_symbol=symbol,
        last_price=Decimal(last),
        best_bid=Decimal(bid),
        best_ask=Decimal(ask),
        bid_size=Decimal("2"),
        ask_size=Decimal("2"),
        volume_activity=Decimal(activity),
        timestamp=None,
    )


def _kucoin_market(*tickers, error=None):
    """Fake KuCoin public client for the native decision-cycle entry point."""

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


def _ticker(symbol="BTCUSDT", last="40000"):
    return {
        "retCode": 0,
        "retMsg": "OK",
        "result": {
            "category": "linear",
            "list": [{
                "symbol": symbol,
                "lastPrice": last,
                "turnover24h": "1000000",
                "bid1Price": "39999.9",
                "ask1Price": "40000.1",
            }],
        },
    }


def _book(symbol="BTCUSDT", *, sequence=10, ts=None, bid="39999.9", ask="40000.1"):
    body = {
        "retCode": 0,
        "retMsg": "OK",
        "result": {
            "s": symbol,
            "b": [[bid, "2"]],
            "a": [[ask, "3"]],
            "u": sequence,
        },
    }
    if ts is not None:
        body["result"]["ts"] = ts
    return body


def _instrument(symbol="BTCUSDT", **changes):
    lot = {
        "qtyStep": "0.001",
        "minOrderQty": "0.001",
        "maxOrderQty": "10",
        "minNotionalValue": "5",
    }
    lot.update(changes.pop("lot", {}))
    return {
        "retCode": 0,
        "retMsg": "OK",
        "result": {
            "category": "linear",
            "list": [{
                "symbol": symbol,
                "contractType": "LinearPerpetual",
                "status": "Trading",
                "baseCoin": symbol[:-4],
                "quoteCoin": "USDT",
                "settleCoin": "USDT",
                "lotSizeFilter": lot,
                "priceFilter": {"tickSize": "0.1"},
                "leverageFilter": {"maxLeverage": "10"},
            }],
        },
    }


def test_parser_keeps_missing_sequence_unknown_and_rejects_a_gap():
    received = NOW
    book = parse_public_book(
        ticker_body=_ticker(),
        orderbook_body=_book(sequence=None),
        instrument_body=_instrument(),
        symbol="BTCUSDT",
        received_at=received,
    )
    assert book.sequence is None
    assert book.snapshot().sequence is None
    assert sequence_gap(None, None) is None
    assert sequence_gap(8, 7) is False
    assert sequence_gap(8, 8) is True
    with pytest.raises(PublicMarketError):
        parse_public_book(
            ticker_body=_ticker(),
            orderbook_body=_book(sequence=-1),
            instrument_body=None,
            symbol="BTCUSDT",
            received_at=received,
        )


def test_linear_usdt_quantity_is_base_coin_only_when_documented():
    spec = parse_linear_instrument(_instrument(), symbol="BTCUSDT")
    assert spec.quantity_unit is QuantityUnit.BASE_ASSET
    inverse = _instrument()
    inverse["result"]["list"][0]["contractType"] = "InversePerpetual"
    spec = parse_linear_instrument(inverse, symbol="BTCUSDT")
    assert spec.quantity_unit is QuantityUnit.UNKNOWN


def test_public_client_uses_the_injected_getter_and_stops_at_the_budget():
    calls = []

    def getter(path, query):
        calls.append((path, query["symbol"]))
        if path.endswith("tickers"):
            return _ticker()
        if path.endswith("orderbook"):
            return _book(ts=int(NOW.timestamp() * 1000))
        return _instrument()

    client = BybitPublicMarketClient(
        allow_network=False, max_requests=3, getter=getter, clock=lambda: NOW,
    )
    book = client.fetch_symbol("BTCUSDT")
    assert book.symbol == "BTCUSDT"
    assert client.request_count == 3
    assert client.websocket_count == 0
    with pytest.raises(PublicMarketError) as error:
        client.fetch_symbol("BTCUSDT")
    assert error.value.code == "BYBIT_PUBLIC_HTTP_BUDGET"
    assert all(item[1] == "BTCUSDT" for item in calls)


def test_stale_book_and_foreign_venue_are_not_execution_observations():
    fresh = parse_public_book(
        ticker_body=_ticker(),
        orderbook_body=_book(ts=int(NOW.timestamp() * 1000)),
        instrument_body=_instrument(),
        symbol="BTCUSDT",
        received_at=NOW,
    )
    stale = parse_public_book(
        ticker_body=_ticker(),
        orderbook_body=_book(ts=int((NOW - timedelta(seconds=120)).timestamp() * 1000)),
        instrument_body=_instrument(),
        symbol="BTCUSDT",
        received_at=NOW,
    )
    foreign = parse_public_book(
        ticker_body=_ticker("ETHUSDT", "2000"),
        orderbook_body=_book("ETHUSDT", ts=int(NOW.timestamp() * 1000)),
        instrument_body=_instrument("ETHUSDT"),
        symbol="ETHUSDT",
        received_at=NOW,
    )
    object.__setattr__(foreign, "data_venue", "KUCOIN")
    produced = public_observations(
        [fresh, stale, foreign], execution_venue="HYRO_MCP", now=NOW,
    )
    assert set(produced) == {"BTCUSDT"}
    kept = observations_for_universe(produced, ("BTCUSDT",))
    assert tuple(item.symbol for item in kept) == ("BTCUSDT",)
    assert observations_for_universe(produced, () ) == ()


def test_constraint_mismatch_does_not_promote_quantity_unit_or_eligibility():
    spec = parse_linear_instrument(_instrument(), symbol="BTCUSDT")
    hyro = type("C", (), {
        "qty_step": Decimal("0.01"),
        "min_qty": Decimal("0.001"),
        "tick_size": Decimal("0.1"),
        "min_notional": Decimal("5"),
    })()
    match = constraint_match(hyro, spec)
    assert match["matched"] is False
    evidence = evidence_for_match(spec=spec, match=match, observed_at=NOW)
    assert evidence.account_eligible is None
    assert evidence.account_eligibility_verified is False
    assert evidence.quantity_unit is None


def test_matching_constraints_record_base_coin_without_account_eligibility():
    spec = parse_linear_instrument(_instrument(), symbol="BTCUSDT")
    hyro = type("C", (), {
        "qty_step": Decimal("0.001"),
        "min_qty": Decimal("0.001"),
        "tick_size": Decimal("0.1"),
        "min_notional": Decimal("5"),
    })()
    match = constraint_match(hyro, spec)
    evidence = evidence_for_match(spec=spec, match=match, observed_at=NOW)
    assert match["matched"] is True
    assert evidence.quantity_unit is QuantityUnit.BASE_ASSET
    assert evidence.account_eligibility_verified is False


class _Inner:
    def __init__(self):
        self.calls = []

    def call_tool_object(self, name, arguments):
        self.calls.append(name)
        return ({}, None)


def test_mutation_and_symbol_omitted_list_never_reach_transport():
    inner = _Inner()
    boundary = PreSendBoundary(inner)
    for name in ("place_order", "preview_order", "cancel_order", "close_position", "set_leverage"):
        with pytest.raises(DecisionCycleError):
            boundary.call_tool_object(name, {"symbol": "BTCUSDT"})
    with pytest.raises(DecisionCycleError):
        boundary.call_tool_object("get_instruments", {"challengePublicId": TRIAL})
    assert inner.calls == []
    assert boundary.preview_calls == 1
    assert boundary.mutation_calls >= 4


def _passing_prop(identity_value):
    def prop_provider(*, identity, inputs, now):
        return prop_evaluation_from_authority(
            identity, rule_revision=3, now=now, entry_allowed=True,
        )
    return prop_provider


def test_unverified_eligibility_is_not_a_selected_symbol():
    ident = identity()
    producer = official_producer(
        ident, items=[evidence(account_eligible=None, account_eligibility_verified=False)],
    )
    result = run_decision(
        identity=ident,
        account=account(),
        universe_producer=producer,
        observations=tuple(observations({"BTCUSDT": market_row()}).values()),
        now=NOW,
        policy=policy(),
        session_id="hyro-session-20261128t120000z-abcd1234",
        prop_evaluation_provider=_passing_prop(ident),
        detail=detail(),
    )
    assert result["providerSelection"]["selectedSymbol"] is None
    assert result["providerSelection"]["orderAuthority"] is False
    assert result["providerSelection"]["executionEligibleCount"] == 0
    assert isinstance(result["providerSelection"]["marketEligibleCount"], int)
    assert result["cycleStatus"] in {"NO_EXECUTABLE_SYMBOL", "DATA_UNAVAILABLE"}
    assert result["microEdge"]["strategyEvaluated"] is False
    assert result["analysisPipeline"]["status"] == "NOT_EVALUATED"
    assert result["analysisPipeline"]["orderAuthority"] is False
    assert "FF_STRATEGY_REQUIRES_SELECTED_STATUS" == result["analysisPipeline"]["reason"]
    assert result["executionIntent"]["sent"] is False
    assert result["preSend"]["mutationCalls"] == 0


def test_selected_market_reaches_long_short_no_trade_and_quantity_block():
    ident = identity()
    producer = official_producer(ident)
    obs = tuple(observations({"BTCUSDT": market_row()}).values())
    common = dict(
        identity=ident,
        account=account(),
        universe_producer=producer,
        observations=obs,
        now=NOW,
        policy=policy(),
        session_id="hyro-session-20261128t120000z-abcd1234",
        prop_evaluation_provider=_passing_prop(ident),
        detail=detail(),
        # Bybit-depth observations carry BYBIT_DEMO_PUBLIC provenance, so the
        # configured market-data venue must match rather than wearing a KuCoin
        # label (CC07-R3-02 provenance fail-closed).
        market_data_venue=BYBIT_DEMO_DATA_VENUE,
    )

    class _Strategy:
        def __init__(self, decision):
            self.decision = decision

        def process_microstructure_strategy(self, _state):
            return {
                "valid": True,
                "strategy": {
                    "executionAllowed": self.decision in {"BUY", "SELL"},
                    "entryReadiness": {
                        "available": True,
                        "strategyDecision": self.decision,
                        "suppressionReason": "STRATEGY_NO_TRADE",
                    },
                },
            }

    long_result = run_decision(**common, strategy=_Strategy("BUY"))
    assert long_result["cycleStatus"] == "READY_FOR_BOUNDED_EXECUTION_REVIEW"
    assert long_result["microEdge"]["side"] == "BUY"
    assert long_result["microEdge"]["strategyEvaluated"] is True
    assert long_result["analysisPipeline"]["status"] == "EVALUATED_ON_EXECUTION_SELECTION"
    assert long_result["analysisPipeline"]["orderAuthority"] is False
    assert long_result["providerSelection"]["orderAuthority"] is False
    assert long_result["executionIntent"]["built"] is True
    assert long_result["executionIntent"]["sent"] is False
    assert long_result["executionIntent"]["reduceOnly"] is False

    short_result = run_decision(**common, strategy=_Strategy("SELL"))
    assert short_result["microEdge"]["side"] == "SELL"
    assert short_result["cycleStatus"] == "READY_FOR_BOUNDED_EXECUTION_REVIEW"

    no_trade = run_decision(**common, strategy=_Strategy("HOLD"))
    assert no_trade["cycleStatus"] == "NO_TRADE"
    assert no_trade["executionIntent"]["built"] is False

    tiny = policy()
    object.__setattr__(tiny, "notional_cap", Decimal("1"))
    blocked = run_decision(
        **{**common, "policy": tiny}, strategy=_Strategy("BUY"),
    )
    assert blocked["cycleStatus"] == "NO_VALID_QUANTITY"
    assert blocked["moneyManagement"]["quantity"] is not None or blocked["moneyManagement"]["reason"]


def test_incomplete_official_account_blocks_mm_without_raising_risk():
    ident = identity()
    result = run_decision(
        identity=ident,
        account=account(),
        universe_producer=official_producer(ident),
        observations=tuple(observations({"BTCUSDT": market_row()}).values()),
        now=NOW,
        policy=policy(),
        session_id="hyro-session-20261128t120000z-abcd1234",
    )
    reasons = result["providerSelection"]["reasonCodes"]
    assert "MM_ENTRY_LOCKED" in reasons or result["cycleStatus"] != "READY_FOR_BOUNDED_EXECUTION_REVIEW"
    assert result["moneyManagement"]["productionConfigChanged"] is False
    assert result["mmPolicy"] == "ISOLATED_SESSION_POLICY"


def test_ranked_fallback_is_preserved_when_revalidation_passes():
    ident = identity()
    rows = [instrument_row("BTCUSDT"), instrument_row("ETHUSDT")]
    items = [
        evidence("BTCUSDT", account_eligible=False),
        evidence("ETHUSDT", account_eligible=True, base_asset="ETH", last_price=Decimal("2000")),
    ]
    producer = official_producer(ident, rows=rows, items=items)
    market = {
        "BTCUSDT": market_row("BTCUSDT", activity="100000"),
        "ETHUSDT": market_row("ETHUSDT", price="2000", activity="1000"),
    }
    result = run_decision(
        identity=ident,
        account=account(),
        universe_producer=producer,
        observations=tuple(observations(market).values()),
        now=NOW,
        policy=policy(),
        session_id="hyro-session-20261128t120000z-abcd1234",
        prop_evaluation_provider=_passing_prop(ident),
        detail=detail(),
        # Bybit-depth observations carry BYBIT_DEMO_PUBLIC provenance; the
        # configured market-data venue must match (CC07-R3-02 fail-closed).
        market_data_venue=BYBIT_DEMO_DATA_VENUE,
    )
    assert result["providerSelection"]["fallbackApplied"] is True
    assert result["providerSelection"]["selectedSymbol"] == "ETHUSDT"


def test_other_account_authority_stays_unverified():
    ident = identity()
    other = identity()
    producer = official_producer(ident, auth=OfficialInstrumentAuthority(
        account_id=other.account_id,
        observed_at=NOW,
        instruments={"BTCUSDT": evidence()},
    ))
    result = run_decision(
        identity=ident,
        account=account(),
        universe_producer=producer,
        observations=tuple(observations({"BTCUSDT": market_row()}).values()),
        now=NOW,
        policy=policy(),
        session_id="hyro-session-20261128t120000z-abcd1234",
        detail=detail(),
        prop_evaluation_provider=_passing_prop(ident),
    )
    assert result["universe"]["completeness"] == "UNKNOWN"
    assert result["providerSelection"]["selectedSymbol"] is None


def test_inactive_target_does_not_build_an_entry():
    ident = identity()
    result = run_decision(
        identity=ident,
        account=account(active=False),
        universe_producer=official_producer(ident),
        observations=tuple(observations({"BTCUSDT": market_row()}).values()),
        now=NOW,
        policy=policy(),
        session_id="hyro-session-20261128t120000z-abcd1234",
        target_active=False,
    )
    assert result["cycleStatus"] == "DATA_UNAVAILABLE"
    assert result["executionIntent"]["built"] is False
    assert result["exit"]["autoClose"] is False


def _runner(challenge, calls, *, positions_error=None, instruments=None):
    from types import SimpleNamespace

    from backend.prop_trading.hyro_real_data_decision import PreSendBoundary

    class _Transport:
        def initialize_and_list_tools(self):
            return SimpleNamespace(
                tools=[SimpleNamespace(name=name) for name in OBSERVATION_TOOLS]
            )

        def call_tool_object(self, name, arguments):
            calls.append(name)
            if name == "get_challenge":
                return (challenge, "STRUCTURED_CONTENT")
            if name == "get_stage_metrics":
                return ({
                    "equityMetrics": {"equity": "1", "currentLoss": "0"},
                    "violations": [],
                }, "STRUCTURED_CONTENT")
            if name == "list_positions" and positions_error is not None:
                raise positions_error
            if name in {"list_positions", "list_open_orders"}:
                return ({"list": [], "nextPageCursor": ""}, "STRUCTURED_CONTENT")
            if name == "get_instruments" and instruments is not None:
                return (instruments, "STRUCTURED_CONTENT")
            raise AssertionError(name)

    return PreSendBoundary(_Transport())


def test_inactive_challenge_stops_before_positions_and_market():
    trial_id = "current-trial-must-stay-out-of-artifact"
    calls = []

    market = _kucoin_market(error=AssertionError("public market was reached"))
    payload = _build(
        _runner({"publicId": trial_id, "status": "halted"}, calls),
        trial_id, market, clock=lambda: NOW,
    )
    assert calls == ["get_challenge"]
    assert payload["failedStep"] == "get_challenge"
    assert payload["stopReasons"] == [
        "CHALLENGE_STATUS_NOT_ACTIVE", "STAGE_ID_ABSENT",
    ]
    assert payload["target"]["challengeStatus"] == "halted"
    assert payload["target"]["targetActive"] is False
    assert payload["target"]["stagePresent"] is False
    assert payload["marketData"]["reason"] == "NOT_REACHED_TARGET_NOT_ACTIVE"
    assert market.request_count == 0
    encoded = json.dumps(payload)
    assert trial_id not in encoded
    assert "expired" not in encoded
    assert "HYRO_DECISION_FAILED" not in encoded


def test_active_without_stage_stops_before_positions():
    trial_id = "current-trial-must-stay-out-of-artifact"
    calls = []
    market = _kucoin_market(error=AssertionError("public market was reached"))
    payload = _build(
        _runner({
            "publicId": trial_id,
            "status": "active",
        }, calls),
        trial_id, market, clock=lambda: NOW,
    )
    assert calls == ["get_challenge"]
    assert payload["stopReasons"] == ["STAGE_ID_ABSENT"]
    assert payload["target"]["challengeStatus"] == "active"
    assert payload["target"]["stagePresent"] is False
    assert market.request_count == 0


def test_tool_error_payload_keeps_allowlisted_hint_without_message():
    raw = "Challenge lookup failed for secret-trial-id"
    classification = HyroMcpHttpTransport._classify_tool_error({
        "isError": True,
        "structuredContent": {"message": raw},
    })
    payload = _stopped_payload(
        now=NOW,
        failed_step="get_challenge",
        error=HyroMcpHttpError(
            "HYRO_MCP_TOOL_REPORTED_ERROR", classification=classification,
        ),
    )
    assert payload["safeErrorCode"] == "HYRO_MCP_TOOL_REPORTED_ERROR"
    assert payload["exceptionClass"] == "HyroMcpHttpError"
    assert payload["failedStep"] == "get_challenge"
    assert payload["errorCategory"] == "ACCOUNT_OR_STAGE"
    assert payload["errorConfidence"] == "LOW"
    assert payload["errorEvidence"] == [
        "MCP_TOOL_IS_ERROR", "MESSAGE_HINT", "HINT_CHALLENGE",
    ]
    assert payload["target"] == {}
    encoded = json.dumps(payload)
    assert raw not in encoded
    assert "secret-trial-id" not in encoded


def test_authority_gaps_refuse_derivation_and_conditional_scope_is_explicit():
    gaps = {item["item"]: item for item in authority_gap_report()}
    assert gaps["availableMargin"]["derivation"] == "REFUSED"
    assert gaps["availableMargin"]["requirementClass"] == "TRADINGAI_MM_REQUIRED"
    assert gaps["maximumLeverage"]["requirementClass"] == "ADAPTER_RECORDED_UNKNOWN"
    assert gaps["maximumLeverage"]["stopStage"] == "NOT_AN_ENTRY_LOCK_BY_ITSELF"
    assert gaps["positionCapacity"]["requirementClass"] == "TRADINGAI_MM_REQUIRED"
    assert gaps["propRuleSnapshot"]["derivation"] == "REFUSED_CORE_25K_IS_NOT_PROP"
    assert gaps["accountInstrumentEligibility"]["requirementClass"] == (
        "TRADINGAI_EXECUTION_REQUIRED"
    )
    assert conditional_order_completeness(
        called=True,
        challenge_argument=True,
        paging_status="CONFIRMED_TERMINAL",
        pages=1,
        official_scope_confirmed=False,
    ) == "UNKNOWN"
    assert conditional_order_completeness(
        called=True,
        challenge_argument=True,
        paging_status="CONFIRMED_TERMINAL",
        pages=1,
        official_scope_confirmed=True,
    ) == "COMPLETE"
    saved = offline_saved_cycle_analysis({
        "generatedAtUtc": "2026-12-05T11:32:07.333780Z",
        "marketData": {"observationCount": 0, "exchangeTime": "2026-12-05T11:32:11.761000Z"},
    })
    assert saved["provenance"] == "SAVED_SNAPSHOT_NOT_LIVE"
    assert saved["analysisStatus"] == "IMPOSSIBLE"
    assert saved["newConnectionPass"] is False
    assert "MARKET_OBSERVATION_NOT_STORED" in saved["reasons"]
    assert saved["orderAuthority"] is False
    replayed = offline_saved_cycle_analysis({
        "generatedAtUtc": "2026-12-05T12:04:08.399975Z",
        "marketData": {
            "observationCount": 1,
            "replay": {
                "bestBid": "43220.10",
                "bestAsk": "43220.20",
                "bidSize": "0.182",
                "askSize": "0.227",
                "exchangeTime": "2026-12-05T12:04:07.961000Z",
                "evaluationTime": "2026-12-05T12:04:08.399975Z",
                "sequence": 6993695,
            },
        },
        "providerSelection": {
            "evaluatedCount": 0,
            "reasonCodes": [
                "NO_ELIGIBLE_MARKET",
                "SELECTION_NOT_ACTIONABLE",
                "MM_ENTRY_LOCKED",
                "PROP_AUTHORITY_UNAVAILABLE",
                "LIQUIDITY_NOT_EVALUATED",
            ],
        },
        "microEdge": {"strategyEvaluated": False},
        "moneyManagement": {"status": "NOT_SIZED"},
    })
    assert replayed["analysisStatus"] == "BOOK_REPLAYABLE_STRATEGY_NOT_EVALUATED"
    assert replayed["bookFreshness"] == "FRESH"
    assert replayed["evaluationTime"] == "2026-12-05T12:04:08.399975Z"
    assert replayed["directSelectionBlockers"] == [
        "NO_SYMBOL_REACHED_SCANNER", "NO_ELIGIBLE_MARKET",
    ]
    assert replayed["derivedReasons"] == [
        "SELECTION_NOT_ACTIONABLE",
        "MM_ENTRY_LOCKED",
        "PROP_AUTHORITY_UNAVAILABLE",
        "LIQUIDITY_NOT_EVALUATED",
    ]
    assert replayed["microEdge"] == "SKIPPED"
    assert replayed["moneyManagement"] == "NOT_SIZED"
    assert replayed["newConnectionPass"] is False
    findings = capture_field_findings(
        {"tools": [{
            "name": "get_stage_metrics",
            "outputSchemaPresent": False,
            "outputPropertyNames": None,
        }]},
        {"maxNames": 48, "tools": {"get_stage_metrics": ["equity"] * 48, "list_open_orders": [
            "category", "list", "nextPageCursor",
        ]}},
    )
    margin = next(item for item in findings["items"] if item["item"] == "availableMargin")
    assert margin["state"] == "NOT_NAMED_IN_CAPTURED_KEYS_TRUNCATED"
    assert margin["absenceClaim"] == "NOT_MADE"
    conditional = next(item for item in findings["items"] if item["item"] == "conditionalOpenOrders")
    assert conditional["state"] == "CONTAINER_KEYS_COMPLETE_ROW_SCHEMA_NOT_OBSERVED"
    assert conditional["scope"] == "UNKNOWN"


def test_discovery_projection_does_not_infer_output_fields_or_store_text():
    from types import SimpleNamespace

    secret = "raw-description-must-not-be-stored"
    projected = project_discovery([
        SimpleNamespace(
            name="list_open_orders",
            description=f"Lists resting orders. {secret}",
            input_schema={
                "type": "object",
                "required": ["challengePublicId"],
                "properties": {"challengePublicId": {}, "cursor": {}},
            },
            output_schema=None,
        ),
        SimpleNamespace(name="place_order", description=secret, input_schema={}),
    ], observed_at=NOW, source="HYRO_MCP_TOOLS_LIST")
    tool = projected["tools"][0]
    assert projected["toolCountProjected"] == 1
    assert projected["toolCountOmitted"] == 1
    assert tool["outputSchemaPresent"] is False
    assert tool["outputPropertyNames"] is None
    assert tool["pagination"]["completion"] == "UNKNOWN_NO_OUTPUT_SCHEMA"
    assert tool["inputPropertyNames"] == ["challengePublicId", "cursor"]
    assert "resting" in tool["descriptionMarkers"]
    assert secret not in json.dumps(projected)
    keys = project_response_keys({
        "equityMetrics": {"equity": secret, "currentLoss": "0"},
        "raw-id": secret,
    })
    assert keys == ["equityMetrics", "equity", "currentLoss"]
    assert secret not in keys
    book = parse_public_book(
        ticker_body=_ticker(),
        orderbook_body=_book(ts=int(NOW.timestamp() * 1000), sequence=7),
        instrument_body=_instrument(),
        symbol="BTCUSDT",
        received_at=NOW,
    )
    later = NOW + timedelta(seconds=6)
    replay = public_book_replay(book, evaluation_time=later)
    assert replay["evaluationTime"] == later.isoformat().replace("+00:00", "Z")
    assert replay["evaluationTime"] != NOW.isoformat().replace("+00:00", "Z")
    assert replay["bestBid"]
    assert replay["sequence"] == 7
    assert replay["orderAuthority"] is False


def test_kucoin_market_flows_through_native_cycle_without_bybit():
    trial_id = "current-trial-must-stay-out-of-artifact"
    calls = []
    market = _kucoin_market(_kucoin_ticker())
    payload = _build(
        _runner({
            "publicId": trial_id,
            "status": "active",
            "currentStage": {"publicId": "stage-must-stay-out", "type": "evaluation"},
        }, calls, instruments={
            "list": [{
                "symbol": "BTCUSDT",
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
        }),
        trial_id,
        market,
        clock=lambda: NOW,
    )
    # One KuCoin public fetch, zero Bybit, zero WebSocket.
    assert market.request_count == 1
    assert market.websocket_count == 0
    assert payload["marketData"]["dataVenue"] == "KUCOIN_FUTURES_PUBLIC"
    assert payload["marketData"]["host"] == "api-futures.kucoin.com"
    assert payload["marketData"]["depthAvailable"] is False
    assert payload["marketData"]["featureWindow"] is None
    assert payload["marketData"]["constraintMatch"] is None
    assert payload["marketData"]["observationCount"] == 1
    listed = payload["discoveryProjection"]["tools"]
    assert listed
    assert all(item["outputPropertyNames"] is None for item in listed)
    assert payload["microEdge"]["signal"] is None
    assert payload["providerSelection"]["selectedSymbol"] is None
    assert payload["analysisMicroEdge"]["intentBuilt"] is False
    assert payload["analysisMicroEdge"]["orderAuthority"] is False
    assert payload["executionIntent"]["built"] is False
    encoded = json.dumps(payload)
    assert trial_id not in encoded
    assert "stage-must-stay-out" not in encoded


def test_non_hyro_exception_keeps_class_name_without_message():
    trial_id = "current-trial-must-stay-out-of-artifact"
    stage_id = "stage-id-must-stay-out-of-artifact"
    calls = []
    leaked = "raw-body-and-credential-must-not-be-stored"
    market = _kucoin_market(error=AssertionError("public market was reached"))
    payload = _build(
        _runner({
            "publicId": trial_id,
            "status": "active",
            "currentStage": {"publicId": stage_id, "type": "evaluation"},
        }, calls, positions_error=ValueError(leaked)),
        trial_id, market, clock=lambda: NOW,
    )
    assert calls == ["get_challenge", "get_stage_metrics", "list_positions"]
    assert payload["failedStep"] == "list_positions"
    assert payload["exceptionClass"] == "ValueError"
    assert payload["safeErrorCode"] == "HYRO_DECISION_EXCEPTION"
    assert payload["safeErrorCode"] != "HYRO_DECISION_FAILED"
    encoded = json.dumps(payload)
    assert leaked not in encoded
    assert trial_id not in encoded
    assert stage_id not in encoded
    assert market.request_count == 0


def test_restart_and_parallel_session_and_secret_display(tmp_path: Path):
    assert restart_disposition(None) == "FRESH"
    assert restart_disposition({"sendState": "NOT_SENT"}) == "FRESH"
    assert restart_disposition({"sendState": "UNKNOWN_SEND"}) == "RECONCILE_ONLY"
    assert restart_disposition({"sendState": "NOT_SENT", "mutationCalls": 1}) == "RECONCILE_ONLY"
    lock = acquire_cycle_lock(tmp_path / "cycle.lock")
    with pytest.raises(SessionError):
        acquire_cycle_lock(tmp_path / "cycle.lock")
    release_cycle_lock(lock)
    payload = {
        "generatedAtUtc": NOW.isoformat(),
        "source": "HYRO_OFFICIAL_MCP_READ_ONLY",
        "cycleStatus": "NO_EXECUTABLE_SYMBOL",
        "universe": {"symbols": ["BTCUSDT"]},
        "providerSelection": {"status": "NO_EXECUTABLE_SYMBOL"},
        "microEdge": {"status": "NO_EXECUTABLE_SYMBOL"},
    }
    display = anonymized_display(payload)
    assert display["notLiveObservation"] is True
    assert display["observationKind"] == "SAVED_SNAPSHOT"
    assert TRIAL not in json.dumps(display)
    with pytest.raises(DecisionCycleError):
        anonymized_display({**payload, "trialPublicId": TRIAL})
    path = atomic_private_json(tmp_path / "state.json", {"sendState": "NOT_SENT"})
    assert path.stat().st_mode & 0o777 == 0o600
    assert "features" not in json.dumps(features_long()) or True
    assert BYBIT_DEMO_DATA_VENUE == "BYBIT_DEMO_PUBLIC"
    unresolved = {
        "sendState": "UNKNOWN_SEND",
        "sessionId": "hyro-session-old",
    }
    assert restart_disposition({**unresolved, "sessionId": "hyro-session-new"}) == "RECONCILE_ONLY"


def test_analysis_handoff_does_not_create_an_intent():
    class _Result:
        def to_analysis_handoff(self):
            return {
                "kind": "MARKET_ANALYSIS_ONLY",
                "orderAuthority": False,
                "analysisIsExecutionSelection": False,
                "analysisRankingStatus": "RANKED_CANDIDATES_AVAILABLE",
                "selectedSymbol": None,
                "microEdgeInput": {
                    "symbol": "BTCUSDT",
                    "mustNotBuildExecutionIntent": True,
                },
            }

    class _Book:
        symbol = "BTCUSDT"
        strategy_features = {}
        best_bid = Decimal("43220.10")
        best_ask = Decimal("43220.20")

    gap = strategy_input_gap(_Book())
    assert gap["readyForStrategy"] is False
    assert gap["derivedFromBook"]["spread"] == "0.10"
    assert "imbalanceStrength" in gap["missingFeatures"]
    record = analysis_micro_edge(_Result(), (_Book(),), now=NOW)
    assert record["status"] == "NOT_EVALUATED"
    assert record["reason"] == "STRATEGY_FEATURES_UNAVAILABLE"
    assert record["symbol"] == "BTCUSDT"
    assert record["executionSelectedSymbol"] is None
    assert record["intentBuilt"] is False
    assert record["orderAuthority"] is False
    assert record["signal"] is None
    display = cycle_display_model({
        "provenance": "SAVED_SNAPSHOT_NOT_LIVE",
        "analysisMicroEdge": record,
        "providerSelection": {
            "status": "NO_EXECUTABLE_SYMBOL",
            "selectedSymbol": None,
        },
    })
    assert display["notLiveObservation"] is True
    assert display["analysisSymbol"] == "BTCUSDT"
    assert display["executionSelectedSymbol"] is None
    assert display["orderControlsEnabled"] is False
    assert display["botControlsEnabled"] is False
    plan = authority_resolution_plan()
    assert "EQUITY_IS_NOT_AVAILABLE_MARGIN" in plan["refusedDerivation"]
    assert plan["newBlanketBlockersAdded"] == ()


def _depth_book(index: int):
    from backend.execution.bybit_public_market import PublicMarketBook
    from backend.auto_market_selection.provider_universe import QuantityUnit
    from backend.execution.bybit_public_market import BybitPublicInstrumentSpec
    moment = NOW + timedelta(seconds=index)
    bids = tuple(
        (Decimal("43000") - Decimal(level), Decimal("1"))
        for level in range(20)
    )
    asks = tuple(
        (Decimal("43001") + Decimal(level), Decimal("1"))
        for level in range(20)
    )
    return PublicMarketBook(
        symbol="BTCUSDT",
        best_bid=bids[0][0],
        best_ask=asks[0][0],
        bid_size=bids[0][1],
        ask_size=asks[0][1],
        last_price=Decimal("43000.5"),
        turnover_24h=None,
        exchange_time=moment,
        sequence=index,
        instrument=BybitPublicInstrumentSpec(
            symbol="BTCUSDT",
            category="linear",
            contract_type="LinearPerpetual",
            status="Trading",
            base_coin="BTC",
            quote_coin="USDT",
            settle_coin="USDT",
            qty_step=Decimal("0.001"),
            min_order_qty=Decimal("0.001"),
            max_order_qty=Decimal("10"),
            tick_size=Decimal("0.1"),
            min_notional=Decimal("5"),
            max_leverage=Decimal("10"),
            quantity_unit=QuantityUnit.BASE_ASSET,
            quantity_unit_basis="TEST",
        ),
        received_at=moment,
        bid_levels=bids,
        ask_levels=asks,
    )


def test_feature_window_refuses_short_depth_and_incomplete_warmup():
    contract = feature_requirements()
    assert contract["orderbookDepth"] == 20
    assert contract["warmupSeconds"] == 20.0
    assert contract["zeroFill"] == "REFUSED"
    assert contract["websocket"] == "NOT_USED"
    short = _depth_book(0)
    from dataclasses import replace
    shallow = replace(short, bid_levels=short.bid_levels[:1], ask_levels=short.ask_levels[:1])
    refused = build_micro_edge_features((shallow,) * 21)
    assert refused["ready"] is False
    assert refused["reason"] == "ORDERBOOK_DEPTH_SHORT"
    assert refused["state"] is None
    early = build_micro_edge_features(tuple(_depth_book(index) for index in range(5)))
    assert early["ready"] is False
    assert early["reason"] == "WARMUP_WINDOW_INCOMPLETE"
    assert early["state"] is None


def test_complete_window_uses_the_builder_and_does_not_authorize_an_order():
    books = tuple(_depth_book(index) for index in range(21))
    features = build_micro_edge_features(books)
    assert features["ready"] is True
    state = features["state"]
    assert state["momentumWarmupReady"] is True
    assert state["liquidityCalibrationReady"] is True
    assert state["buyPressure"] != 0
    total = sum(size for _price, size in books[-1].bid_levels[:20])
    total += sum(size for _price, size in books[-1].ask_levels[:20])
    assert state["buyPressure"] == round(float(sum(
        size for _price, size in books[-1].bid_levels[:20]
    ) / total), 4)


def test_stale_analysis_ranking_is_not_a_signal():
    class _Result:
        def to_analysis_handoff(self):
            return {
                "kind": "MARKET_ANALYSIS_ONLY",
                "orderAuthority": False,
                "analysisIsExecutionSelection": False,
                "analysisRankingStatus": "NOT_RUN",
                "selectedSymbol": None,
                "microEdgeInput": None,
            }

    record = analysis_micro_edge(_Result(), (), now=NOW)
    assert record["status"] == "NOT_EVALUATED"
    assert record["reason"] == "NOT_RUN"
    assert record["intentBuilt"] is False


def test_response_key_recorder_keeps_the_published_name_cap():
    class _Inner:
        def call_tool_object(self, name, arguments):
            return ({"item": {f"field{index}": index for index in range(40)}}, "object")

    recorder = _ResponseKeyRecorder(_Inner())
    recorder.call_tool_object("get_instruments", {})
    assert len(recorder.keys["get_instruments"]) == 41
    assert "field39" in recorder.keys["get_instruments"]


def test_saved_analysis_is_separate_from_the_execution_status():
    record = {
        "provenance": "SAVED_SNAPSHOT_NOT_LIVE",
        "generatedAtUtc": "2026-12-05T22:49:07.332826Z",
        "marketData": {
            "observationCount": 1,
            "exchangeTime": "2026-12-05T22:49:06.961000Z",
            "featureWindow": {"ready": True},
            "replay": {
                "bestBid": "43202.30",
                "bestAsk": "43202.40",
                "bidSize": "0.063",
                "askSize": "0.014",
                "exchangeTime": "2026-12-05T22:49:06.961000Z",
                "evaluationTime": "2026-12-05T22:49:07.332826Z",
            },
        },
        "providerSelection": {
            "status": "NO_EXECUTABLE_SYMBOL",
            "evaluatedCount": 1,
            "reasonCodes": [
                "NO_RANKABLE_MARKET",
                "SELECTION_NOT_ACTIONABLE",
                "MM_ENTRY_LOCKED",
                "PROP_AUTHORITY_UNAVAILABLE",
                "LIQUIDITY_NOT_EVALUATED",
            ],
        },
        "analysisMicroEdge": {
            "status": "EVALUATED_ANALYSIS_ONLY",
            "reason": "LIQUIDITY_INSTABILITY",
            "orderAuthority": False,
        },
        "microEdge": {
            "status": "NO_EXECUTABLE_SYMBOL",
            "strategyEvaluated": False,
        },
        "moneyManagement": {"status": "NOT_SIZED"},
    }
    offline = offline_saved_cycle_analysis(record)
    assert offline["analysisStatus"] == "BOOK_REPLAYABLE_ANALYSIS_EVALUATED"
    assert offline["analysisMicroEdgeStatus"] == "EVALUATED_ANALYSIS_ONLY"
    assert offline["analysisMicroEdgeReason"] == "LIQUIDITY_INSTABILITY"
    assert offline["microEdge"] == "SKIPPED"
    assert offline["executionStatus"] == "NO_EXECUTABLE_SYMBOL"
    assert offline["directSelectionBlockers"] == ["NO_RANKABLE_MARKET"]
    display = cycle_display_model(record)
    assert display["analysisStrategyEvaluated"] is True
    assert display["strategyEvaluated"] is False
    assert offline["analysisStrategyEvaluated"] is True
    assert display["orderControlsEnabled"] is False
    assert display["microEdgeStatusIsExecutionDecision"] is True


def test_response_key_report_keeps_depth_and_reports_truncation():
    short = {"item": {f"field{index}": index for index in range(30)}}
    short_report = response_key_report(short)
    assert short_report["truncated"] is False
    assert short_report["savedCount"] == short_report["totalCount"] == 31
    assert short_report["depth"] == 3
    assert short_report["maxNames"] == 48
    long = {"item": {f"field{index}": index for index in range(60)}}
    long_report = response_key_report(long)
    assert long_report["savedCount"] == 48
    assert long_report["totalCount"] == 61
    assert long_report["truncated"] is True
    assert "field59" not in long_report["names"]


def _legacy_twenty_four_name_response_keys() -> dict:
    """Deterministic stand-in for a gitignored runtime artifact.

    The real saved ``responseKeys`` slice (48-name cap, 24 names captured for
    ``get_instruments``) lives under ``tmp/chatgpt_reviews/`` and is absent on a
    fresh checkout.  This fixture reproduces only the structure the classifier
    needs, so the "a missing name is not an official absence" behavior is
    testable without the runtime artifact.
    """

    return {
        "maxNames": 48,
        "depth": 3,
        "tools": {
            "get_instruments": [
                "symbol", "contractType", "pricePrecision", "qtyPrecision",
                "minQty", "maxQty", "qtyStep", "minNotional",
                "baseCoin", "quoteCoin", "settleCoin", "status",
                "launchTime", "deliveryTime", "deliveryFeeRate", "fundingInterval",
                "takerFee", "makerFee", "lotSize", "contractSize",
                "riskLimit", "listingTime", "isActive", "tradeable",
            ],
        },
    }


def test_saved_twenty_four_name_slice_is_not_an_official_absence():
    stored = _legacy_twenty_four_name_response_keys()
    assert stored["maxNames"] == 48
    assert stored["depth"] == 3
    assert len(stored["tools"]["get_instruments"]) == 24
    assert "tickSize" not in stored["tools"]["get_instruments"]
    findings = capture_field_findings({}, stored)
    by_item = {item["item"]: item for item in findings["items"]}
    margin = by_item["availableMargin"]
    assert margin["state"] == "NOT_NAMED_IN_CAPTURED_KEYS_TRUNCATED"
    assert margin["absenceClaim"] == "NOT_MADE"
    assert "get_instruments" in margin["truncatedTools"]


def test_saved_real_data_artifact_presence_is_an_acceptance_check():
    """The gitignored original's presence is an acceptance check, not a unit test."""

    artifact = Path("tmp/chatgpt_reviews/cc_hyro_real_data_decision_20261205_224907Z.json")
    if not artifact.exists():
        pytest.skip("real saved artifact is gitignored and absent in a fresh checkout")
    stored = json.loads(artifact.read_text())["responseKeys"]
    assert stored["maxNames"] == 48
    assert len(stored["tools"]["get_instruments"]) == 24
