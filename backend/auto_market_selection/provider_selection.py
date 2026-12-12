"""Work FF-02 provider-aware AUTO market selection.

This module extends the existing AUTO MARKET SELECTION foundation with an
explicit provider abstraction.  It deliberately **reuses** the existing
components instead of creating a second selector, ranking engine, MM engine or
PROP rule engine:

    provider universe -> MarketScanner -> CandidateRankingEngine
        -> MM capital/contract eligibility -> PROP eligibility
        -> market-data compatibility -> ranked fallback -> bound result

Provider identity is derived from the existing ``AccountIdentity`` contract
(see ``provider_universe.provider_identity``); no duplicate account model or
provider string table is introduced.

The result of selection is evidence only.  ``order_authority`` is always
``False`` and execution-time account / MM / PROP revalidation is still required
by Work CC before any order is submitted.
"""

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from threading import RLock
from typing import Mapping, Optional, Tuple

from backend.accounts.models import (
    AccountIdentity,
    AccountId,
    AccountType,
)
from backend.market.kucoin_futures_public import (
    MarketUniverseSnapshot,
    canonicalize_futures_symbol,
)
from backend.money_management.capital_eligibility import (
    CapitalEligibilityContract,
    evaluate_market_capital_eligibility,
)
from backend.prop_trading.contracts import (
    EvaluationState,
    FreshnessState,
    PropRuleEvaluation,
    RuleOperation,
)

from .candidate_ranking import CandidateRankingEngine, RankingStatus
from .market_data_resolution import (
    MarketDataResolutionStatus,
    MarketDataSourceRegistry,
    default_market_data_registry,
)
from .market_scanner import (
    MarketScanner,
    ScannerCandidate,
    ScannerCycleResult,
    ScannerInput,
    TickerSnapshot,
)
from .provider_contract import (
    CapabilityStatus,
    ProviderRegistration,
    ProviderRegistry,
    ProviderResolutionStatus,
    resolve_provider_registration,
)
from .provider_universe import (
    HYRO_EXECUTION_VENUES,
    HYRO_PROVIDER,
    AssetClass,
    ProviderUniverseSnapshot,
    UniverseCompleteness,
    account_stage,
    normalize_provider_symbol,
    provider_identity,
)


PROVIDER_SELECTION_CONTRACT_VERSION = "work-ff-02-provider-selection/v1"

_UNKNOWN_EXECUTION_REASONS = frozenset({
    "ELIGIBILITY_UNAVAILABLE", "MM_UNAVAILABLE", "MM_STALE",
    "CAPITAL_AUTHORITY_STALE", "CAPITAL_AUTHORITY_INCOMPLETE",
    "MARKET_METADATA_STALE", "MARKET_METADATA_INCOMPLETE",
    "LEVERAGE_AUTHORITY_INVALID", "TICKER_UNAVAILABLE", "TICKER_STALE",
    "UNIVERSE_UNAVAILABLE", "UNIVERSE_STALE",
})


def _utc(name: str, value: object) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise TypeError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _encoded(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, tuple):
        return [_encoded(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): _encoded(item) for key, item in value.items()}
    if hasattr(value, "to_dict"):
        return value.to_dict()
    return value


def _positive(value: object) -> bool:
    return isinstance(value, Decimal) and value.is_finite() and value > 0


class MarketDataCompatibilityStatus(str, Enum):
    COMPATIBLE = "COMPATIBLE"
    INCOMPATIBLE = "INCOMPATIBLE"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class MarketDataCompatibility:
    """Explicit market-data compatibility evidence for one symbol.

    Compatibility is validated against the declared market-data venue, contract,
    quantity/price units and freshness.  ``None`` means UNKNOWN, which fails
    closed.  ``False`` means definitively incompatible.
    """

    symbol: str
    market_data_venue: str
    observed_at: datetime
    provenance: str
    symbol_compatible: Optional[bool] = None
    contract_compatible: Optional[bool] = None
    quantity_unit_compatible: Optional[bool] = None
    price_unit_compatible: Optional[bool] = None
    price_deviation_validated: Optional[bool] = None
    source_venue_compatible: Optional[bool] = None
    quantity_unit: Optional[str] = None
    price_unit: Optional[str] = None
    reason_codes: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "symbol", normalize_provider_symbol(self.symbol))
        object.__setattr__(self, "market_data_venue", str(self.market_data_venue).strip().upper())
        object.__setattr__(self, "observed_at", _utc("observed_at", self.observed_at))
        if not isinstance(self.provenance, str) or not self.provenance.strip():
            raise ValueError("provenance must be a non-empty string")
        for name in (
            "symbol_compatible", "contract_compatible", "quantity_unit_compatible",
            "price_unit_compatible", "price_deviation_validated",
            "source_venue_compatible",
        ):
            value = getattr(self, name)
            if value is not None and type(value) is not bool:
                raise TypeError(f"{name} must be bool or None")
        object.__setattr__(self, "reason_codes", tuple(str(item) for item in self.reason_codes))

    def evaluate(self, *, now: datetime, max_age_seconds: int):
        now = _utc("now", now)
        reasons = list(self.reason_codes)
        flags = (
            self.symbol_compatible,
            self.contract_compatible,
            self.quantity_unit_compatible,
            self.price_unit_compatible,
            self.price_deviation_validated,
            self.source_venue_compatible,
        )
        age = (now - self.observed_at).total_seconds()
        fresh = 0 <= age <= max_age_seconds
        if not fresh:
            reasons.append("MARKET_DATA_STALE")
        if any(flag is False for flag in flags):
            return MarketDataCompatibilityStatus.INCOMPATIBLE, tuple(dict.fromkeys(reasons)) or ("MARKET_DATA_INCOMPATIBLE",)
        if any(flag is None for flag in flags) or not fresh:
            return MarketDataCompatibilityStatus.UNKNOWN, tuple(dict.fromkeys(reasons)) or ("MARKET_DATA_COMPATIBILITY_UNKNOWN",)
        return MarketDataCompatibilityStatus.COMPATIBLE, ()

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "marketDataVenue": self.market_data_venue,
            "observedAt": _encoded(self.observed_at),
            "provenance": self.provenance,
            "symbolCompatible": self.symbol_compatible,
            "contractCompatible": self.contract_compatible,
            "quantityUnitCompatible": self.quantity_unit_compatible,
            "priceUnitCompatible": self.price_unit_compatible,
            "priceDeviationValidated": self.price_deviation_validated,
            "sourceVenueCompatible": self.source_venue_compatible,
            "quantityUnit": self.quantity_unit,
            "priceUnit": self.price_unit,
            "reasonCodes": list(self.reason_codes),
        }


