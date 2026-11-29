"""MM-owned, read-only capital eligibility contracts consumed by AMS."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN
from typing import Mapping, Optional, Tuple

from backend.market.kucoin_futures_public import FuturesContractMetadata

from .order_sizing import MARGIN_BUFFER_RATIO, margin_limited_notional
from .position_risk import PositionSizingInput, calculate_position_size


EXECUTABLE_MAX_CONCURRENT_POSITIONS = 1
METADATA_FUTURE_SKEW_TOLERANCE_SECONDS = 1


def _value(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return value


@dataclass(frozen=True)
class CapitalEligibilityContract:
    capital_authority: str
    equity: Optional[Decimal]
    available_capital: Optional[Decimal]
    mm_mode: str
    mm_regime: str
    risk_budget: Optional[Decimal]
    max_position_notional: Optional[Decimal]
    total_exposure_percent: Optional[Decimal]
    max_total_exposure: Optional[Decimal]
    remaining_exposure: Optional[Decimal]
    theoretical_max_concurrent_positions: Optional[int]
    executable_max_concurrent_positions: int
    remaining_position_capacity: Optional[int]
    ruin_guard_status: str
    compounding_enabled: bool
    policy_version: str
    evaluated_at: datetime
    authority_fresh: bool
    execution_entry_allowed: bool
    capital_source: str = "UNSPECIFIED"
    input_authority: str = "UNSPECIFIED"
    capital_basis: Optional[Decimal] = None
    single_symbol_exposure_percent: Optional[Decimal] = None
    max_single_symbol_exposure: Optional[Decimal] = None
    # Work FF freshness authority separation. ``evaluated_at``/``observed_at``
    # describe when this eligibility was computed from the authoritative source.
    # ``source_updated_at`` preserves the underlying persisted mutation time so
    # an old durable account state is never silently relabelled as freshly
    # updated market evidence.
    observed_at: Optional[datetime] = None
    source_updated_at: Optional[datetime] = None
    freshness_basis: str = "UNSPECIFIED"

    def to_dict(self):
        return {
            "capitalAuthority": self.capital_authority,
            "capitalSource": self.capital_source,
            "inputAuthority": self.input_authority,
            "equity": _value(self.equity),
            "availableCapital": _value(self.available_capital),
            "capitalBasis": _value(self.capital_basis),
            "mmMode": self.mm_mode,
            "mmRegime": self.mm_regime,
            "riskBudget": _value(self.risk_budget),
            "maxPositionNotional": _value(self.max_position_notional),
            "totalExposurePercent": _value(self.total_exposure_percent),
            "singleSymbolExposurePercent": _value(self.single_symbol_exposure_percent),
            "maxSingleSymbolExposure": _value(self.max_single_symbol_exposure),
            "maxTotalExposure": _value(self.max_total_exposure),
            "remainingExposure": _value(self.remaining_exposure),
            "maxTotalExposureAmount": _value(self.max_total_exposure),
            "remainingExposureAmount": _value(self.remaining_exposure),
            "theoreticalMaxConcurrentPositions": self.theoretical_max_concurrent_positions,
            "executableMaxConcurrentPositions": self.executable_max_concurrent_positions,
            "remainingPositionCapacity": self.remaining_position_capacity,
            "ruinGuardStatus": self.ruin_guard_status,
            "compoundingEnabled": self.compounding_enabled,
            "policyVersion": self.policy_version,
            "evaluatedAt": _value(self.evaluated_at),
            "observedAt": _value(self.observed_at),
            "sourceUpdatedAt": _value(self.source_updated_at),
            "freshnessBasis": self.freshness_basis,
            "authorityFresh": self.authority_fresh,
            "executionEntryAllowed": self.execution_entry_allowed,
        }


def build_capital_eligibility_contract(
    *, equity, available_capital, risk_budget, max_position_notional,
    total_exposure_percent, open_exposure, position_count, pending_order_count,
    mm_regime, policy_version, evaluated_at, authority_fresh=True,
    execution_entry_allowed=True, capital_source="UNSPECIFIED",
    input_authority="UNSPECIFIED", compounding_enabled=False,
    capital_basis=None, single_symbol_exposure_percent=None,
    observed_at=None, source_updated_at=None, freshness_basis="UNSPECIFIED",
):
    if type(compounding_enabled) is not bool:
        raise TypeError("compounding_enabled must be bool")
    max_total = (
        equity * total_exposure_percent / Decimal("100")
        if equity is not None and total_exposure_percent is not None else None
    )
    max_single_symbol = (
        equity * single_symbol_exposure_percent / Decimal("100")
        if equity is not None and single_symbol_exposure_percent is not None
        else None
    )
    remaining = (
        max(max_total - open_exposure, Decimal("0"))
        if max_total is not None and open_exposure is not None else None
    )
    theoretical = (
        int((max_total / max_position_notional).to_integral_value(rounding=ROUND_DOWN))
        if max_total is not None and max_position_notional is not None
        and max_position_notional > 0 else None
    )
    counts_known = (
        type(position_count) is int and position_count >= 0
        and type(pending_order_count) is int and pending_order_count >= 0
    )
    capacity = (
        max(EXECUTABLE_MAX_CONCURRENT_POSITIONS - position_count - pending_order_count, 0)
        if counts_known and authority_fresh else None
    )
    return CapitalEligibilityContract(
        "MONEY_MANAGEMENT", equity, available_capital, "MANUAL", mm_regime,
        risk_budget, max_position_notional, total_exposure_percent,
        max_total, remaining, theoretical,
        EXECUTABLE_MAX_CONCURRENT_POSITIONS, capacity, "UNAVAILABLE",
        compounding_enabled,
        policy_version, evaluated_at, bool(authority_fresh),
        bool(execution_entry_allowed and authority_fresh),
        capital_source, input_authority, capital_basis,
        single_symbol_exposure_percent, max_single_symbol,
        observed_at, source_updated_at, freshness_basis,
    )


def resolve_compounding_capital_basis(config, current_capital):
    """Apply the existing simulation rule to authoritative runtime capital."""
    from .models import MoneyManagementConfig
    if not isinstance(config, MoneyManagementConfig):
        return None
    if config.compounding_enabled:
        if (
            not isinstance(current_capital, Decimal)
            or not current_capital.is_finite()
            or current_capital <= 0
        ):
            return None
        return current_capital
    return config.initial_reference_equity


def _valid_runtime_capital(current_capital):
    return (
        isinstance(current_capital, Decimal)
        and current_capital.is_finite()
        and current_capital > 0
    )


def resolve_authority_capital_basis(config, current_capital, *, authority=None):
    """Resolve the Effective Capital Basis through the MM authority chain.

    USER SAVED CONFIG -> MM GLOBAL AUTHORITY -> COMPOUNDING RULE AUTHORITY ->
    EFFECTIVE CAPITAL BASIS.

    * Global MM explicitly OFF: no compounding-derived reference-capital
      restriction is introduced; authoritative runtime capital is used.
    * Global MM ON and Compounding rule ON: current runtime capital.
    * Global MM ON and Compounding rule OFF: immutable initial reference
      capital.
    * Authority UNKNOWN / legacy: only the persisted compounding flag is
      honoured; a rule is never silently invented.

    ``authority=None`` preserves the legacy configuration-only behaviour for
    callers that have not wired an authority provider.

    Returns ``(capital_basis, compounding_applied)``.
    """
    from .authority import RULE_COMPOUNDING
    from .models import MoneyManagementConfig

    if not isinstance(config, MoneyManagementConfig):
        return None, False

    if authority is None:
        basis = resolve_compounding_capital_basis(config, current_capital)
        return basis, bool(config.compounding_enabled)

    if getattr(authority, "is_explicitly_disabled", False):
        if _valid_runtime_capital(current_capital):
            return current_capital, False
        return config.initial_reference_equity, False

    if getattr(authority, "is_explicitly_enabled", False):
        applied = bool(authority.rule_enabled(RULE_COMPOUNDING))
        if applied:
            if not _valid_runtime_capital(current_capital):
                return None, True
            return current_capital, True
        return config.initial_reference_equity, False

    # Legacy / unset / corrupt authority: use only the persisted compounding
    # flag. A rule is never silently invented, so a missing flag stays OFF.
    basis = resolve_compounding_capital_basis(config, current_capital)
    return basis, bool(config.compounding_enabled)


@dataclass(frozen=True)
class PerMarketEligibilityResult:
    """MM-owned, read-only per-market capital + execution eligibility evidence.

    ``market_eligible`` answers "does an authoritative, fresh, tradable market
    observation with complete contract metadata exist?" while
    ``execution_eligible`` answers "can the MM risk/policy/margin authority size
    at least the exchange minimum for this market right now?". They are kept
    separate on purpose. Neither value grants order authority.
    """

    symbol: str
    eligible: bool
    calculation_allowed: bool
    position_feasible: bool
    approved_quantity_preview: Optional[Decimal]
    reason_codes: Tuple[str, ...]
    capital_authority: str
    risk_budget: Optional[Decimal]
    remaining_exposure: Optional[Decimal]
    remaining_position_capacity: Optional[int]
    metadata_evaluated_at: datetime
    mm_evaluated_at: datetime
    approved_position_notional: Optional[Decimal] = None
    effective_leverage: Optional[Decimal] = None
    market_data_ready: bool = False
    capital_authority_ready: bool = False
    mm_policy_eligible: bool = False
    execution_quantity_valid: bool = False
    entry_authority_enabled: bool = False
    preselection_eligible: bool = False

    # --- Work FF capital-aware execution eligibility evidence ---
    market_eligible: bool = False
    execution_eligible: bool = False
    eligibility_status: str = "UNKNOWN"
    eligibility_authority: str = "MONEY_MANAGEMENT"
    risk_percent: Optional[Decimal] = None
    stop_loss_percent: Optional[Decimal] = None
    effective_cost_percent: Optional[Decimal] = None
    fee_percent: Optional[Decimal] = None
    slippage_percent: Optional[Decimal] = None
    equity: Optional[Decimal] = None
    available_capital: Optional[Decimal] = None
    entry_price: Optional[Decimal] = None
    contract_multiplier: Optional[Decimal] = None
    quantity_step: Optional[Decimal] = None
    minimum_quantity: Optional[Decimal] = None
    minimum_order_notional: Optional[Decimal] = None
    tick_size: Optional[Decimal] = None
    estimated_stop_loss: Optional[Decimal] = None
    estimated_fees: Optional[Decimal] = None
    estimated_slippage: Optional[Decimal] = None
    estimated_loss: Optional[Decimal] = None
    required_margin: Optional[Decimal] = None
    available_margin: Optional[Decimal] = None
    margin_sufficient: Optional[bool] = None
    risk_budget_sufficient: Optional[bool] = None
    liquidity_status: str = "NOT_EVALUATED"
    liquidity_sufficient: Optional[bool] = None
    top_book_notional: Optional[Decimal] = None
    estimated_minimum_equity: Optional[Decimal] = None
    rejection_reason: Optional[str] = None
    provenance: Mapping[str, object] = field(default_factory=dict)
    order_authority: bool = False

    def to_dict(self):
        return {
            "symbol": self.symbol, "eligible": self.eligible,
            "calculationAllowed": self.calculation_allowed,
            "positionFeasible": self.position_feasible,
            "approvedQuantityPreview": _value(self.approved_quantity_preview),
            "reasonCodes": list(self.reason_codes),
            "capitalAuthority": self.capital_authority,
            "riskBudget": _value(self.risk_budget),
            "remainingExposure": _value(self.remaining_exposure),
            "remainingPositionCapacity": self.remaining_position_capacity,
            "metadataEvaluatedAt": _value(self.metadata_evaluated_at),
            "mmEvaluatedAt": _value(self.mm_evaluated_at),
            "approvedPositionNotional": _value(self.approved_position_notional),
            "effectiveLeverage": _value(self.effective_leverage),
            "marketDataReady": self.market_data_ready,
            "capitalAuthorityReady": self.capital_authority_ready,
            "mmPolicyEligible": self.mm_policy_eligible,
            "executionQuantityValid": self.execution_quantity_valid,
            "entryAuthorityEnabled": self.entry_authority_enabled,
            "preselectionEligible": self.preselection_eligible,
            "marketEligible": self.market_eligible,
            "executionEligible": self.execution_eligible,
            "eligibility": self.eligibility_status,
            "eligibilityAuthority": self.eligibility_authority,
            "riskPercent": _value(self.risk_percent),
            "stopLossPercent": _value(self.stop_loss_percent),
            "effectiveCostPercent": _value(self.effective_cost_percent),
            "feePercent": _value(self.fee_percent),
            "slippagePercent": _value(self.slippage_percent),
            "equity": _value(self.equity),
            "availableCapital": _value(self.available_capital),
            "entryPrice": _value(self.entry_price),
            "contractMultiplier": _value(self.contract_multiplier),
            "quantityStep": _value(self.quantity_step),
            "minimumQuantity": _value(self.minimum_quantity),
            "minimumOrderNotional": _value(self.minimum_order_notional),
            "tickSize": _value(self.tick_size),
            "estimatedStopLoss": _value(self.estimated_stop_loss),
            "estimatedFees": _value(self.estimated_fees),
            "estimatedSlippage": _value(self.estimated_slippage),
            "estimatedLoss": _value(self.estimated_loss),
            "requiredMargin": _value(self.required_margin),
            "availableMargin": _value(self.available_margin),
            "marginSufficient": self.margin_sufficient,
            "riskBudgetSufficient": self.risk_budget_sufficient,
            "liquidityStatus": self.liquidity_status,
            "liquiditySufficient": self.liquidity_sufficient,
            "topBookNotional": _value(self.top_book_notional),
            "estimatedMinimumEquity": _value(self.estimated_minimum_equity),
            "rejectionReason": self.rejection_reason,
            "provenance": dict(self.provenance),
            "orderAuthority": False,
            "orderCreated": False,
            "sizingStage": "PRE_SELECTION_ELIGIBILITY",
        }


def evaluate_market_capital_eligibility(
    metadata, capital, *, stop_loss_percent, effective_cost_percent,
    risk_percent, evaluated_at, effective_leverage=Decimal("1"),
    maximum_metadata_age_seconds=900, fee_percent=None, slippage_percent=None,
    top_book_notional=None, minimum_liquidity_multiple=Decimal("1"),
):
    """Evaluate MM-owned market + capital-aware execution eligibility.

    The result keeps ``market_eligible`` (fresh, complete, tradable observation)
    separate from ``execution_eligible`` (MM/risk/margin can size the exchange
    minimum). Evidence that is incomplete or stale yields ``UNKNOWN`` and fails
    closed. The contract is informational only: ``order_authority`` is always
    ``False`` and no order object is created.
    """
    if not isinstance(metadata, FuturesContractMetadata):
        raise TypeError("FuturesContractMetadata required")
    if not isinstance(capital, CapitalEligibilityContract):
        raise TypeError("CapitalEligibilityContract required")
    if (
        not isinstance(evaluated_at, datetime)
        or evaluated_at.tzinfo is None
        or evaluated_at.utcoffset() is None
    ):
        raise TypeError("evaluated_at must be timezone-aware")
    evaluated_at = evaluated_at.astimezone(timezone.utc)
    policy_reasons = []
    market_reasons = []
    capital_reasons = []
    entry_reasons = []
    liquidity_reasons = []
    if (
        not isinstance(effective_leverage, Decimal)
        or not effective_leverage.is_finite()
        or effective_leverage <= 0
    ):
        policy_reasons.append("LEVERAGE_AUTHORITY_INVALID")
    metadata_age = evaluated_at - metadata.metadata_evaluated_at
    if (
        maximum_metadata_age_seconds <= 0
        or metadata_age.total_seconds()
        < -METADATA_FUTURE_SKEW_TOLERANCE_SECONDS
        or metadata_age.total_seconds() > maximum_metadata_age_seconds
    ):
        market_reasons.append("MARKET_METADATA_STALE")
    required_metadata = (
        metadata.contract_multiplier, metadata.quantity_step, metadata.minimum_quantity,
        metadata.last_price,
    )
    if not metadata.is_tradable:
        market_reasons.append("MARKET_NOT_TRADABLE")
    if any(value is None for value in required_metadata):
        market_reasons.append("MARKET_METADATA_INCOMPLETE")
    # Single-symbol exposure authority is a required capital input; a missing
    # cap must fail closed rather than silently lenient-sizing the candidate.
    required_capital = (
        capital.available_capital, capital.capital_basis, capital.risk_budget,
        capital.max_position_notional, capital.remaining_exposure,
        capital.remaining_position_capacity, capital.max_single_symbol_exposure,
    )
    if not capital.authority_fresh:
        capital_reasons.append("CAPITAL_AUTHORITY_STALE")
    if not capital.execution_entry_allowed:
        entry_reasons.append("MM_ENTRY_LOCKED")
    if any(value is None for value in required_capital):
        capital_reasons.append("CAPITAL_AUTHORITY_INCOMPLETE")
    elif capital.remaining_position_capacity <= 0:
        capital_reasons.append("POSITION_CAPACITY_EXHAUSTED")

    market_data_ready = not market_reasons
    capital_authority_ready = not capital_reasons
    mm_policy_eligible = not policy_reasons
    entry_authority_enabled = bool(capital.execution_entry_allowed)
    market_eligible = not market_reasons

    # --- Work FF evidence provenance (read-only; no order authority) ---
    entry_price = metadata.last_price if _positive(metadata.last_price) else None
    multiplier = metadata.contract_multiplier
    minimum_quantity = metadata.minimum_quantity
    quantity_step = metadata.quantity_step
    tick_size = metadata.tick_size
    computed_min_notional = (
        minimum_quantity * multiplier * entry_price
        if (
            _positive(minimum_quantity) and _positive(multiplier)
            and _positive(entry_price)
        ) else None
    )
    minimum_order_notional = _max_optional(
        metadata.minimum_notional if _positive(metadata.minimum_notional) else None,
        computed_min_notional,
    )
    resolved_fee_percent = _optional_percent(fee_percent)
    if resolved_fee_percent is None and metadata.taker_fee is not None:
        resolved_fee_percent = (
            metadata.taker_fee * Decimal("100")
            if metadata.taker_fee.is_finite() and metadata.taker_fee >= 0 else None
        )
    resolved_slippage_percent = _optional_percent(slippage_percent)
    loss_percent = None
    if _positive(stop_loss_percent) and _nonnegative(effective_cost_percent):
        loss_percent = stop_loss_percent + effective_cost_percent
        if resolved_fee_percent is not None and resolved_slippage_percent is None:
            resolved_slippage_percent = max(
                effective_cost_percent - resolved_fee_percent, Decimal("0")
            )

    sizing = None
    if (
        _positive(entry_price) and _positive(risk_percent)
        and _positive(stop_loss_percent) and _nonnegative(effective_cost_percent)
        and _positive(capital.capital_basis)
        and _positive(capital.max_position_notional)
        and _nonnegative(capital.remaining_exposure)
        and _nonnegative(capital.max_single_symbol_exposure)
        and _nonnegative(capital.available_capital)
        and _positive(quantity_step) and _positive(multiplier)
        and _positive(effective_leverage)
    ):
        try:
            sizing = calculate_position_size(PositionSizingInput(
                entry_price=entry_price,
                stop_loss_percent=stop_loss_percent,
                effective_cost_percent=effective_cost_percent,
                risk_percent=risk_percent,
                risk_base_capital=capital.capital_basis,
                maximum_position_notional=capital.max_position_notional,
                total_exposure_remaining=capital.remaining_exposure,
                single_symbol_exposure_remaining=capital.max_single_symbol_exposure,
                available_capital=margin_limited_notional(
                    capital.available_capital, effective_leverage
                ),
                quantity_step=quantity_step,
                contract_multiplier=multiplier,
                risk_budget_remaining=capital.risk_budget,
            ))
        except (ValueError, TypeError):
            sizing = None

    final_notional = sizing.final_position_notional if sizing is not None else None
    feasible = bool(
        sizing is not None and sizing.calculation_allowed
        and sizing.position_quantity >= (minimum_quantity or Decimal("0"))
        and (
            metadata.minimum_notional is None
            or sizing.final_position_notional >= metadata.minimum_notional
        )
    )

    estimated_stop_loss = (
        final_notional * stop_loss_percent / Decimal("100")
        if final_notional is not None and _positive(stop_loss_percent) else None
    )
    estimated_fees = (
        final_notional * resolved_fee_percent / Decimal("100")
        if final_notional is not None and resolved_fee_percent is not None else None
    )
    estimated_slippage = (
        final_notional * resolved_slippage_percent / Decimal("100")
        if final_notional is not None and resolved_slippage_percent is not None else None
    )
    if (
        estimated_stop_loss is not None and estimated_fees is not None
        and estimated_slippage is not None
    ):
        # Keep the displayed loss components exactly additive. If the
        # authoritative fee exceeds the configured effective cost the sum is
        # more conservative than the blended cost, never less.
        estimated_loss = estimated_stop_loss + estimated_fees + estimated_slippage
    else:
        estimated_loss = (
            final_notional * loss_percent / Decimal("100")
            if final_notional is not None and loss_percent is not None else None
        )
    required_margin = (
        final_notional / effective_leverage
        if final_notional is not None and _positive(effective_leverage) else None
    )
    available_margin = (
        capital.available_capital * MARGIN_BUFFER_RATIO
        if _nonnegative(capital.available_capital) else None
    )
    margin_sufficient = (
        required_margin <= available_margin
        if required_margin is not None and available_margin is not None else None
    )
    risk_budget_sufficient = (
        estimated_loss <= capital.risk_budget
        if estimated_loss is not None and _positive(capital.risk_budget) else None
    )

    # Liquidity is only judged when authoritative top-book notional is supplied.
    # Missing evidence is explicit (NOT_EVALUATED) rather than assumed sufficient.
    liquidity_status = "NOT_EVALUATED"
    liquidity_sufficient = None
    required_liquidity = (
        final_notional if _positive(final_notional) else minimum_order_notional
    )
    if top_book_notional is not None and _nonnegative(top_book_notional):
        multiple = (
            minimum_liquidity_multiple
            if _positive(minimum_liquidity_multiple) else Decimal("1")
        )
        if required_liquidity is not None:
            liquidity_sufficient = bool(
                top_book_notional >= required_liquidity * multiple
            )
            liquidity_status = (
                "SUFFICIENT" if liquidity_sufficient else "INSUFFICIENT"
            )
            if not liquidity_sufficient:
                liquidity_reasons.append("LIQUIDITY_INSUFFICIENT")
        else:
            liquidity_status = "UNKNOWN"

    estimated_minimum_equity = None
    component_loss_percent = loss_percent
    if (
        _positive(stop_loss_percent) and resolved_fee_percent is not None
        and resolved_slippage_percent is not None
    ):
        component_loss_percent = (
            stop_loss_percent + resolved_fee_percent + resolved_slippage_percent
        )
    if (
        _positive(minimum_order_notional) and component_loss_percent is not None
        and _positive(risk_percent)
    ):
        min_equity_by_risk = (
            minimum_order_notional * component_loss_percent / risk_percent
        )
        min_available_by_margin = (
            minimum_order_notional
            / (effective_leverage * MARGIN_BUFFER_RATIO)
            if _positive(effective_leverage) else None
        )
        estimated_minimum_equity = _max_optional(
            min_equity_by_risk, min_available_by_margin
        )

    blocking = tuple(
        policy_reasons + market_reasons + capital_reasons + liquidity_reasons
    )
    reasons = tuple(
        list(blocking) + (list(sizing.reasons) if sizing is not None else [])
    )
    if sizing is not None and not feasible:
        reasons = tuple(list(reasons) + ["MINIMUM_ORDER_NOT_FEASIBLE"])
    reasons = tuple(list(reasons) + entry_reasons)
    reasons = tuple(dict.fromkeys(reasons))

    eligible = bool(feasible and not blocking and not entry_reasons)
    execution_eligible = bool(feasible and not blocking)
    unknown_reasons = {
        "MARKET_METADATA_INCOMPLETE", "MARKET_METADATA_STALE",
        "CAPITAL_AUTHORITY_INCOMPLETE", "CAPITAL_AUTHORITY_STALE",
        "LEVERAGE_AUTHORITY_INVALID",
    }
    if unknown_reasons.intersection(reasons):
        eligibility_status = "UNKNOWN"
    elif not execution_eligible:
        eligibility_status = "INELIGIBLE"
    else:
        eligibility_status = "ELIGIBLE"

    provenance = {
        "eligibilityAuthority": "MONEY_MANAGEMENT",
        "capitalAuthority": capital.capital_authority,
        "capitalSource": capital.capital_source,
        "inputAuthority": capital.input_authority,
        "policyVersion": capital.policy_version,
        "metadataEvaluatedAt": _value(metadata.metadata_evaluated_at),
        "mmEvaluatedAt": _value(capital.evaluated_at),
        "evaluatedAt": _value(evaluated_at),
        "riskPercentSource": "MONEY_MANAGEMENT_CONFIG",
        "stopLossPercentSource": "CANONICAL_RUNTIME_CONFIG",
        "effectiveLeverageSource": "CANONICAL_RUNTIME_CONFIG",
        "marginBufferRatio": _value(MARGIN_BUFFER_RATIO),
        "minimumNotionalSource": (
            "EXCHANGE_METADATA_AND_DERIVED"
            if metadata.minimum_notional is not None
            else "EXCHANGE_METADATA_DERIVED"
        ),
        "liquiditySource": (
            "PUBLIC_TOP_BOOK" if top_book_notional is not None
            else "NOT_PROVIDED"
        ),
    }

    return PerMarketEligibilityResult(
        metadata.canonical_symbol, eligible,
        bool(sizing is not None and sizing.calculation_allowed and not blocking),
        bool(feasible and not blocking),
        sizing.position_quantity if sizing is not None and not blocking else None,
        reasons,
        capital.capital_authority,
        capital.risk_budget, capital.remaining_exposure,
        capital.remaining_position_capacity, metadata.metadata_evaluated_at,
        capital.evaluated_at,
        sizing.final_position_notional if sizing is not None and not blocking else None,
        effective_leverage,
        market_data_ready=market_data_ready,
        capital_authority_ready=capital_authority_ready,
        mm_policy_eligible=mm_policy_eligible,
        execution_quantity_valid=execution_eligible,
        entry_authority_enabled=entry_authority_enabled,
        preselection_eligible=eligible,
        market_eligible=market_eligible,
        execution_eligible=execution_eligible,
        eligibility_status=eligibility_status,
        eligibility_authority="MONEY_MANAGEMENT",
        risk_percent=risk_percent,
        stop_loss_percent=stop_loss_percent,
        effective_cost_percent=effective_cost_percent,
        fee_percent=resolved_fee_percent,
        slippage_percent=resolved_slippage_percent,
        equity=capital.equity,
        available_capital=capital.available_capital,
        entry_price=entry_price,
        contract_multiplier=multiplier,
        quantity_step=quantity_step,
        minimum_quantity=minimum_quantity,
        minimum_order_notional=minimum_order_notional,
        tick_size=tick_size,
        estimated_stop_loss=estimated_stop_loss,
        estimated_fees=estimated_fees,
        estimated_slippage=estimated_slippage,
        estimated_loss=estimated_loss,
        required_margin=required_margin,
        available_margin=available_margin,
        margin_sufficient=margin_sufficient,
        risk_budget_sufficient=risk_budget_sufficient,
        liquidity_status=liquidity_status,
        liquidity_sufficient=liquidity_sufficient,
        top_book_notional=top_book_notional,
        estimated_minimum_equity=estimated_minimum_equity,
        rejection_reason=(reasons[0] if not eligible and reasons else None),
        provenance=provenance,
        order_authority=False,
    )


def _positive(value):
    return isinstance(value, Decimal) and value.is_finite() and value > 0


def _nonnegative(value):
    return isinstance(value, Decimal) and value.is_finite() and value >= 0


def _optional_percent(value):
    if value is None:
        return None
    try:
        result = Decimal(str(value))
    except Exception:
        return None
    return result if result.is_finite() and result >= 0 else None


def _max_optional(left, right):
    values = [item for item in (left, right) if item is not None]
    return max(values) if values else None
