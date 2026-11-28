"""Work CC bridge between FF-02 provider selection and the CC Trading Cycle.

This module is deliberately thin.  It does not rank, evaluate MM, evaluate PROP
or size positions; it only:

* exposes whether a provider selection result is an *actionable* handoff, and
* revalidates that a previously selected result is still bound to the current
  account context at execution time.

The FF-02 result is evidence only.  ``orderAuthority`` is always ``False`` and
the existing CC Trading Cycle still applies its own account, MM, freshness and
liquidity execution-time checks to the selected symbol.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from .provider_selection import (
    ProviderSelectionContext,
    ProviderSelectionResult,
    build_market_data_compatibility,
    selection_is_current,
)
from .provider_universe import (
    ProviderInstrument,
    ProviderUniverseSnapshot,
    QuantityUnit,
    UniverseCompleteness,
    account_stage,
    provider_identity,
)


ACTIONABLE_STATUS = "SELECTED"


def _status_value(result: Any) -> str:
    raw = getattr(result, "status", None)
    return str(getattr(raw, "value", raw) or "")


def _utc(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else None
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except (ValueError, TypeError):
            return None
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else None
    return None


def to_actionable_handoff(result: Any) -> Optional[dict]:
    """Return the Work CC handoff DTO only for an actionable SELECTED result.

    Any non-SELECTED outcome (``NO_EXECUTABLE_SYMBOL``, ``NO_RANKABLE_MARKET``,
    ``NO_ELIGIBLE_MARKET``, ``UNAVAILABLE``) returns ``None`` so no symbol is
    forced into the Trading Cycle.
    """

    if not isinstance(result, ProviderSelectionResult):
        raise TypeError("ProviderSelectionResult required")
    if _status_value(result) != ACTIONABLE_STATUS:
        return None
    if not result.selected_symbol:
        return None
    handoff = result.to_work_cc_handoff()
    if handoff.get("orderAuthority") is not False:
        # Fail closed: selection evidence may never escalate order authority.
        return None
    return handoff


def revalidate_provider_selection_at_execution(
    result: Any,
    *,
    account_identity,
    now: datetime,
    max_age_seconds: float,
    mm_entry_allowed: bool,
    prop_eligible: bool,
    liquidity_status: Optional[str],
    market_data_venue: Optional[str] = None,
    stage: Optional[str] = None,
    rule_revision: Optional[int] = None,
    universe_revision: Optional[str] = None,
) -> dict:
    """Revalidate a prior provider selection against the current execution context.

    Returns ``actionable=False`` with explicit reasons whenever any mandatory
    gate cannot be proven.  This never mutates account, MM, PROP or order state.
    """

    reasons = []
    status = _status_value(result)
    if status != ACTIONABLE_STATUS or not getattr(result, "selected_symbol", None):
        reasons.append("SELECTION_NOT_ACTIONABLE")
    if not selection_is_current(
        result,
        account_identity=account_identity,
        market_data_venue=market_data_venue,
        stage=stage,
        rule_revision=rule_revision,
        universe_revision=universe_revision,
    ):
        reasons.append("SELECTION_CONTEXT_CHANGED")
    evaluated_at = _utc(getattr(result, "evaluated_at", None))
    now_utc = _utc(now)
    if evaluated_at is None or now_utc is None:
        reasons.append("SELECTION_TIMESTAMP_UNKNOWN")
    elif (now_utc - evaluated_at).total_seconds() > max_age_seconds:
        reasons.append("SELECTION_STALE")
    if not mm_entry_allowed:
        reasons.append("MM_ENTRY_LOCKED")
    if not prop_eligible:
        reasons.append("PROP_AUTHORITY_UNAVAILABLE")
    liquidity = str(liquidity_status or "").upper()
    if liquidity in {"INSUFFICIENT", "NOT_EVALUATED", "UNKNOWN", ""}:
        # Missing / unknown liquidity is explicit and never treated as sufficient.
        reasons.append(
            "LIQUIDITY_INSUFFICIENT"
            if liquidity == "INSUFFICIENT"
            else "LIQUIDITY_NOT_EVALUATED"
        )
    evidence = getattr(result, "selected_evidence", None)
    if isinstance(evidence, Mapping) and evidence.get("orderAuthority") is not False:
        reasons.append("ORDER_AUTHORITY_ESCALATION")
    reasons = list(dict.fromkeys(reasons))
    return {
        "actionable": not reasons,
        "reasons": tuple(reasons),
        "selectedSymbol": getattr(result, "selected_symbol", None),
        "accountId": getattr(result, "account_id", None),
        "provider": getattr(result, "provider", None),
        "executionVenue": getattr(result, "execution_venue", None),
        "evaluatedAt": evaluated_at.isoformat().replace("+00:00", "Z") if evaluated_at else None,
        "orderAuthority": False,
        "requiresExecutionTimeRevalidation": True,
    }


# ---------------------------------------------------------------------------
# CC market-data / account adapters (offline contract mapping)
# ---------------------------------------------------------------------------

def _quantity_unit(value: Any) -> QuantityUnit:
    text = str(value or "").strip().lower()
    if text in {"contract", "contracts"}:
        return QuantityUnit.CONTRACT
    if text in {"coin", "base", "base_asset", "asset"}:
        return QuantityUnit.BASE_ASSET
    if text in {"quote", "quote_asset"}:
        return QuantityUnit.QUOTE_ASSET
    return QuantityUnit.UNKNOWN


def provider_instrument_from_cc_observation(observation: Any, *, account_eligible=None):
    """Map one CC market observation to a provider instrument without inference.

    Fields the CC contract does not authoritatively provide (trading status,
    account eligibility, max market quantity) remain explicit ``None``.
    """

    contract = getattr(observation, "contract", None)
    if contract is None:
        return None
    symbol = str(getattr(contract, "symbol", "") or getattr(observation, "symbol", ""))
    exchange_symbol = str(getattr(contract, "exchange_symbol", symbol) or symbol)
    base_asset = quote_asset = settle_asset = None
    if symbol.upper().endswith("USDT") and len(symbol) > 4:
        base_asset = symbol[:-4]
        quote_asset = "USDT"
        settle_asset = "USDT"
    return ProviderInstrument(
        symbol=symbol,
        exchange_symbol=exchange_symbol,
        quantity_unit=_quantity_unit(getattr(contract, "qty_unit", None)),
        trading_status=getattr(contract, "trading_status", None),
        category=getattr(contract, "category", None),
        contract_type=getattr(contract, "contract_type", None),
        account_eligible=account_eligible,
        quantity_step=getattr(contract, "qty_step", None),
        minimum_quantity=getattr(contract, "min_qty", None),
        maximum_quantity=getattr(contract, "max_qty", None),
        maximum_market_quantity=None,
        tick_size=getattr(contract, "tick_size", None),
        minimum_notional=getattr(contract, "min_notional", None),
        base_asset=base_asset,
        quote_asset=quote_asset,
        settle_asset=settle_asset,
        contract_multiplier=getattr(contract, "contract_multiplier", None),
        maximum_leverage=getattr(contract, "max_leverage", None),
        taker_fee=getattr(contract, "taker_fee", None),
        last_price=getattr(observation, "last_price", None),
        observed_at=getattr(contract, "observed_at", None),
        provenance=str(getattr(contract, "source", "CC_MARKET_OBSERVATION")),
    )


def provider_universe_from_cc_observations(
    account_identity,
    observations,
    *,
    universe_revision: str,
    evaluated_at: datetime,
    acquired_at: Optional[datetime] = None,
    rule_revision: Optional[int] = None,
    freshness: str = "UNKNOWN",
    completeness: UniverseCompleteness = UniverseCompleteness.UNKNOWN,
    provenance: str = "CC_MARKET_OBSERVATION",
):
    """Build a provider universe from CC observations with explicit unknown scope."""

    instruments = tuple(
        instrument
        for instrument in (
            provider_instrument_from_cc_observation(item) for item in observations
        )
        if instrument is not None
    )
    return ProviderUniverseSnapshot(
        provider=provider_identity(account_identity),
        execution_venue=account_identity.execution_venue.value,
        account_id=account_identity.account_id,
        stage=account_stage(account_identity),
        rule_revision=rule_revision,
        universe_revision=universe_revision,
        acquired_at=acquired_at or evaluated_at,
        evaluated_at=evaluated_at,
        freshness=str(freshness).upper(),
        provenance=provenance,
        completeness=completeness,
        instruments=instruments,
    )


def provider_selection_context_from_cc_account(
    account_identity,
    *,
    market_data_venue: str,
    stage: Optional[str] = None,
    rule_revision: Optional[int] = None,
    universe_revision: Optional[str] = None,
):
    return ProviderSelectionContext(
        account_identity=account_identity,
        market_data_venue=market_data_venue,
        stage=stage,
        rule_revision=rule_revision,
        universe_revision=universe_revision,
    )


def market_data_compatibility_from_cc_observation(
    observation: Any,
    *,
    market_data_venue: str,
    now: datetime,
    max_age_seconds: int = 60,
):
    """Map CC observation provenance to explicit compatibility evidence."""

    contract = getattr(observation, "contract", None)
    observed_at = getattr(observation, "observed_at", None)
    if not isinstance(observed_at, datetime):
        raise TypeError("observation.observed_at must be a datetime")
    return build_market_data_compatibility(
        symbol=str(getattr(observation, "symbol", "")),
        market_data_venue=market_data_venue,
        observed_at=observed_at,
        provenance=str(getattr(observation, "feature_source", "CC_MARKET_OBSERVATION")),
        now=now,
        max_age_seconds=max_age_seconds,
        quantity_unit=(str(getattr(contract, "qty_unit", "") or "") or None),
        symbol_compatible=True,
        contract_compatible=contract is not None,
        quantity_unit_compatible=None if contract is None else True,
        price_unit_compatible=True,
        price_deviation_validated=None,
    )
