"""Work FF — capital-aware execution eligibility contract + selection tests.

All exchange access is offline: metadata is built directly or through a fake
in-memory HTTP transport. No order, cancellation, position or exchange write is
performed or authorized anywhere in these tests.
"""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from backend.auto_market_selection.candidate_ranking import CandidateRankingEngine
from backend.auto_market_selection.execution_selection import (
    ExecutionSelectionStatus, execution_selection_identity,
    select_execution_candidate,
)
from backend.auto_market_selection.market_scanner import (
    MarketScanner, ScannerInput, TickerSnapshot,
)
from backend.auto_market_selection.selection_proposal import (
    build_selection_proposal,
)
from backend.auto_market_selection.selection_audit import (
    build_selection_audit_event,
)
from backend.market.kucoin_futures_public import (
    FuturesContractMetadata, FuturesTicker, KucoinFuturesPublicClient,
    MarketUniverseSnapshot,
)
from backend.money_management.capital_eligibility import (
    build_capital_eligibility_contract, evaluate_market_capital_eligibility,
)


NOW = datetime(2026, 11, 22, 3, tzinfo=timezone.utc)
D = Decimal


def metadata(**changes):
    value = FuturesContractMetadata(
        "BTCUSDT", "XBTUSDTM", "XBT", "USDT", "USDT", "FFWCSX", "Open",
        D("0.001"), D("1"), D("1"), None, D("0.1"),
        D("0.0002"), D("0.0006"), D("100"),
        {"initialMargin": D("0.01")}, D("60000"), NOW,
    )
    return replace(value, **changes)


def capital(
    *, equity=D("100"), available=None, basis=None, risk_percent=D("0.5"),
    risk_budget=None, max_position_notional=None, total_pct=D("100"),
    single_pct=D("100"), evaluated_at=NOW, entry_allowed=True, fresh=True,
):
    available = equity if available is None else available
    basis = equity if basis is None else basis
    risk_budget = (
        basis * risk_percent / D("100") if risk_budget is None else risk_budget
    )
    max_position_notional = (
        equity if max_position_notional is None else max_position_notional
    )
    return build_capital_eligibility_contract(
        equity=equity, available_capital=available, capital_basis=basis,
        risk_budget=risk_budget, max_position_notional=max_position_notional,
        total_exposure_percent=total_pct, single_symbol_exposure_percent=single_pct,
        open_exposure=D("0"), position_count=0, pending_order_count=0,
        mm_regime="NORMAL", policy_version="work-ff/test-v1",
        evaluated_at=evaluated_at, authority_fresh=fresh,
        execution_entry_allowed=entry_allowed,
    )


def evaluate(market=None, authority=None, *, risk=D("0.5"), sl=D("1"),
             cost=D("0.2"), leverage=D("1"), now=NOW, **kwargs):
    return evaluate_market_capital_eligibility(
        market or metadata(), authority or capital(),
        stop_loss_percent=sl, effective_cost_percent=cost, risk_percent=risk,
        effective_leverage=leverage, evaluated_at=now, **kwargs,
    )


def ticker(exchange="XBTUSDTM", **changes):
    value = FuturesTicker(
        exchange, D("60000"), D("59999"), D("60001"), D("50"), D("50"),
        None, 1,
    )
    return replace(value, **changes)


@pytest.mark.parametrize("equity", [D("7.9"), D("20"), D("50"), D("100"), D("500")])
@pytest.mark.parametrize("risk_percent", [D("0.1"), D("0.2"), D("0.5")])
def test_equity_and_risk_matrix_is_explicit_and_orderless(equity, risk_percent):
    result = evaluate(
        authority=capital(equity=equity, risk_percent=risk_percent),
        risk=risk_percent,
    )
    payload = result.to_dict()
    assert payload["eligibility"] in {"ELIGIBLE", "INELIGIBLE", "UNKNOWN"}
    assert payload["eligible"] is result.eligible
    assert payload["marketEligible"] is True
    assert payload["executionEligible"] is result.execution_eligible
    assert payload["orderAuthority"] is False
    assert payload["orderCreated"] is False
    assert D(payload["minimumOrderNotional"]) == D("60")
    assert payload["riskPercent"] == format(risk_percent, "f")
    assert payload["estimatedMinimumEquity"] is not None
    if result.execution_eligible:
        assert result.required_margin <= result.available_margin
        assert result.margin_sufficient is True
        assert result.estimated_loss <= result.risk_budget
    else:
        assert result.rejection_reason is not None