def build_market_data_compatibility(
    *,
    symbol: str,
    market_data_venue: str,
    observed_at: datetime,
    provenance: str,
    now: datetime,
    max_age_seconds: int = 60,
    quantity_unit: Optional[str] = None,
    price_unit: Optional[str] = "QUOTE",
    symbol_compatible: bool = True,
    contract_compatible: bool = True,
    quantity_unit_compatible: Optional[bool] = True,
    price_unit_compatible: Optional[bool] = True,
    price_deviation_validated: Optional[bool] = True,
    source_venue_compatible: Optional[bool] = True,
    reason_codes: Tuple[str, ...] = (),
) -> MarketDataCompatibility:
    """Factory for fixtures and provider adapters (no I/O, no inference)."""

    compatibility = MarketDataCompatibility(
        symbol=symbol,
        market_data_venue=market_data_venue,
        observed_at=observed_at,
        provenance=provenance,
        symbol_compatible=symbol_compatible,
        contract_compatible=contract_compatible,
        quantity_unit_compatible=quantity_unit_compatible,
        price_unit_compatible=price_unit_compatible,
        price_deviation_validated=price_deviation_validated,
        source_venue_compatible=source_venue_compatible,
        quantity_unit=quantity_unit,
        price_unit=price_unit,
        reason_codes=reason_codes,
    )
    status, _ = compatibility.evaluate(now=_utc("now", now), max_age_seconds=max_age_seconds)
    if status is not MarketDataCompatibilityStatus.COMPATIBLE:
        return compatibility
    return compatibility


@dataclass(frozen=True)
class ProviderSelectionContext:
    """Account/provider/venue binding for one selection evaluation."""

    account_identity: AccountIdentity
    market_data_venue: str
    stage: Optional[str] = None
    rule_revision: Optional[int] = None
    universe_revision: Optional[str] = None

    def __post_init__(self) -> None:
        if not isinstance(self.account_identity, AccountIdentity):
            raise TypeError("AccountIdentity required")
        venue = str(self.market_data_venue).strip().upper()
        if not venue:
            raise ValueError("market_data_venue must be non-empty")
        object.__setattr__(self, "market_data_venue", venue)
        stage = self.stage if self.stage is not None else account_stage(self.account_identity)
        object.__setattr__(self, "stage", str(stage).strip().upper())
        if self.rule_revision is not None and (
            isinstance(self.rule_revision, bool)
            or not isinstance(self.rule_revision, int)
            or self.rule_revision < 1
        ):
            raise ValueError("rule_revision must be a positive integer or None")
        object.__setattr__(self, "provider", provider_identity(self.account_identity))

    provider: str = field(init=False, default="")

    @property
    def account_id(self) -> AccountId:
        return self.account_identity.account_id

    @property
    def is_prop(self) -> bool:
        return self.account_identity.account_type is AccountType.PROP

    def to_dict(self) -> dict:
        return {
            "provider": self.provider,
            "executionVenue": self.account_identity.execution_venue.value,
            "marketDataVenue": self.market_data_venue,
            "accountId": self.account_id.value,
            "stage": self.stage,
            "ruleRevision": self.rule_revision,
            "universeRevision": self.universe_revision,
        }


@dataclass(frozen=True)
class ProviderSelectionInput:
    context: ProviderSelectionContext
    universe: ProviderUniverseSnapshot
    capital: CapitalEligibilityContract
    ticker_snapshot: TickerSnapshot
    market_data_compatibility: Mapping[str, MarketDataCompatibility]
    evaluated_at: datetime
    risk_percent: Decimal
    stop_loss_percent: Decimal
    effective_cost_percent: Decimal
    effective_leverage: Decimal
    prop_evaluation: Optional[PropRuleEvaluation] = None
    fee_percent: Optional[Decimal] = None
    slippage_percent: Optional[Decimal] = None
    minimum_liquidity_multiple: Decimal = Decimal("1")
    maximum_universe_age_seconds: int = 900
    maximum_compatibility_age_seconds: int = 60
    excluded_symbols: Tuple[str, ...] = ()
    require_market_data_compatibility: bool = True
    provider_registry: Optional[ProviderRegistry] = None
    market_data_registry: Optional[MarketDataSourceRegistry] = None
    enforce_provider_capabilities: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.context, ProviderSelectionContext):
            raise TypeError("ProviderSelectionContext required")
        if not isinstance(self.universe, ProviderUniverseSnapshot):
            raise TypeError("ProviderUniverseSnapshot required")
        if not isinstance(self.capital, CapitalEligibilityContract):
            raise TypeError("CapitalEligibilityContract required")
        if not isinstance(self.ticker_snapshot, TickerSnapshot):
            raise TypeError("TickerSnapshot required")
        object.__setattr__(self, "evaluated_at", _utc("evaluated_at", self.evaluated_at))
        for name in (
            "risk_percent", "stop_loss_percent", "effective_cost_percent",
            "effective_leverage", "minimum_liquidity_multiple",
        ):
            value = getattr(self, name)
            if not isinstance(value, Decimal) or not value.is_finite():
                raise TypeError(f"{name} must be a finite Decimal")
        if self.fee_percent is not None and not isinstance(self.fee_percent, Decimal):
            raise TypeError("fee_percent must be Decimal or None")
        if self.slippage_percent is not None and not isinstance(self.slippage_percent, Decimal):
            raise TypeError("slippage_percent must be Decimal or None")
        if self.maximum_universe_age_seconds <= 0:
            raise ValueError("maximum_universe_age_seconds must be positive")
        if self.maximum_compatibility_age_seconds <= 0:
            raise ValueError("maximum_compatibility_age_seconds must be positive")
        object.__setattr__(self, "excluded_symbols", tuple(
            normalize_provider_symbol(item) for item in (self.excluded_symbols or ())
        ))


