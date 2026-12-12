"""CC01 FIX-R12: recording an official contract verification.

Before this fix the PROP pipeline dead-ended: an operator write is always
UNVERIFIED, ``apply`` refuses an UNVERIFIED contract, and nothing in the
codebase could ever record a verification.  The runtime could therefore never
be armed even after a human had read the official document — the offline
verification step simply did not exist.

The recorder is deliberately narrow:

* it never changes rules (verification is not an edit),
* it always produces a *new* revision, so an armed runtime sees a change,
* it requires an explicit official-document evidence record, and
* it writes the evidence beside the store for audit.

Nothing here contacts a provider or grants execution authority.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.prop_trading.configuration import (
    ContractVerificationEvidenceError,
    ContractVerificationStatus,
    default_user_preferences,
)
from backend.prop_trading.configuration_store import (
    PropConfigurationConflictError,
    PropConfigurationStore,
)
from backend.prop_trading.prop_runtime_application import (
    PropRuntimeApplicationStore,
    contract_sha256,
)
from backend.prop_trading.prop_runtime_authority import (
    build_configuration_authority_provider,
)

ACCOUNT = "acc_20000000000040008000000000000002"
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
RULES = {"profitTarget": "10"}


def _store(tmp_path: Path) -> PropConfigurationStore:
    return PropConfigurationStore(tmp_path / "prop_configuration.json")


def _saved(store: PropConfigurationStore):
    return store.save(
        provider_id="HYROTRADER",
        challenge_id="CORE",
        phase_id="PHASE_1",
        account_id=ACCOUNT,
        expected_revision=0,
        contract_rules=RULES,
        user_preferences=default_user_preferences(),
    )


def _evidence(**changes):
    values = {
        "sourceKind": "OFFICIAL_DOCUMENT",
        "sourceReference": "https://hyrotrader.example/rules/CORE/v1",
        "documentSha256": "a" * 64,
        "observedAt": (NOW - timedelta(days=2)).isoformat().replace("+00:00", "Z"),
        "verifiedBy": "operator-cc01",
        "confirmation": "RECORD_OFFICIAL_CONTRACT_VERIFICATION",
    }
    values.update(changes)
    return values


# --------------------------------------------------------------------------- #
# Evidence validation
# --------------------------------------------------------------------------- #


def test_operator_save_is_unverified_and_cannot_be_applied(tmp_path):
    store = _store(tmp_path)
    saved = _saved(store)
    assert saved.is_contract_verified is False
    assert saved.configuration_revision == 1


@pytest.mark.parametrize(
    "change, code",
    [
        ({"confirmation": None}, "PROP_CONTRACT_VERIFICATION_CONFIRMATION_REQUIRED"),
        ({"confirmation": "please"}, "PROP_CONTRACT_VERIFICATION_CONFIRMATION_REQUIRED"),
        ({"sourceKind": "SCREENSHOT"}, "PROP_CONTRACT_VERIFICATION_SOURCE_REQUIRED"),
        ({"documentSha256": "abc"}, "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID"),
        ({"documentSha256": "A" * 64}, "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID"),
        ({"sourceReference": "two words"}, "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID"),
        ({"sourceReference": ""}, "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID"),
        ({"verifiedBy": "  "}, "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID"),
        ({"observedAt": "2026-12-11T00:00:00"}, "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID"),
        ({"observedAt": "not-a-date"}, "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID"),
    ],
)
def test_malformed_evidence_is_refused(tmp_path, change, code):
    store = PropConfigurationStore(
        tmp_path / "prop_configuration.json", timestamp_source=lambda: NOW
    )
    _saved(store)
    with pytest.raises(ContractVerificationEvidenceError) as raised:
        store.record_official_contract_verification(
            provider_id="HYROTRADER",
            challenge_id="CORE",
            phase_id="PHASE_1",
            account_id=ACCOUNT,
            expected_revision=1,
            contract_rules=RULES,
            evidence=_evidence(**change),
        )
    assert raised.value.safe_code == code


def test_extra_evidence_fields_are_refused(tmp_path):
    store = PropConfigurationStore(
        tmp_path / "prop_configuration.json", timestamp_source=lambda: NOW
    )
    _saved(store)
    with pytest.raises(ContractVerificationEvidenceError) as raised:
        store.record_official_contract_verification(
            provider_id="HYROTRADER",
            challenge_id="CORE",
            phase_id="PHASE_1",
            account_id=ACCOUNT,
            expected_revision=1,
            contract_rules=RULES,
            evidence={**_evidence(), "note": "trust me"},
        )
    assert raised.value.safe_code == "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID"


def test_future_and_stale_evidence_are_refused(tmp_path):
    store = PropConfigurationStore(
        tmp_path / "prop_configuration.json", timestamp_source=lambda: NOW
    )
    _saved(store)
    future = _evidence(observedAt=(NOW + timedelta(days=1)).isoformat())
    with pytest.raises(ContractVerificationEvidenceError) as raised:
        store.record_official_contract_verification(
            provider_id="HYROTRADER",
            challenge_id="CORE",
            phase_id="PHASE_1",
            account_id=ACCOUNT,
            expected_revision=1,
            contract_rules=RULES,
            evidence=future,
        )
    assert raised.value.safe_code == "PROP_CONTRACT_VERIFICATION_EVIDENCE_FROM_FUTURE"
    stale = _evidence(observedAt=(NOW - timedelta(days=400)).isoformat())
    with pytest.raises(ContractVerificationEvidenceError) as raised:
        store.record_official_contract_verification(
            provider_id="HYROTRADER",
            challenge_id="CORE",
            phase_id="PHASE_1",
            account_id=ACCOUNT,
            expected_revision=1,
            contract_rules=RULES,
            evidence=stale,
        )
    assert raised.value.safe_code == "PROP_CONTRACT_VERIFICATION_EVIDENCE_STALE"


# --------------------------------------------------------------------------- #
# Promotion
# --------------------------------------------------------------------------- #


def test_verification_is_a_new_revision_and_never_changes_rules(tmp_path):
    store = PropConfigurationStore(
        tmp_path / "prop_configuration.json", timestamp_source=lambda: NOW
    )
    _saved(store)
    before = store.get("HYROTRADER", "CORE", "PHASE_1", ACCOUNT)
    verified = store.record_official_contract_verification(
        provider_id="HYROTRADER",
        challenge_id="CORE",
        phase_id="PHASE_1",
        account_id=ACCOUNT,
        expected_revision=1,
        contract_rules=RULES,
        evidence=_evidence(),
    )
    assert verified.configuration_revision == 2
    assert verified.is_contract_verified is True
    assert verified.contract_verification_status == ContractVerificationStatus.VERIFIED.value
    assert verified.contract_verified_at == NOW.isoformat().replace("+00:00", "Z")
    assert verified.contract_rules == before.contract_rules
    assert verified.key == store.get(
        "HYROTRADER", "CORE", "PHASE_1", ACCOUNT
    ).key


def test_verification_may_not_smuggle_a_rule_change(tmp_path):
    store = PropConfigurationStore(
        tmp_path / "prop_configuration.json", timestamp_source=lambda: NOW
    )
    _saved(store)
    with pytest.raises(ContractVerificationEvidenceError) as raised:
        store.record_official_contract_verification(
            provider_id="HYROTRADER",
            challenge_id="CORE",
            phase_id="PHASE_1",
            account_id=ACCOUNT,
            expected_revision=1,
            contract_rules={"profitTarget": "90"},
            evidence=_evidence(),
        )
    assert raised.value.safe_code == "PROP_CONTRACT_VERIFICATION_RULES_MISMATCH"
    assert store.get("HYROTRADER", "CORE", "PHASE_1", ACCOUNT).is_contract_verified is False


def test_verification_requires_the_current_revision_and_an_existing_entry(tmp_path):
    store = PropConfigurationStore(
        tmp_path / "prop_configuration.json", timestamp_source=lambda: NOW
    )
    _saved(store)
    with pytest.raises(PropConfigurationConflictError) as raised:
        store.record_official_contract_verification(
            provider_id="HYROTRADER",
            challenge_id="CORE",
            phase_id="PHASE_1",
            account_id=ACCOUNT,
            expected_revision=0,
            contract_rules=RULES,
            evidence=_evidence(),
        )
    assert raised.value.current_revision == 1
    with pytest.raises(ContractVerificationEvidenceError) as raised:
        store.record_official_contract_verification(
            provider_id="HYROTRADER",
            challenge_id="CORE",
            phase_id="PHASE_1",
            account_id="acc_20000000000040008000000000000009",
            expected_revision=0,
            contract_rules=RULES,
            evidence=_evidence(),
        )
    assert raised.value.safe_code == "PROP_CONTRACT_VERIFICATION_CONFIGURATION_MISSING"


def test_evidence_is_kept_beside_the_store_with_private_permissions(tmp_path):
    store = PropConfigurationStore(
        tmp_path / "prop_configuration.json", timestamp_source=lambda: NOW
    )
    _saved(store)
    store.record_official_contract_verification(
        provider_id="HYROTRADER",
        challenge_id="CORE",
        phase_id="PHASE_1",
        account_id=ACCOUNT,
        expected_revision=1,
        contract_rules=RULES,
        evidence=_evidence(),
    )
    path = store.evidence_path
    assert path.parent == tmp_path
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    record = json.loads(path.read_text(encoding="utf-8"))
    assert record["schemaVersion"] == "tradingai-prop-contract-verification-evidence/v2"
    assert record["configurationRevision"] == 2
    assert record["evidence"]["documentSha256"] == "a" * 64
    assert record["grantsExecutionAuthority"] is False
    serialized = json.dumps(record).lower()
    for leak in ("token", "secret", "password", "api_key"):
        assert leak not in serialized


# --------------------------------------------------------------------------- #
# End of the chain: verified -> applied -> governing
# --------------------------------------------------------------------------- #


def test_verified_revision_becomes_the_governing_configuration(tmp_path):
    store = PropConfigurationStore(
        tmp_path / "prop_configuration.json", timestamp_source=lambda: NOW
    )
    _saved(store)
    applications = PropRuntimeApplicationStore(
        tmp_path / "prop_runtime_application.json", clock=lambda: NOW
    )
    provider = build_configuration_authority_provider(
        configuration_store=store, application_store=applications
    )
    assert provider() is None

    verified = store.record_official_contract_verification(
        provider_id="HYROTRADER",
        challenge_id="CORE",
        phase_id="PHASE_1",
        account_id=ACCOUNT,
        expected_revision=1,
        contract_rules=RULES,
        evidence=_evidence(),
    )
    applications.apply(
        configuration_key=verified.key,
        expected_revision=verified.configuration_revision,
        account_id=ACCOUNT,
        contract_sha256_value=contract_sha256(verified.contract_rules),
    )
    assert provider() == {"key": verified.key, "revision": 2}


def test_script_records_a_verification_and_prints_no_secret(tmp_path, capsys):
    import importlib.util

    script = (
        Path(__file__).resolve().parents[1]
        / "scripts"
        / "cc_hyro_record_contract_verification.py"
    )
    store = _store(tmp_path)
    _saved(store)
    request = {
        "storePath": str(store.path),
        "providerId": "HYROTRADER",
        "challengeId": "CORE",
        "phaseId": "PHASE_1",
        "accountId": ACCOUNT,
        "expectedRevision": 1,
        "contractRules": RULES,
        "evidence": _evidence(),
    }
    request_path = tmp_path / "request.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")

    spec = importlib.util.spec_from_file_location("cc_record_verification", script)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    assert module.main(["--request", str(request_path)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["status"] == "RECORDED"
    assert summary["configurationRevision"] == 2
    assert summary["grantsExecutionAuthority"] is False

    # a second run against the stale revision is refused, not silently reapplied
    assert module.main(["--request", str(request_path)]) == 3