@pytest.mark.parametrize("multiplier,step,minimum,price,expected_min_notional", [
    (D("0.001"), D("1"), D("1"), D("60000"), D("60")),
    (D("0.01"), D("10"), D("10"), D("2"), D("0.2")),
    (D("1"), D("1"), D("1"), D("0.5"), D("0.5")),
    (D("0.1"), D("5"), D("5"), D("150"), D("75")),
])
def test_different_multipliers_and_quantity_steps(
    multiplier, step, minimum, price, expected_min_notional,
):
    market = metadata(
        contract_multiplier=multiplier, quantity_step=step,
        minimum_quantity=minimum, last_price=price,
    )
    authority = capital(equity=D("500"), risk_percent=D("0.5"))
    result = evaluate(market, authority)
    assert result.minimum_order_notional == expected_min_notional
    if result.execution_eligible:
        assert result.approved_quantity_preview % step == 0
        assert result.approved_quantity_preview >= minimum


def test_quantity_step_flooring_and_tick_size_evidence_are_deterministic():
    market = metadata(quantity_step=D("5"), tick_size=D("0.5"))
    coarse = evaluate(market, capital(equity=D("100")))
    fine = evaluate(
        replace(market, quantity_step=D("1")), capital(equity=D("100")),
    )
    assert coarse.tick_size == D("0.5")
    assert coarse.quantity_step == D("5")
    assert (coarse.approved_quantity_preview or D("0")) % D("5") == 0
    assert fine.approved_quantity_preview is not None
    assert fine.approved_quantity_preview % D("1") == 0
    # A coarser contract step can never become executable before a finer one
    # at the same price/risk/capital authority.
    assert not (coarse.execution_eligible and not fine.execution_eligible)


def test_insufficient_margin_blocks_execution_with_reason():
    market = metadata(last_price=D("60000"))
    authority = capital(
        equity=D("20"), available=D("1"), basis=D("20"),
        risk_percent=D("0.5"), total_pct=D("100"), single_pct=D("100"),
    )
    result = evaluate(market, authority, leverage=D("1"))
    assert result.market_eligible is True
    assert result.execution_eligible is False
    assert result.eligibility_status == "INELIGIBLE"
    assert result.rejection_reason is not None
    assert result.estimated_minimum_equity is not None
    assert result.estimated_minimum_equity > authority.equity


def test_insufficient_risk_budget_blocks_execution():
    market = metadata(last_price=D("60000"))
    authority = capital(equity=D("100"), risk_budget=D("0.01"))
    result = evaluate(market, authority, risk=D("0.5"))
    assert result.execution_eligible is False
    assert result.eligibility_status == "INELIGIBLE"
    assert result.rejection_reason is not None


def test_missing_metadata_is_unknown_and_fails_closed():
    result = evaluate(metadata(quantity_step=None))
    assert result.eligibility_status == "UNKNOWN"
    assert result.execution_eligible is False
    assert "MARKET_METADATA_INCOMPLETE" in result.reason_codes


@pytest.mark.parametrize("age", [timedelta(minutes=20)])
def test_stale_metadata_is_unknown_and_fails_closed(age):
    market = metadata(metadata_evaluated_at=NOW - age)
    result = evaluate(market, capital(evaluated_at=NOW), now=NOW)
    assert result.eligibility_status == "UNKNOWN"
    assert result.execution_eligible is False
    assert "MARKET_METADATA_STALE" in result.reason_codes


def test_price_and_account_changes_recompute_evidence_without_cache():
    market = metadata(last_price=D("60000"))
    low = evaluate(market, capital(equity=D("100")))
    high_price = evaluate(replace(market, last_price=D("30000")), capital(equity=D("100")))
    rich_account = evaluate(market, capital(equity=D("500")))
    assert low.minimum_order_notional == D("60")
    assert high_price.minimum_order_notional == D("30")
    assert low.estimated_minimum_equity != high_price.estimated_minimum_equity
    assert rich_account.estimated_minimum_equity == low.estimated_minimum_equity
    assert rich_account.execution_eligible is True


def test_entry_lock_is_reported_but_does_not_imply_order_authority():
    market = metadata(last_price=D("100"))
    locked = capital(equity=D("100"), entry_allowed=False)
    result = evaluate(market, locked, risk=D("0.5"))
    assert result.execution_eligible is True
    assert result.eligible is False
    assert result.preselection_eligible is False
    assert "MM_ENTRY_LOCKED" in result.reason_codes
    assert result.order_authority is False
    assert result.to_dict()["orderAuthority"] is False