class ProviderSelectionStatus(str, Enum):
    SELECTED = "SELECTED"
    NO_EXECUTABLE_SYMBOL = "NO_EXECUTABLE_SYMBOL"
    NO_ELIGIBLE_MARKET = "NO_ELIGIBLE_MARKET"
    NO_RANKABLE_MARKET = "NO_RANKABLE_MARKET"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class ProviderSelectionResult:
    status: ProviderSelectionStatus
    provider: str
    execution_venue: str
    market_data_venue: str
    account_id: str
    stage: str
    rule_revision: Optional[int]
    universe_revision: str
    completeness: str
    evaluated_at: datetime
    selected_symbol: Optional[str]
    selected_rank: Optional[int]
    fallback_applied: bool
    prop_required: bool
    prop_eligible: bool
    ranked_symbols: Tuple[str, ...]
    skipped_candidates: Tuple[dict, ...]
    reason_codes: Tuple[str, ...]
    universe_count: int
    evaluated_count: int
    unevaluated_count: int
    market_eligible_count: int
    market_rejected_count: int
    execution_eligible_count: int
    execution_rejected_count: int
    execution_unknown_count: int
    selected_evidence: Optional[dict] = None
    selected_market_context: Optional[dict] = None
    provider_resolution_status: Optional[str] = None
    market_data_status: Optional[str] = None
    market_data_source_venue: Optional[str] = None
    market_data_reason_codes: Tuple[str, ...] = ()
    universe_scope: Optional[str] = None
    asset_classes: Tuple[str, ...] = ()
    contract_version: str = PROVIDER_SELECTION_CONTRACT_VERSION
    order_authority: bool = False
    analysis_ranked_symbols: Tuple[str, ...] = ()
    analysis_top_symbol: Optional[str] = None
    analysis_ranking_status: str = "NOT_RUN"
    unevaluated_candidates: Tuple[dict, ...] = ()
    execution_outcomes: Tuple[dict, ...] = ()

    def to_dict(self) -> dict:
        return {
            "contractVersion": self.contract_version,
            "status": self.status.value,
            "provider": self.provider,
            "executionVenue": self.execution_venue,
            "marketDataVenue": self.market_data_venue,
            "accountId": self.account_id,
            "stage": self.stage,
            "ruleRevision": self.rule_revision,
            "universeRevision": self.universe_revision,
            "completeness": self.completeness,
            "evaluatedAt": _encoded(self.evaluated_at),
            "selectedSymbol": self.selected_symbol,
            "selectedRank": self.selected_rank,
            "fallbackApplied": self.fallback_applied,
            "propRequired": self.prop_required,
            "propEligible": self.prop_eligible,
            "rankedSymbols": list(self.ranked_symbols),
            "analysisRankedSymbols": list(self.analysis_ranked_symbols),
            "analysisTopSymbol": self.analysis_top_symbol,
            "analysisRankingStatus": self.analysis_ranking_status,
            "analysisIsExecutionSelection": False,
            "unevaluatedCandidates": [dict(item) for item in self.unevaluated_candidates],
            "executionOutcomes": [dict(item) for item in self.execution_outcomes],
            "skippedCandidates": [dict(item) for item in self.skipped_candidates],
            "reasonCodes": list(self.reason_codes),
            "counts": {
                "universeCount": self.universe_count,
                "evaluatedCount": self.evaluated_count,
                "unevaluatedCount": self.unevaluated_count,
                "marketEligibleCount": self.market_eligible_count,
                "marketRejectedCount": self.market_rejected_count,
                "executionEligibleCount": self.execution_eligible_count,
                "executionRejectedCount": self.execution_rejected_count,
                "executionUnknownCount": self.execution_unknown_count,
            },
            "selectedEvidence": _encoded(self.selected_evidence),
            "selectedMarketContext": _encoded(self.selected_market_context),
            "providerResolutionStatus": self.provider_resolution_status,
            "marketDataStatus": self.market_data_status,
            "marketDataSourceVenue": self.market_data_source_venue,
            "marketDataReasonCodes": list(self.market_data_reason_codes),
            "universeScope": self.universe_scope,
            "assetClasses": list(self.asset_classes),
            "orderAuthority": False,
            "orderCreated": False,
            "orderSubmitted": False,
            "sizingStage": "PRE_SELECTION_ELIGIBILITY",
            "requiresExecutionTimeRevalidation": True,
        }

    def evaluation_id(self) -> str:
        """Deterministic evidence identifier for cross-report correlation."""

        payload = {
            "provider": self.provider,
            "accountId": self.account_id,
            "stage": self.stage,
            "universeRevision": self.universe_revision,
            "evaluatedAt": _encoded(self.evaluated_at),
            "status": self.status.value,
            "selectedSymbol": self.selected_symbol,
            "reasonCodes": list(self.reason_codes),
        }
        import json
        from hashlib import sha256

        identity = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
        return "ams-selection-" + sha256(identity.encode("utf-8")).hexdigest()[:20]

    def to_read_model(self) -> dict:
        return {
            "provider": self.provider,
            "executionVenue": self.execution_venue,
            "marketDataVenue": self.market_data_venue,
            "accountId": self.account_id,
            "stage": self.stage,
            "ruleRevision": self.rule_revision,
            "universeRevision": self.universe_revision,
            "completeness": self.completeness,
            "evaluatedAt": _encoded(self.evaluated_at),
            "status": self.status.value,
            "selectedSymbol": self.selected_symbol,
            "selectedRank": self.selected_rank,
            "fallbackApplied": self.fallback_applied,
            "propRequired": self.prop_required,
            "propEligible": self.prop_eligible,
            "counts": {
                "universeCount": self.universe_count,
                "evaluatedCount": self.evaluated_count,
                "unevaluatedCount": self.unevaluated_count,
                "marketEligibleCount": self.market_eligible_count,
                "marketRejectedCount": self.market_rejected_count,
                "executionEligibleCount": self.execution_eligible_count,
                "executionRejectedCount": self.execution_rejected_count,
                "executionUnknownCount": self.execution_unknown_count,
            },
            "reasonCodes": list(self.reason_codes),
            "analysisRankedSymbols": list(self.analysis_ranked_symbols),
            "analysisTopSymbol": self.analysis_top_symbol,
            "analysisRankingStatus": self.analysis_ranking_status,
            "unevaluatedCandidates": [dict(item) for item in self.unevaluated_candidates],
            "executionOutcomes": [dict(item) for item in self.execution_outcomes],
            "orderAuthority": False,
            "providerResolutionStatus": self.provider_resolution_status,
            "marketDataStatus": self.market_data_status,
            "marketDataSourceVenue": self.market_data_source_venue,
            "marketDataReasonCodes": list(self.market_data_reason_codes),
            "universeScope": self.universe_scope,
            "assetClasses": list(self.asset_classes),
            "evaluationId": self.evaluation_id(),
        }

    def to_analysis_handoff(self) -> dict:
        """Market-analysis DTO for CC.  This is not an execution selection."""

        symbol = self.analysis_top_symbol
        return {
            "contractVersion": self.contract_version,
            "kind": "MARKET_ANALYSIS_ONLY",
            "orderAuthority": False,
            "executionStatus": self.status.value,
            "selectedSymbol": self.selected_symbol,
            "analysisRankedSymbols": list(self.analysis_ranked_symbols),
            "analysisTopSymbol": symbol,
            "analysisRankingStatus": self.analysis_ranking_status,
            "analysisIsExecutionSelection": False,
            "microEdgeInput": None if symbol is None else {
                "symbol": symbol,
                "source": "ANALYSIS_RANKING",
                "orderAuthority": False,
                "mustNotBuildExecutionIntent": True,
            },
        }

    def to_work_cc_handoff(self) -> dict:
        """Selected-candidate DTO consumed by Work CC Trading Cycle."""

        return {
            "contractVersion": self.contract_version,
            "provider": self.provider,
            "executionVenue": self.execution_venue,
            "marketDataVenue": self.market_data_venue,
            "accountId": self.account_id,
            "stage": self.stage,
            "ruleRevision": self.rule_revision,
            "universeRevision": self.universe_revision,
            "selectionStatus": self.status.value,
            "selectedSymbol": self.selected_symbol,
            "selectedRank": self.selected_rank,
            "fallbackApplied": self.fallback_applied,
            "propRequired": self.prop_required,
            "propEligible": self.prop_eligible,
            "marketContext": _encoded(self.selected_market_context),
            "sizingEvidence": _encoded(self.selected_evidence),
            "orderAuthority": False,
            "orderCreated": False,
            "orderSubmitted": False,
            "requiresExecutionTimeRevalidation": True,
            "requiresOfficialAccountRevalidation": True,
            "requiresMmRevalidation": True,
            "requiresPropRevalidation": self.prop_required,
            "microEdgeCompatible": self.selected_symbol is not None,
        }


