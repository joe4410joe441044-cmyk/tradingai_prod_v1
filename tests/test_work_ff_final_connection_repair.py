"""Work FF final connection repair regressions.

Deterministic, offline only.  No exchange access, order, or authority change is
performed by these tests.  They pin the repaired semantics:

* persisted PAPER mutation time is not misused as the MM evaluation time;
* PAPER and REAL capital authority contexts stay separate;
* the shared read-only observation is ownership-aware and non-destructive;
* a completed evaluation projects real zeroes, while missing evidence is null.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import threading
import time

import pytest

from backend.auto_market_selection.auto_selection_runtime import (
    AutoMarketSelectionRuntime,
)
from backend.auto_market_selection.dashboard_status import (
    build_auto_market_selection_status,
)
from backend.auto_market_selection.market_scanner import (
    MarketScanner, ScannerInput, ScannerStatus, TickerSnapshot,
)
from backend.bot_manager.bot_manager import BotManager
from backend.market.kucoin_futures_public import (
    FuturesContractMetadata, FuturesTicker, MarketUniverseSnapshot,
)
from backend.money_management.capital_eligibility import (
    build_capital_eligibility_contract, evaluate_market_capital_eligibility,
)
from backend.money_management.models import (
    MoneyManagementConfig, MoneyManagementProfile, TradingMode,
)
from backend.money_management.paper_capital_authority import (
    build_paper_capital_eligibility,
)

NOW = datetime(2026, 11, 25, 3, tzinfo=timezone.utc)
D = Decimal


def money_config():
    return MoneyManagementConfig(
        MoneyManagementProfile.CAPITAL_PROTECTION_STANDARD,
        TradingMode.PAPER, D("1000"), D("0.50"), D("100"), D("5"),
        D("20"), D("10"), D("5"), False,
    )


_DEFAULT_UPDATED_AT = object()


def paper_state(*, updated_at=_DEFAULT_UPDATED_AT):
    return {
        "schemaVersion": 1,
        "capital": "1000.00",
        "balance": "1000.00",
        "equity": "1000.00",
        "availableBalance": "1000.00",
        "realizedPnl": "0.00",
        "unrealizedPnl": "0.00",
        "totalPnl": "0.00",
        "position": None,
        "positions": [],
        "positionState": "FLAT",
        "pendingOrder": False,
        "updatedAt": (
            (NOW - timedelta(days=2)).timestamp()
            if updated_at is _DEFAULT_UPDATED_AT else updated_at
        ),
        "source": "PAPER_SIMULATION",
    }


def paper_capital(*, state=None, evaluated_at=NOW):
    return build_paper_capital_eligibility(
        state or paper_state(), config=money_config(),
        policy_version="work-ff-repair/v1", mm_evaluated_at=evaluated_at,
    )


def metadata(*, evaluated_at=NOW, multiplier=D("0.001"), minimum=D("1")):
    return FuturesContractMetadata(
        "BTCUSDT", "XBTUSDTM", "XBT", "USDT", "USDT", "FFWCSX", "Open",
        multiplier, D("1"), minimum, None, D("0.1"),
        D("0.0002"), D("0.0006"), D("100"),
        {"initialMargin": D("0.01")}, D("60000"), evaluated_at,
    )


def ticker(*, bid_size=D("50")):
    return FuturesTicker(
        "XBTUSDTM", D("60000"), D("59999"), D("60001"),
        bid_size, bid_size, None, 1,
    )


def market_input(*, market=None, authority=None, now=NOW, tick=None,
                 top_book_notional=D("3000000")):
    market = market or metadata()
    authority = authority or paper_capital()
    tick = tick or ticker()
    universe = MarketUniverseSnapshot((market,), now, "FRESH")
    eligibility = {
        market.canonical_symbol: evaluate_market_capital_eligibility(
            market, authority, stop_loss_percent=D("1"),
            effective_cost_percent=D("0.1"), risk_percent=D("0.5"),
            evaluated_at=now, top_book_notional=top_book_notional,
        )
    }
    return ScannerInput(
        universe, TickerSnapshot((tick,), now, "FRESH"), authority,
        eligibility, now, now,
    )


# --------------------------------------------------------------------------
# Freshness semantics
# --------------------------------------------------------------------------

def test_old_persisted_paper_updated_at_with_current_observation_is_not_stale():
    old = paper_state()["updatedAt"]
    capital = paper_capital()
    assert capital.evaluated_at == NOW
    assert capital.observed_at == NOW
    assert capital.source_updated_at == datetime.fromtimestamp(
        old, timezone.utc
    )
    assert capital.source_updated_at < capital.evaluated_at
    assert capital.authority_fresh is True
    assert capital.freshness_basis == "PERSISTED_CANONICAL_PAPER_ACCOUNT"

    result = MarketScanner().scan(market_input(authority=capital))
    assert result.status is ScannerStatus.CANDIDATES_AVAILABLE
    assert result.eligible_count == 1
    all_reasons = [
        reason.value
        for item in tuple(result.candidates) + tuple(result.rejections)
        for reason in item.rejection_reasons
    ]
    assert "MM_STALE" not in all_reasons
    assert "ELIGIBILITY_STALE" not in all_reasons


@pytest.mark.parametrize("raw_timestamp", [None, "invalid", True, -1, 0])
def test_missing_or_invalid_persisted_timestamp_fails_closed(raw_timestamp):
    capital = paper_capital(
        state=paper_state(updated_at=raw_timestamp)
    )
    assert capital.evaluated_at == NOW
    assert capital.source_updated_at is None
    assert capital.authority_fresh is False
    result = MarketScanner().scan(market_input(authority=capital))
    assert result.status is ScannerStatus.NO_ELIGIBLE_MARKET
    assert any(
        reason.value == "MM_STALE"
        for item in result.rejections for reason in item.rejection_reasons
    )


@pytest.mark.parametrize("authority_fresh", [False, True])
def test_genuinely_stale_or_expired_authority_is_rejected(authority_fresh):
    evaluated_at = NOW - timedelta(minutes=20)
    authority = build_capital_eligibility_contract(
        equity=D("1000"), available_capital=D("1000"), risk_budget=D("5"),
        max_position_notional=D("100"), total_exposure_percent=D("20"),
        single_symbol_exposure_percent=D("10"), open_exposure=D("0"),
        position_count=0, pending_order_count=0, mm_regime="NORMAL",
        policy_version="work-ff-repair/v1", evaluated_at=evaluated_at,
        authority_fresh=authority_fresh, execution_entry_allowed=True,
        capital_source="PAPER_ACCOUNT", input_authority="PAPER_ACCOUNT",
        capital_basis=D("1000"),
    )
    result = MarketScanner().scan(market_input(authority=authority))
    assert result.status is ScannerStatus.NO_ELIGIBLE_MARKET
    reasons = {
        reason.value
        for item in result.rejections for reason in item.rejection_reasons
    }
    assert "MM_STALE" in reasons


def test_freshness_clock_boundary_is_inclusive_and_not_extended():
    boundary = NOW - MarketScanner().maximum_snapshot_age
    at_boundary = build_capital_eligibility_contract(
        equity=D("1000"), available_capital=D("1000"), risk_budget=D("5"),
        max_position_notional=D("100"), total_exposure_percent=D("20"),
        single_symbol_exposure_percent=D("10"), open_exposure=D("0"),
        position_count=0, pending_order_count=0, mm_regime="NORMAL",
        policy_version="work-ff-repair/v1", evaluated_at=boundary,
        authority_fresh=True, execution_entry_allowed=True,
        capital_source="PAPER_ACCOUNT", input_authority="PAPER_ACCOUNT",
        capital_basis=D("1000"),
    )
    assert MarketScanner().scan(
        market_input(authority=at_boundary)
    ).status is ScannerStatus.CANDIDATES_AVAILABLE

    older = build_capital_eligibility_contract(
        equity=D("1000"), available_capital=D("1000"), risk_budget=D("5"),
        max_position_notional=D("100"), total_exposure_percent=D("20"),
        single_symbol_exposure_percent=D("10"), open_exposure=D("0"),
        position_count=0, pending_order_count=0, mm_regime="NORMAL",
        policy_version="work-ff-repair/v1",
        evaluated_at=boundary - timedelta(microseconds=1),
        authority_fresh=True, execution_entry_allowed=True,
        capital_source="PAPER_ACCOUNT", input_authority="PAPER_ACCOUNT",
        capital_basis=D("1000"),
    )
    assert MarketScanner().scan(
        market_input(authority=older)
    ).status is ScannerStatus.NO_ELIGIBLE_MARKET


# --------------------------------------------------------------------------
# Account authority separation
# --------------------------------------------------------------------------

class _FakeLiveAutoStatus:
    def get_status(self):
        return {"liveAutoEnabled": False}


class _FakeObservation:
    def __init__(self, timestamp, mode="PAPER_READ_ONLY"):
        self.timestamp = timestamp
        self.mode = mode

    def to_dict(self):
        return {
            "mode": self.mode, "timestamp": self.timestamp,
            "universeCount": 1, "evaluatedCount": 1,
            "eligibleCount": 1, "rejectedCount": 0,
            "scannerCycleId": "fake-scanner", "rankingCycleId": "fake-ranking",
            "rankedCandidates": [], "topCandidate": "BTCUSDT",
            "universeEvaluatedAt": self.timestamp,
            "rankingEvaluatedAt": self.timestamp,
        }


class _FakeValidation:
    seen_capitals = []

    def __init__(self, client, **kwargs):
        self.capital = kwargs["capital_provider"]()
        type(self).seen_capitals.append(self.capital)

    def observe(self):
        timestamp = self.capital.evaluated_at.isoformat().replace("+00:00", "Z")
        mode = (
            "PAPER_READ_ONLY"
            if self.capital.capital_source == "PAPER_ACCOUNT"
            else "LIVE_READ_ONLY"
        )
        return _FakeObservation(timestamp, mode)


class _FakeTradeClient:
    @staticmethod
    def credentials_present():
        return True


class _FakeAccount:
    open_position_state = "FLAT"
    pending_order_state = "NONE"

    def __init__(self, evaluated_at=NOW):
        self.evaluated_at = evaluated_at

    def to_dict(self):
        value = self.evaluated_at.isoformat().replace("+00:00", "Z")
        return {
            "sourceAuthority": "REAL_LIVE_ACCOUNT",
            "capitalAuthority": "REAL_LIVE_ACCOUNT",
            "openPositionState": "FLAT",
            "pendingOrderState": "NONE",
            "authorityFresh": True,
            "accountFresh": True,
            "positionFresh": True,
            "pendingOrdersFresh": True,
            "snapshotConsistent": True,
            "currentExposure": "0",
            "evaluatedAt": value,
            "authorityEvaluatedAt": value,
            "reasonCodes": [],
        }


class _FakeLiveAuthority:
    def __init__(self, client, *, safety_provider=None):
        self.safety = safety_provider

    def read(self):
        return _FakeAccount()

    def build_capital_eligibility(self, account, *, policy):
        return build_capital_eligibility_contract(
            equity=D("100"), available_capital=D("100"), risk_budget=D("0.5"),
            max_position_notional=D("100"), total_exposure_percent=D("20"),
            single_symbol_exposure_percent=D("10"), open_exposure=D("0"),
            position_count=0, pending_order_count=0, mm_regime="NORMAL",
            policy_version="work-ff-repair/v1",
            evaluated_at=account.evaluated_at,
            observed_at=account.evaluated_at,
            source_updated_at=account.evaluated_at,
            freshness_basis="LIVE_ACCOUNT_OBSERVATION",
            authority_fresh=True, execution_entry_allowed=True,
            capital_source="REAL_LIVE_ACCOUNT",
            input_authority="REAL_LIVE_ACCOUNT", capital_basis=D("100"),
        )


class _ForbiddenRealAuthority:
    def __init__(self, *args, **kwargs):
        raise AssertionError("REAL account authority must not be read in PAPER mode")


def make_manager(*, mode="paper", state=None):
    manager = BotManager.__new__(BotManager)
    manager.config = {
        "mode": mode, "dry_run": mode == "paper",
        "realOrderAllowed": False, "executionRealOrderEnabled": False,
        "autoTradeEnabled": False, "selection_mode": "MANUAL",
    }
    manager.paper_account_state = state or paper_state()
    manager.production_ams_mm_config_provider = money_config
    manager.money_management_config_provider = money_config
    manager.production_ams_observation_ttl = 30
    manager.production_ams_last_observed_at = 0.0
    manager.production_ams_observation_lock = threading.Lock()
    manager.auto_market_selection_observation = None
    manager.auto_market_selection_observation_lock = threading.RLock()
    manager.auto_market_selection_observation_generation = 0
    manager.live_auto_selection_runtime = _FakeLiveAutoStatus()
    manager.live_auto_control_arming = False
    manager._running = False
    manager.lifecycle_state = "STOPPED"
    manager._active_symbol = "BTCUSDT"
    manager.exchange_name = "kucoin"
    manager.account_read_client = None
    manager.account_snapshot = {}
    return manager


def _patch_read_model(monkeypatch, *, forbid_real=False):
    _FakeValidation.seen_capitals = []
    monkeypatch.setattr(
        "backend.auto_market_selection.LiveReadOnlyValidation", _FakeValidation,
    )
    monkeypatch.setattr(
        "backend.auto_market_selection.ExistingKucoinLiveAccountAuthority",
        _ForbiddenRealAuthority if forbid_real else _FakeLiveAuthority,
    )
    monkeypatch.setattr(
        "backend.bot_manager.bot_manager.KucoinTradeClient", _FakeTradeClient,
    )


def test_paper_read_model_uses_paper_authority_and_never_reads_real_account(monkeypatch):
    _patch_read_model(monkeypatch, forbid_real=True)
    manager = make_manager(mode="paper")
    observation = manager.refresh_production_ams_read_model(force=True)

    assert observation["capitalEligibility"]["capitalSource"] == "PAPER_ACCOUNT"
    assert observation["capitalEligibility"]["inputAuthority"] == "PAPER_ACCOUNT"
    assert observation["observationAuthority"]["accountContext"] == "PAPER"
    assert observation["capitalEligibilityContract"].capital_source == (
        "PAPER_ACCOUNT"
    )
    assert "liveAccountAuthority" not in observation
    assert observation["paperAccountAuthority"]["accountContext"] == "PAPER"
    assert observation["productionIntegration"]["accountContext"] == "PAPER"
    assert _FakeValidation.seen_capitals[-1].capital_source == "PAPER_ACCOUNT"


def test_real_read_model_uses_real_authority_and_never_papers_over(monkeypatch):
    _patch_read_model(monkeypatch)
    manager = make_manager(mode="live")
    manager.config["dry_run"] = False
    observation = manager.refresh_production_ams_read_model(force=True)

    assert observation["capitalEligibility"]["capitalSource"] == "REAL_LIVE_ACCOUNT"
    assert observation["observationAuthority"]["accountContext"] == "REAL"
    assert observation["liveAccountAuthority"]["sourceAuthority"] == (
        "REAL_LIVE_ACCOUNT"
    )
    assert "paperAccountAuthority" not in observation
    assert _FakeValidation.seen_capitals[-1].capital_source == (
        "REAL_LIVE_ACCOUNT"
    )


def test_paper_authority_unavailable_never_falls_back_to_real(monkeypatch):
    _patch_read_model(monkeypatch, forbid_real=True)
    unavailable = paper_state()
    unavailable["restoreReason"] = "PAPER_ACCOUNT_STATE_CORRUPT"
    manager = make_manager(mode="paper", state=unavailable)
    observation = manager.refresh_production_ams_read_model(force=True)
    assert observation["productionIntegration"]["status"] == "BLOCKED"
    assert "PAPER_MM_AUTHORITY_UNAVAILABLE" in observation[
        "productionIntegration"
    ]["reasonCodes"]
    assert "liveAccountAuthority" not in observation
    assert "paperAccountAuthority" not in observation
    assert "capitalEligibility" not in observation


def test_requested_mode_mismatch_fails_closed_without_authority_substitution(monkeypatch):
    _patch_read_model(monkeypatch, forbid_real=True)
    manager = make_manager(mode="paper")
    observation = manager.refresh_production_ams_read_model(
        force=True, requested_mode="live", requested_dry_run=False,
    )
    assert observation["productionIntegration"]["status"] == "BLOCKED"
    assert "ACCOUNT_MODE_MISMATCH" in observation["productionIntegration"][
        "reasonCodes"
    ]
    assert "liveAccountAuthority" not in observation
    assert "paperAccountAuthority" not in observation


def test_mode_change_replaces_incompatible_authority_without_mixing(monkeypatch):
    _patch_read_model(monkeypatch)
    manager = make_manager(mode="paper")
    first = manager.refresh_production_ams_read_model(force=True)
    assert "paperAccountAuthority" in first
    manager.config["mode"] = "live"
    manager.config["dry_run"] = False
    manager.production_ams_last_observed_at = time.time()
    # The cache TTL must not keep serving the old account context after a mode
    # change, even without an explicit force refresh.
    second = manager.refresh_production_ams_read_model()
    assert second["observationAuthority"]["accountContext"] == "REAL"
    assert "liveAccountAuthority" in second
    assert "paperAccountAuthority" not in second


def test_account_identity_mismatch_fails_closed():
    manager = make_manager(mode="live")
    manager.config["dry_run"] = False
    manager.pending_order = False
    manager.engine = None
    manager.account_read_client_exchange = "binance"
    account = _FakeAccount(evaluated_at=datetime.now(timezone.utc)).to_dict()
    manager.refresh_production_ams_read_model = lambda **kwargs: {
        "liveAccountAuthority": account,
        "productionIntegration": {"status": "READY"},
    }
    result = manager.get_authoritative_pending_order_state(
        requested_mode="live", requested_dry_run=False,
        requested_exchange="kucoin",
    )
    assert result["known"] is False
    assert result["safe"] is False
    assert result["reason"] == "LIVE_ACCOUNT_IDENTITY_MISMATCH"


def test_preview_never_grants_order_authority():
    runtime, manager = _paper_runtime()
    runtime.observe_cycle(started_at=NOW)
    observation = manager.auto_market_selection_observation
    assert observation["executionSelection"]["orderAuthority"] is False
    for candidate in observation["auditEvent"]["candidates"]:
        assert candidate["executionEligibility"]["orderAuthority"] is False

    status = build_auto_market_selection_status(
        active_symbol="BTCUSDT",
        audit_event=observation["auditEvent"],
        execution_selection=observation["executionSelection"],
        scanner_result=observation["scannerResult"],
        ranking_result=observation["rankingResult"],
        capital_eligibility=observation["capitalEligibility"]
        if "capitalEligibility" in observation else None,
        observation_context=observation["evaluationContext"],
    )
    execution = status["executionEligibility"]
    assert execution["orderAuthority"] is False
    assert execution["readOnly"] is True
    assert execution["selectedCandidate"]["provenance"]["eligibilityAuthority"] == (
        "MONEY_MANAGEMENT"
    )


# --------------------------------------------------------------------------
# Runtime / observation lifecycle
# --------------------------------------------------------------------------

def _paper_runtime(*, state=None, authority=None, tick=None, market=None,
                   active="BTCUSDT"):
    manager = make_manager(mode="paper", state=state or paper_state())
    manager._active_symbol = active
    authority = authority or paper_capital(state=state or paper_state())
    universe = MarketUniverseSnapshot((market or metadata(),), NOW, "FRESH")
    tick_snapshot = TickerSnapshot((tick or ticker(),), NOW, "FRESH")

    def eligibility_provider(universe_arg, capital, ticker_snapshot=None):
        return {
            contract.canonical_symbol: evaluate_market_capital_eligibility(
                contract, capital, stop_loss_percent=D("1"),
                effective_cost_percent=D("0.1"), risk_percent=D("0.5"),
                evaluated_at=NOW, top_book_notional=D("3000000"),
            )
            for contract in universe_arg.contracts
        }

    runtime = AutoMarketSelectionRuntime(
        manager,
        universe_provider=lambda: universe,
        ticker_provider=lambda: tick_snapshot,
        capital_provider=lambda: authority,
        eligibility_provider=eligibility_provider,
        position_provider=lambda: "FLAT",
        pending_order_provider=lambda: {"known": True, "pending": False},
        emergency_provider=lambda: True,
        clock=lambda: NOW,
    )
    return runtime, manager


def test_paper_runtime_with_old_persisted_state_produces_execution_evidence():
    runtime, manager = _paper_runtime()
    result = runtime.observe_cycle(started_at=NOW)
    assert result["accepted"] is True
    observation = manager.auto_market_selection_observation
    assert observation["evaluationContext"]["accountContext"] == "PAPER"
    assert observation["evaluationContext"]["capitalSource"] == "PAPER_ACCOUNT"
    assert observation["evaluationContext"]["sourceUpdatedAt"] != (
        observation["evaluationContext"]["evaluatedAt"]
    )
    selection = observation["executionSelection"]
    assert selection["status"] == "EXECUTABLE_CANDIDATE_AVAILABLE"
    assert selection["selectedSymbol"] == "BTCUSDT"
    assert selection["orderAuthority"] is False
    evidence = next(
        item["executionEligibility"]
        for item in observation["auditEvent"]["candidates"]
        if item["symbol"] == "BTCUSDT"
    )
    assert evidence["minimumOrderNotional"] is not None
    assert evidence["requiredMargin"] is not None
    assert evidence["estimatedLoss"] is not None
    assert evidence["liquidityStatus"] == "SUFFICIENT"


def test_no_eligible_market_publishes_audit_rejections_not_silent_zero():
    authority = build_capital_eligibility_contract(
        equity=D("1000"), available_capital=D("1000"), risk_budget=D("5"),
        max_position_notional=D("100"), total_exposure_percent=D("20"),
        single_symbol_exposure_percent=D("10"), open_exposure=D("0"),
        position_count=0, pending_order_count=0, mm_regime="NORMAL",
        policy_version="work-ff-repair/v1", evaluated_at=NOW,
        authority_fresh=False, execution_entry_allowed=False,
        capital_source="PAPER_ACCOUNT", input_authority="PAPER_ACCOUNT",
        capital_basis=D("1000"),
    )
    runtime, manager = _paper_runtime(authority=authority)
    runtime.observe_cycle(started_at=NOW)
    observation = manager.auto_market_selection_observation
    assert observation["scannerResult"]["status"] == "NO_ELIGIBLE_MARKET"
    assert observation["auditEvent"]["candidates"]
    assert observation["executionSelection"]["status"] == "NO_EXECUTABLE_SYMBOL"
    assert observation["executionSelection"]["selectedSymbol"] is None

    status = build_auto_market_selection_status(
        active_symbol="BTCUSDT",
        audit_event=observation["auditEvent"],
        execution_selection=observation["executionSelection"],
        scanner_result=observation["scannerResult"],
        ranking_result=observation["rankingResult"],
        observation_context=observation["evaluationContext"],
    )
    execution = status["executionEligibility"]
    assert execution["availability"] == "AVAILABLE"
    assert execution["evaluatedCount"] == 1
    assert execution["marketRejectedCount"] == 0
    assert execution["executionRejectedCount"] == 1
    assert execution["countsAvailable"] is True
    assert execution["candidateListStatus"] == "AVAILABLE"
    assert execution["orderAuthority"] is False


def test_canonical_observation_preserves_read_model_keys():
    runtime, manager = _paper_runtime()
    manager.auto_market_selection_observation = {
        "liveObservation": {"topCandidate": "LIVE"},
        "capitalEligibility": {"capitalSource": "PAPER_ACCOUNT"},
        "productionIntegration": {"status": "READY"},
    }
    runtime.observe_cycle(started_at=NOW)
    observation = manager.auto_market_selection_observation
    assert observation["liveObservation"] == {"topCandidate": "LIVE"}
    assert observation["productionIntegration"] == {"status": "READY"}
    assert observation["auditEvent"]["eventId"]
    assert observation["executionSelection"]["status"]


def test_read_model_refresh_preserves_canonical_evidence(monkeypatch):
    _patch_read_model(monkeypatch)
    manager = make_manager(mode="paper")
    manager.auto_market_selection_observation = {
        "auditEvent": {"eventId": "canonical-audit"},
        "executionSelection": {"status": "EXECUTABLE_CANDIDATE_AVAILABLE"},
        "scannerResult": {"scannerCycleId": "canonical-scanner"},
        "autoSelectionCycle": {"autoSelectionCycleId": "canonical-cycle"},
    }
    observation = manager.refresh_production_ams_read_model(force=True)
    assert observation["auditEvent"] == {"eventId": "canonical-audit"}
    assert observation["executionSelection"] == {
        "status": "EXECUTABLE_CANDIDATE_AVAILABLE"
    }
    assert observation["scannerResult"] == {"scannerCycleId": "canonical-scanner"}
    assert observation["autoSelectionCycle"] == {
        "autoSelectionCycleId": "canonical-cycle"
    }
    assert observation["capitalEligibility"]["capitalSource"] == "PAPER_ACCOUNT"


def test_repeated_read_model_refreshes_preserve_canonical_evidence(monkeypatch):
    _patch_read_model(monkeypatch)
    manager = make_manager(mode="paper")
    manager.auto_market_selection_observation = {
        "executionSelection": {"status": "EXECUTABLE_CANDIDATE_AVAILABLE"},
    }
    for _ in range(3):
        manager.production_ams_last_observed_at = 0.0
        observation = manager.refresh_production_ams_read_model(force=True)
        assert observation["executionSelection"]["status"] == (
            "EXECUTABLE_CANDIDATE_AVAILABLE"
        )
        assert observation["observationAuthority"]["accountContext"] == "PAPER"


def test_newer_publication_wins_and_late_older_publication_is_rejected():
    manager = make_manager(mode="paper")
    newer = NOW + timedelta(seconds=5)
    manager.publish_auto_market_selection_observation(
        {"auditEvent": {"eventId": "newer"}}, owner="CANONICAL",
        evaluated_at=newer,
    )
    manager.publish_auto_market_selection_observation(
        {"auditEvent": {"eventId": "older"}}, owner="CANONICAL",
        evaluated_at=NOW,
    )
    assert manager.auto_market_selection_observation["auditEvent"]["eventId"] == (
        "newer"
    )
    assert manager.auto_market_selection_observation["evaluationScopes"][
        "CANONICAL"
    ]["evaluatedAt"] == newer.isoformat().replace("+00:00", "Z")


def test_concurrent_owner_publications_preserve_both_key_sets():
    manager = make_manager(mode="paper")
    errors = []

    def publish(owner, key, count):
        try:
            for index in range(count):
                manager.publish_auto_market_selection_observation(
                    {key: index}, owner=owner,
                    evaluated_at=NOW + timedelta(microseconds=index),
                )
        except Exception as error:  # pragma: no cover - assertion aid
            errors.append(error)

    threads = [
        threading.Thread(
            target=publish, args=("CANONICAL", "auditEvent", 100)
        ),
        threading.Thread(
            target=publish, args=("READ_MODEL", "liveObservation", 100)
        ),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    observation = manager.auto_market_selection_observation
    assert "auditEvent" in observation
    assert "liveObservation" in observation
    assert set(observation["evaluationScopes"]) == {"CANONICAL", "READ_MODEL"}


def test_delayed_paper_publication_rejected_after_authorized_real_transition():
    manager = make_manager(mode="paper")
    paper_context = {"mode": "AUTO_PAPER", "accountContext": "PAPER"}
    real_context = {"mode": "AUTO_LIVE", "accountContext": "REAL"}
    manager.publish_auto_market_selection_observation(
        {"auditEvent": {"eventId": "paper-reviewed"},
         "evaluationContext": paper_context},
        owner="CANONICAL", evaluated_at=NOW,
    )
    manager.config["mode"] = "live"
    manager.config["dry_run"] = False
    manager.publish_auto_market_selection_observation(
        {"auditEvent": {"eventId": "real-current"},
         "evaluationContext": real_context},
        owner="CANONICAL", evaluated_at=NOW + timedelta(seconds=5),
    )
    # The PAPER evaluation started before the transition and finishes late.
    manager.publish_auto_market_selection_observation(
        {"auditEvent": {"eventId": "paper-delayed"},
         "evaluationContext": paper_context},
        owner="CANONICAL", evaluated_at=NOW + timedelta(seconds=1),
    )
    observation = manager.auto_market_selection_observation
    assert observation["auditEvent"]["eventId"] == "real-current"
    assert observation["evaluationContext"]["accountContext"] == "REAL"
    assert observation["evaluationScopes"]["CANONICAL"]["accountContext"] == (
        "REAL"
    )


def test_delayed_real_publication_rejected_after_authorized_paper_transition():
    manager = make_manager(mode="live")
    manager.config["dry_run"] = False
    real_context = {"mode": "AUTO_LIVE", "accountContext": "REAL"}
    paper_context = {"mode": "AUTO_PAPER", "accountContext": "PAPER"}
    manager.publish_auto_market_selection_observation(
        {"auditEvent": {"eventId": "real-reviewed"},
         "evaluationContext": real_context},
        owner="CANONICAL", evaluated_at=NOW,
    )
    manager.config["mode"] = "paper"
    manager.config["dry_run"] = True
    manager.publish_auto_market_selection_observation(
        {"auditEvent": {"eventId": "paper-current"},
         "evaluationContext": paper_context},
        owner="CANONICAL", evaluated_at=NOW + timedelta(seconds=5),
    )
    manager.publish_auto_market_selection_observation(
        {"auditEvent": {"eventId": "real-delayed"},
         "evaluationContext": real_context},
        owner="CANONICAL", evaluated_at=NOW + timedelta(seconds=1),
    )
    observation = manager.auto_market_selection_observation
    assert observation["auditEvent"]["eventId"] == "paper-current"
    assert observation["evaluationContext"]["accountContext"] == "PAPER"
    assert observation["evaluationScopes"]["CANONICAL"]["accountContext"] == (
        "PAPER"
    )


def test_mismatched_context_cannot_gain_authority_by_being_newer():
    manager = make_manager(mode="paper")
    real_context = {"mode": "AUTO_LIVE", "accountContext": "REAL"}
    manager.config["mode"] = "live"
    manager.config["dry_run"] = False
    manager.publish_auto_market_selection_observation(
        {"auditEvent": {"eventId": "real-current"},
         "evaluationContext": real_context},
        owner="CANONICAL", evaluated_at=NOW,
    )
    # A newer publication still may not assert a context the runtime does not
    # currently own.
    manager.publish_auto_market_selection_observation(
        {"auditEvent": {"eventId": "paper-spoof"},
         "evaluationContext": {"mode": "AUTO_PAPER",
                              "accountContext": "PAPER"}},
        owner="CANONICAL", evaluated_at=NOW + timedelta(minutes=5),
    )
    observation = manager.auto_market_selection_observation
    assert observation["auditEvent"]["eventId"] == "real-current"
    assert observation["evaluationContext"]["accountContext"] == "REAL"


def test_context_transition_invalidates_other_owner_incompatible_evidence():
    manager = make_manager(mode="paper")
    paper_context = {"mode": "AUTO_PAPER", "accountContext": "PAPER"}
    real_context = {"mode": "AUTO_LIVE", "accountContext": "REAL"}
    manager.publish_auto_market_selection_observation(
        {"auditEvent": {"eventId": "paper-audit"},
         "evaluationContext": paper_context},
        owner="CANONICAL", evaluated_at=NOW,
    )
    manager.publish_auto_market_selection_observation(
        {"capitalEligibility": {"capitalSource": "PAPER_ACCOUNT"},
         "observationAuthority": {"mode": "paper",
                                  "accountContext": "PAPER"}},
        owner="READ_MODEL", evaluated_at=NOW,
    )
    manager.config["mode"] = "live"
    manager.config["dry_run"] = False
    observation = manager.publish_auto_market_selection_observation(
        {"capitalEligibility": {"capitalSource": "REAL_LIVE_ACCOUNT"},
         "observationAuthority": {"mode": "live",
                                  "accountContext": "REAL"}},
        owner="READ_MODEL", evaluated_at=NOW + timedelta(seconds=5),
    )
    # The PAPER canonical evidence is incompatible with the REAL context.
    assert "auditEvent" not in observation
    assert "evaluationContext" not in observation
    assert "CANONICAL" not in observation["evaluationScopes"]
    assert observation["observationAuthority"]["accountContext"] == "REAL"

    manager.config["mode"] = "paper"
    manager.config["dry_run"] = True
    observation = manager.publish_auto_market_selection_observation(
        {"capitalEligibility": {"capitalSource": "PAPER_ACCOUNT"},
         "observationAuthority": {"mode": "paper",
                                  "accountContext": "PAPER"}},
        owner="READ_MODEL", evaluated_at=NOW + timedelta(seconds=10),
    )
    assert observation["observationAuthority"]["accountContext"] == "PAPER"
    assert observation["evaluationScopes"]["READ_MODEL"]["accountContext"] == (
        "PAPER"
    )


def test_missing_context_completion_publication_preserves_known_context():
    manager = make_manager(mode="paper")
    paper_context = {"mode": "AUTO_PAPER", "accountContext": "PAPER"}
    manager.publish_auto_market_selection_observation(
        {"auditEvent": {"eventId": "fresh"},
         "evaluationContext": paper_context},
        owner="CANONICAL", evaluated_at=NOW + timedelta(seconds=5),
    )
    # A late completion publication without context must not blank authority.
    manager.publish_auto_market_selection_observation(
        {"autoSelectionCycle": {"autoSelectionCycleId": "late"}},
        owner="CANONICAL", evaluated_at=NOW,
    )
    observation = manager.auto_market_selection_observation
    assert observation["auditEvent"]["eventId"] == "fresh"
    assert "autoSelectionCycle" not in observation
    assert observation["evaluationScopes"]["CANONICAL"]["mode"] == "AUTO_PAPER"
    assert observation["evaluationScopes"]["CANONICAL"]["accountContext"] == (
        "PAPER"
    )

    manager.publish_auto_market_selection_observation(
        {"autoSelectionCycle": {"autoSelectionCycleId": "newer"}},
        owner="CANONICAL", evaluated_at=NOW + timedelta(seconds=10),
    )
    observation = manager.auto_market_selection_observation
    assert observation["autoSelectionCycle"]["autoSelectionCycleId"] == "newer"
    assert observation["evaluationScopes"]["CANONICAL"]["mode"] == "AUTO_PAPER"
    assert observation["evaluationScopes"]["CANONICAL"]["accountContext"] == (
        "PAPER"
    )


def test_restart_reconstruction_republishes_read_model_without_canonical_data(monkeypatch):
    _patch_read_model(monkeypatch)
    manager = make_manager(mode="paper")
    manager.auto_market_selection_observation = None
    observation = manager.refresh_production_ams_read_model(force=True)
    assert observation["capitalEligibility"]["capitalSource"] == "PAPER_ACCOUNT"
    assert "auditEvent" not in observation
    assert "executionSelection" not in observation


# --------------------------------------------------------------------------
# Dashboard projection semantics
# --------------------------------------------------------------------------

def test_dashboard_missing_audit_emits_null_counts_not_zero():
    status = build_auto_market_selection_status(
        active_symbol="BTCUSDT",
        capital_eligibility={
            "capitalSource": "PAPER_ACCOUNT",
            "capitalAuthority": "MONEY_MANAGEMENT",
            "authorityFresh": True,
            "executionEntryAllowed": True,
            "remainingPositionCapacity": 1,
        },
        live_observation={
            "universeCount": 725, "evaluatedCount": 725,
            "eligibleCount": 431, "rejectedCount": 294,
            "scannerCycleId": "live-scanner",
            "rankingCycleId": "live-ranking",
            "rankedCandidates": [{"symbol": "GALAUSDT", "rank": 1}],
            "topCandidate": "GALAUSDT",
        },
    )
    execution = status["executionEligibility"]
    assert execution["availability"] == "UNAVAILABLE"
    assert execution["candidateListStatus"] == "UNAVAILABLE"
    assert execution["countsAvailable"] is False
    for key in (
        "marketEligibleCount", "marketRejectedCount",
        "executionEligibleCount", "executionRejectedCount",
        "capitalEligibleCount", "capitalRejectedCount", "evaluatedCount",
    ):
        assert execution[key] is None
    assert status["scanner"]["evaluatedCount"] == 725


def test_dashboard_uses_matching_canonical_counts_not_live_preview_counts():
    runtime, manager = _paper_runtime()
    runtime.observe_cycle(started_at=NOW)
    observation = manager.auto_market_selection_observation
    status = build_auto_market_selection_status(
        active_symbol="BTCUSDT",
        audit_event=observation["auditEvent"],
        execution_selection=observation["executionSelection"],
        scanner_result=observation["scannerResult"],
        ranking_result=observation["rankingResult"],
        live_observation={
            "universeCount": 999, "evaluatedCount": 999,
            "eligibleCount": 999, "rejectedCount": 0,
            "topCandidate": "LIVE-ONLY", "rankedCandidates": [],
        },
        observation_context=observation["evaluationContext"],
    )
    assert status["scanner"]["evaluatedCount"] == 1
    assert status["scanner"]["eligibleCount"] == 1
    assert status["ranking"]["rankedCount"] == 1
    assert status["topCandidate"]["symbol"] == "BTCUSDT"
    execution = status["executionEligibility"]
    assert execution["evaluatedCount"] == 1
    assert execution["marketEligibleCount"] == 1
    assert execution["executionEligibleCount"] == 1
    assert execution["evaluationScope"]["accountContext"] == "PAPER"
    assert execution["evaluationScope"]["countsSource"] == "CANONICAL_AUDIT"


def test_dashboard_completed_zero_evaluation_is_an_actual_zero():
    status = build_auto_market_selection_status(
        active_symbol=None,
        audit_event={
            "eventId": "audit-empty",
            "scannerCycleId": "scanner-empty",
            "rankingCycleId": "ranking-empty",
            "scannerSummary": {
                "scannerStatus": "NO_ELIGIBLE_MARKET",
                "evaluatedCount": 0, "eligibleCount": 0, "rejectedCount": 0,
            },
            "rankingSummary": {
                "rankingStatus": "NO_RANKABLE_MARKET",
                "rankedCandidateCount": 0,
            },
            "capitalSnapshot": {
                "capitalSource": "PAPER_ACCOUNT",
                "capitalAuthority": "MONEY_MANAGEMENT",
                "authorityFresh": True,
            },
            "candidates": [],
            "timestamps": {},
        },
        execution_selection={
            "status": "NO_EXECUTABLE_SYMBOL", "selectedSymbol": None,
            "marketTopSymbol": None, "fallbackApplied": False,
            "reasonCodes": ["NO_RANKABLE_MARKET"], "orderAuthority": False,
        },
    )
    execution = status["executionEligibility"]
    assert execution["availability"] == "AVAILABLE"
    assert execution["countsAvailable"] is True
    assert execution["evaluatedCount"] == 0
    assert execution["zeroEvaluated"] is True
    assert execution["marketEligibleCount"] == 0
    assert execution["executionEligibleCount"] == 0
    assert execution["candidateListStatus"] == "EMPTY"
    assert execution["status"] == "NO_EXECUTABLE_SYMBOL"


# --------------------------------------------------------------------------
# End-to-end offline acceptance (small-capital observed configuration)
# --------------------------------------------------------------------------

def _small_capital_authority(*, evaluated_at=NOW):
    return build_capital_eligibility_contract(
        equity=D("7.90409697"),
        available_capital=D("7.90409697"),
        capital_basis=D("7.90409697"),
        risk_budget=D("0.03952048485"),
        max_position_notional=D("100"),
        total_exposure_percent=D("20"),
        single_symbol_exposure_percent=D("10"),
        open_exposure=D("0"),
        position_count=0,
        pending_order_count=0,
        mm_regime="CAPITAL_PROTECTION_STANDARD",
        policy_version="work-ff-repair/v1",
        evaluated_at=evaluated_at,
        observed_at=evaluated_at,
        source_updated_at=datetime.fromtimestamp(
            paper_state()["updatedAt"], timezone.utc
        ),
        freshness_basis="PERSISTED_CANONICAL_PAPER_ACCOUNT",
        authority_fresh=True,
        execution_entry_allowed=True,
        capital_source="PAPER_ACCOUNT",
        input_authority="PAPER_ACCOUNT",
    )


def _cheap_contract():
    return FuturesContractMetadata(
        "GALAUSDT", "GALAUSDTM", "GALA", "USDT", "USDT", "FFWCSX", "Open",
        D("1"), D("1"), D("1"), None, D("0.00001"),
        D("0.0002"), D("0.0006"), D("100"),
        {"initialMargin": D("0.01")}, D("0.001"), NOW,
    )


def _cheap_ticker():
    return FuturesTicker(
        "GALAUSDTM", D("0.001"), D("0.00099"), D("0.00101"),
        D("500000"), D("500000"), None, 1,
    )


def _e2e_runtime(contracts, tickers, authority):
    manager = make_manager(mode="paper")
    manager._active_symbol = None
    universe = MarketUniverseSnapshot(tuple(contracts), NOW, "FRESH")
    tick_snapshot = TickerSnapshot(tuple(tickers), NOW, "FRESH")
    from backend.market.kucoin_futures_public import canonicalize_futures_symbol
    from backend.auto_market_selection.live_read_only import (
        compute_top_book_notional,
    )

    def eligibility_provider(universe_arg, capital, ticker_snapshot=None):
        by_symbol = {
            canonicalize_futures_symbol(item.exchange_symbol): item
            for item in (ticker_snapshot.tickers if ticker_snapshot else ())
        }
        return {
            contract.canonical_symbol: evaluate_market_capital_eligibility(
                contract, capital, stop_loss_percent=D("1"),
                effective_cost_percent=D("0.1"), risk_percent=D("0.5"),
                evaluated_at=NOW,
                top_book_notional=compute_top_book_notional(
                    contract, by_symbol.get(contract.canonical_symbol)
                ),
            )
            for contract in universe_arg.contracts
        }

    runtime = AutoMarketSelectionRuntime(
        manager,
        universe_provider=lambda: universe,
        ticker_provider=lambda: tick_snapshot,
        capital_provider=lambda: authority,
        eligibility_provider=eligibility_provider,
        position_provider=lambda: "FLAT",
        pending_order_provider=lambda: {"known": True, "pending": False},
        emergency_provider=lambda: True,
        clock=lambda: NOW,
    )
    return runtime, manager


def _e2e_status(observation):
    return build_auto_market_selection_status(
        active_symbol=None,
        audit_event=observation["auditEvent"],
        execution_selection=observation["executionSelection"],
        scanner_result=observation["scannerResult"],
        ranking_result=observation["rankingResult"],
        capital_eligibility={
            "capitalSource": "PAPER_ACCOUNT",
            "capitalAuthority": "MONEY_MANAGEMENT",
            "authorityFresh": True,
            "executionEntryAllowed": True,
            "remainingPositionCapacity": 1,
        },
        observation_context=observation["evaluationContext"],
    )


def test_offline_e2e_small_capital_projects_an_executable_candidate():
    authority = _small_capital_authority()
    runtime, manager = _e2e_runtime(
        [metadata(), _cheap_contract()],
        [ticker(), _cheap_ticker()],
        authority,
    )
    runtime.observe_cycle(started_at=NOW)
    observation = manager.auto_market_selection_observation

    selection = observation["executionSelection"]
    assert selection["status"] == "EXECUTABLE_CANDIDATE_AVAILABLE"
    assert selection["selectedSymbol"] == "GALAUSDT"
    assert selection["orderAuthority"] is False

    status = _e2e_status(observation)
    execution = status["executionEligibility"]
    assert execution["availability"] == "AVAILABLE"
    assert execution["selectedSymbol"] == "GALAUSDT"
    assert execution["selectedCandidate"]["minimumOrderNotional"] is not None
    assert execution["selectedCandidate"]["requiredMargin"] is not None
    assert execution["selectedCandidate"]["estimatedLoss"] is not None
    assert execution["selectedCandidate"]["liquidityStatus"] == "SUFFICIENT"
    assert execution["executionEligibleCount"] >= 1
    assert execution["executionRejectedCount"] >= 1
    assert execution["orderAuthority"] is False
    assert status["topCandidate"]["symbol"] == "GALAUSDT"


def test_offline_e2e_small_capital_returns_no_executable_symbol():
    authority = _small_capital_authority()
    runtime, manager = _e2e_runtime(
        [metadata(), metadata(evaluated_at=NOW, multiplier=D("0.01"),
                              minimum=D("1"))],
        [ticker(), FuturesTicker(
            "ETHUSDTM", D("60000"), D("59999"), D("60001"),
            D("50"), D("50"), None, 1,
        )],
        authority,
    )
    # Replace the second metadata symbol/exchange so it is distinct.
    second = FuturesContractMetadata(
        "ETHUSDT", "ETHUSDTM", "ETH", "USDT", "USDT", "FFWCSX", "Open",
        D("0.01"), D("1"), D("1"), None, D("0.1"),
        D("0.0002"), D("0.0006"), D("100"),
        {"initialMargin": D("0.01")}, D("30000"), NOW,
    )
    eth_ticker = FuturesTicker(
        "ETHUSDTM", D("30000"), D("29999"), D("30001"),
        D("50"), D("50"), None, 1,
    )
    runtime, manager = _e2e_runtime(
        [metadata(), second], [ticker(), eth_ticker], authority,
    )
    runtime.observe_cycle(started_at=NOW)
    observation = manager.auto_market_selection_observation
    assert observation["scannerResult"]["status"] == "NO_ELIGIBLE_MARKET"
    assert observation["executionSelection"]["status"] == "NO_EXECUTABLE_SYMBOL"
    assert observation["executionSelection"]["selectedSymbol"] is None
    assert observation["executionSelection"]["orderAuthority"] is False
    assert observation["auditEvent"]["candidates"]
    assert all(
        candidate["executionEligibility"]["executionEligible"] is False
        for candidate in observation["auditEvent"]["candidates"]
    )

    status = _e2e_status(observation)
    execution = status["executionEligibility"]
    assert execution["availability"] == "AVAILABLE"
    assert execution["status"] == "NO_EXECUTABLE_SYMBOL"
    assert execution["executionEligibleCount"] == 0
    assert execution["executionRejectedCount"] == 2
    assert execution["countsAvailable"] is True
    assert execution["orderAuthority"] is False


def test_offline_e2e_stale_mandatory_evidence_is_explicit_and_not_executable():
    stale = _small_capital_authority(evaluated_at=NOW - timedelta(minutes=20))
    runtime, manager = _e2e_runtime(
        [metadata(), _cheap_contract()],
        [ticker(), _cheap_ticker()],
        stale,
    )
    runtime.observe_cycle(started_at=NOW)
    observation = manager.auto_market_selection_observation
    assert observation["scannerResult"]["status"] == "NO_ELIGIBLE_MARKET"
    status = _e2e_status(observation)
    execution = status["executionEligibility"]
    assert execution["availability"] == "AVAILABLE"
    assert execution["executionEligibleCount"] == 0
    assert execution["selectedSymbol"] is None
    assert execution["orderAuthority"] is False
    reasons = {
        reason
        for candidate in observation["auditEvent"]["candidates"]
        for reason in candidate["scannerRejectionReasons"]
    }
    assert "MM_STALE" in reasons


def test_missing_universe_is_unavailable_without_invalid_audit():
    manager = make_manager(mode="paper")
    authority = paper_capital()
    runtime = AutoMarketSelectionRuntime(
        manager,
        universe_provider=lambda: None,
        ticker_provider=lambda: TickerSnapshot((ticker(),), NOW, "FRESH"),
        capital_provider=lambda: authority,
        eligibility_provider=lambda universe, capital, ticker=None: {},
        position_provider=lambda: "FLAT",
        pending_order_provider=lambda: {"known": True, "pending": False},
        emergency_provider=lambda: True,
        clock=lambda: NOW,
    )
    result = runtime.observe_cycle(started_at=NOW)
    assert result["accepted"] is True
    observation = manager.auto_market_selection_observation
    assert observation["scannerResult"]["status"] == "AUTO_SELECTION_UNAVAILABLE"
    assert "auditEvent" not in observation
    assert "rankingResult" not in observation
    assert "executionSelection" not in observation
    assert observation["evaluationContext"]["scannerStatus"] == (
        "AUTO_SELECTION_UNAVAILABLE"
    )

    status = build_auto_market_selection_status(
        active_symbol=None,
        scanner_result=observation["scannerResult"],
        observation_context=observation["evaluationContext"],
        capital_eligibility={
            "capitalSource": "PAPER_ACCOUNT",
            "capitalAuthority": "MONEY_MANAGEMENT",
            "authorityFresh": True,
            "executionEntryAllowed": True,
            "remainingPositionCapacity": 1,
        },
    )
    execution = status["executionEligibility"]
    assert execution["availability"] == "UNAVAILABLE"
    assert execution["countsAvailable"] is False
    assert execution["marketEligibleCount"] is None
    assert execution["executionEligibleCount"] is None
    assert execution["candidateListStatus"] == "UNAVAILABLE"