def test_liquidity_evidence_is_explicit_and_gates_execution():
    market = metadata(last_price=D("100"))
    authority = capital(equity=D("500"))
    thin = evaluate(market, authority, top_book_notional=D("0.01"))
    deep = evaluate(market, authority, top_book_notional=D("1000"))
    unknown = evaluate(market, authority)
    assert thin.liquidity_status == "INSUFFICIENT"
    assert thin.execution_eligible is False
    assert "LIQUIDITY_INSUFFICIENT" in thin.reason_codes
    assert deep.liquidity_status == "SUFFICIENT"
    assert deep.execution_eligible is True
    assert unknown.liquidity_status == "NOT_EVALUATED"
    assert unknown.liquidity_sufficient is None


def scanner_result(markets, authority, *, now=NOW):
    tickers = tuple(ticker(item.exchange_symbol) for item in markets)
    eligibility = {
        item.canonical_symbol: evaluate(item, authority, now=now)
        for item in markets
    }
    return MarketScanner().scan(ScannerInput(
        MarketUniverseSnapshot(tuple(markets), now, "FRESH"),
        TickerSnapshot(tickers, now, "FRESH"), authority, eligibility, now, now,
    ))


def test_ranking_falls_back_to_next_execution_eligible_candidate():
    markets = (
        metadata(canonical_symbol="BTCUSDT", exchange_symbol="XBTUSDTM", base_currency="XBT"),
        metadata(canonical_symbol="ETHUSDT", exchange_symbol="ETHUSDTM", base_currency="ETH"),
    )
    authority = capital(equity=D("500"))
    scan = scanner_result(markets, authority)
    ranking = CandidateRankingEngine().rank(scan)
    first, second = scan.candidates
    degraded_first = replace(first, execution_eligible=False)
    degraded = replace(
        scan, candidates=(degraded_first, second),
        rejections=(), eligible_count=2, rejected_count=0,
    )
    selection = select_execution_candidate(ranking, degraded, evaluated_at=NOW)
    assert selection.status is ExecutionSelectionStatus.EXECUTABLE_CANDIDATE_AVAILABLE
    assert selection.market_top_symbol == first.symbol
    assert selection.selected_symbol == second.symbol
    assert selection.fallback_applied is True
    assert selection.reason_codes == ("EXECUTION_FALLBACK_APPLIED",)
    assert selection.to_dict()["orderCreated"] is False
    assert selection.to_dict()["orderAuthority"] is False
    assert execution_selection_identity(selection).startswith("work-ff-selection-")


def test_no_executable_symbol_when_every_ranked_candidate_is_ineligible():
    markets = (
        metadata(canonical_symbol="BTCUSDT", exchange_symbol="XBTUSDTM", base_currency="XBT"),
        metadata(canonical_symbol="ETHUSDT", exchange_symbol="ETHUSDTM", base_currency="ETH"),
    )
    authority = capital(equity=D("500"))
    scan = scanner_result(markets, authority)
    ranking = CandidateRankingEngine().rank(scan)
    degraded = replace(
        scan,
        candidates=tuple(replace(item, execution_eligible=False) for item in scan.candidates),
        rejections=(), eligible_count=2, rejected_count=0,
    )
    selection = select_execution_candidate(ranking, degraded, evaluated_at=NOW)
    assert selection.status is ExecutionSelectionStatus.NO_EXECUTABLE_SYMBOL
    assert selection.selected_symbol is None
    assert len(selection.skipped_candidates) == 2


def test_fallback_proposal_still_requires_position_and_runtime_authority():
    markets = (
        metadata(canonical_symbol="BTCUSDT", exchange_symbol="XBTUSDTM", base_currency="XBT"),
        metadata(canonical_symbol="ETHUSDT", exchange_symbol="ETHUSDTM", base_currency="ETH"),
    )
    authority = capital(equity=D("500"))
    scan = scanner_result(markets, authority)
    ranking = CandidateRankingEngine().rank(scan)
    # Build the audit from the canonical universe snapshot used by the scanner.
    universe = MarketUniverseSnapshot(tuple(markets), NOW, "FRESH")
    audit = build_selection_audit_event(universe, authority, scan, ranking)
    second = scan.candidates[1]
    proposal = build_selection_proposal(
        ranking, audit,
        active_symbol_authority={"activeSymbol": "BTCUSDT", "selectionMode": "AUTO"},
        position_state="OPEN", pending_order_state=False,
        mm_authority=authority, emergency_safe=True, proposed_at=NOW,
        selected_candidate_symbol=second.symbol,
    )
    assert proposal.proposed_symbol == second.symbol
    assert proposal.switch_eligible is False
    assert "POSITION_NOT_FLAT" in {r.value for r in proposal.reason_codes}