def _validate_binding(request: ProviderSelectionInput) -> Tuple[str, ...]:
    context = request.context
    universe = request.universe
    reasons = []
    provider = provider_identity(context.account_identity)
    if universe.provider != provider:
        reasons.append("PROVIDER_CONTEXT_MISMATCH")
    if universe.account_id != context.account_id:
        reasons.append("ACCOUNT_CONTEXT_MISMATCH")
    if universe.stage != context.stage:
        reasons.append("STAGE_CONTEXT_MISMATCH")
    if context.is_prop and context.stage != account_stage(context.account_identity):
        reasons.append("STAGE_CONTEXT_MISMATCH")
    if context.rule_revision is not None and universe.rule_revision != context.rule_revision:
        reasons.append("RULE_REVISION_MISMATCH")
    if context.universe_revision is not None and universe.universe_revision != context.universe_revision:
        reasons.append("UNIVERSE_REVISION_MISMATCH")

    account_venue = context.account_identity.execution_venue.value
    if provider == HYRO_PROVIDER:
        if (
            universe.execution_venue not in HYRO_EXECUTION_VENUES
            or account_venue not in HYRO_EXECUTION_VENUES
        ):
            reasons.append("EXECUTION_VENUE_MISMATCH")
        # HYRO_MCP and BYBIT_DEMO are both members of the allowed set, but for
        # different account types (native Hyro MCP trial vs the old
        # Bybit-linked challenge).  A mixed account/universe binding must be
        # rejected here rather than passing a bare allowed-set membership, so
        # the two venues can never cross over.
        if universe.execution_venue != account_venue:
            reasons.append("EXECUTION_VENUE_MISMATCH")
        # KuCoin is a permitted market-data venue for the common analysis
        # pipeline.  A KuCoin *execution* fallback is impossible by
        # construction: the account execution venue must be HYRO_MCP (enforced
        # above) and HYRO_MCP never routes an order to a KuCoin exchange.
    elif universe.execution_venue != account_venue:
        reasons.append("EXECUTION_VENUE_MISMATCH")

    if universe.freshness != "FRESH":
        reasons.append("UNIVERSE_STALE")
    age = (request.evaluated_at - universe.evaluated_at).total_seconds()
    if age < 0 or age > request.maximum_universe_age_seconds:
        reasons.append("UNIVERSE_STALE")
    if universe.completeness is UniverseCompleteness.UNKNOWN:
        reasons.append("UNIVERSE_COMPLETENESS_UNKNOWN")
    return tuple(dict.fromkeys(reasons))


def _ticker_index(ticker_snapshot: TickerSnapshot):
    index = {}
    for ticker in ticker_snapshot.tickers:
        index[canonicalize_futures_symbol(ticker.exchange_symbol)] = ticker
        try:
            index[normalize_provider_symbol(ticker.exchange_symbol)] = ticker
        except ValueError:
            continue
    return index


def _top_book_notional(ticker) -> Optional[Decimal]:
    if ticker is None:
        return None
    prices = (ticker.best_bid, ticker.best_ask)
    sizes = (ticker.bid_size, ticker.ask_size)
    if any(value is None or not value.is_finite() or value <= 0 for value in prices + sizes):
        return None
    mid = (ticker.best_bid + ticker.best_ask) / Decimal("2")
    return min(ticker.bid_size, ticker.ask_size) * mid


