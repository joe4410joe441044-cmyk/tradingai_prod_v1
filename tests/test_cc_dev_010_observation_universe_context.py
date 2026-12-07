"""CC-DEV-010 PHASE B/C/D targeted tests: observation, universe, context.

All offline: isolated observation store under ``tmp_path``, no network, no
secret material, and no execution authority anywhere.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from backend.accounts.account_context import (
    IntegratedAccountContext,
    build_integrated_account_context,
)
from backend.accounts.account_management_service import AccountManagementService
from backend.accounts.account_observation import (
    AccountObservationRecord,
    AccountObservationRefreshService,
    FileAccountObservationStore,
    OBSERVATION_SCHEMA_VERSION,
    ObservationFreshness,
)
from backend.accounts.account_universe import (
    ConfirmedInstrumentUniverseAuthority,
    UniverseCompleteness,
    UniverseInstrument,
    normalize_instrument_row,
    universe_from_instruments,
)
from backend.accounts.models import (
    AccountId,
    AccountIdentity,
    AccountLifecycleState,
    AccountType,
    ExecutionMode,
    ExecutionVenue,
    PropPhase,
    PropProgram,
)
from backend.accounts.registry_store import AccountRegistryStore, DurableAccountRegistry

FREE_TRIAL = {
    "registration_request_id": "reg-free-1",
    "account_type": "PROP",
    "execution_mode": "EXTERNAL_SIMULATION",
    "execution_venue": "HYRO_MCP",
    "prop_program": "HYROTRADER",
    "prop_phase": "FREE_TRIAL",
    "display_label": "Free Trial",
    "external_binding": {
        "venue": "HYRO_MCP",
        "environment": "DEMO",
        "status": "UNVERIFIED",
        "binding_key": "ext-ft-1",
    },
}


def make_service(tmp_path, **kwargs) -> AccountManagementService:
    registry = DurableAccountRegistry(AccountRegistryStore(tmp_path))
    return AccountManagementService(registry, **kwargs)


def observation_for(account_id, **overrides) -> AccountObservationRecord:
    values = {
        "schema_version": OBSERVATION_SCHEMA_VERSION,
        "account_id": account_id,
        "observed_at": datetime.now(timezone.utc),
        "provenance": "HYRO_OFFICIAL_WALLET_READ_OBSERVATION",
        "balance": Decimal("25000"),
        "equity": Decimal("25000"),
        "available_balance": Decimal("25000"),
        "available_margin": None,
        "margin_balance": Decimal("25000"),
        "used_margin": Decimal("0"),
        "realized_pnl": None,
        "unrealized_pnl": Decimal("0"),
        "currency": "USDT",
        "completeness": "PARTIAL",
        "source_ref": "src-anonymized",
    }
    values.update(overrides)
    return AccountObservationRecord(**values)


def identity_for(account_id: AccountId, *, phase=PropPhase.FREE_TRIAL) -> AccountIdentity:
    now = datetime.now(timezone.utc)
    return AccountIdentity(
        "tradingai-account-identity/v1",
        account_id,
        AccountType.PROP,
        ExecutionMode.EXTERNAL_SIMULATION,
        ExecutionVenue.HYRO_MCP,
        AccountLifecycleState.REGISTERED,
        1,
        now,
        now,
        PropProgram.HYROTRADER,
        phase,
    )


# --------------------------------------------------------------------------- #
# PHASE B — Observation extension + refresh pipeline
# --------------------------------------------------------------------------- #

def test_observation_extended_fields_roundtrip():
    account_id = AccountId.new()
    record = observation_for(
        account_id,
        current_loss=Decimal("-12.5"),
        daily_loss=Decimal("-3.25"),
        total_loss=None,
        position_state="FLAT",
        open_orders=0,
        conditional_orders=1,
        trading_days=2,
        challenge_progress="ACTIVE",
        rule_violations=0,
        challenge_fingerprint="abcdef0123456789",
        lifecycle="REGISTERED",
        connection="NOT_CONNECTED",
        verification="VERIFIED",
        stage="EVALUATION",
    )
    restored = AccountObservationRecord.from_dict(record.to_dict())
    assert restored.account_id == account_id
    assert restored.current_loss == Decimal("-12.5")
    assert restored.daily_loss == Decimal("-3.25")
    assert restored.total_loss is None
    assert restored.position_state == "FLAT"
    assert restored.open_orders == 0
    assert restored.conditional_orders == 1
    assert restored.trading_days == 2
    assert restored.rule_violations == 0
    assert restored.challenge_fingerprint == "abcdef0123456789"


def test_observation_missing_fields_not_zero_filled():
    record = observation_for(AccountId.new(), available_margin=None, realized_pnl=None)
    missing = set(record.missing_fields)
    assert "available_margin" in missing
    assert "realized_pnl" in missing
    # Present values must NOT appear as missing.
    assert "balance" not in missing
    assert "equity" not in missing


def test_observation_store_save_and_latest_roundtrip(tmp_path):
    store = FileAccountObservationStore(tmp_path)
    account_id = AccountId.new()
    store.save(observation_for(account_id))
    restored = store.latest(account_id)
    assert restored is not None
    assert restored.account_id == account_id
    assert restored.balance == Decimal("25000")


def test_observation_store_is_account_keyed(tmp_path):
    store = FileAccountObservationStore(tmp_path)
    first = AccountId.new()
    second = AccountId.new()
    store.save(observation_for(first))
    assert store.latest(second) is None
    assert store.latest(first) is not None


class StubSource:
    def __init__(self, records=None) -> None:
        self.records = records or {}

    def fetch(self, account_id):
        return self.records.get(account_id)


def test_refresh_service_persists_and_reports_fresh(tmp_path):
    account_id = AccountId.new()
    source = StubSource({account_id: observation_for(account_id)})
    store = FileAccountObservationStore(tmp_path)
    refresher = AccountObservationRefreshService(source, store)
    freshness, record = refresher.refresh(account_id)
    assert freshness is ObservationFreshness.FRESH
    assert record is not None
    assert store.latest(account_id) is not None


def test_refresh_service_fails_closed_when_source_has_nothing(tmp_path):
    account_id = AccountId.new()
    refresher = AccountObservationRefreshService(StubSource(), FileAccountObservationStore(tmp_path))
    freshness, record = refresher.refresh(account_id)
    assert freshness is ObservationFreshness.NO_OBSERVATION
    assert record is None


def test_refresh_service_reports_stale(tmp_path):
    account_id = AccountId.new()
    old = observation_for(account_id, observed_at=datetime.now(timezone.utc) - timedelta(seconds=2000))
    refresher = AccountObservationRefreshService(
        StubSource({account_id: old}),
        FileAccountObservationStore(tmp_path),
        clock=lambda: datetime.now(timezone.utc),
    )
    freshness, _ = refresher.refresh(account_id)
    assert freshness is ObservationFreshness.STALE


def test_refresh_service_rejects_cross_account_record(tmp_path):
    requested = AccountId.new()
    other = AccountId.new()
    source = StubSource({requested: observation_for(other)})  # wrong binding
    refresher = AccountObservationRefreshService(source, FileAccountObservationStore(tmp_path))
    with pytest.raises(ValueError):
        refresher.refresh(requested)


# --------------------------------------------------------------------------- #
# PHASE C — Universe normalization + confirmed-instrument authority
# --------------------------------------------------------------------------- #

def test_normalize_instrument_row_adopts_allowlisted_keys_only():
    row = {
        "symbol": "BTCUSDT",
        "contractType": "linear-perpetual",
        "qtyUnit": "BTC",
        "qtyStep": "0.001",
        "minQty": "0.001",
        "maxQty": "100",
        "minNotional": "10",
        "tickSize": "0.1",
        "contractMultiplier": "1",
        "maxLeverage": "20",
        "unknownSecretField": "should-not-leak",
    }
    instrument = normalize_instrument_row(row)
    assert instrument.symbol == "BTCUSDT"
    assert instrument.qty_step == "0.001"
    assert instrument.max_leverage == "20"
    assert "unknownSecretField" not in instrument.to_dict()


def test_normalize_instrument_row_rejects_non_symbol():
    with pytest.raises(ValueError):
        normalize_instrument_row({"symbol": "not a symbol"})
    with pytest.raises(ValueError):
        normalize_instrument_row({})


def test_universe_from_instruments_builds_restricted_universe():
    account_id = AccountId.new()
    instruments = (
        normalize_instrument_row({"symbol": "BTCUSDT", "qtyStep": "0.001"}),
        normalize_instrument_row({"symbol": "ETHUSDT"}),
    )
    universe = universe_from_instruments(account_id, ExecutionVenue.HYRO_MCP, instruments)
    assert universe.completeness is UniverseCompleteness.RESTRICTED_REGISTERED_UNIVERSE
    assert universe.symbols == ("BTCUSDT", "ETHUSDT")
    assert universe.has_executable_symbols is True
    assert universe.to_dict()["instruments"][0]["symbol"] == "BTCUSDT"


def test_confirmed_instrument_authority_is_account_keyed():
    first = AccountId.new()
    second = AccountId.new()
    authority = ConfirmedInstrumentUniverseAuthority({
        first: (normalize_instrument_row({"symbol": "BTCUSDT"}),),
    })
    assert authority.universe_for(first, ExecutionVenue.HYRO_MCP).symbols == ("BTCUSDT",)
    assert authority.universe_for(second, ExecutionVenue.HYRO_MCP).symbols == ()
    assert authority.universe_for(second, ExecutionVenue.HYRO_MCP).completeness is UniverseCompleteness.UNCONFIRMED_NOT_CALLED


# --------------------------------------------------------------------------- #
# PHASE D — Integrated account context threading
# --------------------------------------------------------------------------- #

def test_integrated_context_never_grants_execution_authority():
    account_id = AccountId.new()
    context = build_integrated_account_context(
        account_id, identity=identity_for(account_id), verification="UNVERIFIED",
    )
    assert context.to_dict()["executionAuthority"] is False
    assert context.to_dict()["moneyManagement"]["accountId"] == account_id.value
    assert context.to_dict()["propRules"]["accountId"] == account_id.value


def test_integrated_context_rejects_cross_account_observation():
    account_id = AccountId.new()
    other = AccountId.new()
    with pytest.raises(ValueError):
        build_integrated_account_context(
            account_id,
            identity=identity_for(account_id),
            verification="UNVERIFIED",
            observation=observation_for(other),
        )


def test_integrated_context_rejects_cross_account_universe():
    account_id = AccountId.new()
    other = AccountId.new()
    with pytest.raises(ValueError):
        build_integrated_account_context(
            account_id,
            identity=identity_for(account_id),
            verification="UNVERIFIED",
            universe=universe_from_instruments(other, ExecutionVenue.HYRO_MCP, ()),
        )


def test_service_context_end_to_end(tmp_path):
    service = make_service(tmp_path)
    account_id = service.register(FREE_TRIAL)["account_id"]
    context = service.context(account_id)
    assert context["ok"] is True
    assert context["accountId"] == account_id
    assert context["displayLabel"] == "Free Trial"
    assert context["executionAuthority"] is False
    assert context["verification"] == "UNVERIFIED"
    assert context["universe"]["completeness"] == "UNCONFIRMED_NOT_CALLED"
    # Display label is present but never used as an identity key.
    assert "displayLabel" not in context["moneyManagement"]
    assert context["moneyManagement"]["accountId"] == account_id


def test_service_context_unknown_account_returns_not_found(tmp_path):
    service = make_service(tmp_path)
    with pytest.raises(Exception) as exc:
        service.context(AccountId.new().value)
    assert exc.value.safe_code == "ACCOUNT_NOT_FOUND"