def test_fake_exchange_transport_is_read_only_and_never_orders():
    class Response:
        status_code = 200
        def raise_for_status(self):
            return None
        def json(self):
            return {"code": "200000", "data": [{
                "symbol": "XBTUSDTM", "baseCurrency": "XBT",
                "quoteCurrency": "USDT", "settleCurrency": "USDT",
                "type": "FFWCSX", "status": "Open", "multiplier": "0.001",
                "lotSize": 1, "tickSize": "0.1", "makerFeeRate": "0.0002",
                "takerFeeRate": "0.0006", "maxLeverage": 100,
                "initialMargin": "0.01", "maintainMargin": "0.005",
                "lastTradePrice": "60000",
            }]}

    class Session:
        def __init__(self):
            self.calls = []
        def get(self, url, timeout):
            self.calls.append((url, timeout))
            return Response()

    session = Session()
    client = KucoinFuturesPublicClient(session=session)
    market = client.get_active_contracts(evaluated_at=NOW)[0]
    result = evaluate(market, capital(equity=D("500")))
    assert result.order_authority is False
    assert result.to_dict()["orderCreated"] is False
    assert all(call[0].endswith("/api/v1/contracts/active") for call in session.calls)

    import inspect
    from backend.auto_market_selection import execution_selection
    source = inspect.getsource(execution_selection)
    assert "create_order" not in source and "cancel" not in source


# --- Runtime wiring: execution fallback, NO_EXECUTABLE_SYMBOL, dashboard ---

from backend.auto_market_selection import (  # noqa: E402
    AutoMarketSelectionRuntime, AutoSelectionCycleStatus, MarketScanner,
    build_auto_market_selection_status,
)


class _StaticScanner:
    def __init__(self, result):
        self._result = result

    def scan(self, source):
        return self._result


class _Manager:
    def __init__(self, active_symbol):
        self.activeSymbol = active_symbol
        self.selection_mode = "AUTO"
        self.config = {"mode": "paper", "dry_run": True}
        self._running = False
        self.active_runtime_id = None
        self.auto_market_selection_observation = None

    def get_active_symbol_contract(self):
        return {
            "activeSymbol": self.activeSymbol,
            "selectionMode": self.selection_mode,
        }

    def set_auto_market_selection_observation(self, value):
        self.auto_market_selection_observation = value


def _runtime_for(scanner_result, *, active_symbol):
    manager = _Manager(active_symbol)
    return AutoMarketSelectionRuntime(
        manager,
        universe_provider=lambda: _UNIVERSE[0],
        ticker_provider=lambda: _UNIVERSE[1],
        capital_provider=lambda: _UNIVERSE[2],
        eligibility_provider=lambda universe, capital: _UNIVERSE[3],
        position_provider=lambda: "FLAT",
        pending_order_provider=lambda: False,
        emergency_provider=lambda: True,
        scanner=_StaticScanner(scanner_result),
        clock=lambda: NOW,
    ), manager


def _universe_bundle():
    markets = (
        metadata(canonical_symbol="BTCUSDT", exchange_symbol="XBTUSDTM",
                 base_currency="XBT"),
        metadata(canonical_symbol="ETHUSDT", exchange_symbol="ETHUSDTM",
                 base_currency="ETH"),
    )
    authority = capital(equity=D("500"))
    universe = MarketUniverseSnapshot(markets, NOW, "FRESH")
    tickers = TickerSnapshot(
        tuple(ticker(item.exchange_symbol) for item in markets), NOW, "FRESH",
    )
    eligibility = {
        item.canonical_symbol: evaluate(item, authority) for item in markets
    }
    return universe, tickers, authority, eligibility, markets


_UNIVERSE = _universe_bundle()


def _scan_from_bundle():
    universe, tickers, authority, eligibility, _ = _UNIVERSE
    return MarketScanner().scan(ScannerInput(
        universe, tickers, authority, eligibility, NOW, NOW,
    ))