def _build_contracts(request, ticker_index):
    contracts = {}
    instruments = {}
    unevaluated = []
    for instrument in request.universe.instruments:
        if not instrument.structurally_usable:
            unevaluated.append({
                "symbol": instrument.symbol,
                "reasonCodes": list(instrument.structural_reason_codes()),
            })
            continue
        metadata = instrument.to_market_metadata()
        ticker = ticker_index.get(instrument.symbol) or ticker_index.get(
            canonicalize_futures_symbol(instrument.exchange_symbol)
        )
        if instrument.last_price is None and ticker is not None and _positive(ticker.last_price):
            metadata = replace(metadata, last_price=ticker.last_price)
        metadata = replace(
            metadata,
            canonical_symbol=instrument.symbol,
        )
        contracts[instrument.symbol] = metadata
        instruments[instrument.symbol] = instrument
    ordered = tuple(contracts[key] for key in sorted(contracts))
    return ordered, contracts, instruments, tuple(unevaluated)


def _mm_eligibility(request, contracts, ticker_index):
    results = {}
    for metadata in contracts:
        ticker = ticker_index.get(metadata.canonical_symbol) or ticker_index.get(
            canonicalize_futures_symbol(metadata.exchange_symbol)
        )
        try:
            results[metadata.canonical_symbol] = evaluate_market_capital_eligibility(
                metadata,
                request.capital,
                stop_loss_percent=request.stop_loss_percent,
                effective_cost_percent=request.effective_cost_percent,
                risk_percent=request.risk_percent,
                evaluated_at=request.capital.evaluated_at,
                effective_leverage=request.effective_leverage,
                fee_percent=request.fee_percent,
                slippage_percent=request.slippage_percent,
                top_book_notional=_top_book_notional(ticker),
                minimum_liquidity_multiple=request.minimum_liquidity_multiple,
            )
        except (TypeError, ValueError):
            continue
    return results


def _prop_gate(request):
    """Return (prop_required, prop_eligible, reasons, outcome)."""

    context = request.context
    if not context.is_prop:
        return False, True, (), "PASS"
    evaluation = request.prop_evaluation
    if evaluation is None:
        return True, False, ("PROP_AUTHORITY_UNAVAILABLE",), "UNKNOWN"
    if not isinstance(evaluation, PropRuleEvaluation):
        return True, False, ("PROP_AUTHORITY_INVALID",), "UNKNOWN"
    reasons = []
    if evaluation.account_id != context.account_id:
        reasons.append("PROP_ACCOUNT_CONTEXT_MISMATCH")
    if evaluation.operation is not RuleOperation.ENTRY:
        reasons.append("PROP_OPERATION_INVALID")
    if context.rule_revision is not None and evaluation.rule_set_revision != context.rule_revision:
        reasons.append("PROP_RULE_REVISION_MISMATCH")
    if evaluation.freshness_state is not FreshnessState.FRESH:
        reasons.append("PROP_AUTHORITY_STALE")
    if reasons:
        return True, False, tuple(dict.fromkeys(reasons)), "UNKNOWN"
    if evaluation.overall_state is EvaluationState.PASS and evaluation.entry_allowed is True:
        return True, True, (), "PASS"
    blockers = tuple(evaluation.blocking_rule_codes) or ("PROP_ENTRY_NOT_ALLOWED",)
    return True, False, tuple(dict.fromkeys(blockers)), "REJECT"


def _combine_outcomes(outcomes):
    rejects = []
    unknowns = []
    for outcome, reasons in outcomes:
        if outcome == "REJECT":
            rejects.extend(reasons)
        elif outcome == "UNKNOWN":
            unknowns.extend(reasons)
    if rejects:
        return "REJECT", tuple(dict.fromkeys(rejects))
    if unknowns:
        return "UNKNOWN", tuple(dict.fromkeys(unknowns))
    return "PASS", ()


def _observation_outcome(observation: Optional[ScannerCandidate]):
    if observation is None:
        return "UNKNOWN", ("SCANNER_OBSERVATION_UNAVAILABLE",)
    capital_reasons = tuple(str(item) for item in (observation.capital_reason_codes or ()))
    if observation.execution_eligible is True:
        # Work CC adaptation: the accepted contract keeps ``execution_eligible``
        # as technical feasibility and deliberately excludes the MM entry lock.
        # The selection predicate must therefore enforce MM entry authority
        # independently so an MM-locked candidate can never be handed off as
        # actionable.
        if "MM_ENTRY_LOCKED" in capital_reasons:
            return "REJECT", ("MM_ENTRY_LOCKED",)
        return "PASS", ()
    reasons = capital_reasons or tuple(
        str(getattr(item, "value", item)) for item in (observation.rejection_reasons or ())
    ) or ("EXECUTION_INELIGIBLE",)
    if any(reason in _UNKNOWN_EXECUTION_REASONS for reason in reasons):
        return "UNKNOWN", reasons
    return "REJECT", reasons


def _capability_registration(request):
    """Resolve the provider capability document when FF-03 enforcement is on.

    A registration alone is not enough: the capabilities that selection
    actually consumes must be available.  An incomplete provider stays
    non-executable instead of silently producing a candidate.  Execution
    capability is deliberately *not* required — market selection is not order
    authority — but an unknown/unavailable observation or universe/metadata
    capability fails closed.
    """

    if not (request.enforce_provider_capabilities or request.provider_registry is not None):
        return None, None, ()
    resolution = resolve_provider_registration(
        request.context.account_identity, request.provider_registry
    )
    if not resolution.resolved:
        return resolution.registration, resolution.status.value, tuple(resolution.reason_codes)
    registration = resolution.registration
    required = [
        ("INSTRUMENT_UNIVERSE", registration.instrument_universe_capability),
        ("INSTRUMENT_METADATA", registration.instrument_metadata_capability),
        ("OBSERVATION", registration.observation_capability),
        ("CAPITAL_AUTHORITY", registration.capital_authority_capability),
    ]
    if request.context.is_prop:
        required.append(("PROP_RULE", registration.prop_rule_capability))
    reasons = [
        f"{name}_CAPABILITY_UNAVAILABLE"
        for name, status in required
        if status is not CapabilityStatus.AVAILABLE
    ]
    return registration, resolution.status.value, tuple(dict.fromkeys(reasons))


def _effective_asset_class(instrument, registration) -> AssetClass:
    """Declared asset class only.

    An undeclared asset class stays ``UNKNOWN`` so the capability gate fails
    closed.  It is never promoted to the first class the provider happens to
    support, because that would let an unidentified instrument pass an
    asset-class check it was never verified against.
    """

    if instrument.has_declared_asset_class:
        return instrument.asset_class
    return AssetClass.UNKNOWN


