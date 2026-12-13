"""L-1: several accounts may each hold an applied contract.

The runtime governs *one* account at a time.  Uniqueness is therefore required
per account, not across the whole store: an operator who selects account A must
not be refused because account B still has an applied contract of its own.
Ambiguity *within* one account still fails closed.
"""

import pytest

from types import SimpleNamespace

from backend.prop_trading.prop_runtime_authority import (
    build_configuration_authority_provider,
    resolve_governing_configuration,
)

ACCOUNT_A = "acc_" + "a" * 32
ACCOUNT_B = "acc_" + "b" * 32
UNLINKED = "UNLINKED"


def _key(account, challenge="CORE", phase="PHASE_1"):
    return f"HYROTRADER|{challenge}|{phase}|{account}"


def _configuration(account, revision=3, verified=True):
    """A stand-in with exactly the attributes the resolver reads.

    The resolver only needs the account a document names, its saved revision and
    whether its contract is verified; constructing the full dataclass would test
    the dataclass, not the selection rule.
    """

    return SimpleNamespace(
        account_id=account,
        configuration_revision=revision,
        is_contract_verified=verified,
    )


def _applied(revision, state="APPLIED"):
    return {"state": state, "appliedRevision": revision}


class TestTwoAccountsDoNotBlockEachOther:
    def test_both_accounts_applied_is_ambiguous_only_without_a_scope(self):
        configurations = {
            _key(ACCOUNT_A): _configuration(ACCOUNT_A),
            _key(ACCOUNT_B): _configuration(ACCOUNT_B),
        }
        applied = {_key(ACCOUNT_A): _applied(3), _key(ACCOUNT_B): _applied(3)}

        # The whole-store question still answers "cannot tell".
        assert resolve_governing_configuration(configurations, applied) is None

        # Scoped to one account each answer is unambiguous and correct.
        selected = resolve_governing_configuration(configurations, applied, ACCOUNT_A)
        assert selected == {"key": _key(ACCOUNT_A), "revision": 3}
        other = resolve_governing_configuration(configurations, applied, ACCOUNT_B)
        assert other == {"key": _key(ACCOUNT_B), "revision": 3}

    def test_a_scope_that_names_no_applied_contract_answers_none(self):
        configurations = {_key(ACCOUNT_A): _configuration(ACCOUNT_A)}
        applied = {_key(ACCOUNT_A): _applied(3)}

        assert resolve_governing_configuration(
            configurations, applied, ACCOUNT_B
        ) is None

    def test_two_contracts_for_the_same_account_stay_ambiguous(self):
        # Same account, two challenges: the account has no single contract.
        configurations = {
            _key(ACCOUNT_A, challenge="CORE"): _configuration(ACCOUNT_A),
            _key(ACCOUNT_A, challenge="ONE_STEP"): _configuration(ACCOUNT_A),
        }
        applied = {
            _key(ACCOUNT_A, challenge="CORE"): _applied(3),
            _key(ACCOUNT_A, challenge="ONE_STEP"): _applied(3),
        }

        assert resolve_governing_configuration(
            configurations, applied, ACCOUNT_A
        ) is None

    def test_a_legacy_unlinked_record_still_never_governs(self):
        configurations = {
            _key(ACCOUNT_A): _configuration(ACCOUNT_A),
            _key(UNLINKED): _configuration(UNLINKED),
        }
        applied = {_key(ACCOUNT_A): _applied(3), _key(UNLINKED): _applied(3)}

        assert resolve_governing_configuration(
            configurations, applied, ACCOUNT_A
        ) == {"key": _key(ACCOUNT_A), "revision": 3}
        # And it cannot be asked for by name either.
        assert resolve_governing_configuration(
            configurations, applied, UNLINKED
        ) is None


class _Store:
    def __init__(self, configurations):
        self._snapshot = type("Snapshot", (), {"configurations": configurations})()

    def load(self):
        return self._snapshot


class _Applications:
    def __init__(self, records):
        self._records = records

    def get(self, key):
        return self._records.get(key)


class _Binding:
    def __init__(self, account_id):
        self.bound = account_id is not None
        self.binding = (
            None
            if account_id is None
            else type("Binding", (), {"account_id": account_id})()
        )

    def read(self):
        return self


def _stores(accounts):
    configurations = {_key(a): _configuration(a) for a in accounts}
    applied = {_key(a): _applied(3) for a in accounts}
    return _Store(configurations), _Applications(applied)