def test_runtime_uses_next_ranked_execution_eligible_candidate():
    scan = _scan_from_bundle()
    ranking = CandidateRankingEngine().rank(scan)
    assert ranking.top_candidate.symbol == "BTCUSDT"
    degraded = replace(
        scan,
        candidates=(replace(scan.candidates[0], execution_eligible=False),
                    scan.candidates[1]),
        rejections=(), eligible_count=2, rejected_count=0,
    )
    runtime, manager = _runtime_for(degraded, active_symbol="ETHUSDT")
    result = runtime.run_cycle(started_at=NOW, reuse_snapshot=False)
    assert result.status is AutoSelectionCycleStatus.NO_SWITCH_REQUIRED
    assert "EXECUTION_FALLBACK_APPLIED" in result.reason_codes
    assert manager.activeSymbol == "ETHUSDT"
    observation = manager.auto_market_selection_observation
    assert observation["executionSelection"]["fallbackApplied"] is True
    assert observation["executionSelection"]["selectedSymbol"] == "ETHUSDT"


def test_runtime_returns_no_executable_symbol_without_switching():
    scan = _scan_from_bundle()
    degraded = replace(
        scan,
        candidates=tuple(
            replace(item, execution_eligible=False) for item in scan.candidates
        ),
        rejections=(), eligible_count=2, rejected_count=0,
    )
    runtime, manager = _runtime_for(degraded, active_symbol="BTCUSDT")
    result = runtime.run_cycle(started_at=NOW, reuse_snapshot=False)
    assert result.status is AutoSelectionCycleStatus.NO_EXECUTABLE_SYMBOL
    assert result.reason_codes
    assert manager.activeSymbol == "BTCUSDT"
    observation = manager.auto_market_selection_observation
    assert observation["executionSelection"]["status"] == "NO_EXECUTABLE_SYMBOL"


def test_dashboard_separates_market_eligibility_from_execution_eligibility():
    universe, _, authority, _, markets = _UNIVERSE
    scan = _scan_from_bundle()
    ranking = CandidateRankingEngine().rank(scan)
    audit = build_selection_audit_event(universe, authority, scan, ranking)
    second = scan.candidates[1]
    proposal = build_selection_proposal(
        ranking, audit,
        active_symbol_authority={"activeSymbol": "BTCUSDT", "selectionMode": "AUTO"},
        position_state="FLAT", pending_order_state=False,
        mm_authority=authority, emergency_safe=True, proposed_at=NOW,
        selected_candidate_symbol=second.symbol,
    )
    status = build_auto_market_selection_status(
        active_symbol="BTCUSDT", selection_mode="AUTO",
        audit_event=audit, proposal=proposal,
        executability_settings={
            "riskPercent": "0.5", "stopLossPercent": "1",
            "effectiveLeverage": "1",
        },
    )
    execution = status["executionEligibility"]
    assert execution["marketStatus"] == "ELIGIBLE"
    assert execution["status"] == "ELIGIBLE"
    assert execution["marketTopSymbol"] == "BTCUSDT"
    assert execution["selectedSymbol"] == "ETHUSDT"
    assert execution["fallbackApplied"] is True
    assert execution["marketEligibleCount"] == 2
    assert execution["executionEligibleCount"] == 2
    assert execution["equity"] is not None
    assert execution["riskPercent"] == "0.5"
    assert execution["selectedCandidate"]["minimumQuantity"] is not None
    assert execution["selectedCandidate"]["estimatedLoss"] is not None
    assert execution["selectedCandidate"]["requiredMargin"] is not None
    assert execution["orderAuthority"] is False
    assert status["capitalEligibility"]["status"] == "ELIGIBLE"


# --- Pre-integration audit repairs: liquidity multiplier + stale UI hygiene ---

from backend.auto_market_selection.live_read_only import (  # noqa: E402
    compute_top_book_notional,
)


def test_top_book_notional_uses_contract_multiplier_not_raw_size():
    market = metadata(last_price=D("60000"), contract_multiplier=D("0.001"))
    top = ticker(bid_size=D("5"), ask_size=D("5"))
    # 5 contracts * 0.001 base/contract * 60000 USDT = 300 USDT
    assert compute_top_book_notional(market, top) == D("300")
    # The unmultiplied value (300000) would overstate liquidity by 1000x and
    # wrongly admit a market that cannot absorb the required order.
    assert compute_top_book_notional(market, top) != D("300000")
    assert compute_top_book_notional(market, ticker(bid_size=None)) is None
    assert compute_top_book_notional(market, ticker(ask_size=D("0"))) is None
    assert compute_top_book_notional(
        replace(market, contract_multiplier=None), top,
    ) is None


