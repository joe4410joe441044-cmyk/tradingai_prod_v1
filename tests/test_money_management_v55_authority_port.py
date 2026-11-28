"""V5.5 Authority / Provenance port regression tests.

These tests exercise the minimal production port:

* the saved authority contract is additive and backward compatible,
* a legacy envelope is read as LEGACY_UNKNOWN and never guessed active,
* per-rule switches persist without inventing defaults,
* EFFECTIVE / EXECUTED stay UNKNOWN while the established runtime does not
  consume the per-rule authority,
* no existing execution policy field is altered by an authority save.
"""

import json

import pytest

from backend.money_management.authority import (
    MoneyManagementAuthoritySource,
    rule_evaluation_states,
)
from backend.money_management.authority_provenance import (
    build_authority_provenance,
)
from backend.money_management.config_persistence import (
    MoneyManagementConfigStore,
    build_envelope,
    parse_envelope,
)
from backend.money_management.loss_application_registration import (
    build_default_money_management_config,
)
from backend.money_management.loss_http_api import (
    MoneyManagementApiBoundaryException,
)
from tests.test_money_management_small_account_persistence import (
    _boundary_with_store,
    _store,
)

UPDATED_AT = "2026-10-16T19:33:45.286865Z"


def _legacy_envelope(revision=3):
    return {
        "schemaVersion": 1,
        "configRevision": revision,
        "updatedAt": UPDATED_AT,
        "config": build_default_money_management_config().to_dict(),
    }


def _write_legacy(store):
    store.path.write_text(json.dumps(_legacy_envelope()), encoding="utf-8")


def test_legacy_envelope_is_read_as_legacy_unknown_without_authority():
    state = parse_envelope(_legacy_envelope())
    assert state.authority is None


def test_envelope_authority_round_trips_additively_without_schema_bump():
    from backend.money_management.authority import build_authority

    authority = build_authority(
        global_enabled=True,
        rules={"dailyLoss": True},
        source=MoneyManagementAuthoritySource.PERSISTED,
    )
    config = build_default_money_management_config()
    envelope = build_envelope(
        config, 7, _parse_time(), authority=authority
    )
    # Additive authority must not require a schema version the old backend
    # rejects; the old reader still accepts schemaVersion 1.
    assert envelope["schemaVersion"] == 1
    state = parse_envelope(envelope)
    assert state.authority is not None
    assert state.authority.explicit is True
    assert state.authority.global_enabled is True
    assert state.authority.rule_saved_enabled("dailyLoss") is True


def _parse_time():
    from datetime import datetime, timezone

    return datetime(2026, 11, 28, 12, tzinfo=timezone.utc)


def test_legacy_authority_never_claims_active_rules():
    store = _store2()
    _write_legacy(store)
    boundary, app, dispatcher, lifecycle, clock = _boundary_with_store(store)
    configuration = boundary.get_configuration().to_dict()
    authority = configuration["authority"]
    assert authority["explicit"] is False
    assert authority["needsReconfirmation"] is True
    assert authority["source"] == "LEGACY_UNKNOWN"
    assert all(value is False for value in authority["rules"].values())

    status = boundary.get_status().to_dict()
    provenance = status["provenance"]
    assert provenance["savedExplicit"] is False
    assert provenance["savedAuthorityState"] == "UNKNOWN"
    assert provenance["effectiveGlobalEnabled"] is None
    assert provenance["effectiveRevision"] is None
    assert provenance["executionAuthority"] == "UNKNOWN"
    assert set(provenance["effectiveRuleStates"].values()) == {"UNKNOWN"}


def test_legacy_envelope_does_not_change_runtime_enabled_policy():
    # Baseline: no store, runtime derives enabled from the registration.
    baseline, _, _, _, _ = _boundary_with_store(_store2())
    baseline_enabled = baseline.get_status().to_dict()["enabled"]

    store = _store2()
    _write_legacy(store)
    boundary, *_ = _boundary_with_store(store)
    payload = boundary.get_status().to_dict()
    assert payload["enabled"] == baseline_enabled
    # Without an explicit authority the runtime must not be silently disabled.
    assert payload["enabled"] is True


