"""Focused Work CC integration tests for the FF-02 provider selection bridge.

These tests reuse the frozen FF-02 fixtures rather than rebuilding the selection
pipeline.  They verify the CC-side adaptations only: actionable handoff gating,
execution-time revalidation, Trading Cycle binding, and Dashboard projection.
"""

from decimal import Decimal
import importlib.util
from pathlib import Path

import pytest

from backend.auto_market_selection.dashboard_status import (
    build_auto_market_selection_status,
)
from backend.auto_market_selection.provider_selection import (
    ProviderSelectionContext,
    ProviderSelectionInput,
    ProviderSelectionStatus,
    select_provider_market,
)
from backend.auto_market_selection.provider_universe import (
    QuantityUnit,
    UniverseCompleteness,
)
from backend.auto_market_selection.work_cc_provider_bridge import (
    market_data_compatibility_from_cc_observation,
    provider_instrument_from_cc_observation,
    provider_selection_context_from_cc_account,
    provider_universe_from_cc_observations,
    revalidate_provider_selection_at_execution,
    to_actionable_handoff,
)
from backend.market.kucoin_futures_public import FuturesContractMetadata
from backend.money_management.capital_eligibility import (
    build_capital_eligibility_contract,
    evaluate_market_capital_eligibility,
)
from backend.prop_trading.hyro_market_strategy_cycle import (
    DECISION_NO_EXECUTABLE_SYMBOL,
    plan_entry_decision,
    selection_from_provider_result,
)


_HERE = Path(__file__).parent
_D = Decimal