def test_liquidity_uses_multiplier_aware_notional_and_fails_closed():
    market = metadata(last_price=D("60000"), contract_multiplier=D("0.001"))
    authority = capital(equity=D("2000"), risk_percent=D("0.5"))
    authoritative = compute_top_book_notional(
        market, ticker(bid_size=D("5"), ask_size=D("5")),
    )
    corrected = evaluate(market, authority, top_book_notional=authoritative)
    naive = evaluate(
        market, authority,
        top_book_notional=D("5") * market.last_price,
    )
    assert authoritative == D("300")
    assert corrected.liquidity_status == "INSUFFICIENT"
    assert corrected.execution_eligible is False
    assert "LIQUIDITY_INSUFFICIENT" in corrected.reason_codes
    # Demonstrate the defect this repair closes: raw size*price would have
    # been treated as sufficient.
    assert naive.liquidity_status == "SUFFICIENT"
    assert naive.execution_eligible is True


def test_no_executable_cycle_replaces_stale_audit_and_clears_action_evidence():
    scan = _scan_from_bundle()
    degraded = replace(
        scan,
        candidates=tuple(
            replace(item, execution_eligible=False) for item in scan.candidates
        ),
        rejections=(), eligible_count=2, rejected_count=0,
    )
    runtime, manager = _runtime_for(degraded, active_symbol="BTCUSDT")
    manager.auto_market_selection_observation = {
        "auditEvent": {"eventId": "stale-audit", "topCandidate": {"symbol": "STALE"}},
        "rankingResult": {"rankingCycleId": "stale-ranking"},
        "selectionProposal": {"proposedSymbol": "STALE"},
        "switchResult": {"state": "FAILED", "committedSymbol": "STALE"},
        "liveObservation": {"topCandidate": "STALE"},
    }
    result = runtime.run_cycle(started_at=NOW, reuse_snapshot=False)
    assert result.status is AutoSelectionCycleStatus.NO_EXECUTABLE_SYMBOL
    observation = manager.auto_market_selection_observation
    assert observation["executionSelection"]["status"] == "NO_EXECUTABLE_SYMBOL"
    # Fresh evidence is published; stale action evidence is removed.
    assert observation["auditEvent"]["eventId"] != "stale-audit"
    assert observation["rankingResult"]["rankingCycleId"] != "stale-ranking"
    assert "selectionProposal" not in observation
    assert "switchResult" not in observation
    assert manager.activeSymbol == "BTCUSDT"


def test_dashboard_prefers_authoritative_execution_selection_status():
    universe, _, authority, _, _ = _UNIVERSE
    scan = _scan_from_bundle()
    degraded = replace(
        scan,
        candidates=tuple(
            replace(item, execution_eligible=False) for item in scan.candidates
        ),
        rejections=(), eligible_count=2, rejected_count=0,
    )
    ranking = CandidateRankingEngine().rank(degraded)
    audit = build_selection_audit_event(universe, authority, degraded, ranking)
    selection = select_execution_candidate(ranking, degraded, evaluated_at=NOW)
    assert selection.status is ExecutionSelectionStatus.NO_EXECUTABLE_SYMBOL
    status = build_auto_market_selection_status(
        active_symbol="BTCUSDT", selection_mode="AUTO",
        audit_event=audit, execution_selection=selection.to_dict(),
        executability_settings={"riskPercent": "0.5"},
    )
    execution = status["executionEligibility"]
    assert execution["status"] == "NO_EXECUTABLE_SYMBOL"
    assert execution["selectedSymbol"] is None
    assert execution["marketTopSymbol"] is not None
    assert execution["executionRejectedCount"] == 2
    assert execution["executionEligibleCount"] == 0
    # Capital and execution are distinct domains and must never contradict.
    assert execution["capitalEligibleCount"] == 2
    assert execution["capitalRejectedCount"] == 0
    assert execution["orderAuthority"] is False