def test_rules_put_persists_without_touching_thresholds():
    store = _store2()
    boundary, *_ = _boundary_with_store(store)
    before = boundary.get_configuration().to_dict()
    revision = before["revision"]
    daily_block_before = before["dailyBlockPercent"]

    result = boundary.update_configuration(
        {
            "enabled": True,
            "rules": {"dailyLoss": True},
            "expectedRevision": revision,
        }
    ).to_dict()
    assert result["applied"] is True
    after = result["configuration"]
    assert after["authority"]["explicit"] is True
    assert after["authority"]["globalEnabled"] is True
    assert after["authority"]["needsReconfirmation"] is False
    assert after["authority"]["rules"]["dailyLoss"] is True
    assert after["authority"]["rules"]["weeklyLoss"] is False
    # No implicit default thresholds and no unrelated numeric change.
    assert after["dailyBlockPercent"] == daily_block_before

    raw = json.loads(store.path.read_text(encoding="utf-8"))
    assert raw["authority"]["rules"]["dailyLoss"] is True
    assert raw["authority"]["rules"]["weeklyLoss"] is False

    reloaded, *_ = _boundary_with_store(store)
    persisted = reloaded.get_configuration().to_dict()["authority"]
    assert persisted["explicit"] is True
    assert persisted["rules"]["dailyLoss"] is True

    status = reloaded.get_status().to_dict()
    provenance = status["provenance"]
    assert provenance["savedExplicit"] is True
    assert provenance["savedAuthorityState"] == "EXPLICIT_ON"
    # The runtime has not been wired to consume per-rule authority, so the
    # effective / executed layers must never be promoted from SAVED.
    assert provenance["effectiveGlobalEnabled"] is None
    assert provenance["effectiveRevision"] is None
    assert provenance["executionAuthority"] == "UNKNOWN"
    assert set(provenance["effectiveRuleStates"].values()) == {"UNKNOWN"}


def test_threshold_only_update_does_not_create_explicit_authority():
    store = _store2()
    _write_legacy(store)
    boundary, *_ = _boundary_with_store(store)
    revision = boundary.get_configuration().to_dict()["revision"]
    boundary.update_configuration(
        {"dailyBlockPercent": "2.50", "expectedRevision": revision}
    )
    authority = boundary.get_configuration().to_dict()["authority"]
    assert authority["explicit"] is False
    assert authority["source"] == "LEGACY_UNKNOWN"


def test_unknown_rule_key_is_rejected():
    store = _store2()
    boundary, *_ = _boundary_with_store(store)
    revision = boundary.get_configuration().to_dict()["revision"]
    with pytest.raises(MoneyManagementApiBoundaryException) as error:
        boundary.update_configuration(
            {
                "enabled": True,
                "rules": {"notARule": True},
                "expectedRevision": revision,
            }
        )
    assert error.value.error.status_code == 422
    assert error.value.error.code == "CONFIGURATION_INVALID"


def test_rules_require_strict_boolean():
    store = _store2()
    boundary, *_ = _boundary_with_store(store)
    revision = boundary.get_configuration().to_dict()["revision"]
    with pytest.raises(MoneyManagementApiBoundaryException):
        boundary.update_configuration(
            {
                "enabled": True,
                "rules": {"dailyLoss": 1},
                "expectedRevision": revision,
            }
        )


def test_revision_conflict_preserved_for_rules_update():
    store = _store2()
    boundary, *_ = _boundary_with_store(store)
    revision = boundary.get_configuration().to_dict()["revision"]
    with pytest.raises(MoneyManagementApiBoundaryException) as error:
        boundary.update_configuration(
            {
                "enabled": True,
                "rules": {"dailyLoss": True},
                "expectedRevision": revision + 100,
            }
        )
    assert error.value.error.status_code == 409


def test_global_off_individual_rules_are_not_active():
    from backend.money_management.authority import build_authority

    authority = build_authority(
        global_enabled=False,
        rules={"dailyLoss": True, "weeklyLoss": True},
    )
    states = rule_evaluation_states(authority)
    assert states["dailyLoss"] == "DISABLED"
    assert states["weeklyLoss"] == "DISABLED"


def test_provenance_unknown_when_runtime_unavailable():
    from backend.money_management.authority import build_authority

    authority = build_authority(global_enabled=True, rules={"dailyLoss": True})
    provenance = build_authority_provenance(
        authority=authority,
        saved_revision=2,
        saved_source="PERSISTED",
        saved_updated_at=_parse_time(),
        runtime_mode="PAPER",
        runtime_available=False,
    )
    assert provenance["savedExplicit"] is True
    assert provenance["runtimeAvailable"] is False
    assert provenance["effectiveRevision"] is None
    assert provenance["executionAuthority"] == "UNKNOWN"
    assert set(provenance["effectiveRuleStates"].values()) == {"UNKNOWN"}


def test_configuration_response_keeps_legacy_fields():
    store = _store2()
    boundary, *_ = _boundary_with_store(store)
    payload = boundary.get_configuration().to_dict()
    for field in (
        "available",
        "enabled",
        "dailyWarningPercent",
        "dailyBlockPercent",
        "weeklyWarningPercent",
        "weeklyBlockPercent",
        "monthlyWarningPercent",
        "monthlyBlockPercent",
        "maximumDrawdownPercent",
        "totalExposurePercent",
        "riskPerTradePercent",
        "maximumPositionNotional",
        "singleSymbolExposurePercent",
        "maximumLeverage",
        "compoundingEnabled",
        "revision",
        "source",
        "updatedAt",
    ):
        assert field in payload, field
    assert "authority" in payload


def _store2():
    import tempfile
    from pathlib import Path

    directory = Path(tempfile.mkdtemp(prefix="mm-v55-authority-"))
    return MoneyManagementConfigStore(
        path=directory / "money_management_config.json"
    )