def _gate_symbol(request, symbol, observation, instrument, prop_gate,
                 registration=None, market_data_gate=None):
    if instrument is None:
        return "UNKNOWN", ("PROVIDER_INSTRUMENT_UNAVAILABLE",)
    outcomes = [_observation_outcome(observation)]

    if registration is not None:
        effective_asset_class = _effective_asset_class(instrument, registration)
        if not registration.supports_asset_class(effective_asset_class):
            outcomes.append(("REJECT", ("ASSET_CLASS_UNSUPPORTED",)))
        if market_data_gate is not None:
            md_status, md_reasons = market_data_gate
            if md_status is MarketDataResolutionStatus.AVAILABLE:
                outcomes.append(("PASS", ()))
            elif md_status is MarketDataResolutionStatus.UNKNOWN:
                outcomes.append(("UNKNOWN", md_reasons or ("MARKET_DATA_CONNECTIVITY_UNKNOWN",)))
            else:
                outcomes.append(("REJECT", md_reasons or ("MARKET_DATA_UNAVAILABLE",)))

    if instrument.account_eligible is None:
        outcomes.append(("UNKNOWN", ("ACCOUNT_INSTRUMENT_ELIGIBILITY_UNKNOWN",)))
    elif instrument.account_eligible is False:
        outcomes.append(("REJECT", ("ACCOUNT_INSTRUMENT_INELIGIBLE",)))

    compatibility = request.market_data_compatibility.get(symbol)
    if compatibility is None:
        compatibility = request.market_data_compatibility.get(
            canonicalize_futures_symbol(symbol)
        )
    if compatibility is None:
        if request.require_market_data_compatibility:
            outcomes.append(("UNKNOWN", ("MARKET_DATA_COMPATIBILITY_UNKNOWN",)))
    else:
        if compatibility.market_data_venue != request.context.market_data_venue:
            outcomes.append(("REJECT", ("MARKET_DATA_VENUE_MISMATCH",)))
        if compatibility.symbol != symbol:
            outcomes.append(("REJECT", ("MARKET_DATA_SYMBOL_MISMATCH",)))
        status, reasons = compatibility.evaluate(
            now=request.evaluated_at,
            max_age_seconds=request.maximum_compatibility_age_seconds,
        )
        if status is MarketDataCompatibilityStatus.INCOMPATIBLE:
            outcomes.append(("REJECT", reasons))
        elif status is MarketDataCompatibilityStatus.UNKNOWN:
            outcomes.append(("UNKNOWN", reasons))

    outcomes.append((prop_gate[3], prop_gate[2]))
    return _combine_outcomes(outcomes)


def _observations(scanner_result: ScannerCycleResult):
    result = {}
    for item in tuple(scanner_result.candidates) + tuple(scanner_result.rejections):
        result[item.symbol] = item
    return result


def _market_context(instrument, observation, request) -> dict:
    return {
        "symbol": instrument.symbol,
        "exchangeSymbol": instrument.exchange_symbol,
        "quantityUnit": instrument.quantity_unit.value,
        "assetClass": instrument.asset_class.value,
        "providerSymbol": instrument.exchange_symbol,
        "canonicalInstrumentId": instrument.canonical_instrument_id,
        "executionVenue": request.context.account_identity.execution_venue.value,
        "marketDataVenue": request.context.market_data_venue,
        "bestBid": _encoded(observation.best_bid),
        "bestAsk": _encoded(observation.best_ask),
        "lastPrice": _encoded(observation.last_price),
        "bidSize": _encoded(observation.bid_size),
        "askSize": _encoded(observation.ask_size),
        "spread": _encoded(observation.spread),
        "spreadPercent": _encoded(observation.spread_percent),
        "quantityStep": _encoded(instrument.quantity_step),
        "minimumQuantity": _encoded(instrument.minimum_quantity),
        "maximumQuantity": _encoded(instrument.maximum_quantity),
        "minimumNotional": _encoded(instrument.minimum_notional),
        "tickSize": _encoded(instrument.tick_size),
        "contractMultiplier": _encoded(instrument.effective_multiplier),
        "provenance": instrument.provenance,
        "marketEligible": observation.market_eligible,
        "executionEligible": observation.execution_eligible,
        "microEdgeCompatible": True,
    }