def test_loss_components_are_additive_and_transparent():
    result = evaluate(metadata(last_price=D("100")), capital(equity=D("500")))
    assert result.estimated_stop_loss is not None
    assert result.estimated_fees is not None
    assert result.estimated_slippage is not None
    assert result.estimated_loss == (
        result.estimated_stop_loss
        + result.estimated_fees
        + result.estimated_slippage
    )
    payload = result.to_dict()
    assert D(payload["estimatedLoss"]) == (
        D(payload["estimatedStopLoss"])
        + D(payload["estimatedFees"])
        + D(payload["estimatedSlippage"])
    )


def test_observe_without_executable_symbol_clears_stale_action_evidence():
    scan = _scan_from_bundle()
    degraded = replace(
        scan,
        candidates=tuple(
            replace(item, execution_eligible=False) for item in scan.candidates
        ),
        rejections=(), eligible_count=2, rejected_count=0,
    )
    runtime, manager = _runtime_for(degraded, active_symbol="BTCUSDT")
    manager.auto_market_selection_observation = {
        "auditEvent": {"eventId": "stale-audit"},
        "rankingResult": {"rankingCycleId": "stale-ranking"},
        "selectionProposal": {"proposedSymbol": "STALE"},
        "switchResult": {"state": "FAILED"},
    }
    observation = runtime.observe_cycle(started_at=NOW)
    assert observation["accepted"] is True
    assert observation["topCandidateSymbol"] is None
    stored = manager.auto_market_selection_observation
    assert stored["executionSelection"]["status"] == "NO_EXECUTABLE_SYMBOL"
    assert stored["auditEvent"]["eventId"] != "stale-audit"
    assert "selectionProposal" not in stored
    assert "switchResult" not in stored


def test_live_observation_liquidity_uses_multiplier_aware_notional():
    from tests.test_ams_0d_foundation import (
        Response, Session, contract_payload,
    )
    from tests.test_ams_5b_live_read_only import service as live_service

    # 0.5 contract per side * 0.001 * 60000 = 30 USDT top-book notional,
    # below the 60 USDT exchange-minimum order for this contract.
    thin = {
        "symbol": "XBTUSDTM", "price": "60000",
        "bestBidPrice": "59999", "bestAskPrice": "60001",
        "bestBidSize": "0.5", "bestAskSize": "0.5", "ts": 1,
    }
    validation, _ = live_service(session=Session([
        Response({"code": "200000", "data": [contract_payload()]}),
        Response({"code": "200000", "data": [thin]}),
    ]))
    payload = validation.observe().to_dict()
    assert payload["eligibleCount"] == 0
    assert any(
        item["reason"] == "LIQUIDITY_INSUFFICIENT"
        for item in payload["topRejectionReasons"]
    )


def test_missing_liquidity_is_explicit_advisory_and_never_confirmed():
    # The MM eligibility contract treats liquidity as advisory: a missing
    # top-book snapshot is explicitly NOT_EVALUATED (never "sufficient") and
    # must never be upgraded to confirmed liquidity evidence.
    result = evaluate(metadata(last_price=D("60000")), capital(equity=D("500")))
    assert result.liquidity_status == "NOT_EVALUATED"
    assert result.liquidity_sufficient is None
    assert result.top_book_notional is None
    assert result.execution_eligible is True
    assert result.liquidity_sufficient is not True
    payload = result.to_dict()
    assert payload["liquidityStatus"] == "NOT_EVALUATED"
    assert payload["liquiditySufficient"] is None
    assert payload["orderAuthority"] is False


def test_stale_liquidity_evidence_never_yields_execution_eligibility():
    # A stale ticker snapshot is stale liquidity evidence: the scanner must
    # reject it even when the capital snapshot itself is fresh and deep.
    market = metadata(last_price=D("60000"))
    authority = capital(equity=D("500"))
    eligibility = {
        market.canonical_symbol: evaluate(
            market, authority, top_book_notional=D("100000"),
        )
    }
    stale_ticker_at = NOW - timedelta(minutes=20)
    scanned = MarketScanner().scan(ScannerInput(
        MarketUniverseSnapshot((market,), NOW, "FRESH"),
        TickerSnapshot((ticker(),), stale_ticker_at, "FRESH"),
        authority, eligibility, NOW, NOW,
    ))
    assert scanned.eligible_count == 0
    assert all(item.execution_eligible is False for item in scanned.rejections)
    assert any(
        reason.value == "TICKER_STALE"
        for item in scanned.rejections for reason in item.rejection_reasons
    )
