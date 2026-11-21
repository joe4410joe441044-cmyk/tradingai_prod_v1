"""Authoritative loss-limit configuration persistence and rehydration."""
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from backend.money_management.config_persistence import (
    MoneyManagementConfigStore,
    load_or_default_money_management_config,
)
from backend.money_management.loss_application_models import (
    ApplicationLifecycleState,
    CompositionReadinessStatus,
    LifecycleOperationStatus,
)
from backend.money_management.loss_application_registration import (
    MoneyManagementApplicationRegistration,
    MoneyManagementConfigProvider,
    MoneyManagementSafeApplicationStatus,
    build_default_money_management_config,
)
from backend.money_management.loss_runtime_hook import (
    register_money_management_runtime_hook,
)
from backend.money_management.config_resolver import (
    apply_loss_limit_config_to_money_management_config,
    build_money_management_config_root,
    loss_limit_config_from_money_management_config,
)
from backend.money_management.loss_http_api import (
    MoneyManagementApiBoundaryException,
    MoneyManagementHttpBoundary,
)
from backend.money_management.loss_models import LossLimitConfig
from tests.test_money_management_api import ready_boundary


def _store(tmp_path):
    return MoneyManagementConfigStore(
        path=tmp_path / "money_management_config.json"
    )


def _boundary_with_store(store):
    boundary, app, dispatcher, lifecycle, clock = ready_boundary()
    app.state.money_management = replace(
        app.state.money_management,
        base_config_provider=MoneyManagementConfigProvider(
            load_or_default_money_management_config(store=store)
        ),
    )
    return (
        MoneyManagementHttpBoundary(
            app, dispatcher, timestamp_source=clock, config_store=store
        ),
        app,
        dispatcher,
        lifecycle,
        clock,
    )


def test_base_config_is_the_canonical_loss_limit_source():
    store_config = load_or_default_money_management_config()
    loss_limits = loss_limit_config_from_money_management_config(store_config)

    assert loss_limits == LossLimitConfig(
        daily_warning_pct=store_config.daily_loss_warning_pct,
        daily_block_pct=store_config.daily_loss_block_pct,
        weekly_warning_pct=store_config.weekly_loss_warning_pct,
        weekly_block_pct=store_config.weekly_loss_block_pct,
        monthly_warning_pct=store_config.monthly_loss_warning_pct,
        monthly_block_pct=store_config.monthly_loss_block_pct,
        maximum_drawdown_pct=store_config.maximum_drawdown_pct,
    )

    synced = apply_loss_limit_config_to_money_management_config(
        store_config,
        LossLimitConfig(
            monthly_warning_pct=Decimal("3.50"),
            monthly_block_pct=Decimal("4.50"),
            maximum_drawdown_pct=Decimal("6.00"),
        ),
    )
    assert synced.monthly_loss_warning_pct == Decimal("3.50")
    assert synced.monthly_loss_block_pct == Decimal("4.50")
    assert synced.maximum_drawdown_pct == Decimal("6.00")
    assert synced.total_exposure_pct == store_config.total_exposure_pct
    build_money_management_config_root(synced)


def test_monthly_thresholds_persist_and_rehydrate(tmp_path):
    store = _store(tmp_path)
    boundary, *_ = _boundary_with_store(store)

    result = boundary.update_configuration(
        {
            "monthlyWarningPercent": "3.50",
            "monthlyBlockPercent": "4.50",
            "maximumDrawdownPercent": "6.00",
            "expectedRevision": 1,
        }
    )

    assert result.applied
    assert result.configuration.source == "PERSISTED"
    assert result.configuration.monthly_warning_percent == Decimal("3.50")
    assert result.configuration.monthly_block_percent == Decimal("4.50")
    assert result.configuration.maximum_drawdown_percent == Decimal("6.00")

    state = store.load()
    assert state is not None
    assert state.config.monthly_loss_warning_pct == Decimal("3.50")
    assert state.config.monthly_loss_block_pct == Decimal("4.50")
    assert state.config.maximum_drawdown_pct == Decimal("6.00")

    restarted, restarted_app, restarted_dispatcher, *_ = (
        _boundary_with_store(store)
    )
    configuration = restarted.get_configuration()
    assert restarted.configuration_revision == state.config_revision
    assert configuration.source == "PERSISTED"
    assert configuration.monthly_warning_percent == Decimal("3.50")
    assert configuration.monthly_block_percent == Decimal("4.50")
    assert configuration.maximum_drawdown_percent == Decimal("6.00")
    assert restarted_dispatcher.get_configuration() == (
        loss_limit_config_from_money_management_config(
            restarted_app.state.money_management.base_config_provider.get_config()
        )
    )