def select_provider_market(
    request: ProviderSelectionInput, *, evidence_out: Optional[dict] = None,
) -> ProviderSelectionResult:
    """Run the provider-aware selection pipeline and return bound evidence.

    ``evidence_out`` is an optional mutable mapping used by FF-03's report
    builder to receive the intermediate *existing* scanner/ranking cycles
    without re-running them.  It never changes selection behaviour.
    """

    if not isinstance(request, ProviderSelectionInput):
        raise TypeError("ProviderSelectionInput required")
    context = request.context
    universe = request.universe
    result_binding = dict(
        provider=context.provider,
        execution_venue=context.account_identity.execution_venue.value,
        market_data_venue=context.market_data_venue,
        account_id=context.account_id.value,
        stage=context.stage or account_stage(context.account_identity),
        rule_revision=context.rule_revision,
        universe_revision=universe.universe_revision,
        completeness=universe.completeness.value,
        evaluated_at=request.evaluated_at,
    )

    binding_reasons = _validate_binding(request)
    if binding_reasons:
        return ProviderSelectionResult(
            status=ProviderSelectionStatus.UNAVAILABLE,
            selected_symbol=None, selected_rank=None, fallback_applied=False,
            prop_required=context.is_prop, prop_eligible=False,
            ranked_symbols=(), skipped_candidates=(), reason_codes=binding_reasons,
            analysis_ranked_symbols=(), analysis_top_symbol=None,
            analysis_ranking_status="NOT_RUN",
            unevaluated_candidates=tuple(
                {"symbol": item.symbol, "reasonCodes": list(binding_reasons)}
                for item in universe.instruments
            ),
            universe_count=len(universe.instruments), evaluated_count=0,
            unevaluated_count=len(universe.instruments),
            market_eligible_count=0, market_rejected_count=0,
            execution_eligible_count=0, execution_rejected_count=0,
            execution_unknown_count=0,
            universe_scope=universe.scope.value,
            asset_classes=[item.value for item in universe.asset_classes],
            **result_binding,
        )

    registration, provider_resolution_status, capability_reasons = _capability_registration(request)
    if capability_reasons:
        return ProviderSelectionResult(
            status=ProviderSelectionStatus.UNAVAILABLE,
            selected_symbol=None, selected_rank=None, fallback_applied=False,
            prop_required=context.is_prop, prop_eligible=False,
            ranked_symbols=(), skipped_candidates=(),
            reason_codes=capability_reasons,
            universe_count=len(universe.instruments), evaluated_count=0,
            unevaluated_count=len(universe.instruments),
            market_eligible_count=0, market_rejected_count=0,
            execution_eligible_count=0, execution_rejected_count=0,
            execution_unknown_count=0,
            provider_resolution_status=provider_resolution_status,
            universe_scope=universe.scope.value,
            asset_classes=[item.value for item in universe.asset_classes],
            **result_binding,
        )

    market_data_by_symbol = {}
    if request.market_data_registry is not None:
        registry = request.market_data_registry or default_market_data_registry()
        for instrument in universe.instruments:
            asset_class = _effective_asset_class(instrument, registration)
            market_data_by_symbol[instrument.symbol] = registry.resolve(
                provider_id=context.provider,
                asset_class=asset_class,
                requested_venue=context.market_data_venue,
            )

    ticker_index = _ticker_index(request.ticker_snapshot)
    contracts, metadata_by_symbol, instruments, unevaluated = _build_contracts(
        request, ticker_index
    )
    per_market = _mm_eligibility(request, contracts, ticker_index)

    scanner = MarketScanner()
    scanner_input = ScannerInput(
        universe=MarketUniverseSnapshot(
            contracts=contracts,
            evaluated_at=universe.evaluated_at,
            freshness=universe.freshness,
        ),
        ticker_snapshot=request.ticker_snapshot,
        capital=request.capital,
        per_market_eligibility=per_market,
        evaluated_at=request.evaluated_at,
    )
    scanner_result = scanner.scan(scanner_input)
    ranking_engine = CandidateRankingEngine()
    ranking = ranking_engine.rank(
        scanner_result,
        evaluated_at=request.evaluated_at,
        excluded_symbols=request.excluded_symbols,
    )
    analysis_ranking = ranking_engine.rank(
        scanner_result,
        evaluated_at=request.evaluated_at,
        excluded_symbols=request.excluded_symbols,
        candidate_source="market_eligible",
    )
    observations = _observations(scanner_result)
    if evidence_out is not None:
        evidence_out["scanner"] = scanner_result
        evidence_out["ranking"] = ranking
        evidence_out["registration"] = registration
        evidence_out["market_data"] = dict(market_data_by_symbol)
    prop_gate = _prop_gate(request)

    evaluated_symbols = tuple(sorted(metadata_by_symbol))
    outcomes = {}
    for symbol in evaluated_symbols:
        resolution = market_data_by_symbol.get(symbol)
        market_data_gate = None
        if resolution is not None:
            market_data_gate = (resolution.status, tuple(resolution.reason_codes))
        outcomes[symbol] = _gate_symbol(
            request, symbol, observations.get(symbol), instruments.get(symbol), prop_gate,
            registration=registration, market_data_gate=market_data_gate,
        )

    market_eligible_count = sum(
        1 for symbol in evaluated_symbols
        if observations.get(symbol) is not None and observations[symbol].market_eligible
    )
    execution_eligible_count = sum(
        1 for outcome, _ in outcomes.values() if outcome == "PASS"
    )
    execution_unknown_count = sum(
        1 for outcome, _ in outcomes.values() if outcome == "UNKNOWN"
    )
    execution_rejected_count = (
        len(evaluated_symbols) - execution_eligible_count - execution_unknown_count
    )

    selected = None
    skipped = []
    for ranked in ranking.ranked_candidates:
        symbol = ranked.symbol
        outcome, reasons = outcomes.get(symbol, ("UNKNOWN", ("SCANNER_OBSERVATION_UNAVAILABLE",)))
        if outcome == "PASS":
            selected = ranked
            break
        skipped.append({
            "symbol": symbol,
            "rank": ranked.rank,
            "outcome": outcome,
            "reasonCodes": list(reasons),
        })

    if selected is not None:
        status = ProviderSelectionStatus.SELECTED
    elif not evaluated_symbols:
        status = ProviderSelectionStatus.NO_ELIGIBLE_MARKET
    elif market_eligible_count == 0:
        status = ProviderSelectionStatus.NO_ELIGIBLE_MARKET
    elif ranking.status is RankingStatus.NO_RANKABLE_MARKET:
        status = ProviderSelectionStatus.NO_RANKABLE_MARKET
    else:
        status = ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL

    selected_symbol = selected.symbol if selected is not None else None
    selected_rank = selected.rank if selected is not None else None
    market_top = ranking.top_candidate.symbol if ranking.top_candidate is not None else None
    fallback = bool(
        selected is not None and market_top is not None and selected_symbol != market_top
    )
    reason_codes = []
    if status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL:
        for item in skipped:
            reason_codes.extend(item["reasonCodes"])
    elif status is ProviderSelectionStatus.NO_RANKABLE_MARKET:
        reason_codes.append("NO_RANKABLE_MARKET")
        for _symbol, (_outcome, reasons) in outcomes.items():
            reason_codes.extend(reasons)
    elif status is ProviderSelectionStatus.NO_ELIGIBLE_MARKET:
        reason_codes.append("NO_ELIGIBLE_MARKET")
        for item in unevaluated:
            reason_codes.extend(item["reasonCodes"])
    reason_codes = list(dict.fromkeys(reason_codes))
    analysis_symbols = tuple(item.symbol for item in analysis_ranking.ranked_candidates)

    selected_evidence = None
    selected_market_context = None
    if selected is not None:
        observation = observations[selected_symbol]
        instrument = instruments[selected_symbol]
        selected_evidence = {
            "symbol": selected_symbol,
            "rank": selected_rank,
            "marketEligible": observation.market_eligible,
            "executionEligible": observation.execution_eligible,
            "accountEligible": instrument.account_eligible,
            "propEligible": prop_gate[1],
            "executionEligibility": _encoded(observation.execution_eligibility),
            "capitalReasonCodes": list(observation.capital_reason_codes),
            "marketDataVenue": request.context.market_data_venue,
            "provenance": instrument.provenance,
            "orderAuthority": False,
        }
        selected_market_context = _market_context(instrument, observation, request)

    identity_payload = {
        "binding": _encoded(result_binding),
        "status": status.value,
        "selectedSymbol": selected_symbol,
        "rankedSymbols": [item.symbol for item in ranking.ranked_candidates],
        "skipped": skipped,
        "counts": [len(universe.instruments), len(evaluated_symbols), execution_eligible_count],
    }
    # Deterministic selection id (evidence correlation only; no state mutation).
    del identity_payload  # identity hash not currently surfaced; kept for parity

    execution_outcomes = tuple(
        {
            "symbol": symbol,
            "outcome": outcome,
            "reasonCodes": list(reasons),
        }
        for symbol, (outcome, reasons) in outcomes.items()
    )
    summary_symbol = selected_symbol or (market_top if market_top else None)
    summary_resolution = (
        market_data_by_symbol.get(summary_symbol) if summary_symbol else None
    )
    if summary_resolution is None and market_data_by_symbol:
        summary_resolution = next(iter(market_data_by_symbol.values()))
    market_data_status = (
        summary_resolution.status.value if summary_resolution is not None else None
    )
    market_data_venue = (
        summary_resolution.venue_id if summary_resolution is not None else None
    )
    market_data_reasons = (
        tuple(summary_resolution.reason_codes) if summary_resolution is not None else ()
    )

    return ProviderSelectionResult(
        status=status,
        selected_symbol=selected_symbol,
        selected_rank=selected_rank,
        fallback_applied=fallback,
        prop_required=prop_gate[0],
        prop_eligible=prop_gate[1],
        ranked_symbols=tuple(item.symbol for item in ranking.ranked_candidates),
        analysis_ranked_symbols=analysis_symbols,
        analysis_top_symbol=analysis_symbols[0] if analysis_symbols else None,
        analysis_ranking_status=analysis_ranking.status.value,
        unevaluated_candidates=tuple(unevaluated),
        execution_outcomes=execution_outcomes,
        skipped_candidates=tuple(skipped),
        reason_codes=tuple(reason_codes),
        universe_count=len(universe.instruments),
        evaluated_count=len(evaluated_symbols),
        unevaluated_count=len(unevaluated),
        market_eligible_count=market_eligible_count,
        market_rejected_count=len(evaluated_symbols) - market_eligible_count,
        execution_eligible_count=execution_eligible_count,
        execution_rejected_count=execution_rejected_count,
        execution_unknown_count=execution_unknown_count,
        selected_evidence=selected_evidence,
        selected_market_context=selected_market_context,
        provider_resolution_status=provider_resolution_status,
        market_data_status=market_data_status,
        market_data_source_venue=market_data_venue,
        market_data_reason_codes=market_data_reasons,
        universe_scope=universe.scope.value,
        asset_classes=tuple(item.value for item in universe.asset_classes),
        **result_binding,
    )