class TestWiredProviderIsAccountScoped:
    def test_the_shipped_provider_answers_per_account(self):
        configuration_store, application_store = _stores([ACCOUNT_A, ACCOUNT_B])
        provider = build_configuration_authority_provider(
            configuration_store=configuration_store,
            application_store=application_store,
        )

        # Unscoped (no execution binding wired) remains fail-closed on
        # cross-account ambiguity.
        assert provider() is None
        assert provider(ACCOUNT_A) == {"key": _key(ACCOUNT_A), "revision": 3}
        assert provider(ACCOUNT_B) == {"key": _key(ACCOUNT_B), "revision": 3}

    def test_the_armed_account_is_answered_without_a_scope_argument(self):
        """The MANUAL gate calls provider() and must get the armed account."""

        configuration_store, application_store = _stores([ACCOUNT_A, ACCOUNT_B])
        provider = build_configuration_authority_provider(
            configuration_store=configuration_store,
            application_store=application_store,
            execution_binding_store=_Binding(ACCOUNT_A),
        )

        # Two accounts hold applied contracts, and the answer is still the
        # armed account's contract -- so a request claiming B's key compares
        # against A's key and is denied as a mismatch.
        assert provider() == {"key": _key(ACCOUNT_A), "revision": 3}

    def test_an_unbound_execution_binding_answers_none(self):
        configuration_store, application_store = _stores([ACCOUNT_A])
        provider = build_configuration_authority_provider(
            configuration_store=configuration_store,
            application_store=application_store,
            execution_binding_store=_Binding(None),
        )

        assert provider() is None

    def test_an_unreadable_execution_binding_answers_none(self):
        configuration_store, application_store = _stores([ACCOUNT_A])

        class Broken:
            def read(self):
                raise RuntimeError("unreadable")

        provider = build_configuration_authority_provider(
            configuration_store=configuration_store,
            application_store=application_store,
            execution_binding_store=Broken(),
        )

        assert provider() is None

    def test_an_unreadable_store_still_answers_none(self):
        class Broken:
            def load(self):
                raise RuntimeError("unreadable")

        provider = build_configuration_authority_provider(
            configuration_store=Broken(), application_store=_Applications({})
        )
        assert provider(ACCOUNT_A) is None


class _RecordingProvider:
    """A provider that records how it was asked."""

    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def __call__(self, account_id=None):
        self.calls.append(account_id)
        return self.answer


class TestBindingReadPassesTheScope:
    def test_an_account_scoped_provider_is_asked_for_the_account(self):
        pytest.importorskip(
            "backend.prop_trading.hyro_automation_service",
            reason="Hyro execution authority is excluded from this release (DC-PRES)",
        )
        from backend.prop_trading.hyro_automation_service import (
            read_configuration_binding,
        )

        provider = _RecordingProvider(
            {"key": _key(ACCOUNT_A), "revision": 3}
        )
        binding, status = read_configuration_binding(provider, ACCOUNT_A)

        assert status == "BOUND"
        assert binding == {"key": _key(ACCOUNT_A), "revision": 3}
        assert provider.calls == [ACCOUNT_A]

    def test_a_zero_argument_provider_keeps_working_unchanged(self):
        pytest.importorskip(
            "backend.prop_trading.hyro_automation_service",
            reason="Hyro execution authority is excluded from this release (DC-PRES)",
        )
        from backend.prop_trading.hyro_automation_service import (
            read_configuration_binding,
        )

        calls = []

        def provider():
            calls.append(True)
            return {"key": _key(ACCOUNT_A), "revision": 3}

        binding, status = read_configuration_binding(provider, ACCOUNT_A)

        assert status == "BOUND"
        assert binding == {"key": _key(ACCOUNT_A), "revision": 3}
        assert calls == [True]

    def test_a_provider_that_raises_is_unavailable_not_reasked(self):
        pytest.importorskip(
            "backend.prop_trading.hyro_automation_service",
            reason="Hyro execution authority is excluded from this release (DC-PRES)",
        )
        from backend.prop_trading.hyro_automation_service import (
            read_configuration_binding,
        )

        calls = []

        def provider(account_id=None):
            calls.append(account_id)
            raise TypeError("internal failure")

        binding, status = read_configuration_binding(provider, ACCOUNT_A)

        assert binding is None
        assert status == "UNAVAILABLE"
        # Exactly one attempt: the TypeError is the answer, not a signal to
        # fall back to the global question.
        assert calls == [ACCOUNT_A]


class TestManualGateDoesNotTrustTheRequestAccount:
    """Audit F1: the MANUAL gate must compare against the *armed* account.

    Scoping the lookup by the account the request names would let a request
    claim another account's contract and be validated against it, which is a
    regression of the previous fail-closed behaviour.
    """

    @staticmethod
    def _engine():
        return SimpleNamespace(mode="paper", external_execution_venue="HYRO_MCP")

    def _manager(self):
        from backend.bot_manager.bot_manager import BotManager

        configuration_store, application_store = _stores([ACCOUNT_A, ACCOUNT_B])
        manager = BotManager()
        manager.set_configuration_authority_provider(
            build_configuration_authority_provider(
                configuration_store=configuration_store,
                application_store=application_store,
                execution_binding_store=_Binding(ACCOUNT_A),
            )
        )
        return manager

    def test_the_armed_accounts_contract_is_accepted(self):
        result = self._manager()._manual_trade_configuration_block(
            self._engine(),
            {
                "expectedConfigurationKey": _key(ACCOUNT_A),
                "expectedConfigurationRevision": 3,
            },
        )
        assert result is None

    def test_a_claim_for_another_accounts_contract_is_denied(self):
        result = self._manager()._manual_trade_configuration_block(
            self._engine(),
            {
                "expectedConfigurationKey": _key(ACCOUNT_B),
                "expectedConfigurationRevision": 3,
            },
        )
        assert result is not None
        assert result["reason"] == "CONFIGURATION_CONTEXT_MISMATCH"
        assert result["currentConfigurationKey"] == _key(ACCOUNT_A)