def test_invalid_monthly_ordering_is_rejected_without_mutation(tmp_path):
    store = _store(tmp_path)
    boundary, app, *_ = _boundary_with_store(store)
    before = boundary.get_configuration()
    before_base = app.state.money_management.base_config_provider.get_config()

    with pytest.raises(MoneyManagementApiBoundaryException) as raised:
        boundary.update_configuration(
            {
                "monthlyWarningPercent": "4.50",
                "monthlyBlockPercent": "4.00",
                "expectedRevision": 1,
            }
        )

    assert raised.value.error.code == "CONFIGURATION_INVALID"
    assert boundary.get_configuration() == before
    assert (
        app.state.money_management.base_config_provider.get_config()
        == before_base
    )
    assert store.load() is None


def test_loss_limit_updates_preserve_unrelated_persisted_fields(tmp_path):
    store = _store(tmp_path)
    boundary, app, *_ = _boundary_with_store(store)

    boundary.update_configuration(
        {"totalExposurePercent": "25.00", "expectedRevision": 1}
    )
    boundary.update_configuration(
        {
            "monthlyWarningPercent": "3.25",
            "monthlyBlockPercent": "4.25",
            "expectedRevision": 2,
        }
    )

    state = store.load()
    assert state is not None
    assert state.config.total_exposure_pct == Decimal("25.00")
    assert state.config.monthly_loss_warning_pct == Decimal("3.25")
    assert state.config.monthly_loss_block_pct == Decimal("4.25")
    assert (
        app.state.money_management.base_config_provider.get_config()
        .monthly_loss_warning_pct
        == Decimal("3.25")
    )


NOW = datetime(2026, 11, 21, 12, tzinfo=timezone.utc)


class _RuntimeBot:
    def get_runtime_metrics_snapshot(self):
        return {}

    def set_money_management_runtime_hook(self, callback):
        return True


def test_runtime_hook_consumes_persisted_authoritative_limits():
    base = replace(
        build_default_money_management_config(),
        monthly_loss_warning_pct=Decimal("3.50"),
        monthly_loss_block_pct=Decimal("4.50"),
        maximum_drawdown_pct=Decimal("6.00"),
    )
    safe = MoneyManagementSafeApplicationStatus(
        True,
        CompositionReadinessStatus.READY,
        ApplicationLifecycleState.RUNNING,
        True,
        "RUNNING",
        True,
        False,
        False,
        2,
        3,
        None,
    )
    registration = MoneyManagementApplicationRegistration(
        CompositionReadinessStatus.READY,
        None,
        LifecycleOperationStatus.SUCCEEDED,
        None,
        safe,
        MoneyManagementConfigProvider(base),
    )
    app = SimpleNamespace(
        state=SimpleNamespace(money_management=registration)
    )
    bot = _RuntimeBot()

    registered = register_money_management_runtime_hook(
        app, lambda: bot, timestamp_source=lambda: NOW
    )

    assert registered is not None
    assert registered.hook.dispatcher.get_configuration() == (
        loss_limit_config_from_money_management_config(base)
    )
    assert (
        registered.hook.dispatcher.get_configuration().monthly_block_pct
        == Decimal("4.50")
    )