def selection_is_current(
    result: ProviderSelectionResult,
    *,
    account_identity: AccountIdentity,
    market_data_venue: Optional[str] = None,
    stage: Optional[str] = None,
    rule_revision: Optional[int] = None,
    universe_revision: Optional[str] = None,
) -> bool:
    """Return True only when the result is bound to the supplied context."""

    if not isinstance(result, ProviderSelectionResult):
        return False
    if not isinstance(account_identity, AccountIdentity):
        return False
    if result.account_id != account_identity.account_id.value:
        return False
    if result.provider != provider_identity(account_identity):
        return False
    expected_stage = str(stage).upper() if stage is not None else account_stage(account_identity)
    if result.stage != expected_stage:
        return False
    if market_data_venue is not None and result.market_data_venue != str(market_data_venue).upper():
        return False
    if rule_revision is not None and result.rule_revision != rule_revision:
        return False
    if universe_revision is not None and result.universe_revision != universe_revision:
        return False
    return True


class ProviderSelectionRegistry:
    """Owner-scoped selection publication with stale/revision invalidation.

    Mirrors the existing observation-publication safety model: a current result
    can only be replaced by a result for the same account/provider with a newer
    or equal evaluation time.  Cross-account and cross-provider late
    publications are rejected, and context/revision transitions invalidate the
    previous selection evidence.  Invalidation never touches open-position
    management obligations, which remain owned by execution.
    """

    def __init__(self) -> None:
        self._lock = RLock()
        self._by_account = {}

    def publish(self, result: ProviderSelectionResult) -> bool:
        if not isinstance(result, ProviderSelectionResult):
            raise TypeError("ProviderSelectionResult required")
        with self._lock:
            current = self._by_account.get(result.account_id)
            if current is not None:
                if current.provider != result.provider:
                    return False
                if current.execution_venue != result.execution_venue:
                    return False
                if result.evaluated_at < current.evaluated_at:
                    return False
            self._by_account[result.account_id] = result
            return True

    def current(self, account_id: AccountId) -> Optional[ProviderSelectionResult]:
        if not isinstance(account_id, AccountId):
            raise TypeError("AccountId required")
        with self._lock:
            return self._by_account.get(account_id.value)

    def invalidate(self, account_id: AccountId, *, reason: str = "SELECTION_INVALIDATED") -> bool:
        if not isinstance(account_id, AccountId):
            raise TypeError("AccountId required")
        with self._lock:
            return self._by_account.pop(account_id.value, None) is not None

    def invalidate_if_context_changed(
        self,
        account_id: AccountId,
        *,
        provider: str,
        stage: str,
        rule_revision: Optional[int],
        universe_revision: str,
    ) -> bool:
        current = self.current(account_id)
        if current is None:
            return False
        if (
            current.provider != str(provider).upper()
            or current.stage != str(stage).upper()
            or current.rule_revision != rule_revision
            or current.universe_revision != universe_revision
        ):
            return self.invalidate(account_id)
        return False


__all__ = [
    "PROVIDER_SELECTION_CONTRACT_VERSION",
    "MarketDataCompatibilityStatus",
    "MarketDataCompatibility",
    "build_market_data_compatibility",
    "ProviderSelectionContext",
    "ProviderSelectionInput",
    "ProviderSelectionStatus",
    "ProviderSelectionResult",
    "ProviderSelectionRegistry",
    "select_provider_market",
    "selection_is_current",
]