def _load(module_name, filename):
    spec = importlib.util.spec_from_file_location(module_name, _HERE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ff02 = _load("work_ff_02_frozen_fixtures", "test_work_ff_02_provider_aware_hyro_selection.py")
cc = _load("work_cc_cycle_fixtures", "test_hyro_market_strategy_cycle.py")


def _kucoin_request(account=None):
    account = account or ff02.kucoin_account()
    instrument = ff02.kucoin_instrument()
    return ProviderSelectionInput(
        context=ProviderSelectionContext(
            account_identity=account,
            market_data_venue=ff02.KUCOIN_MD_VENUE,
            stage="NORMAL",
        ),
        universe=ff02.universe(
            account, [instrument], provider="KUCOIN_FUTURES",
            venue="KUCOIN_FUTURES", stage="NORMAL", rule_revision=None,
        ),
        capital=ff02.capital(),
        ticker_snapshot=ff02.ticker_snapshot(
            ff02.ticker("XBTUSDTM", venue_symbol="XBTUSDTM")
        ),
        market_data_compatibility={
            "BTCUSDT": ff02.compatibility("BTCUSDT", venue=ff02.KUCOIN_MD_VENUE),
        },
        evaluated_at=ff02.NOW,
        risk_percent=_D("0.5"), stop_loss_percent=_D("1"),
        effective_cost_percent=_D("0.2"), effective_leverage=_D("1"),
    )


def _make_selected():
    account = ff02.kucoin_account()
    result = select_provider_market(_kucoin_request(account))
    assert result.status is ProviderSelectionStatus.SELECTED
    return account, result


def _revalidate(result, account, **changes):
    params = dict(
        account_identity=account,
        now=ff02.NOW,
        max_age_seconds=60,
        mm_entry_allowed=True,
        prop_eligible=True,
        liquidity_status="SUFFICIENT",
    )
    params.update(changes)
    return revalidate_provider_selection_at_execution(result, **params)


def test_selected_result_yields_actionable_handoff_without_order_authority():
    account, result = _make_selected()
    handoff = to_actionable_handoff(result)
    assert handoff is not None
    assert handoff["selectedSymbol"] == "BTCUSDT"
    assert handoff["orderAuthority"] is False
    assert handoff["orderCreated"] is False
    assert handoff["requiresExecutionTimeRevalidation"] is True
    assert handoff["microEdgeCompatible"] is True


def test_non_selected_result_never_yields_handoff():
    result = select_provider_market(
        ff02.hyro_request(
            ff02.hyro_account(),
            capital_contract=ff02.capital(entry_allowed=False),
        )
    )
    assert result.status is not ProviderSelectionStatus.SELECTED
    assert to_actionable_handoff(result) is None


def test_execution_revalidation_passes_for_current_context():
    account, result = _make_selected()
    gate = _revalidate(result, account)
    assert gate["actionable"] is True
    assert gate["reasons"] == ()
    assert gate["orderAuthority"] is False


def test_execution_revalidation_invalidates_on_account_or_revision_change():
    account, result = _make_selected()
    other_account = ff02.kucoin_account()
    gate = _revalidate(result, other_account)
    assert gate["actionable"] is False
    assert "SELECTION_CONTEXT_CHANGED" in gate["reasons"]

    gate = _revalidate(result, account, universe_revision="different-revision")
    assert gate["actionable"] is False
    assert "SELECTION_CONTEXT_CHANGED" in gate["reasons"]

    gate = _revalidate(result, account, stage="CHALLENGE")
    assert gate["actionable"] is False
    assert "SELECTION_CONTEXT_CHANGED" in gate["reasons"]


def test_execution_revalidation_enforces_mm_lock_and_prop_authority():
    account, result = _make_selected()
    gate = _revalidate(result, account, mm_entry_allowed=False)
    assert gate["actionable"] is False
    assert "MM_ENTRY_LOCKED" in gate["reasons"]

    gate = _revalidate(result, account, prop_eligible=False)
    assert gate["actionable"] is False
    assert "PROP_AUTHORITY_UNAVAILABLE" in gate["reasons"]


@pytest.mark.parametrize("status", ["NOT_EVALUATED", "UNKNOWN", None, ""])
def test_execution_revalidation_keeps_unknown_liquidity_explicit(status):
    account, result = _make_selected()
    gate = _revalidate(result, account, liquidity_status=status)
    assert gate["actionable"] is False
    assert "LIQUIDITY_NOT_EVALUATED" in gate["reasons"]


def test_execution_revalidation_blocks_known_insufficient_liquidity():
    account, result = _make_selected()
    gate = _revalidate(result, account, liquidity_status="INSUFFICIENT")
    assert gate["actionable"] is False
    assert "LIQUIDITY_INSUFFICIENT" in gate["reasons"]


def test_execution_revalidation_blocks_stale_selection():
    account, result = _make_selected()
    gate = _revalidate(result, account, max_age_seconds=-1)
    assert gate["actionable"] is False
    assert "SELECTION_STALE" in gate["reasons"]


def test_dashboard_projection_exposes_provider_selection_without_authority():
    account, result = _make_selected()
    projection = build_auto_market_selection_status(provider_selection=result)
    provider = projection["providerSelection"]
    assert provider is not None
    assert provider["status"] == "SELECTED"
    assert provider["selectedSymbol"] == "BTCUSDT"
    assert provider["orderAuthority"] is False
    assert provider["counts"]["executionEligibleCount"] >= 1
    # Existing callers without provider_selection still work.
    assert build_auto_market_selection_status()["providerSelection"] is None


def test_provider_selection_binds_to_existing_cycle_selection():
    account, result = _make_selected()
    observation = cc._observation("BTCUSDT", venue="HYRO_MCP")
    selection = selection_from_provider_result(
        result, [observation], now=cc.NOW, requested_leverage=_D("1"),
    )
    assert selection.selected_symbol == "BTCUSDT"


def test_non_selected_provider_result_blocks_cycle_entry():
    account = ff02.hyro_account()
    result = select_provider_market(
        ff02.hyro_request(
            account,
            prop=ff02.prop_evaluation(account, entry_allowed=False),
        )
    )
    assert result.status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL
    decision = plan_entry_decision(
        [], account=cc._account(), now=cc.NOW, policy=cc.POLICY,
        provider_selection=result,
    )
    assert decision.status == DECISION_NO_EXECUTABLE_SYMBOL
    assert decision.symbol is None


def test_execution_time_revalidation_blocks_selected_symbol_when_cc_gate_fails():
    account, result = _make_selected()
    # Provider selected BTCUSDT, but the CC observation is no longer capital
    # eligible at execution time; the existing CC gate must win.
    observation = cc._observation("BTCUSDT", venue="HYRO_MCP", capital_eligible=False)
    decision = plan_entry_decision(
        [observation], account=cc._account(), now=cc.NOW, policy=cc.POLICY,
        provider_selection=result,
    )
    assert decision.status == DECISION_NO_EXECUTABLE_SYMBOL
    assert decision.symbol is None


# ---------------------------------------------------------------------------
# MM contract semantics (direct)
# ---------------------------------------------------------------------------

def _mm_capital(*, entry_allowed=True):
    return build_capital_eligibility_contract(
        equity=_D("1000"), available_capital=_D("1000"),
        capital_basis=_D("1000"), risk_budget=_D("5"),
        max_position_notional=_D("1000"), total_exposure_percent=_D("100"),
        single_symbol_exposure_percent=_D("100"), open_exposure=_D("0"),
        position_count=0, pending_order_count=0, mm_regime="NORMAL",
        policy_version="work-cc-ff02/test-v1", evaluated_at=ff02.NOW,
        authority_fresh=True, execution_entry_allowed=entry_allowed,
        capital_source="PAPER_ACCOUNT", input_authority="PAPER_ACCOUNT",
    )


def _mm_metadata():
    return FuturesContractMetadata(
        canonical_symbol="BTCUSDT", exchange_symbol="XBTUSDTM",
        base_currency="XBT", quote_currency="USDT", settle_currency="USDT",
        contract_type="FFWCSX", tradable_status="Open",
        contract_multiplier=_D("0.001"), quantity_step=_D("1"),
        minimum_quantity=_D("1"), minimum_notional=_D("5"),
        tick_size=_D("0.1"), maker_fee=_D("0.0002"), taker_fee=_D("0.0006"),
        maximum_leverage=_D("100"), margin_metadata={},
        last_price=_D("60000"), metadata_evaluated_at=ff02.NOW,
    )


def _mm_evaluate(capital, **changes):
    kwargs = dict(
        stop_loss_percent=_D("1"), effective_cost_percent=_D("0.1"),
        risk_percent=_D("0.5"), evaluated_at=ff02.NOW,
        fee_percent=_D("0.06"), slippage_percent=_D("0.04"),
        top_book_notional=_D("100000"), minimum_liquidity_multiple=_D("1"),
    )
    kwargs.update(changes)
    return evaluate_market_capital_eligibility(_mm_metadata(), capital, **kwargs)


def test_mm_entry_lock_is_separate_from_technical_execution_eligibility():
    result = _mm_evaluate(_mm_capital(entry_allowed=False))
    # Accepted contract: execution_eligible is technical feasibility only.
    assert result.execution_eligible is True
    # But the candidate is not fully eligible and carries the MM lock.
    assert result.eligible is False
    assert "MM_ENTRY_LOCKED" in result.reason_codes
    assert result.entry_authority_enabled is False
    assert result.order_authority is False


def test_mm_missing_liquidity_stays_explicit_not_evaluated():
    result = _mm_evaluate(_mm_capital(), top_book_notional=None)
    assert result.liquidity_status == "NOT_EVALUATED"
    assert result.liquidity_sufficient is None
    assert "LIQUIDITY_INSUFFICIENT" not in result.reason_codes


def test_mm_insufficient_liquidity_blocks_execution():
    result = _mm_evaluate(_mm_capital(), top_book_notional=_D("0.01"))
    assert result.liquidity_status == "INSUFFICIENT"
    assert result.liquidity_sufficient is False
    assert result.execution_eligible is False
    assert "LIQUIDITY_INSUFFICIENT" in result.reason_codes


def test_mm_serialization_exposes_evidence_and_never_order_authority():
    payload = _mm_evaluate(_mm_capital()).to_dict()
    assert payload["marketEligible"] is True
    assert payload["executionEligible"] is True
    assert payload["liquidityStatus"] == "SUFFICIENT"
    assert payload["orderAuthority"] is False
    assert payload["orderCreated"] is False
    assert payload["requiredMargin"] is not None
    assert payload["estimatedLoss"] is not None


# ---------------------------------------------------------------------------
# CC market-data -> provider universe adapters
# ---------------------------------------------------------------------------

def test_cc_observation_maps_to_provider_universe_with_explicit_unknowns():
    account = ff02.hyro_account()
    observation = cc._observation("BTCUSDT", venue="HYRO_MCP")

    instrument = provider_instrument_from_cc_observation(observation)
    assert instrument.symbol == "BTCUSDT"
    # CC reports a base-asset ("coin") quantity unit.
    assert instrument.quantity_unit is QuantityUnit.BASE_ASSET
    # Account eligibility / trading status are not authoritatively known here.
    assert instrument.account_eligible is None
    assert instrument.trading_status is None

    universe = provider_universe_from_cc_observations(
        account,
        [observation],
        universe_revision="cc-rev-1",
        evaluated_at=cc.NOW,
    )
    assert universe.provider == "HYROTRADER"
    assert universe.completeness is UniverseCompleteness.UNKNOWN
    assert universe.freshness == "UNKNOWN"
    assert len(universe.instruments) == 1

    context = provider_selection_context_from_cc_account(
        account, market_data_venue=ff02.HYRO_MD_VENUE,
    )
    assert context.account_identity.account_id == account.account_id

    compatibility = market_data_compatibility_from_cc_observation(
        observation, market_data_venue=ff02.HYRO_MD_VENUE, now=cc.NOW,
    )
    assert compatibility.market_data_venue == ff02.HYRO_MD_VENUE
    # Price deviation is not independently verified offline.
    assert compatibility.price_deviation_validated is None


# ---------------------------------------------------------------------------
# Offline end-to-end: provider selection -> existing CC cycle -> fake execution
# ---------------------------------------------------------------------------

def test_offline_e2e_provider_selection_drives_cc_cycle_to_fake_execution():
    account = ff02.hyro_account()
    result = select_provider_market(ff02.hyro_request(account))
    assert result.status is ProviderSelectionStatus.SELECTED
    assert result.selected_symbol == "BTCUSDT"

    transport = cc.SyntheticTransport()
    btc = cc._observation("BTCUSDT", "40000")
    ports = cc.FixturePort(transport, {"BTCUSDT": btc})

    report = cc.run_strategy_cycle(
        ports=ports,
        observations=[btc],
        now=cc.NOW,
        policy=cc.POLICY,
        provider_selection=result,
    )

    assert report.status == cc.CYCLE_COMPLETED, report.to_dict()
    assert report.selection is not None
    assert report.selection.selected_symbol == "BTCUSDT"
    assert report.symbol == "BTCUSDT"
    assert report.mutations["place"] == 1
    assert len(transport.count("place_order")) == 1
    # Fake execution boundary only; no real/external order submission.
    assert transport.count("place_order")[0][1]["symbol"] == "BTCUSDT"
