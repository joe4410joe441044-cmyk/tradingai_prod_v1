"""Authoritative Hyro account/PROP inputs and provider-selection runtime.

This is the Work CC connection layer between the official data producer
(``hyro_official_data``) and the accepted FF-02 selection / CC Trading Cycle.
It reuses:

* the existing MM capital contract builder,
* the existing PROP rule engine evaluation contract,
* the frozen ``select_provider_market`` body,
* the accepted ``work_cc_provider_bridge`` execution-time revalidation.

It never creates an order, an execution intent or an external connection.
Every mandatory input that cannot be proven stays explicit and blocks entry.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Mapping, Optional, Sequence, Tuple

from backend.accounts.models import AccountIdentity, AccountType
from backend.auto_market_selection.hyro_official_data import (
    OfficialInstrumentAuthority,
    OfficialUniverseResult,
    account_environment,
    market_data_compatibility_from_bybit_observation,
)
from backend.auto_market_selection.kucoin_market_data import (
    KUCOIN_MARKET_DATA_VENUE,
)
from backend.auto_market_selection.provider_selection import (
    ProviderSelectionContext,
    ProviderSelectionInput,
    ProviderSelectionResult,
    ProviderSelectionStatus,
    select_provider_market,
)
from backend.auto_market_selection.provider_universe import (
    ProviderInstrument,
    ProviderUniverseSnapshot,
    account_stage,
    provider_identity,
)
from backend.auto_market_selection.work_cc_provider_bridge import (
    revalidate_provider_selection_at_execution,
)
from backend.market.kucoin_futures_public import FuturesTicker
from backend.auto_market_selection.market_scanner import TickerSnapshot
from backend.money_management.capital_eligibility import (
    CapitalEligibilityContract,
    build_capital_eligibility_contract,
)
from backend.prop_trading.contracts import (
    PROP_RULE_EVALUATION_SCHEMA_VERSION,
    EvaluationState,
    FreshnessState,
    PropRuleEvaluation,
    RuleOperation,
    RuleResult,
)
from backend.prop_trading.hyro_market_strategy_cycle import (
    AccountView,
    MarketObservation,
)


PROVIDER_RUNTIME_VERSION = "work-cc-hyro-provider-runtime/v1"
OFFICIAL_ACCOUNT_PROVENANCE = "HYRO_OFFICIAL_ACCOUNT_OBSERVATION"
UNKNOWN_PROP_REASON = "PROP_AUTHORITY_UNAVAILABLE"


def _utc(value: datetime) -> datetime:
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise TypeError("timezone-aware datetime required")
    return value.astimezone(timezone.utc)


def _decimal(value: object) -> Optional[Decimal]:
    if isinstance(value, bool) or not isinstance(
        value, (str, int, float, Decimal)
    ):
        return None
    try:
        parsed = Decimal(str(value))
    except Exception:
        return None
    return parsed if parsed.is_finite() else None


@dataclass(frozen=True)
class OfficialAccountDetail:
    """Account fields that the official account read does not always expose.

    These are injected from the verified account contract.  ``None`` means
    unknown and will block MM entry eligibility rather than being filled in.
    """

    available_margin: Optional[Decimal] = None
    open_exposure: Optional[Decimal] = None
    position_capacity: Optional[int] = None
    pending_orders: Optional[int] = None
    challenge_eligible: Optional[bool] = None
    daily_loss_limit: Optional[Decimal] = None
    maximum_drawdown: Optional[Decimal] = None
    maximum_leverage: Optional[Decimal] = None
    instrument_restrictions: Mapping[str, bool] = None  # type: ignore[assignment]
    observed_at: Optional[datetime] = None
    freshness: str = "UNKNOWN"
    provenance: str = OFFICIAL_ACCOUNT_PROVENANCE
    reason_codes: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in (
            "available_margin", "open_exposure", "daily_loss_limit",
            "maximum_drawdown", "maximum_leverage",
        ):
            object.__setattr__(self, name, _decimal(getattr(self, name)))
        for name in ("position_capacity", "pending_orders"):
            value = getattr(self, name)
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, int) or value < 0
            ):
                raise ValueError(f"{name} must be a nonnegative integer or None")
        if (
            self.challenge_eligible is not None
            and type(self.challenge_eligible) is not bool
        ):
            raise TypeError("challenge_eligible must be bool or None")
        if self.observed_at is not None:
            object.__setattr__(
                self, "observed_at", _utc(self.observed_at)
            )
        object.__setattr__(
            self, "freshness", str(self.freshness or "UNKNOWN").upper()
        )
        object.__setattr__(
            self, "instrument_restrictions",
            {
                str(key).strip().upper(): bool(value)
                for key, value in dict(self.instrument_restrictions or {}).items()
            },
        )
        object.__setattr__(
            self, "reason_codes",
            tuple(str(item) for item in self.reason_codes),
        )


@dataclass(frozen=True)
class OfficialAccountInputs:
    account_id: Any
    identity_revision: int
    equity: Optional[Decimal]
    available_margin: Optional[Decimal]
    open_exposure: Optional[Decimal]
    position_count: int
    pending_orders: Optional[int]
    position_capacity: Optional[int]
    challenge_eligible: Optional[bool]
    daily_loss_limit: Optional[Decimal]
    maximum_drawdown: Optional[Decimal]
    maximum_leverage: Optional[Decimal]
    instrument_restrictions: Mapping[str, bool]
    rule_revision: Optional[int]
    observed_at: datetime
    freshness: str
    provenance: str
    reason_codes: Tuple[str, ...] = ()
    environment: str = "UNKNOWN"

    @property
    def complete(self) -> bool:
        return (
            self.equity is not None
            and self.available_margin is not None
            and self.open_exposure is not None
            and self.pending_orders is not None
            and self.position_capacity is not None
            and self.challenge_eligible is not None
            and self.freshness == "FRESH"
        )

    def to_dict(self) -> dict:
        def encoded(value: object) -> object:
            if isinstance(value, Decimal):
                return format(value, "f")
            if isinstance(value, datetime):
                return value.isoformat().replace("+00:00", "Z")
            return value

        return {
            "accountId": self.account_id.value,
            "identityRevision": self.identity_revision,
            "environment": self.environment,
            "equity": encoded(self.equity),
            "availableMargin": encoded(self.available_margin),
            "openExposure": encoded(self.open_exposure),
            "positionCount": self.position_count,
            "pendingOrders": self.pending_orders,
            "positionCapacity": self.position_capacity,
            "challengeEligible": self.challenge_eligible,
            "dailyLossLimit": encoded(self.daily_loss_limit),
            "maximumDrawdown": encoded(self.maximum_drawdown),
            "maximumLeverage": encoded(self.maximum_leverage),
            "instrumentRestrictions": dict(self.instrument_restrictions),
            "ruleRevision": self.rule_revision,
            "observedAt": encoded(self.observed_at),
            "freshness": self.freshness,
            "provenance": self.provenance,
            "reasonCodes": list(self.reason_codes),
            "complete": self.complete,
            "orderAuthority": False,
        }


def official_account_inputs(
    *,
    account_identity: AccountIdentity,
    account: AccountView,
    detail: Optional[OfficialAccountDetail] = None,
    rule_revision: Optional[int] = None,
    now: Optional[datetime] = None,
) -> OfficialAccountInputs:
    """Merge the official account view with verified account detail (no inference)."""

    if not isinstance(account_identity, AccountIdentity):
        raise TypeError("AccountIdentity required")
    if not isinstance(account, AccountView):
        raise TypeError("AccountView required")
    at = _utc(now or account.observed_at)
    detail = detail or OfficialAccountDetail()
    reasons = list(getattr(account, "reasons", ()) or ())
    if detail.reason_codes:
        reasons.extend(detail.reason_codes)
    detail_at = detail.observed_at or at
    if not isinstance(detail_at, datetime):
        detail_at = at
    observed_at = min(_utc(detail_at), at)
    age = (at - observed_at).total_seconds()
    freshness = (
        "FRESH"
        if detail.freshness == "FRESH" and 0 <= age <= 90
        and account.complete
        else "STALE" if detail.freshness in {"FRESH", "STALE"} else "UNKNOWN"
    )
    challenge_eligible = detail.challenge_eligible
    if challenge_eligible is None and account.complete:
        challenge_eligible = bool(account.target_active)
    pending = detail.pending_orders
    if pending is None and account.open_order_count is not None:
        pending = int(account.open_order_count)
    instrument_restrictions = {
        str(key).strip().upper(): bool(value)
        for key, value in dict(detail.instrument_restrictions or {}).items()
    }
    return OfficialAccountInputs(
        account_id=account_identity.account_id,
        identity_revision=account_identity.revision,
        equity=account.equity,
        available_margin=detail.available_margin,
        open_exposure=detail.open_exposure,
        position_count=len([item for item in account.positions if item.size != 0]),
        pending_orders=pending,
        position_capacity=detail.position_capacity,
        challenge_eligible=challenge_eligible,
        daily_loss_limit=detail.daily_loss_limit,
        maximum_drawdown=detail.maximum_drawdown,
        maximum_leverage=detail.maximum_leverage,
        instrument_restrictions=instrument_restrictions,
        rule_revision=rule_revision,
        observed_at=observed_at,
        freshness=freshness,
        provenance=(
            f"{detail.provenance}|{OFFICIAL_ACCOUNT_PROVENANCE}"
        ),
        reason_codes=tuple(dict.fromkeys(reasons)),
        environment=account_environment(account_identity),
    )


def build_capital_contract_from_official_inputs(
    inputs: OfficialAccountInputs,
    *,
    policy: Any,
    now: datetime,
    mm_regime: Optional[str] = None,
) -> CapitalEligibilityContract:
    """Reuse the existing MM contract builder with authoritative inputs only."""

    at = _utc(now)
    equity = inputs.equity
    available = inputs.available_margin
    leverage = _decimal(getattr(policy, "leverage", None)) or Decimal("1")
    risk_pct = _decimal(getattr(policy, "risk_per_trade_pct", None))
    single_pct = _decimal(getattr(policy, "single_symbol_exposure_pct", None))
    risk_budget = (
        equity * risk_pct / Decimal("100")
        if equity is not None and risk_pct is not None else None
    )
    max_position_notional = (
        min(equity, available * leverage)
        if equity is not None and available is not None else None
    )
    authority_fresh = inputs.freshness == "FRESH"
    entry_allowed = bool(
        authority_fresh
        and inputs.challenge_eligible is True
        and inputs.complete
    )
    return build_capital_eligibility_contract(
        equity=equity,
        available_capital=available,
        capital_basis=equity,
        risk_budget=risk_budget,
        max_position_notional=max_position_notional,
        total_exposure_percent=Decimal("100"),
        single_symbol_exposure_percent=single_pct,
        open_exposure=inputs.open_exposure,
        position_count=inputs.position_count,
        pending_order_count=inputs.pending_orders,
        mm_regime=(
            mm_regime if mm_regime is not None
            else "NORMAL" if inputs.complete and authority_fresh else "UNKNOWN"
        ),
        policy_version=PROVIDER_RUNTIME_VERSION,
        evaluated_at=at,
        authority_fresh=authority_fresh,
        execution_entry_allowed=entry_allowed,
        compounding_enabled=False,
        capital_source="EXTERNAL_SIMULATION",
        input_authority="OFFICIAL_HYRO_ACCOUNT_OBSERVATION",
    )


def unknown_prop_evaluation(
    account_identity: AccountIdentity,
    *,
    rule_revision: Optional[int],
    now: datetime,
    reason: str = UNKNOWN_PROP_REASON,
) -> PropRuleEvaluation:
    """Fail-closed PROP evaluation used when no authoritative rules exist."""

    at = _utc(now)
    revision = rule_revision if rule_revision is not None else 1
    return PropRuleEvaluation(
        schema_version=PROP_RULE_EVALUATION_SCHEMA_VERSION,
        evaluation_id=f"provider-runtime-unknown-{account_identity.account_id.value}",
        account_id=account_identity.account_id,
        rule_set_id="HYRO_OFFICIAL_RULES",
        rule_set_revision=revision,
        observation_id=f"provider-runtime-{at.isoformat()}",
        evaluated_at=at,
        operation=RuleOperation.ENTRY,
        overall_state=EvaluationState.UNKNOWN,
        entry_allowed=None,
        rule_results=(
            RuleResult(
                "PROP_AUTHORITY", EvaluationState.UNKNOWN, "UNKNOWN",
                None, None, None, reason,
            ),
        ),
        blocking_rule_codes=(),
        unknown_rule_codes=("PROP_AUTHORITY",),
        warnings=("NO_EXECUTION_AUTHORITY",),
        freshness_state=FreshnessState.UNKNOWN,
        calculation_version=PROVIDER_RUNTIME_VERSION,
    )


def prop_evaluation_from_authority(
    account_identity: AccountIdentity,
    *,
    rule_revision: Optional[int],
    now: datetime,
    entry_allowed: Optional[bool],
    blocking_rule_codes: Sequence[str] = (),
    freshness: str = "FRESH",
    reason: Optional[str] = None,
) -> PropRuleEvaluation:
    """Minimal adapter over an already-evaluated authoritative PROP decision."""

    at = _utc(now)
    revision = rule_revision if rule_revision is not None else 1
    state = str(freshness or "UNKNOWN").upper()
    fresh = state == "FRESH"
    if entry_allowed is True and fresh and not blocking_rule_codes:
        results = (RuleResult("PROP_GATE", EvaluationState.PASS, "BOOLEAN", None, None, None, None),)
        overall = EvaluationState.PASS
        blocking: Tuple[str, ...] = ()
        unknown: Tuple[str, ...] = ()
        allowed: Optional[bool] = True
    elif entry_allowed is False or blocking_rule_codes:
        codes = tuple(str(item) for item in blocking_rule_codes) or ("PROP_ENTRY_NOT_ALLOWED",)
        results = tuple(
            RuleResult(
                code, EvaluationState.BLOCK, "BOOLEAN", None, None, None,
                reason or code,
            )
            for code in codes
        )
        overall = EvaluationState.BLOCK
        blocking = codes
        unknown = ()
        allowed = False
    else:
        code = reason or UNKNOWN_PROP_REASON
        results = (RuleResult("PROP_GATE", EvaluationState.UNKNOWN, "BOOLEAN", None, None, None, code),)
        overall = EvaluationState.UNKNOWN
        blocking = ()
        unknown = ("PROP_GATE",)
        allowed = None
    return PropRuleEvaluation(
        schema_version=PROP_RULE_EVALUATION_SCHEMA_VERSION,
        evaluation_id=f"provider-runtime-prop-{account_identity.account_id.value}",
        account_id=account_identity.account_id,
        rule_set_id="HYRO_OFFICIAL_RULES",
        rule_set_revision=revision,
        observation_id=f"provider-runtime-prop-{at.isoformat()}",
        evaluated_at=at,
        operation=RuleOperation.ENTRY,
        overall_state=overall,
        entry_allowed=allowed if fresh else None,
        rule_results=results,
        blocking_rule_codes=blocking,
        unknown_rule_codes=unknown,
        warnings=("NO_EXECUTION_AUTHORITY",),
        freshness_state=FreshnessState(state) if state in FreshnessState._value2member_map_ else FreshnessState.UNKNOWN,
        calculation_version=PROVIDER_RUNTIME_VERSION,
    )


class _UpstreamUnavailable(RuntimeError):
    pass


def _unavailable_result(
    *,
    account_identity: AccountIdentity,
    now: datetime,
    market_data_venue: str,
    reasons: Sequence[str],
    universe_revision: str = "UNAVAILABLE",
    rule_revision: Optional[int] = None,
    stage: Optional[str] = None,
    instruments: int = 0,
) -> ProviderSelectionResult:
    return ProviderSelectionResult(
        status=ProviderSelectionStatus.UNAVAILABLE,
        provider=provider_identity(account_identity),
        execution_venue=account_identity.execution_venue.value,
        market_data_venue=str(market_data_venue).strip().upper(),
        account_id=account_identity.account_id.value,
        stage=str(stage or account_stage(account_identity)).upper(),
        rule_revision=rule_revision,
        universe_revision=universe_revision,
        completeness="UNKNOWN",
        evaluated_at=_utc(now),
        selected_symbol=None,
        selected_rank=None,
        fallback_applied=False,
        prop_required=account_identity.account_type is AccountType.PROP,
        prop_eligible=False,
        ranked_symbols=(),
        skipped_candidates=(),
        reason_codes=tuple(dict.fromkeys(str(item) for item in reasons)),
        universe_count=instruments,
        evaluated_count=0,
        unevaluated_count=instruments,
        market_eligible_count=0,
        market_rejected_count=0,
        execution_eligible_count=0,
        execution_rejected_count=0,
        execution_unknown_count=0,
    )


def blocked_provider_selection(
    result: ProviderSelectionResult, reasons: Sequence[str],
) -> ProviderSelectionResult:
    """Fail closed without inventing a selected symbol."""

    if not isinstance(result, ProviderSelectionResult):
        raise TypeError("ProviderSelectionResult required")
    merged = tuple(
        dict.fromkeys(tuple(result.reason_codes) + tuple(str(item) for item in reasons))
    )
    return replace(
        result,
        status=ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL,
        selected_symbol=None,
        selected_rank=None,
        fallback_applied=False,
        selected_evidence=None,
        selected_market_context=None,
        prop_eligible=False,
        reason_codes=merged,
    )


def _ticker_from_observation(observation: MarketObservation) -> FuturesTicker:
    contract = observation.contract
    return FuturesTicker(
        exchange_symbol=(
            contract.exchange_symbol if contract is not None else observation.symbol
        ),
        last_price=observation.last_price,
        best_bid=observation.best_bid,
        best_ask=observation.best_ask,
        bid_size=observation.bid_size,
        ask_size=observation.ask_size,
        volume_activity=observation.activity_metric,
        timestamp=None,
    )


class HyroProviderSelectionRuntime:
    """Injectable runtime boundary: official inputs -> FF-02 selection -> gate."""

    def __init__(
        self,
        *,
        account_identity: AccountIdentity,
        universe_producer: Any,
        market_data_venue: str = KUCOIN_MARKET_DATA_VENUE,
        account_inputs_provider: Optional[Callable[..., OfficialAccountInputs]] = None,
        prop_evaluation_provider: Optional[Callable[..., PropRuleEvaluation]] = None,
        policy: Any,
        clock: Callable[[], datetime],
        risk_percent: Optional[Decimal] = None,
        stop_loss_percent: Decimal = Decimal("1"),
        effective_cost_percent: Decimal = Decimal("0.2"),
        effective_leverage: Decimal = Decimal("1"),
        fee_percent: Optional[Decimal] = None,
        slippage_percent: Optional[Decimal] = None,
        minimum_liquidity_multiple: Decimal = Decimal("1"),
        maximum_universe_age_seconds: int = 900,
        maximum_compatibility_age_seconds: int = 60,
        maximum_selection_age_seconds: int = 90,
        max_price_divergence_percent: Decimal = Decimal("0.5"),
    ) -> None:
        if not isinstance(account_identity, AccountIdentity):
            raise TypeError("AccountIdentity required")
        self.account_identity = account_identity
        self.universe_producer = universe_producer
        self.market_data_venue = str(market_data_venue).strip().upper()
        self.account_inputs_provider = account_inputs_provider
        self.prop_evaluation_provider = prop_evaluation_provider
        self.policy = policy
        self.clock = clock
        self.risk_percent = (
            risk_percent
            if risk_percent is not None
            else Decimal(str(getattr(policy, "risk_per_trade_pct", "0.5")))
        )
        self.stop_loss_percent = stop_loss_percent
        self.effective_cost_percent = effective_cost_percent
        self.effective_leverage = effective_leverage
        self.fee_percent = fee_percent
        self.slippage_percent = slippage_percent
        self.minimum_liquidity_multiple = minimum_liquidity_multiple
        self.maximum_universe_age_seconds = maximum_universe_age_seconds
        self.maximum_compatibility_age_seconds = maximum_compatibility_age_seconds
        self.maximum_selection_age_seconds = maximum_selection_age_seconds
        self.max_price_divergence_percent = max_price_divergence_percent

    # -- inputs ---------------------------------------------------------
    def _universe_snapshot(self, universe: Any, now: datetime) -> ProviderUniverseSnapshot:
        if isinstance(universe, ProviderUniverseSnapshot):
            return universe
        snapshot = getattr(universe, "provider_snapshot", None)
        if isinstance(snapshot, ProviderUniverseSnapshot):
            return snapshot
        if hasattr(self.universe_producer, "fetch"):
            fetched = self.universe_producer.fetch(now=now)
            snapshot = getattr(fetched, "provider_snapshot", None)
            if isinstance(snapshot, ProviderUniverseSnapshot):
                return snapshot
        raise _UpstreamUnavailable("PROVIDER_UNIVERSE_UNAVAILABLE")

    def _account_inputs(
        self, account: AccountView, now: datetime,
    ) -> OfficialAccountInputs:
        if self.account_inputs_provider is None:
            return official_account_inputs(
                account_identity=self.account_identity,
                account=account,
                rule_revision=(
                    getattr(self.universe_producer, "rule_revision", None)
                ),
                now=now,
            )
        value = self.account_inputs_provider(
            identity=self.account_identity, account=account, now=now,
        )
        if not isinstance(value, OfficialAccountInputs):
            raise _UpstreamUnavailable("OFFICIAL_ACCOUNT_INPUTS_INVALID")
        return value

    def _prop(
        self,
        inputs: OfficialAccountInputs,
        *,
        now: datetime,
        rule_revision: Optional[int],
    ) -> PropRuleEvaluation:
        if self.prop_evaluation_provider is None:
            return unknown_prop_evaluation(
                self.account_identity,
                rule_revision=rule_revision,
                now=now,
            )
        value = self.prop_evaluation_provider(
            identity=self.account_identity, inputs=inputs, now=now,
        )
        if value is None:
            return unknown_prop_evaluation(
                self.account_identity,
                rule_revision=rule_revision,
                now=now,
            )
        if not isinstance(value, PropRuleEvaluation):
            raise _UpstreamUnavailable("PROP_AUTHORITY_INVALID")
        return value

    def _compatibility(
        self,
        snapshot: ProviderUniverseSnapshot,
        observations: Sequence[MarketObservation],
        *,
        now: datetime,
    ):
        by_symbol = {item.symbol: item for item in observations}
        mapping = {}
        for instrument in snapshot.instruments:
            observation = by_symbol.get(instrument.symbol)
            if observation is None:
                continue
            mapping[instrument.symbol] = (
                market_data_compatibility_from_bybit_observation(
                    instrument,
                    observation,
                    market_data_venue=self.market_data_venue,
                    now=now,
                    max_age_seconds=self.maximum_compatibility_age_seconds,
                    max_price_divergence_percent=self.max_price_divergence_percent,
                )
            )
        return mapping

    # -- public ---------------------------------------------------------
    def evaluate(
        self,
        *,
        account: AccountView,
        universe: Any,
        observations: Sequence[MarketObservation],
        now: Optional[datetime] = None,
    ) -> ProviderSelectionResult:
        at = _utc(now or self.clock())
        try:
            snapshot = self._universe_snapshot(universe, at)
            inputs = self._account_inputs(account, at)
            prop = self._prop(
                inputs, now=at, rule_revision=snapshot.rule_revision,
            )
            capital = build_capital_contract_from_official_inputs(
                inputs, policy=self.policy, now=at,
            )
            compatibility = self._compatibility(snapshot, observations, now=at)
            tickers = tuple(
                _ticker_from_observation(item) for item in observations
            )
            ticker_snapshot = TickerSnapshot(
                tickers=tickers,
                evaluated_at=at,
                freshness=(
                    "FRESH"
                    if tickers and all(
                        item.market_blockers(at) == () for item in observations
                    )
                    else "STALE"
                ),
            )
            context = ProviderSelectionContext(
                account_identity=self.account_identity,
                market_data_venue=self.market_data_venue,
                stage=snapshot.stage,
                rule_revision=snapshot.rule_revision,
                universe_revision=snapshot.universe_revision,
            )
            request = ProviderSelectionInput(
                context=context,
                universe=snapshot,
                capital=capital,
                ticker_snapshot=ticker_snapshot,
                market_data_compatibility=compatibility,
                evaluated_at=at,
                risk_percent=self.risk_percent,
                stop_loss_percent=self.stop_loss_percent,
                effective_cost_percent=self.effective_cost_percent,
                effective_leverage=self.effective_leverage,
                prop_evaluation=prop,
                fee_percent=self.fee_percent,
                slippage_percent=self.slippage_percent,
                minimum_liquidity_multiple=self.minimum_liquidity_multiple,
                maximum_universe_age_seconds=self.maximum_universe_age_seconds,
                maximum_compatibility_age_seconds=(
                    self.maximum_compatibility_age_seconds
                ),
            )
            return select_provider_market(request)
        except _UpstreamUnavailable as error:
            return _unavailable_result(
                account_identity=self.account_identity,
                now=at,
                market_data_venue=self.market_data_venue,
                reasons=(str(error),),
            )
        except Exception:
            return _unavailable_result(
                account_identity=self.account_identity,
                now=at,
                market_data_venue=self.market_data_venue,
                reasons=("PROVIDER_SELECTION_RUNTIME_FAILED",),
            )

    def revalidate(
        self,
        result: ProviderSelectionResult,
        *,
        account: AccountView,
        observations: Sequence[MarketObservation],
        universe: Any,
        now: Optional[datetime] = None,
    ) -> dict:
        at = _utc(now or self.clock())
        try:
            snapshot = self._universe_snapshot(universe, at)
        except _UpstreamUnavailable:
            snapshot = None
        if snapshot is None:
            return {
                "actionable": False,
                "reasons": ("PROVIDER_UNIVERSE_UNAVAILABLE",),
                "selectedSymbol": getattr(result, "selected_symbol", None),
                "orderAuthority": False,
                "requiresExecutionTimeRevalidation": True,
            }
        inputs = self._account_inputs(account, at)
        capital = build_capital_contract_from_official_inputs(
            inputs, policy=self.policy, now=at,
        )
        prop = self._prop(inputs, now=at, rule_revision=snapshot.rule_revision)
        prop_eligible = (
            prop.overall_state is EvaluationState.PASS
            and prop.entry_allowed is True
            and prop.freshness_state is FreshnessState.FRESH
        )
        liquidity_status = self._liquidity_status(result, observations)
        gate = revalidate_provider_selection_at_execution(
            result,
            account_identity=self.account_identity,
            now=at,
            max_age_seconds=self.maximum_selection_age_seconds,
            mm_entry_allowed=bool(capital.execution_entry_allowed),
            prop_eligible=prop_eligible,
            liquidity_status=liquidity_status,
            market_data_venue=self.market_data_venue,
            stage=snapshot.stage,
            rule_revision=snapshot.rule_revision,
            universe_revision=snapshot.universe_revision,
        )
        return {
            **gate,
            "accountEnvironment": inputs.environment,
            "accountFreshness": inputs.freshness,
            "capital": capital.to_dict(),
            "propState": prop.overall_state.value,
            "propFreshness": prop.freshness_state.value,
        }

    @staticmethod
    def block(
        result: ProviderSelectionResult, reasons: Sequence[str],
    ) -> ProviderSelectionResult:
        """Fail-closed helper used by the session runner before handoff."""

        return blocked_provider_selection(result, reasons)

    @staticmethod
    def _liquidity_status(
        result: ProviderSelectionResult,
        observations: Sequence[MarketObservation],
    ) -> str:
        evidence = getattr(result, "selected_evidence", None)
        if isinstance(evidence, Mapping):
            execution = evidence.get("executionEligibility")
            if isinstance(execution, Mapping):
                status = str(execution.get("liquidityStatus") or "").upper()
                if status:
                    return status
        symbol = getattr(result, "selected_symbol", None)
        observation = next(
            (item for item in observations if item.symbol == symbol), None,
        )
        if observation is None:
            return "NOT_EVALUATED"
        if (
            observation.best_bid is None or observation.best_ask is None
            or observation.bid_size is None or observation.ask_size is None
            or observation.best_bid <= 0 or observation.best_ask < observation.best_bid
        ):
            return "NOT_EVALUATED"
        mid = (observation.best_bid + observation.best_ask) / Decimal("2")
        notional = min(observation.bid_size, observation.ask_size) * mid
        return "SUFFICIENT" if notional > 0 else "INSUFFICIENT"


__all__ = [
    "PROVIDER_RUNTIME_VERSION",
    "OFFICIAL_ACCOUNT_PROVENANCE",
    "OfficialAccountDetail",
    "OfficialAccountInputs",
    "official_account_inputs",
    "build_capital_contract_from_official_inputs",
    "unknown_prop_evaluation",
    "prop_evaluation_from_authority",
    "blocked_provider_selection",
    "HyroProviderSelectionRuntime",
]
