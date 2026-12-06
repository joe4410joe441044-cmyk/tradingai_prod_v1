"""Read-only Hyro decision cycle up to, and not including, order transport.

The registered universe is the explicit set confirmed by an official
``get_instruments`` call that included ``symbol``.  The symbol-omitted call
failed (``UNIVERSE_READ_FAILED``, 2026-11-28T01:13:46Z) and is not repeated.

Account eligibility is not inferred from that listing.  Bybit public metadata
is attached only when the documented linear base-coin contract matches the
Hyro quantity, tick and notional constraints exactly.  A missing Hyro reference
price leaves price-deviation compatibility UNKNOWN and does not open execution.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from backend.accounts.models import (
    AccountId,
    AccountIdentity,
    AccountLifecycleState,
    AccountType,
    ExecutionMode,
    ExecutionVenue,
    PropPhase,
)
from backend.auto_market_selection.hyro_official_data import (
    BYBIT_DEMO_DATA_VENUE,
    BybitDemoMarketDataProducer,
    BybitDemoMarketSnapshot,
    HyroOfficialUniverseProducer,
    OfficialInstrumentAuthority,
    OfficialInstrumentEvidence,
    account_environment,
)
from backend.auto_market_selection.kucoin_market_data import (
    KUCOIN_MARKET_DATA_VENUE,
    KucoinMarketDataProducer,
    KucoinMarketSnapshot,
    kucoin_snapshot_from_ticker,
)
from backend.auto_market_selection.provider_universe import QuantityUnit
from backend.execution.adapter_contracts import (
    ExecutionIntent,
    ExecutionOperation,
    OrderSide,
    OrderType,
)
from backend.execution.bybit_public_market import (
    BybitPublicInstrumentSpec,
    PublicMarketBook,
)
from backend.market.kucoin_futures_public import FuturesTicker
from backend.prop_trading.hyro_market_strategy_cycle import (
    UNIVERSE_SCOPE_REGISTERED,
    AccountView,
    HyroUniverseProvider,
    InstrumentContract,
    MarketObservation,
    plan_entry_decision,
    evaluate_position_exit,
    evaluate_strategy_signal,
)
from backend.prop_trading.hyro_provider_runtime import (
    HyroProviderSelectionRuntime,
    OfficialAccountDetail,
    official_account_inputs,
)
from backend.prop_trading.hyro_session_runner import SessionLock, new_session_id
from backend.prop_trading.hyro_strategy_session import (
    SESSION_MODE_OBSERVATION,
    StrategySessionPolicy,
)
from scripts.cc_hyro_universe_observation_runner import (
    FORBIDDEN_TOOLS,
    OBSERVATION_TOOLS,
)


REGISTERED_SYMBOLS = ("BTCUSDT",)
REGISTERED_SCOPE = "RESTRICTED_REGISTERED_ALLOWLIST"
REGISTERED_SCOPE_BASIS = (
    "HYRO_MCP get_instruments symbol=BTCUSDT confirmed "
    "2026-11-28T01:13:46Z; symbol-omitted list failed and is not retried"
)
PROVIDER_WIDE_LIST = "NOT_REQUESTED_PREVIOUSLY_FAILED"
ISOLATED_MM_POLICY = "ISOLATED_SESSION_POLICY"
CYCLE_VERSION = "cc-hyro-real-data-decision/v1"
MUTATION_TOOLS = frozenset(FORBIDDEN_TOOLS) | frozenset({
    "set_margin",
    "set_margin_mode",
    "change_margin",
    "create_trial",
    "purchase_challenge",
    "start_bot",
    "stop_bot",
})


class DecisionCycleError(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass
class PreSendBoundary:
    """Mutation and preview names die here.  The inner transport is not called."""

    inner: Any
    calls: list[str]
    rejected: list[str]
    preview_calls: int = 0
    mutation_calls: int = 0

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.calls = []
        self.rejected = []
        self.preview_calls = 0
        self.mutation_calls = 0

    def initialize_and_list_tools(self):
        return self.inner.initialize_and_list_tools()

    def call_tool_object(self, name: str, arguments: Mapping[str, Any]):
        if name == "preview_order" or name in MUTATION_TOOLS or name not in OBSERVATION_TOOLS:
            self.rejected.append(name)
            if name == "preview_order":
                self.preview_calls += 1
            else:
                self.mutation_calls += 1
            raise DecisionCycleError("MUTATION_REFUSED_BEFORE_TRANSPORT")
        arguments = dict(arguments)
        if name == "get_instruments" and "symbol" not in arguments:
            self.rejected.append(name)
            raise DecisionCycleError("SYMBOL_OMITTED_INSTRUMENT_LIST_REFUSED")
        self.calls.append(name)
        return self.inner.call_tool_object(name, arguments)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise DecisionCycleError("CLOCK_NAIVE")
    return value.astimezone(timezone.utc)


def _phase(stage_type: object) -> PropPhase:
    text = str(stage_type or "").strip().upper()
    if "FREE" in text:
        return PropPhase.FREE_TRIAL
    if "CHALLENGE" in text or "EVALUATION" in text:
        return PropPhase.CHALLENGE
    if "VERIF" in text:
        return PropPhase.VERIFICATION
    if "FUND" in text:
        return PropPhase.FUNDED
    return PropPhase.UNKNOWN


def trial_fingerprint(trial_id: str) -> str:
    return hashlib.sha256(trial_id.encode("utf-8")).hexdigest()[:16]


def isolated_policy(symbols: Sequence[str] = REGISTERED_SYMBOLS) -> StrategySessionPolicy:
    """Session bounds used only by this isolated cycle.  Production MM is untouched."""

    return StrategySessionPolicy(
        max_cycles=1,
        max_session_seconds=180,
        max_monitor_seconds=60,
        loss_budget_usdt=Decimal("1"),
        notional_cap=Decimal("100"),
        leverage=Decimal("1"),
        risk_per_trade_pct=Decimal("0.50"),
        assumed_adverse_percent=Decimal("1.0"),
        single_symbol_exposure_pct=Decimal("10"),
        symbol_allowlist=tuple(symbols),
        session_mode=SESSION_MODE_OBSERVATION,
    )


def _same_decimal(left: Optional[Decimal], right: Optional[Decimal]) -> Optional[bool]:
    if left is None or right is None:
        return None
    return left == right


def constraint_match(
    hyro_contract: Any, spec: BybitPublicInstrumentSpec,
) -> dict[str, Any]:
    """Exact Decimal match.  A missing side stays unknown and does not pass."""

    checks = {
        "qtyStep": _same_decimal(getattr(hyro_contract, "qty_step", None), spec.qty_step),
        "minQty": _same_decimal(getattr(hyro_contract, "min_qty", None), spec.min_order_qty),
        "tickSize": _same_decimal(getattr(hyro_contract, "tick_size", None), spec.tick_size),
        "minNotional": _same_decimal(
            getattr(hyro_contract, "min_notional", None), spec.min_notional,
        ),
    }
    matched = all(value is True for value in checks.values())
    return {
        "matched": matched,
        "checks": checks,
        "quantityUnit": (
            spec.quantity_unit.value if matched else QuantityUnit.UNKNOWN.value
        ),
        "quantityUnitBasis": spec.quantity_unit_basis if matched else "NOT_APPLIED",
        "executionVenue": "HYRO_MCP",
        "dataVenue": BYBIT_DEMO_DATA_VENUE,
    }


def evidence_for_match(
    *,
    spec: BybitPublicInstrumentSpec,
    match: Mapping[str, Any],
    observed_at: datetime,
) -> OfficialInstrumentEvidence:
    verified_unit = match.get("matched") is True
    return OfficialInstrumentEvidence(
        symbol=spec.symbol,
        account_eligible=None,
        account_eligibility_verified=False,
        quantity_unit=spec.quantity_unit if verified_unit else None,
        category=spec.category if verified_unit else None,
        contract_type=spec.contract_type if verified_unit else None,
        base_asset=spec.base_coin if verified_unit else None,
        quote_asset=spec.quote_coin if verified_unit else None,
        settle_asset=spec.settle_coin if verified_unit else None,
        trading_status=spec.status or None,
        maximum_leverage=spec.max_leverage if verified_unit else None,
        observed_at=observed_at,
        provenance=(
            "BYBIT_DEMO_PUBLIC_INSTRUMENTS_INFO|MATCHED_HYRO_CONSTRAINTS"
            if verified_unit else
            "BYBIT_DEMO_PUBLIC_INSTRUMENTS_INFO|CONSTRAINT_MISMATCH"
        ),
    )


def read_registered_universe(
    transport: PreSendBoundary,
    *,
    trial_id: str,
    clock: Callable[[], datetime],
    symbols: Sequence[str] = REGISTERED_SYMBOLS,
):
    reader = HyroUniverseProvider(
        transport,
        trial_public_id=trial_id,
        clock=clock,
        allowlist=tuple(symbols),
        scope=UNIVERSE_SCOPE_REGISTERED,
        max_pages=1,
    )
    return reader.fetch(now=clock())


def _detail_from_account(account: AccountView) -> OfficialAccountDetail:
    flat_exposure = (
        Decimal("0")
        if account.complete and account.flat()
        else None
    )
    reasons = [
        "AVAILABLE_MARGIN_UNKNOWN",
        "POSITION_CAPACITY_UNKNOWN",
        "DAILY_LOSS_LIMIT_UNKNOWN",
        "MAX_DRAWDOWN_UNKNOWN",
        "MAX_LEVERAGE_UNKNOWN",
        "PROP_RULE_LIMITS_NOT_IN_OFFICIAL_READ",
    ]
    if flat_exposure is None:
        reasons.append("OPEN_EXPOSURE_UNKNOWN")
    else:
        reasons.append("OPEN_EXPOSURE_FROM_COMPLETE_FLAT_POSITION_READ")
    return OfficialAccountDetail(
        available_margin=None,
        open_exposure=flat_exposure,
        position_capacity=None,
        pending_orders=account.open_order_count,
        challenge_eligible=bool(account.target_active) if account.complete else None,
        observed_at=account.observed_at,
        freshness="FRESH" if account.complete else "UNKNOWN",
        provenance="HYRO_OFFICIAL_ACCOUNT_READ_OBSERVATION",
        reason_codes=tuple(reasons),
    )


def _intent(decision: Any, *, account_id: AccountId, now: datetime, session_id: str):
    if getattr(decision, "status", None) != "ENTER":
        return None
    if not decision.symbol or not decision.side or not decision.quantity:
        return None
    side = OrderSide.BUY if decision.side == "BUY" else OrderSide.SELL
    return ExecutionIntent(
        account_id=account_id,
        client_order_id=f"{session_id}-{decision.symbol}-{side.value}",
        operation=ExecutionOperation.ENTRY,
        instrument_id=decision.symbol,
        side=side,
        order_type=OrderType.MARKET,
        quantity=decision.quantity,
        reduce_only=False,
        created_at=now,
    )


def _exit_view(account: AccountView, observations: Sequence[MarketObservation], *, now: datetime):
    if account.flat():
        return {
            "mode": "NOT_APPLICABLE",
            "reason": "NO_OPEN_POSITION",
            "authoritative": False,
            "autoClose": False,
        }
    views = []
    by_symbol = {item.symbol: item for item in observations}
    for position in account.positions:
        if position.size == 0:
            continue
        decision = evaluate_position_exit(
            observation=by_symbol.get(position.symbol),
            position=position,
            now=now,
        )
        views.append({
            "symbol": position.symbol,
            "decision": decision.decision,
            "reason": decision.reason,
            "authoritative": False,
            "autoClose": False,
        })
    return {
        "mode": "DECISION_ONLY",
        "positions": views,
        "autoClose": False,
    }


_REQUIRED_STRATEGY_FEATURES = (
    "imbalanceStrength",
    "buyPressure",
    "sellPressure",
    "momentumDirection",
    "momentumWarmupReady",
    "directionPurity",
    "activityRatio",
    "spread",
    "normalizedSpreadQuality",
    "normalizedLiquidityQuality",
    "liquidityCalibrationReady",
    "parameterAuthority",
)


def feature_requirements() -> dict[str, Any]:
    """Existing Micro Edge inputs.  Thresholds are the current builder contract."""

    from backend.aggregation.MicrostructureStateBuilder import MicrostructureStateBuilder
    from backend.prop_trading.hyro_market_strategy_cycle import (
        DEFAULT_MAX_FEATURE_AGE_SECONDS,
    )
    from backend.strategy.normalized_parameters import PAPER_NORMALIZED_CALIBRATION

    parameters = PAPER_NORMALIZED_CALIBRATION["parameters"]
    return {
        "builder": "MicrostructureStateBuilder.build_microstructure_state",
        "parameterScope": "PAPER_ONLY",
        "calibrationId": PAPER_NORMALIZED_CALIBRATION["calibrationId"],
        "orderbookDepth": MicrostructureStateBuilder.ORDERBOOK_AGGREGATION_DEPTH,
        "orderbookLimit": 50,
        "priceSource": "SUCCESSIVE_PUBLIC_ORDERBOOK_MIDS",
        "tradeHistoryRequired": False,
        "websocket": "NOT_USED",
        "samples": 21,
        "cadenceSeconds": parameters["momentumSampleCadenceSeconds"]["value"],
        "warmupSeconds": parameters["momentumMinimumWarmupSeconds"]["value"],
        "minimumSamples": parameters["momentumMinimumSamples"]["value"],
        "windowSeconds": parameters["momentumWindowSeconds"]["value"],
        "volumeHistory": parameters["volumeMinimumHistory"]["value"],
        "observationFreshnessSeconds": DEFAULT_MAX_FEATURE_AGE_SECONDS,
        "bookFreshnessSeconds": 60,
        "zeroFill": "REFUSED",
        "spreadSubstitute": "REFUSED",
    }


def strategy_input_gap(observation: Any) -> dict[str, Any]:
    """Book fields that are present, and strategy fields one book cannot supply."""

    features = getattr(observation, "strategy_features", None) or {}
    if not isinstance(features, Mapping):
        features = {}
    missing = [name for name in _REQUIRED_STRATEGY_FEATURES if name not in features]
    derived: dict[str, str] = {}
    bid = getattr(observation, "best_bid", None)
    ask = getattr(observation, "best_ask", None)
    if isinstance(bid, Decimal) and isinstance(ask, Decimal) and ask >= bid > 0:
        derived["spread"] = format(ask - bid, "f")
    return {
        "readyForStrategy": bool(features) and not missing,
        "missingFeatures": missing,
        "derivedFromBook": derived,
        "orderAuthority": False,
    }


def build_micro_edge_features(books: Sequence[Any]) -> dict[str, Any]:
    """Run the existing builder over a real depth window.  Do not publish a partial state."""

    from backend.aggregation.MicrostructureStateBuilder import MicrostructureStateBuilder
    from backend.strategy.normalized_parameters import PAPER_NORMALIZED_CALIBRATION

    requirements = feature_requirements()
    depth = requirements["orderbookDepth"]
    if len(books) < requirements["samples"]:
        return {
            "ready": False,
            "reason": "WARMUP_WINDOW_INCOMPLETE",
            "sampleCount": len(books),
            "state": None,
            "orderAuthority": False,
        }
    for book in books:
        if len(getattr(book, "bid_levels", ()) or ()) < depth or len(getattr(book, "ask_levels", ()) or ()) < depth:
            return {
                "ready": False,
                "reason": "ORDERBOOK_DEPTH_SHORT",
                "sampleCount": len(books),
                "depth": depth,
                "state": None,
                "orderAuthority": False,
            }
    builder = MicrostructureStateBuilder(PAPER_NORMALIZED_CALIBRATION)
    state = None
    for book in books:
        observed = book.exchange_time or book.received_at
        mid = (book.best_bid + book.best_ask) / Decimal("2")
        state = builder.build_microstructure_state({
            "orderbookBids": {str(price): str(size) for price, size in book.bid_levels},
            "orderbookAsks": {str(price): str(size) for price, size in book.ask_levels},
            "bestBid": str(book.best_bid),
            "bestAsk": str(book.best_ask),
            "lastPrice": str(mid),
            "pricePathDebug": {"marketUpdateTime": observed.timestamp()},
        })
    momentum = state.get("strategyMomentumFeatures") if isinstance(state, Mapping) else None
    if not isinstance(momentum, Mapping) or momentum.get("warmupReady") is not True:
        return {
            "ready": False,
            "reason": "MOMENTUM_WARMUP_INCOMPLETE",
            "sampleCount": len(books),
            "warmup": None if not isinstance(momentum, Mapping) else {
                "sampleCount": momentum.get("sampleCount"),
                "elapsedSeconds": momentum.get("elapsedSeconds"),
                "warmupReason": momentum.get("warmupReason"),
            },
            "state": None,
            "orderAuthority": False,
        }
    if state.get("liquidityCalibrationReady") is not True:
        return {
            "ready": False,
            "reason": "LIQUIDITY_HISTORY_INCOMPLETE",
            "sampleCount": len(books),
            "state": None,
            "orderAuthority": False,
        }
    published = {
        key: value for key, value in state.items()
        if key not in {
            "momentumPersistenceDebug",
            "priceHistoryGenerationDebug",
        }
    }
    return {
        "ready": True,
        "reason": None,
        "sampleCount": len(books),
        "state": published,
        "orderAuthority": False,
    }


def observe_public_feature_window(
    client: Any, symbol: str, *, sleeper: Callable[[float], None],
) -> tuple[Any, dict[str, Any]]:
    """Collect the bounded public window and publish features only when complete."""

    books = client.fetch_feature_window(symbol, sleeper=sleeper)
    features = build_micro_edge_features(books)
    final = books[-1]
    if features["ready"] and features["state"] is not None:
        final = replace(final, strategy_features=features["state"])
    last_levels = {
        "bidLevels": [
            [format(price, "f"), format(size, "f")]
            for price, size in final.bid_levels[:20]
        ],
        "askLevels": [
            [format(price, "f"), format(size, "f")]
            for price, size in final.ask_levels[:20]
        ],
    }
    replay = {
        "samples": [
            {
                "receivedAt": book.received_at.isoformat().replace("+00:00", "Z"),
                "exchangeTime": (
                    book.exchange_time.isoformat().replace("+00:00", "Z")
                    if book.exchange_time is not None else None
                ),
                "mid": format((book.best_bid + book.best_ask) / Decimal("2"), "f"),
                "bidLevels": len(book.bid_levels),
                "askLevels": len(book.ask_levels),
            }
            for book in books
        ],
        "finalDepth": last_levels,
        "valuesArePublic": True,
        "orderAuthority": False,
    }
    return final, {
        "ready": features["ready"],
        "reason": features["reason"],
        "sampleCount": features["sampleCount"],
        "requirements": feature_requirements(),
        "warmup": features.get("warmup"),
        "replay": replay,
        "orderAuthority": False,
    }


def analysis_micro_edge(
    provider_result: Any,
    observations: Sequence[Any],
    *,
    now: datetime,
    strategy: Any = None,
) -> dict[str, Any]:
    """Run Micro Edge on the analysis DTO.  Never builds an intent."""

    handoff = (
        provider_result.to_analysis_handoff()
        if hasattr(provider_result, "to_analysis_handoff") else None
    )
    refused = {
        "status": "REFUSED",
        "orderAuthority": False,
        "intentBuilt": False,
        "signal": None,
    }
    if not isinstance(handoff, Mapping) or handoff.get("kind") != "MARKET_ANALYSIS_ONLY":
        return {**refused, "reason": "ANALYSIS_HANDOFF_MISSING"}
    if (
        handoff.get("orderAuthority") is not False
        or handoff.get("analysisIsExecutionSelection") is not False
    ):
        return {**refused, "reason": "ANALYSIS_CONTRACT_VIOLATION"}
    if handoff.get("analysisRankingStatus") != "RANKED_CANDIDATES_AVAILABLE":
        return {
            "status": "NOT_EVALUATED",
            "reason": handoff.get("analysisRankingStatus") or "NOT_RUN",
            "symbol": None,
            "orderAuthority": False,
            "intentBuilt": False,
            "signal": None,
            "executionSelectedSymbol": handoff.get("selectedSymbol"),
        }
    micro = handoff.get("microEdgeInput")
    if not isinstance(micro, Mapping) or micro.get("mustNotBuildExecutionIntent") is not True:
        return {**refused, "reason": "ANALYSIS_CONTRACT_VIOLATION"}
    symbol = micro.get("symbol")
    observation = next(
        (item for item in observations if getattr(item, "symbol", None) == symbol),
        None,
    )
    if observation is None:
        return {
            "status": "NOT_EVALUATED",
            "reason": "ANALYSIS_OBSERVATION_MISSING",
            "symbol": symbol,
            "orderAuthority": False,
            "intentBuilt": False,
            "signal": None,
            "executionSelectedSymbol": handoff.get("selectedSymbol"),
        }
    gap = strategy_input_gap(observation)
    if not gap["readyForStrategy"]:
        return {
            "status": "NOT_EVALUATED",
            "reason": "STRATEGY_FEATURES_UNAVAILABLE",
            "symbol": symbol,
            "inputGap": gap,
            "orderAuthority": False,
            "intentBuilt": False,
            "signal": None,
            "executionSelectedSymbol": handoff.get("selectedSymbol"),
        }
    signal = evaluate_strategy_signal(observation, now=now, strategy=strategy)
    return {
        "status": "EVALUATED_ANALYSIS_ONLY",
        "reason": signal.reason,
        "symbol": symbol,
        "signal": signal.to_dict(),
        "side": signal.side,
        "inputGap": gap,
        "orderAuthority": False,
        "intentBuilt": False,
        "executionSelectedSymbol": handoff.get("selectedSymbol"),
    }


def cycle_display_model(record: Mapping[str, Any]) -> dict[str, Any]:
    """Separate analysis, execution eligibility, order permission, and observation age."""

    analysis = record.get("analysisMicroEdge") if isinstance(record.get("analysisMicroEdge"), Mapping) else {}
    selection = record.get("providerSelection") if isinstance(record.get("providerSelection"), Mapping) else {}
    micro = record.get("microEdge") if isinstance(record.get("microEdge"), Mapping) else {}
    return {
        "observationKind": "SAVED_SNAPSHOT" if record.get("provenance") == "SAVED_SNAPSHOT_NOT_LIVE" else "CYCLE_RECORD",
        "notLiveObservation": record.get("provenance") == "SAVED_SNAPSHOT_NOT_LIVE",
        "analysisStatus": analysis.get("status"),
        "analysisReason": analysis.get("reason"),
        "analysisSymbol": analysis.get("symbol"),
        "analysisStrategyEvaluated": (
            analysis.get("status") == "EVALUATED_ANALYSIS_ONLY"
            or micro.get("analysisStrategyEvaluated") is True
        ),
        "strategyEvaluated": micro.get("strategyEvaluated") is True,
        "executionStatus": selection.get("status"),
        "executionSelectedSymbol": selection.get("selectedSymbol"),
        "microEdgeStatusIsExecutionDecision": True,
        "orderAuthority": False,
        "orderControlsEnabled": False,
        "botControlsEnabled": False,
        "productionImpact": "NONE",
    }


def authority_resolution_plan() -> dict[str, Any]:
    """Split remaining authority gaps.  A missing captured name is not official absence."""

    return {
        "ccImplemented": (
            "ANALYSIS_DTO_TO_MICRO_EDGE",
            "SPREAD_DERIVED_FROM_SAVED_BOOK",
            "CURRENT_DRAWDOWN_KEPT_AS_OBSERVATION",
        ),
        "formalDerivation": (
            "SPREAD_FROM_BID_ASK",
        ),
        "refusedDerivation": (
            "EQUITY_IS_NOT_AVAILABLE_MARGIN",
            "CORE_25K_IS_NOT_PROP",
            "INSTRUMENT_LISTING_IS_NOT_ACCOUNT_ELIGIBILITY",
            "CURRENT_DRAWDOWN_IS_NOT_MAXIMUM_DRAWDOWN",
        ),
        "nextOfficialReadCanCheckNames": (
            "availableMargin",
            "positionCapacity",
            "dailyLossLimit",
            "maximumDrawdown",
            "maximumLeverage",
            "propRuleSnapshot",
            "accountInstrumentEligibility",
        ),
        "providerQuestionsIfNamesRemainAbsentOrUndefined": (
            "available margin field, unit, and timestamp",
            "remaining position capacity field",
            "daily loss limit and maximum drawdown limit fields",
            "account maximum leverage field",
            "PROP rule snapshot source",
            "per-account instrument eligibility field",
            "whether list_open_orders includes untriggered protective orders",
        ),
        "newBlanketBlockersAdded": (),
    }


def run_decision(
    *,
    identity: AccountIdentity,
    account: AccountView,
    universe_producer: HyroOfficialUniverseProducer,
    observations: Sequence[MarketObservation],
    now: datetime,
    policy: StrategySessionPolicy,
    session_id: str,
    strategy: Any = None,
    prop_evaluation_provider: Any = None,
    target_active: bool = True,
    detail: Optional[OfficialAccountDetail] = None,
    market_data_venue: str = KUCOIN_MARKET_DATA_VENUE,
) -> dict[str, Any]:
    """FF selection, Micro Edge, MM and a pre-send intent.  Nothing is sent."""

    now = _utc(now)
    detail = detail if detail is not None else _detail_from_account(account)

    def account_inputs_provider(*, identity, account, now):
        return official_account_inputs(
            account_identity=identity,
            account=account,
            detail=detail,
            rule_revision=universe_producer.rule_revision,
            now=now,
        )

    runtime = HyroProviderSelectionRuntime(
        account_identity=identity,
        universe_producer=universe_producer,
        market_data_venue=market_data_venue,
        account_inputs_provider=account_inputs_provider,
        prop_evaluation_provider=prop_evaluation_provider,
        policy=policy,
        clock=lambda: now,
    )
    universe = universe_producer.fetch(now=now)
    if not target_active:
        provider_result = runtime.block(
            runtime.evaluate(
                account=account, universe=universe,
                observations=(), now=now,
            ),
            ("TARGET_NOT_ACTIVE",),
        )
        decision = plan_entry_decision(
            (), account=account, now=now, policy=policy,
            provider_selection=provider_result, strategy=strategy,
        )
    else:
        provider_result = runtime.evaluate(
            account=account, universe=universe,
            observations=observations, now=now,
        )
        gate = runtime.revalidate(
            provider_result, account=account, observations=observations,
            universe=universe, now=now,
        )
        if not gate.get("actionable", False):
            provider_result = runtime.block(
                provider_result, gate.get("reasons", ()),
            )
        decision = plan_entry_decision(
            observations, account=account, now=now, policy=policy,
            provider_selection=provider_result, strategy=strategy,
        )
        execution_gate = gate
    if target_active:
        pass
    else:
        execution_gate = {
            "actionable": False,
            "reasons": ["TARGET_NOT_ACTIVE"],
            "orderAuthority": False,
        }
    intent = None if not target_active else _intent(
        decision, account_id=identity.account_id, now=now, session_id=session_id,
    )
    analysis = analysis_micro_edge(
        provider_result, observations if target_active else (),
        now=now, strategy=strategy,
    )
    if analysis.get("intentBuilt") is not False or analysis.get("orderAuthority") is not False:
        analysis = {
            "status": "REFUSED",
            "reason": "ANALYSIS_CONTRACT_VIOLATION",
            "orderAuthority": False,
            "intentBuilt": False,
            "signal": None,
        }
    status = _cycle_status(decision, intent, target_active=target_active)
    return {
        "cycleVersion": CYCLE_VERSION,
        "sessionId": session_id,
        "mmPolicy": ISOLATED_MM_POLICY,
        "policy": policy.to_dict(),
        "accountEnvironment": account_environment(identity),
        "universe": {
            "status": universe.status,
            "scope": universe.scope,
            "completeness": universe.provider_snapshot.completeness.value,
            "symbols": list(universe.symbols),
            "instrumentCount": len(universe.instruments),
            "providerComplete": universe.provider_complete,
            "accountVerified": universe.account_verified,
            "reasonCodes": list(universe.reason_codes),
            "registeredScope": REGISTERED_SCOPE,
            "registeredScopeBasis": REGISTERED_SCOPE_BASIS,
            "providerWideList": PROVIDER_WIDE_LIST,
            "rejections": {
                symbol: list(reasons)
                for symbol, reasons in dict(universe.rejections).items()
            },
        },
        "providerSelection": {
            "status": getattr(getattr(provider_result, "status", None), "value", None),
            "selectedSymbol": getattr(provider_result, "selected_symbol", None),
            "selectedRank": getattr(provider_result, "selected_rank", None),
            "fallbackApplied": getattr(provider_result, "fallback_applied", None),
            "rankedSymbols": list(getattr(provider_result, "ranked_symbols", ()) or ()),
            "reasonCodes": list(getattr(provider_result, "reason_codes", ()) or ()),
            "evaluatedCount": getattr(provider_result, "evaluated_count", None),
            "marketEligibleCount": getattr(provider_result, "market_eligible_count", None),
            "marketRejectedCount": getattr(provider_result, "market_rejected_count", None),
            "executionEligibleCount": getattr(provider_result, "execution_eligible_count", None),
            "executionUnknownCount": getattr(provider_result, "execution_unknown_count", None),
            "executionRejectedCount": getattr(provider_result, "execution_rejected_count", None),
            "skippedCandidates": [
                {
                    "symbol": item.get("symbol"),
                    "outcome": item.get("outcome"),
                    "reasonCodes": list(item.get("reasonCodes") or ()),
                }
                for item in (getattr(provider_result, "skipped_candidates", ()) or ())
                if isinstance(item, Mapping)
            ],
            "analysisRankedSymbols": list(
                getattr(provider_result, "analysis_ranked_symbols", ()) or ()
            ),
            "analysisTopSymbol": getattr(provider_result, "analysis_top_symbol", None),
            "analysisRankingStatus": getattr(
                provider_result, "analysis_ranking_status", "NOT_RUN",
            ),
            "executionOutcomes": [
                {
                    "symbol": item.get("symbol"),
                    "outcome": item.get("outcome"),
                    "reasonCodes": list(item.get("reasonCodes") or ()),
                }
                for item in (getattr(provider_result, "execution_outcomes", ()) or ())
                if isinstance(item, Mapping)
            ],
            "orderAuthority": False,
        },
        "executionRevalidation": execution_gate,
        "analysisPipeline": analysis_pipeline_record(decision, provider_result),
        "analysisMicroEdge": analysis,
        "microEdge": {
            "reached": True,
            "strategyEvaluated": decision.signal is not None,
            "status": decision.status,
            "statusSource": "EXECUTION_DECISION",
            "reason": decision.reason,
            "signal": decision.signal.to_dict() if decision.signal else None,
            "side": decision.side,
            "analysisStrategyEvaluated": analysis.get("status") == "EVALUATED_ANALYSIS_ONLY",
            "analysisReason": analysis.get("reason"),
            "orderSent": False,
        },
        "moneyManagement": {
            "authority": ISOLATED_MM_POLICY,
            "productionConfigChanged": False,
            "status": decision.status if decision.status in {
                "MM_BLOCK", "NO_VALID_QUANTITY", "ENTER",
            } else "NOT_SIZED",
            "reason": decision.reason,
            "quantity": (
                format(decision.quantity, "f") if decision.quantity is not None else None
            ),
            "sizing": decision.sizing.to_dict() if decision.sizing else None,
        },
        "executionIntent": {
            "built": intent is not None,
            "operation": intent.operation.value if intent is not None else None,
            "reduceOnly": intent.reduce_only if intent is not None else None,
            "sent": False,
            "clientOrderId": intent.client_order_id if intent is not None else None,
        },
        "preSend": {
            "boundary": "MUTATION_REFUSED_BEFORE_TRANSPORT",
            "previewCalls": 0,
            "mutationCalls": 0,
        },
        "exit": _exit_view(account, observations if target_active else (), now=now),
        "cycleStatus": status,
        "orderAuthority": False,
    }


def _cycle_status(decision: Any, intent: Any, *, target_active: bool) -> str:
    if not target_active:
        return "DATA_UNAVAILABLE"
    status = getattr(decision, "status", None)
    mapping = {
        "NO_EXECUTABLE_SYMBOL": "NO_EXECUTABLE_SYMBOL",
        "DATA_UNAVAILABLE": "DATA_UNAVAILABLE",
        "NO_TRADE": "NO_TRADE",
        "MM_BLOCK": "MM_BLOCKED",
        "NO_VALID_QUANTITY": "NO_VALID_QUANTITY",
        "ENTER": "READY_FOR_BOUNDED_EXECUTION_REVIEW",
    }
    if status == "ENTER" and intent is None:
        return "MM_BLOCKED"
    return mapping.get(status, "DATA_UNAVAILABLE")


_SCHEMA_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,64}$")
_DISCOVERY_TOOLS = frozenset({
    "get_challenge",
    "get_stage_metrics",
    "get_instruments",
    "list_open_orders",
    "list_positions",
})
_DESCRIPTION_MARKERS = (
    "resting", "untriggered", "nextpagecursor", "pagination", "cursor",
)
_MAX_SCHEMA_NAMES = 24
_MAX_RESPONSE_KEYS = 48
_RESPONSE_KEY_DEPTH = 3
_MAX_DISCOVERY_TOOLS = 8


def _schema_names(schema: object) -> list[str]:
    if not isinstance(schema, Mapping):
        return []
    properties = schema.get("properties")
    if not isinstance(properties, Mapping):
        return []
    names: list[str] = []
    for name in properties:
        if isinstance(name, str) and _SCHEMA_NAME.fullmatch(name):
            names.append(name)
        if len(names) >= _MAX_SCHEMA_NAMES:
            break
    return names


def _required_names(schema: object) -> list[str]:
    if not isinstance(schema, Mapping) or not isinstance(schema.get("required"), list):
        return []
    names: list[str] = []
    for name in schema["required"]:
        if isinstance(name, str) and _SCHEMA_NAME.fullmatch(name):
            names.append(name)
        if len(names) >= _MAX_SCHEMA_NAMES:
            break
    return names


def project_discovery(
    tools: Sequence[Any], *, observed_at: datetime, source: str,
) -> dict[str, Any]:
    """Allowlisted tools/list projection.  Output fields are not inferred."""

    projected: list[dict[str, Any]] = []
    omitted = 0
    for tool in tools:
        if len(projected) >= _MAX_DISCOVERY_TOOLS:
            omitted += 1
            continue
        name = getattr(tool, "name", None)
        if name not in _DISCOVERY_TOOLS:
            omitted += 1
            continue
        input_schema = getattr(tool, "input_schema", None)
        output_schema = getattr(tool, "output_schema", None)
        description = getattr(tool, "description", None)
        text = description.lower() if isinstance(description, str) else ""
        input_names = _schema_names(input_schema)
        output_present = isinstance(output_schema, Mapping)
        output_names = _schema_names(output_schema) if output_present else None
        projected.append({
            "name": name,
            "inputSchemaPresent": isinstance(input_schema, Mapping),
            "outputSchemaPresent": output_present,
            "inputRequired": _required_names(input_schema),
            "inputPropertyNames": input_names,
            "outputPropertyNames": output_names,
            "pagination": {
                "inputCursor": any(
                    item in input_names for item in ("cursor", "nextPageCursor")
                ),
                "outputCursor": (
                    None if output_names is None else any(
                        item in output_names for item in ("cursor", "nextPageCursor")
                    )
                ),
                "completion": (
                    "UNKNOWN_NO_OUTPUT_SCHEMA"
                    if not output_present else
                    "OUTPUT_SCHEMA_PRESENT_COMPLETION_NOT_INFERRED"
                ),
            },
            "descriptionPresent": isinstance(description, str) and bool(description),
            "descriptionMarkers": [
                marker for marker in _DESCRIPTION_MARKERS if marker in text
            ],
        })
    return {
        "observedAt": observed_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": source,
        "binding": "TRIAL_FINGERPRINT_ON_TARGET",
        "toolCountProjected": len(projected),
        "toolCountOmitted": omitted,
        "tools": projected,
    }


def response_key_report(
    payload: object, *, depth: int = _RESPONSE_KEY_DEPTH, max_names: int = _MAX_RESPONSE_KEYS,
) -> dict[str, Any]:
    """Key names only.  The walk continues so a cap is visible as truncation."""

    names: list[str] = []
    seen: set[str] = set()

    def walk(value: object, level: int) -> None:
        if level > depth or not isinstance(value, Mapping):
            return
        for key, child in value.items():
            if isinstance(key, str) and _SCHEMA_NAME.fullmatch(key) and key not in seen:
                seen.add(key)
                if len(names) < max_names:
                    names.append(key)
            if isinstance(child, Mapping):
                walk(child, level + 1)
            elif isinstance(child, list) and child and isinstance(child[0], Mapping):
                walk(child[0], level + 1)

    walk(payload, 1)
    return {
        "names": names,
        "savedCount": len(names),
        "totalCount": len(seen),
        "truncated": len(seen) > len(names),
        "depth": depth,
        "maxNames": max_names,
    }


def project_response_keys(payload: object, *, depth: int = _RESPONSE_KEY_DEPTH) -> list[str]:
    """Saved key names.  Values, including balances and identifiers, are dropped."""

    return list(response_key_report(payload, depth=depth)["names"])


def public_book_replay(book: Any, *, evaluation_time: datetime) -> Optional[dict[str, Any]]:
    """Public top of book at the post-read evaluation time.  Not an order."""

    if book is None:
        return None
    evaluated = evaluation_time.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    exchange = getattr(book, "exchange_time", None)
    received = getattr(book, "received_at", None)
    return {
        "symbol": getattr(book, "symbol", None),
        "bestBid": format(book.best_bid, "f"),
        "bestAsk": format(book.best_ask, "f"),
        "bidSize": format(book.bid_size, "f"),
        "askSize": format(book.ask_size, "f"),
        "lastPrice": format(book.last_price, "f"),
        "exchangeTime": (
            exchange.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
            if isinstance(exchange, datetime) else None
        ),
        "receivedAt": (
            received.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
            if isinstance(received, datetime) else None
        ),
        "evaluationTime": evaluated,
        "sequence": getattr(book, "sequence", None),
        "dataVenue": getattr(book, "data_venue", None),
        "source": "BYBIT_DEMO_PUBLIC_REST",
        "orderAuthority": False,
    }


def conditional_order_completeness(
    *,
    called: bool,
    challenge_argument: bool,
    paging_status: Optional[str],
    pages: Optional[int],
    official_scope_confirmed: bool,
) -> str:
    """Conditional completeness needs scope, arguments, paging and a finished call.

    A description keyword match is not ``official_scope_confirmed``.
    """

    paging_done = (
        paging_status == "CONFIRMED_TERMINAL"
        and type(pages) is int
        and pages >= 1
    )
    if (
        called
        and challenge_argument
        and paging_done
        and official_scope_confirmed
    ):
        return "COMPLETE"
    return "UNKNOWN"


def authority_gap_report() -> tuple[dict[str, str], ...]:
    """Confirmed read contract only.  Missing limits are not derived."""

    return (
        {
            "item": "availableMargin",
            "requirementClass": "TRADINGAI_MM_REQUIRED",
            "decisionMeaning": "MM available capital and max position notional",
            "officialInput": "OfficialAccountInputs.available_margin",
            "officialPublication": "PUBLIC_DOCS_DO_NOT_NAME_THIS_FIELD",
            "acquisition": "SAVED_TOOL_SCHEMA_UNINVESTIGATED",
            "derivation": "REFUSED",
            "stopStage": "MM_EXECUTION_ELIGIBILITY",
        },
        {
            "item": "positionCapacity",
            "requirementClass": "TRADINGAI_MM_REQUIRED",
            "decisionMeaning": "remaining position slots for a new entry",
            "officialInput": "CapitalEligibilityContract.remaining_position_capacity",
            "officialPublication": "PUBLIC_DOCS_DO_NOT_NAME_THIS_FIELD",
            "acquisition": "SAVED_TOOL_SCHEMA_UNINVESTIGATED",
            "derivation": "REFUSED",
            "stopStage": "MM_EXECUTION_ELIGIBILITY",
        },
        {
            "item": "dailyLossLimit",
            "requirementClass": "TRADINGAI_PROP_INPUT_NOT_IN_COMPLETE",
            "decisionMeaning": "PROP daily loss limit",
            "officialInput": "OfficialAccountInputs.daily_loss_limit",
            "officialPublication": "PUBLIC_DOCS_DO_NOT_NAME_THIS_FIELD",
            "acquisition": "SAVED_TOOL_SCHEMA_UNINVESTIGATED",
            "derivation": "REFUSED",
            "stopStage": "NOT_AN_ENTRY_LOCK_BY_ITSELF",
        },
        {
            "item": "maximumDrawdown",
            "requirementClass": "TRADINGAI_PROP_INPUT_NOT_IN_COMPLETE",
            "decisionMeaning": "PROP maximum drawdown limit",
            "officialInput": "OfficialAccountInputs.maximum_drawdown",
            "officialPublication": "CURRENT_DRAWDOWN_IS_OBSERVED_NOT_A_LIMIT",
            "acquisition": "SAVED_TOOL_SCHEMA_UNINVESTIGATED",
            "derivation": "REFUSED",
            "stopStage": "NOT_AN_ENTRY_LOCK_BY_ITSELF",
        },
        {
            "item": "maximumLeverage",
            "requirementClass": "ADAPTER_RECORDED_UNKNOWN",
            "decisionMeaning": "Hyro account leverage limit",
            "officialInput": "OfficialAccountInputs.maximum_leverage",
            "officialPublication": "INSTRUMENT_MAX_LEVERAGE_IS_NOT_ACCOUNT_LIMIT",
            "acquisition": "SAVED_TOOL_SCHEMA_UNINVESTIGATED",
            "derivation": "REFUSED",
            "stopStage": "NOT_AN_ENTRY_LOCK_BY_ITSELF",
        },
        {
            "item": "propRuleSnapshot",
            "requirementClass": "TRADINGAI_PROP_REQUIRED",
            "decisionMeaning": "official PROP entry permission",
            "officialInput": "PropRuleEvaluation",
            "officialPublication": "PUBLIC_DOCS_DO_NOT_NAME_A_RULE_TOOL",
            "acquisition": "SAVED_TOOL_SCHEMA_UNINVESTIGATED",
            "derivation": "REFUSED_CORE_25K_IS_NOT_PROP",
            "stopStage": "PROP_EXECUTION_ELIGIBILITY",
        },
        {
            "item": "conditionalOpenOrders",
            "requirementClass": "TRADINGAI_FLATNESS_REQUIRED",
            "decisionMeaning": "untriggered resting orders included in flatness",
            "officialInput": "list_open_orders scope plus terminal paging",
            "officialPublication": "ORDER_TYPES_PUBLISHED_TOOL_SCOPE_NOT_PUBLISHED",
            "acquisition": "CALL_AND_PAGING_KNOWN_SCOPE_UNKNOWN",
            "derivation": "KEYWORD_MATCH_REFUSED",
            "stopStage": "FLATNESS_CLAIM",
        },
        {
            "item": "hyroReferencePrice",
            "requirementClass": "TRADINGAI_COMPATIBILITY_REQUIRED",
            "decisionMeaning": "execution-venue price for deviation compatibility",
            "officialInput": "preview estimatedFillPrice fillPrice price markPrice",
            "officialPublication": "LOCAL_PREVIEW_CONTRACT_ONLY",
            "acquisition": "NOT_FETCHED_PREVIEW_FORBIDDEN",
            "derivation": "REFUSED",
            "stopStage": "PRICE_DEVIATION_COMPATIBILITY",
        },
        {
            "item": "accountInstrumentEligibility",
            "requirementClass": "TRADINGAI_EXECUTION_REQUIRED",
            "decisionMeaning": "this account may trade the listed symbol",
            "officialInput": "OfficialInstrumentEvidence.account_eligible",
            "officialPublication": "LISTING_IS_NOT_ELIGIBILITY_IN_LOCAL_CONTRACT",
            "acquisition": "SAVED_TOOL_SCHEMA_UNINVESTIGATED",
            "derivation": "REFUSED",
            "stopStage": "EXECUTION_ELIGIBILITY",
        },
    )


def analysis_pipeline_record(decision: Any, provider_result: Any) -> dict[str, Any]:
    """Separate an FF analysis from order permission.

    FF evaluates Micro Edge only after status SELECTED.  Ranking keeps
    scanner-eligible symbols, and that flag already includes execution locks.
    The provider result does not name the market-eligible symbols.  This record
    does not choose a symbol and does not create an intent.
    """

    ranked = tuple(getattr(provider_result, "ranked_symbols", ()) or ())
    evaluated = getattr(provider_result, "evaluated_count", None)
    base = {
        "marketEligibleCount": getattr(provider_result, "market_eligible_count", None),
        "rankedCount": len(ranked),
        "evaluatedCount": evaluated,
        "orderAuthority": False,
    }
    if decision.signal is not None:
        return {
            "status": "EVALUATED_ON_EXECUTION_SELECTION",
            "provenance": "FF_SELECTED_SYMBOL",
            **base,
        }
    gap = (
        "RANKING_REQUIRES_SCANNER_ELIGIBLE;"
        "SCANNER_ELIGIBLE_INCLUDES_EXECUTION_LOCKS;"
        "RESULT_OMITS_MARKET_ELIGIBLE_SYMBOLS"
    )
    if evaluated == 0:
        gap += ";NO_SYMBOL_REACHED_SCANNER"
    return {
        "status": "NOT_EVALUATED",
        "provenance": "FF_CONTRACT",
        "reason": "FF_STRATEGY_REQUIRES_SELECTED_STATUS",
        "directCause": "NO_SYMBOL_REACHED_SCANNER" if evaluated == 0 else None,
        "ffGap": gap,
        **base,
    }


_DERIVED_SELECTION_REASONS = (
    "SELECTION_NOT_ACTIONABLE",
    "MM_ENTRY_LOCKED",
    "PROP_AUTHORITY_UNAVAILABLE",
    "LIQUIDITY_NOT_EVALUATED",
)
_FIELD_ALIASES = {
    "availableMargin": ("availableMargin", "availableBalance", "marginBalance"),
    "positionCapacity": ("positionCapacity", "maxPositions", "remainingPositionCapacity"),
    "dailyLossLimit": ("dailyLossLimit", "maxDailyLoss"),
    "maximumDrawdown": ("maximumDrawdown", "maxDrawdown"),
    "maximumLeverage": ("maximumLeverage", "accountLeverage"),
    "propRuleSnapshot": ("propRules", "ruleSnapshot"),
    "accountInstrumentEligibility": ("accountEligible", "accountEligibility"),
}
_OBSERVED_NAMES_NOT_LIMITS = (
    "currentDrawdown",
    "currentLoss",
    "drawdownPivot",
    "leverageFilter",
    "maxLeverage",
    "minLeverage",
    "leverageStep",
    "isUserCompliant",
    "initialBalance",
)


def _parse_utc(value: object) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


_LEGACY_RESPONSE_KEY_SLICE = 24


def _stored_key_names(
    tool_keys: object, response_keys: Mapping[str, Any], name_limit: int,
) -> tuple[list[str], bool]:
    """A full name list is not implied by a cap that the recorder did not reach."""

    if isinstance(tool_keys, Mapping):
        names = [item for item in tool_keys.get("names") or () if isinstance(item, str)]
        if isinstance(tool_keys.get("truncated"), bool):
            return names, tool_keys["truncated"]
        saved = tool_keys.get("savedCount")
        total = tool_keys.get("totalCount")
        if type(saved) is int and type(total) is int:
            return names, total > saved
        return names, len(names) >= name_limit
    if not isinstance(tool_keys, list):
        return [], False
    names = [item for item in tool_keys if isinstance(item, str)]
    legacy_slice = (
        response_keys.get("maxNames") == _MAX_RESPONSE_KEYS
        and len(names) == _LEGACY_RESPONSE_KEY_SLICE
        and "truncated" not in response_keys
    )
    return names, legacy_slice or len(names) >= name_limit


def capture_field_findings(
    discovery: Mapping[str, Any], response_keys: Mapping[str, Any],
) -> dict[str, Any]:
    """Classify captured names.  A missing name is not an official absence."""

    raw_limit = response_keys.get("maxNames", _MAX_RESPONSE_KEYS)
    name_limit = raw_limit if type(raw_limit) is int and raw_limit > 0 else _MAX_RESPONSE_KEYS
    tools = {
        item.get("name"): item
        for item in discovery.get("tools") or ()
        if isinstance(item, Mapping) and isinstance(item.get("name"), str)
    }
    stored = response_keys.get("tools") if isinstance(response_keys.get("tools"), Mapping) else {}
    items = []
    for item, aliases in _FIELD_ALIASES.items():
        named = []
        truncated = []
        complete = []
        for tool_name, tool_keys in stored.items():
            names, is_truncated = _stored_key_names(tool_keys, response_keys, name_limit)
            if any(alias in names for alias in aliases):
                named.append(tool_name)
            elif is_truncated:
                truncated.append(tool_name)
            else:
                complete.append(tool_name)
        schema_named = []
        output_absent = []
        for tool_name, tool in tools.items():
            if tool.get("outputSchemaPresent") is not True:
                output_absent.append(tool_name)
                continue
            names = tool.get("outputPropertyNames") or ()
            if any(alias in names for alias in aliases):
                schema_named.append(tool_name)
        if named or schema_named:
            state = "NAMED_IN_CAPTURE"
        elif truncated:
            state = "NOT_NAMED_IN_CAPTURED_KEYS_TRUNCATED"
        else:
            state = "NOT_NAMED_IN_COMPLETE_CAPTURED_KEYS"
        items.append({
            "item": item,
            "state": state,
            "absenceClaim": "NOT_MADE",
            "namedIn": named,
            "truncatedTools": truncated,
            "completeToolsWithoutName": complete,
            "outputSchemaAbsent": output_absent,
        })
    order_keys, _order_truncated = _stored_key_names(
        stored.get("list_open_orders"), response_keys, name_limit,
    )
    order_tool = tools.get("list_open_orders") or {}
    items.append({
        "item": "conditionalOpenOrders",
        "state": (
            "CONTAINER_KEYS_COMPLETE_ROW_SCHEMA_NOT_OBSERVED"
            if {"category", "list", "nextPageCursor"} <= set(order_keys)
            and len(order_keys) < name_limit
            else "ROW_OR_CONTAINER_KEYS_INCOMPLETE"
        ),
        "absenceClaim": "NOT_MADE",
        "scope": "UNKNOWN",
        "pagingKeyPresent": "nextPageCursor" in order_keys,
        "outputSchemaPresent": order_tool.get("outputSchemaPresent") is True,
        "descriptionMarkersAreNotScope": True,
    })
    return {
        "absenceClaim": "NOT_MADE",
        "observedNamesNotUsedAsLimits": [
            name for name in _OBSERVED_NAMES_NOT_LIMITS
            if any(name in _stored_key_names(keys, response_keys, name_limit)[0] for keys in stored.values())
        ],
        "items": items,
    }


def offline_saved_cycle_analysis(record: Mapping[str, Any]) -> dict[str, Any]:
    """Re-read one saved cycle at its own timestamp.  Not a live pass."""

    encoded = json.dumps(record, default=str).lower()
    if any(word in encoded for word in ("token", "authorization", "trialpublicid", "secret")):
        raise DecisionCycleError("DISPLAY_SECRET_REJECTED")
    market = record.get("marketData") if isinstance(record.get("marketData"), Mapping) else {}
    replay = market.get("replay") if isinstance(market.get("replay"), Mapping) else {}
    book = {
        name: replay.get(name, market.get(name))
        for name in ("bestBid", "bestAsk", "bidSize", "askSize")
    }
    reasons: list[str] = []
    if market.get("observationCount") in (0, None) and not replay:
        reasons.append("MARKET_OBSERVATION_NOT_STORED")
    for name, value in book.items():
        if value is None:
            reasons.append("MISSING_" + name.upper())
    evaluation = _parse_utc(record.get("generatedAtUtc"))
    replay_evaluation = _parse_utc(replay.get("evaluationTime"))
    exchange = _parse_utc(replay.get("exchangeTime") or market.get("exchangeTime"))
    if (
        evaluation is not None and replay_evaluation is not None
        and evaluation != replay_evaluation
    ):
        reasons.append("REPLAY_EVALUATION_TIME_MISMATCH")
    age = None
    freshness = "NOT_STORED"
    clock = replay_evaluation or (evaluation if replay else None)
    if clock is not None and exchange is not None and "MISSING_BESTBID" not in reasons:
        age = (clock - exchange).total_seconds()
        if age < 0 or age > 60:
            freshness = "NOT_FRESH"
            reasons.append("PUBLIC_MARKET_OBSERVATION_NOT_FRESH")
        else:
            freshness = "FRESH"
    selection = record.get("providerSelection") if isinstance(record.get("providerSelection"), Mapping) else {}
    codes = [str(item) for item in selection.get("reasonCodes") or ()]
    direct: list[str] = []
    derived = [item for item in codes if item in _DERIVED_SELECTION_REASONS]
    if selection.get("evaluatedCount") == 0 and "NO_ELIGIBLE_MARKET" in codes:
        direct.extend(["NO_SYMBOL_REACHED_SCANNER", "NO_ELIGIBLE_MARKET"])
    else:
        direct.extend(item for item in codes if item not in _DERIVED_SELECTION_REASONS)
    for item in selection.get("executionOutcomes") or ():
        if not isinstance(item, Mapping):
            continue
        for code in item.get("reasonCodes") or ():
            text = str(code)
            if text not in _DERIVED_SELECTION_REASONS and text not in direct:
                direct.append(text)
    micro = record.get("microEdge") if isinstance(record.get("microEdge"), Mapping) else {}
    money = record.get("moneyManagement") if isinstance(record.get("moneyManagement"), Mapping) else {}
    analysis_edge = record.get("analysisMicroEdge") if isinstance(record.get("analysisMicroEdge"), Mapping) else {}
    feature_window = market.get("featureWindow") if isinstance(market.get("featureWindow"), Mapping) else {}
    if any(item.startswith("MISSING_") or item == "MARKET_OBSERVATION_NOT_STORED" for item in reasons):
        status = "IMPOSSIBLE"
    elif freshness == "NOT_FRESH":
        status = "NOT_FRESH"
    elif analysis_edge.get("status") == "EVALUATED_ANALYSIS_ONLY":
        status = "BOOK_REPLAYABLE_ANALYSIS_EVALUATED"
    else:
        status = "BOOK_REPLAYABLE_STRATEGY_NOT_EVALUATED"
    return {
        "provenance": "SAVED_SNAPSHOT_NOT_LIVE",
        "evaluationTime": record.get("generatedAtUtc"),
        "bookFreshness": freshness,
        "bookAgeSeconds": age,
        "analysisStatus": status,
        "reasons": reasons,
        "directSelectionBlockers": direct,
        "derivedReasons": derived,
        "microEdge": "EVALUATED" if micro.get("strategyEvaluated") is True else "SKIPPED",
        "microEdgeStatusSource": micro.get("statusSource") or (
            "EXECUTION_DECISION" if micro.get("strategyEvaluated") is False else None
        ),
        "analysisStrategyEvaluated": analysis_edge.get("status") == "EVALUATED_ANALYSIS_ONLY",
        "analysisMicroEdgeStatus": analysis_edge.get("status"),
        "analysisMicroEdgeReason": analysis_edge.get("reason"),
        "executionStatus": selection.get("status"),
        "moneyManagement": money.get("status") or "NOT_RECORDED",
        "strategyFeatures": "STORED" if feature_window.get("ready") is True else "NOT_STORED",
        "analysisContract": (
            "PRESENT" if "analysisRankedSymbols" in selection else "NOT_IN_ARTIFACT"
        ),
        "newConnectionPass": False,
        "orderAuthority": False,
    }


def sequence_gap(previous: Optional[int], current: Optional[int]) -> Optional[bool]:
    """True when the update id does not move backwards.  None stays unknown."""

    if previous is None or current is None:
        return None
    return current >= previous


def public_observations(
    books: Sequence[PublicMarketBook],
    *,
    execution_venue: str,
    now: datetime,
) -> dict[str, MarketObservation]:
    snapshots = {}
    for book in books:
        if book.exchange_time is None:
            continue
        age = (now - book.exchange_time).total_seconds()
        if age < 0 or age > 60:
            continue
        if book.data_venue != BYBIT_DEMO_DATA_VENUE:
            continue
        snapshots[book.symbol] = book.snapshot()
    source = _SnapshotSource(snapshots)
    return dict(BybitDemoMarketDataProducer(
        source, execution_venue=execution_venue,
    ).produce(tuple(snapshots), now=now))


class _SnapshotSource:
    data_venue = BYBIT_DEMO_DATA_VENUE

    def __init__(self, snapshots: Mapping[str, BybitDemoMarketSnapshot]) -> None:
        self._snapshots = dict(snapshots)

    def snapshot(self, symbols: Sequence[str], *, now: datetime):
        return {
            symbol: self._snapshots[symbol]
            for symbol in symbols
            if symbol in self._snapshots
        }


class _KucoinSnapshotSource:
    """In-memory KuCoin source backed by already-normalized snapshots."""

    data_venue = KUCOIN_MARKET_DATA_VENUE

    def __init__(self, snapshots: Mapping[str, KucoinMarketSnapshot]) -> None:
        self._snapshots = dict(snapshots)

    def snapshot(self, symbols: Sequence[str], *, now: datetime):
        return {
            symbol: self._snapshots[symbol]
            for symbol in symbols
            if symbol in self._snapshots
        }


def kucoin_observations(
    tickers: Sequence[FuturesTicker],
    *,
    execution_venue: str,
    now: datetime,
    contracts: Optional[Mapping[str, InstrumentContract]] = None,
) -> dict[str, MarketObservation]:
    """Reuse the existing KuCoin public tickers for the common analysis path.

    This is the runtime reuse point that mirrors ``public_observations`` for the
    Bybit feed: the existing KuCoin public pipeline's ``FuturesTicker`` (already
    produced by ``KucoinFuturesPublicClient`` / ``MarketScanner``) is converted
    into CC ``MarketObservation`` objects with
    ``data_venue=KUCOIN_FUTURES_PUBLIC`` and ``venue=execution_venue`` (HYRO_MCP).
    Only the official Hyro execution ``InstrumentContract`` is attached; a
    missing contract leaves ``contract=None`` so the selection gate fails closed
    (``EXECUTION_CONTRACT_MISSING``) instead of inventing KuCoin contract terms.
    """

    snapshots: dict[str, KucoinMarketSnapshot] = {}
    for ticker in tickers:
        if not isinstance(ticker, FuturesTicker):
            continue
        snapshot = kucoin_snapshot_from_ticker(ticker, observed_at=now)
        snapshots[snapshot.symbol] = snapshot
    source = _KucoinSnapshotSource(snapshots)
    return dict(KucoinMarketDataProducer(
        source,
        execution_venue=execution_venue,
        contracts=contracts,
    ).produce(tuple(snapshots), now=now))


def observations_for_universe(
    observations: Mapping[str, MarketObservation], universe_symbols: Sequence[str],
) -> tuple[MarketObservation, ...]:
    allowed = {symbol.upper() for symbol in universe_symbols}
    return tuple(
        item for symbol, item in observations.items() if symbol.upper() in allowed
    )


def anonymized_display(record: Mapping[str, Any]) -> dict[str, Any]:
    """Saved snapshot for an isolated read model.  Not a live observation."""

    blocked = ("token", "authorization", "trialpublicid", "secret")
    encoded = json.dumps(record, default=str).lower()
    if any(word in encoded for word in blocked):
        raise DecisionCycleError("DISPLAY_SECRET_REJECTED")
    return {
        "observationKind": "SAVED_SNAPSHOT",
        "notLiveObservation": True,
        "generatedAtUtc": record.get("generatedAtUtc"),
        "source": record.get("source"),
        "cycleStatus": record.get("cycleStatus"),
        "registeredScope": REGISTERED_SCOPE,
        "symbols": list(
            (record.get("universe") or {}).get("symbols") or []
        ),
        "providerSelectionStatus": (
            (record.get("providerSelection") or {}).get("status")
        ),
        "microEdgeStatus": (record.get("microEdge") or {}).get("status"),
        "orderAuthority": False,
        "productionImpact": "NONE",
    }


def atomic_private_json(path: Path, payload: Mapping[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = (json.dumps(payload, sort_keys=True, default=str) + "\n").encode("utf-8")
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)
    os.chmod(path, 0o600)
    return path


def load_private_json(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise DecisionCycleError("STATE_INVALID")
    return value


def restart_disposition(previous: Optional[Mapping[str, Any]]) -> str:
    """A new session id cannot clear an unresolved send."""

    if not previous:
        return "FRESH"
    send_state = str(previous.get("sendState") or "")
    if send_state in {"UNKNOWN", "UNKNOWN_SEND", "SENT_UNCONFIRMED"}:
        return "RECONCILE_ONLY"
    if previous.get("mutationCalls"):
        return "RECONCILE_ONLY"
    return "FRESH"


def acquire_cycle_lock(path: Path) -> SessionLock:
    lock = SessionLock(path)
    lock.__enter__()
    return lock


def release_cycle_lock(lock: SessionLock) -> None:
    lock.__exit__(None, None, None)


def new_cycle_session_id(now: datetime) -> str:
    return new_session_id(now)


def identity_for_stage(now: datetime, stage_type: object) -> AccountIdentity:
    return AccountIdentity(
        schema_version="tradingai-account-identity/v1",
        account_id=AccountId.new(),
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.HYRO_MCP,
        lifecycle_state=AccountLifecycleState.REGISTERED,
        revision=1,
        created_at=now,
        updated_at=now,
        prop_program="HYROTRADER",
        prop_phase=_phase(stage_type),
    )
