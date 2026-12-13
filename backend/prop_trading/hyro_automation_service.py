"""Process-local lifecycle for the bounded Hyro MCP automation adapter."""

from __future__ import annotations

from datetime import datetime, timezone
from inspect import Parameter, signature
from pathlib import Path
from threading import RLock
from typing import Any, Callable
from uuid import uuid4

from backend.accounts.models import (
    ACCOUNT_IDENTITY_SCHEMA_VERSION,
    AccountId,
    AccountIdentity,
    AccountLifecycleState,
    AccountType,
    ExecutionMode,
    ExecutionVenue,
    PropPhase,
    PropProgram,
)
from backend.execution.adapter_contracts import AdapterCapabilities, AdapterErrorCode
from backend.execution.hyro_mcp_trading_adapter import (
    HyroMcpTradingAdapter,
    HyroOrderResult,
    HyroOrderState,
    HyroRuntimeState,
    HyroStrategyOrder,
    HyroTradingConfig,
    HyroTradingError,
)
from backend.prop_trading.configuration import UNLINKED_ACCOUNT_ID
from backend.prop_trading.hyro_state_paths import (
    hyro_state_root,
    hyro_state_root_is_configured,
)
from backend.prop_trading.hyro_execution_journal import HyroExecutionJournal
from backend.prop_trading.execution_account_binding import (
    BindingSnapshot,
    BindingState,
    ExecutionAccountBindingStore,
    resolve_store as resolve_binding_store,
    unconfigured_snapshot,
)
from backend.prop_trading.hyro_runtime_coordination import (
    HyroRuntimeLeaseStore,
    RuntimeLeaseError,
    RuntimeLeaseSnapshot,
    RuntimeLeaseState,
    coordination_lock,
    resolve_lease_store,
)


HYRO_AUTOMATION_ACCOUNT_ID = "acc_20000000000040008000000000000002"
# Durable pre-send journal directory shared with the bounded trial runner and
# the coordinator.  The API /start ingress must fail closed on an unresolved
# prior execution just like the coordinator does.  The location is resolved
# through the shared Hyro state root so a release switch cannot reset it.
#
# ``None`` means "resolve from the environment at call time".  Resolving once
# at import time would freeze whatever ``TRADINGAI_HYRO_STATE_DIR`` happened to
# be during import, so a later configuration change (or a test that sets it)
# would scan the wrong directory for an unresolved prior execution.
_HYRO_JOURNAL_DIR = None


def _trial_journal_dir():
    """Directory scanned for prior bounded-trial markers, resolved per call."""

    override = _HYRO_JOURNAL_DIR
    return override if override is not None else hyro_state_root()


# Block codes produced by the PROP configuration binding (FIX-R11).  They are a
# different axis from the execution-account divergence: the account may be
# perfectly well bound while the configuration the route captured is no longer
# the one in force.
_CONFIGURATION_BLOCKS = frozenset(
    {
        "HYRO_ENTRY_CONFIGURATION_UNAVAILABLE",
        "HYRO_ENTRY_CONFIGURATION_CHANGED",
        "HYRO_ENTRY_CONFIGURATION_REVISION_CHANGED",
    }
)


def _provider_accepts_scope(provider: Callable[..., Any]) -> bool:
    """Whether ``provider`` can be asked for one account.

    Decided from the signature, not by catching ``TypeError``: a provider that
    raises ``TypeError`` internally must surface as ``UNAVAILABLE`` rather than
    be silently re-asked the global question.
    """

    try:
        parameters = signature(provider).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(
        parameter.kind
        in (
            Parameter.POSITIONAL_ONLY,
            Parameter.POSITIONAL_OR_KEYWORD,
            Parameter.VAR_POSITIONAL,
        )
        for parameter in parameters
    )


def read_configuration_binding(
    provider: Callable[..., dict[str, Any] | None] | None,
    account_id: object = None,
) -> tuple[dict[str, Any] | None, str]:
    """Resolve the governing configuration for one account, or say why none.

    Returns ``({"key", "revision"}, "BOUND")`` only for a complete answer.  A
    missing provider is ``NOT_CONFIGURED`` (a composition that never wired the
    authority); a provider that answers ``None``, raises, or returns a malformed
    record is ``UNAVAILABLE``, which is a *blocking* state — never "no
    configuration needed".

    ``account_id`` scopes the question to one formally bound account when the
    provider can answer per account.  A provider that only accepts no arguments
    is asked the global question, which keeps every existing wiring and test
    working unchanged.
    """

    if provider is None:
        return None, "NOT_CONFIGURED"
    try:
        current = (
            provider(account_id)
            if account_id is not None and _provider_accepts_scope(provider)
            else provider()
        )
    except Exception:
        return None, "UNAVAILABLE"
    if not isinstance(current, dict):
        return None, "UNAVAILABLE"
    key = current.get("key")
    revision = current.get("revision")
    if not isinstance(key, str) or not key.strip():
        return None, "UNAVAILABLE"
    if type(revision) is not int or revision < 1:
        return None, "UNAVAILABLE"
    return {"key": key.strip(), "revision": revision}, "BOUND"


def configuration_key_account(key: str) -> str | None:
    """The account segment of a ``provider|challenge|phase|account`` key."""

    if not isinstance(key, str) or "|" not in key:
        return None
    account = key.rsplit("|", 1)[-1].strip()
    return account or None


class HyroAutomationService:
    """Shared BOT/MANUAL execution boundary without a browser order method."""

    def __init__(
        self,
        *,
        adapter: HyroMcpTradingAdapter | None = None,
        config: HyroTradingConfig | None = None,
        capabilities: AdapterCapabilities | None = None,
        journal: HyroExecutionJournal | None = None,
        binding_store: ExecutionAccountBindingStore | None = None,
        lease_store: HyroRuntimeLeaseStore | None = None,
        configuration_authority: Callable[[], dict[str, Any] | None] | None = None,
    ) -> None:
        self._config = config or HyroTradingConfig.from_environment()
        self._adapter = adapter or HyroMcpTradingAdapter(config=self._config)
        self._lock = RLock()
        # The execution account is an *explicit* durable choice.  When a
        # durable Hyro root is configured the choice is mandatory: an
        # unbound route refuses to start instead of silently executing
        # against a constant identifier.
        self._binding_store = (
            binding_store if binding_store is not None else resolve_binding_store()
        )
        # Absent an independently confirmed capability set the service stays
        # fail-closed: the shared-contract adapter it builds rejects new
        # entries at the final send boundary.
        self._capabilities = capabilities
        # Durable pre-send journal for the BOT/MANUAL engine route.  It is a
        # different directory from the bounded trial runner's markers so the
        # two runs never share an execution record by accident.  A
        # repository-relative root is not durable across a release switch, so
        # the journal is left unconfigured there and ``start`` refuses.
        if journal is not None:
            self._journal = journal
        elif hyro_state_root_is_configured():
            self._journal = HyroExecutionJournal(
                hyro_state_root() / "hyro_execution"
            )
        else:
            self._journal = None
        self._journal_root = (
            str(self._journal.directory) if self._journal is not None else None
        )
        self._last_reconciliation: dict[str, Any] | None = None
        self._bound_manager = None
        self._bound_engine = None
        self._bound_sink = None
        # The identity the route actually executes against.  Captured once at
        # START and never re-read from the document, so a later binding edit
        # cannot silently redirect (or misdescribe) a live route.
        self._bound_identity = None
        self._bound_binding_revision: int | None = None
        self._bound_runtime_id: str | None = None
        self._lease_store = (
            lease_store
            if lease_store is not None
            else resolve_lease_store(
                binding_store.path if binding_store is not None else None
            )
        )
        # FIX-R11: the PROP configuration the BOT route executes under.  The
        # provider is the same one the MANUAL path uses (one applied-and-verified
        # configuration, or nothing).  It is captured at START and re-checked at
        # every send, so a save/apply under a live route cannot silently change
        # the contract the BOT is trading against.
        self._configuration_authority_override = configuration_authority
        self._bound_configuration_provider: Callable[[], dict[str, Any] | None] | None = None
        self._bound_configuration: dict[str, Any] | None = None
        self._configuration_binding: str = "NOT_CONFIGURED"

    @staticmethod
    def _default_manager():
        from backend.bot_manager import get_bot_manager

        return get_bot_manager()

    @staticmethod
    def _default_identity() -> AccountIdentity:
        now = datetime.now(timezone.utc)
        return AccountIdentity(
            schema_version=ACCOUNT_IDENTITY_SCHEMA_VERSION,
            account_id=AccountId(HYRO_AUTOMATION_ACCOUNT_ID),
            account_type=AccountType.PROP,
            execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
            execution_venue=ExecutionVenue.HYRO_MCP,
            lifecycle_state=AccountLifecycleState.REGISTERED,
            revision=1,
            created_at=now,
            updated_at=now,
            prop_program=PropProgram.HYROTRADER,
            prop_phase=PropPhase.FREE_TRIAL,
        )

    # ------------------------------------------------------- account binding
    def execution_binding(self) -> BindingSnapshot:
        """Current explicit binding; never raises, always fail-closed."""

        store = self._binding_store
        if store is None:
            return unconfigured_snapshot()
        try:
            return store.read()
        except Exception:
            return BindingSnapshot(
                state=BindingState.UNSAFE,
                binding=None,
                binding_revision=0,
                detail="HYRO_EXECUTION_BINDING_UNREADABLE",
            )

    def _resolve_identity(self) -> tuple[AccountIdentity | None, str]:
        """Resolve the account the route would execute against.

        Returns ``(identity, source)``.  ``identity`` is None when the durable
        store exists but holds no usable choice, in which case the caller must
        refuse to start.
        """

        snapshot = self.execution_binding()
        if snapshot.state is BindingState.BOUND and snapshot.binding is not None:
            return snapshot.binding.identity(), "EXPLICIT_BINDING"
        if snapshot.state is BindingState.UNCONFIGURED:
            # No durable root at all: the journal check already refuses start,
            # so the legacy projection is only used for status transparency.
            return self._default_identity(), "LEGACY_DEFAULT"
        return None, snapshot.state.value

    # -------------------------------------------------- runtime coordination
    def runtime_lease(self) -> RuntimeLeaseSnapshot | None:
        """Durable runtime lease, or ``None`` when no durable root exists."""

        store = self._lease_store
        if store is None:
            return None
        try:
            return store.read()
        except Exception:
            return RuntimeLeaseSnapshot(
                RuntimeLeaseState.UNSAFE, detail="LEASE_READ_FAILED"
            )

    @property
    def runtime_bound(self) -> bool:
        """True when this process currently holds a bound execution runtime."""

        return self._bound_manager is not None

    def binding_mutation_block(self, manager: object | None = None) -> str | None:
        """Block code for a binding mutation, or ``None`` when it is allowed.

        The gate is a whitelist: the runtime must be proven stopped (no durable
        lease) *and* this process must hold no bound manager.  Nothing else is
        accepted, so neither a live runtime, an orphaned runtime, nor an
        unreadable lease can be mutated under.

        Deliberately lock-free: the HTTP binding boundary calls this while it
        already holds the cross-process coordination lock, and taking the
        service lock here would invert the ``service -> coordination`` order
        that ``start`` uses.  Both reads are single attribute loads, and the
        durable lease remains the authoritative cross-process signal.
        """

        bound = manager if manager is not None else self._bound_manager
        lease = self.runtime_lease()
        if bound is not None:
            return "HYRO_EXECUTION_BINDING_RUNTIME_ACTIVE"
        if lease is None:
            return "HYRO_EXECUTION_BINDING_COORDINATION_UNAVAILABLE"
        if lease.state is RuntimeLeaseState.ABSENT:
            return None
        if lease.state is RuntimeLeaseState.ACTIVE:
            return "HYRO_EXECUTION_BINDING_RUNTIME_ACTIVE"
        if lease.state is RuntimeLeaseState.ORPHANED:
            return "HYRO_EXECUTION_RUNTIME_LEASE_ORPHANED"
        return "HYRO_EXECUTION_RUNTIME_LEASE_UNTRUSTED"

    def _lease_directory(self) -> Path | None:
        store = self._lease_store
        return store.path.parent if store is not None else None

    def _reset_bound_state(self) -> None:
        self._bound_manager = None
        self._bound_engine = None
        self._bound_sink = None
        self._bound_identity = None
        self._bound_binding_revision = None
        self._bound_runtime_id = None
        self._bound_configuration_provider = None
        self._bound_configuration = None
        self._configuration_binding = "NOT_CONFIGURED"

    def seek_configuration_binding(
        self,
        manager: object | None,
        account_id: object = None,
    ) -> tuple[
        dict[str, Any] | None, str, Callable[..., dict[str, Any] | None] | None
    ]:
        """Resolve the configuration provider this route must obey.

        An explicitly injected provider wins.  Otherwise the manager's own
        provider is used — the same wiring that governs the MANUAL path — so the
        BOT and MANUAL routes are bound to one configuration authority.

        ``account_id`` scopes the lookup to the account being armed.  Another
        account keeping its own applied contract must not make this account's
        answer ambiguous.
        """

        provider = self._configuration_authority_override
        if provider is None:
            candidate = getattr(manager, "_configuration_authority_provider", None)
            provider = candidate if callable(candidate) else None
        configuration, status = read_configuration_binding(provider, account_id)
        return configuration, status, provider

    def entry_authority_block(self) -> str | None:
        """Final pre-send authority re-check for the live route.

        Evaluated at the send boundary, not at START.  It answers one question:
        is the account this route captured still the account the operator has
        configured?  Any doubt — no runtime, an unexpected lease, a cleared or
        re-pointed binding, or a revision change — refuses the entry before a
        journal marker is written, so a blocked entry never dirties the
        durable journal.
        """

        with self._lock:
            manager = self._bound_manager
            captured = self._bound_identity
            if manager is None or captured is None:
                return "HYRO_ENTRY_RUNTIME_NOT_BOUND"
            lease = self.runtime_lease()
            if lease is None:
                return "HYRO_ENTRY_RUNTIME_LEASE_INVALID"
            if lease.state is not RuntimeLeaseState.ACTIVE or lease.lease is None:
                return "HYRO_ENTRY_RUNTIME_LEASE_INVALID"
            if lease.lease.account_id != captured.account_id.value:
                return "HYRO_ENTRY_RUNTIME_LEASE_MISMATCH"
            if (
                self._bound_runtime_id is not None
                and lease.lease.runtime_id != self._bound_runtime_id
            ):
                return "HYRO_ENTRY_RUNTIME_LEASE_MISMATCH"
            snapshot = self.execution_binding()
            if snapshot.state is not BindingState.BOUND or snapshot.binding is None:
                return "HYRO_ENTRY_ACCOUNT_UNRESOLVED"
            if snapshot.binding.account_id != captured.account_id.value:
                return "HYRO_ENTRY_ACCOUNT_MISMATCH"
            if (
                self._bound_binding_revision is not None
                and snapshot.binding.binding_revision != self._bound_binding_revision
            ):
                return "HYRO_ENTRY_BINDING_REVISION_CHANGED"
            # FIX-R11: the configuration the route was armed under must still be
            # the configuration in force.  A save (or a new apply) after START
            # changes the governing revision, and the BOT must not keep trading
            # against a contract the operator has replaced.
            binding_status = self._configuration_binding
            if binding_status != "BOUND":
                # FIX-U1: "the authority was never wired" is not "no
                # configuration is required".  NOT_CONFIGURED (a composition
                # that never wired the provider, including one whose import
                # wiring failed), UNAVAILABLE (wired but unanswered/unreadable)
                # and any status this build does not recognise are all
                # blocking.  MANUAL already denies when the provider is
                # absent; this makes the BOT side answer the same way.
                return "HYRO_ENTRY_CONFIGURATION_UNAVAILABLE"
            bound = self._bound_configuration or {}
            current, status = read_configuration_binding(
                self._bound_configuration_provider,
                account_id=configuration_key_account(str(bound.get("key") or "")),
            )
            if status != "BOUND" or current is None:
                return "HYRO_ENTRY_CONFIGURATION_UNAVAILABLE"
            if current["key"] != bound.get("key"):
                return "HYRO_ENTRY_CONFIGURATION_CHANGED"
            if current["revision"] != bound.get("revision"):
                return "HYRO_ENTRY_CONFIGURATION_REVISION_CHANGED"
            return None

    def _configured_account(self) -> dict[str, Any]:
        snapshot = self.execution_binding()
        identity, source = self._resolve_identity()
        return {
            "state": snapshot.state.value,
            "accountId": identity.account_id.value if identity is not None else None,
            "bindingRevision": snapshot.binding_revision,
            "source": "BINDING_DOCUMENT",
            "resolved": identity is not None,
            "resolutionSource": source,
            "grantsAuthority": False,
            "displaySelectionBound": False,
        }

    def _effective_account(self) -> dict[str, Any]:
        """The account the live route captured, from durable state only.

        While this process holds a bound manager the captured identity is
        authoritative.  After a restart the durable lease answers instead, so
        the projection survives a page reload and does not depend on any
        client-held reference.
        """

        with self._lock:
            manager = self._bound_manager
            captured = self._bound_identity
            lease = self.runtime_lease()
            if manager is not None and captured is not None:
                return {
                    "state": "RUNNING",
                    "accountId": captured.account_id.value,
                    "bindingRevision": self._bound_binding_revision,
                    "runtimeId": self._bound_runtime_id,
                    "source": "CAPTURED_AT_START",
                    "capturedAt": (
                        lease.lease.acquired_at
                        if lease is not None and lease.lease is not None
                        else None
                    ),
                    "grantsAuthority": False,
                }
            if lease is not None and lease.state is RuntimeLeaseState.ACTIVE:
                payload = {
                    "state": "RUNNING",
                    "accountId": lease.lease.account_id if lease.lease else None,
                    "bindingRevision": (
                        lease.lease.binding_revision if lease.lease else None
                    ),
                    "runtimeId": lease.lease.runtime_id if lease.lease else None,
                    "source": "DURABLE_LEASE",
                    "capturedAt": lease.lease.acquired_at if lease.lease else None,
                    "grantsAuthority": False,
                }
                return payload
            state = "UNBOUND"
            if lease is not None:
                state = {
                    RuntimeLeaseState.ORPHANED: "LEASE_ORPHANED",
                    RuntimeLeaseState.CORRUPT: "LEASE_UNTRUSTED",
                    RuntimeLeaseState.UNSAFE: "LEASE_UNTRUSTED",
                    RuntimeLeaseState.INCOMPATIBLE: "LEASE_UNTRUSTED",
                }.get(lease.state, "UNBOUND")
            return {
                "state": state,
                "accountId": None,
                "bindingRevision": None,
                "runtimeId": None,
                "source": "NONE",
                "capturedAt": None,
                "grantsAuthority": False,
            }

    def _divergence(self, block: str | None) -> str:
        if self._bound_manager is None:
            lease = self.runtime_lease()
            if lease is not None and lease.state is not RuntimeLeaseState.ABSENT:
                if lease.state is RuntimeLeaseState.ACTIVE:
                    return "RUNTIME_NOT_IN_THIS_PROCESS"
                if lease.state is RuntimeLeaseState.ORPHANED:
                    return "LEASE_ORPHANED"
                return "LEASE_UNTRUSTED"
            return "NOT_RUNNING"
        if block is None:
            return "NONE"
        if block in _CONFIGURATION_BLOCKS:
            # The account identity is intact; the block is the configuration
            # axis and must not be reported as an account divergence.
            return "NONE"
        return {
            "HYRO_ENTRY_ACCOUNT_MISMATCH": "ACCOUNT_MISMATCH",
            "HYRO_ENTRY_BINDING_REVISION_CHANGED": "BINDING_REVISION_CHANGED",
            "HYRO_ENTRY_ACCOUNT_UNRESOLVED": "RUNTIME_ACCOUNT_UNRESOLVED",
            "HYRO_ENTRY_RUNTIME_LEASE_INVALID": "LEASE_INVALID",
            "HYRO_ENTRY_RUNTIME_LEASE_MISMATCH": "LEASE_MISMATCH",
            "HYRO_ENTRY_RUNTIME_NOT_BOUND": "RUNTIME_NOT_BOUND",
        }.get(block, "UNKNOWN")

    def _release_lease(self, runtime_id: str | None) -> bool:
        """Release the durable lease *this* runtime owns, under the lock.

        Best effort by design: a release failure must never mask the stop that
        already revoked authority, and a stale lease can only ever *block*
        mutations (fail-closed), never enable one.

        FIX-R9: an unknown runtime id releases nothing.  ``HyroRuntimeLeaseStore
        .release(runtime_id=None)`` removes whatever lease is present, so calling
        it from a process that never started (a second worker, or the process
        that came up after a crash) would silently delete an ``ORPHANED`` lease
        and bypass the explicit operator reconciliation that an ambiguous prior
        execution requires.

        If the coordination lock cannot be taken (another process is mid
        mutation) the owning runtime still releases directly: its own lease
        file is the only thing being removed, so no reader can observe a
        mutation it did not already refuse.
        """

        store = self._lease_store
        if store is None or runtime_id is None:
            return False
        try:
            with coordination_lock(store.path.parent):
                return bool(store.release(runtime_id=runtime_id))
        except RuntimeLeaseError:
            pass
        except Exception:
            return False
        try:
            return bool(store.release(runtime_id=runtime_id))
        except Exception:
            return False

    def status(self) -> dict[str, Any]:
        with self._lock:
            result = self._adapter.status()
            manager = self._bound_manager
            from backend.runtime.governance_runtime import governance_state
            unresolved = 0
            journal_state = "UNAVAILABLE"
            if self._journal is not None:
                journal_state = "ENABLED"
            else:
                journal_state = "UNCONFIGURED"
            if self._journal is not None:
                try:
                    unresolved = len(self._journal.unresolved_entries())
                except Exception:
                    journal_state = "UNREADABLE"
                    unresolved = -1
            binding_snapshot = self.execution_binding()
            identity, identity_source = self._resolve_identity()
            block = self.entry_authority_block()
            configured = self._configured_account()
            effective = self._effective_account()
            lease_snapshot = self.runtime_lease()
            mutation_block = self.binding_mutation_block(manager)
            mutation_allowed = mutation_block is None
            return {
                **result,
                "configured": self._config.ready,
                "automationEnabled": self._config.enabled,
                "browserOrderSubmissionAllowed": False,
                "fillReconciliationStatus": "UNCONFIRMED_OUTPUT_CONTRACT",
                "persistentJournal": journal_state,
                "journalRoot": self._journal_root,
                "unresolvedExecutionCount": unresolved,
                # ``executionAccountId`` is retained for compatibility and is
                # the *configured document* value.  It is not the executing
                # account; use ``effectiveExecutionAccount`` for that.
                "executionAccountId": (
                    identity.account_id.value if identity is not None else None
                ),
                "executionAccountSource": identity_source,
                "executionAccountResolved": identity is not None,
                "executionAccountProjection": "CONFIGURED_DOCUMENT",
                "configuredExecutionAccount": configured,
                "effectiveExecutionAccount": effective,
                "executionAccountDivergence": self._divergence(block),
                "entryAuthorityBlock": block,
                "runtimeLease": (
                    lease_snapshot.to_dict()
                    if lease_snapshot is not None
                    else {"state": "UNCONFIGURED", "active": False, "grantsAuthority": False}
                ),
                "bindingMutationAllowed": mutation_allowed,
                "bindingMutationBlock": mutation_block,
                # FIX-R11: which PROP configuration revision this route was
                # armed under, and whether it is still the governing one.  The
                # projection grants no authority; the send boundary re-checks it.
                "configurationBinding": self._configuration_binding,
                "boundConfiguration": (
                    dict(self._bound_configuration)
                    if self._bound_configuration is not None
                    else None
                ),
                "configurationAuthorityGrantsAuthority": False,
                "executionBinding": binding_snapshot.to_dict(),
                "reconciliationStatus": (
                    "UNRESOLVED_PRIOR_EXECUTION"
                    if unresolved
                    else "NO_UNRESOLVED_EXECUTION"
                ),
                "lastReconciliation": self._last_reconciliation,
                "botManagerBinding": "BOUND" if manager is not None else "UNBOUND",
                "botLifecycleState": str(getattr(manager, "lifecycle_state", "UNBOUND")),
                "botLoopState": str(getattr(manager, "loop_state", "UNBOUND")),
                "botExecutionAuthority": (
                    "ENABLED"
                    if manager is not None
                    and result.get("runtimeState") == HyroRuntimeState.RUNNING.value
                    and result.get("entryAllowed") is True
                    and getattr(manager, "loop_state", None) == "RUNNING"
                    and governance_state.get("execution_enabled") is True
                    else "DISABLED"
                ),
            }

    def reconcile_runtime_lease(
        self,
        *,
        confirm: object,
        expected_runtime_id: object = None,
    ) -> dict[str, Any]:
        """Explicit operator reconciliation of an ``ORPHANED`` runtime lease.

        A lease whose owner process is dead is ``ORPHANED``, never ``ABSENT``,
        because that process may have left an ambiguous order behind.  Clearing
        it is the only way to unblock a binding mutation or a new START, so it
        is a deliberate, confirmed, operator-only action:

        * ``confirm`` must be the literal ``CLEAR_ORPHANED_LEASE``; a typo must
          never remove durable safety evidence;
        * an ``ACTIVE`` lease is never cleared, and neither is a lease this
          process currently owns;
        * the caller may pin the runtime id it reviewed, so a lease that was
          replaced between the review and the clear is not removed;
        * the response reports the unresolved executions that the dead runtime
          may have left behind, so the operator sees what the lease was
          protecting.
        """

        store = self._lease_store
        if store is None:
            return {
                "ok": False,
                "error": {"code": "HYRO_EXECUTION_BINDING_COORDINATION_UNAVAILABLE"},
            }
        if confirm != "CLEAR_ORPHANED_LEASE":
            return {
                "ok": False,
                "error": {"code": "HYRO_RUNTIME_LEASE_CONFIRMATION_REQUIRED"},
            }
        if self._bound_manager is not None:
            return {
                "ok": False,
                "error": {"code": "HYRO_EXECUTION_BINDING_RUNTIME_ACTIVE"},
            }
        pinned = None
        if expected_runtime_id is not None:
            if not isinstance(expected_runtime_id, str) or not expected_runtime_id.strip():
                return {
                    "ok": False,
                    "error": {"code": "HYRO_RUNTIME_LEASE_ID_INVALID"},
                }
            pinned = expected_runtime_id.strip()
        unresolved = 0
        if self._journal is not None:
            try:
                unresolved = len(self._journal.unresolved_entries())
            except Exception:
                unresolved = -1
        try:
            with coordination_lock(store.path.parent):
                status, snapshot = store.clear_orphan(
                    expected_runtime_id=pinned,
                )
        except RuntimeLeaseError as error:
            return {"ok": False, "error": {"code": error.safe_code}}
        if status == "NOT_ORPHANED":
            return {
                "ok": False,
                "error": {"code": "HYRO_RUNTIME_LEASE_NOT_ORPHANED"},
                "runtimeLease": snapshot.to_dict(),
            }
        if status == "RUNTIME_ID_MISMATCH":
            return {
                "ok": False,
                "error": {"code": "HYRO_RUNTIME_LEASE_ID_MISMATCH"},
                "runtimeLease": snapshot.to_dict(),
            }
        return {
            "ok": True,
            "mutation": status,
            "unresolvedExecutionCount": unresolved,
            "runtimeLease": store.read().to_dict(),
            "automation": self.status(),
        }

    def reconcile(
        self,
        reader: Any = None,
    ) -> dict[str, Any]:
        """Read-only reconciliation of ambiguous prior submissions.

        No venue reader is configured by default, so this reports
        ``RECONCILIATION_READER_UNAVAILABLE`` and leaves every marker
        unresolved.  It never sends, cancels, or closes an order.
        """

        with self._lock:
            trial_id = self._config.trial_public_id
            binding = None
            if isinstance(trial_id, str) and trial_id.strip():
                from backend.prop_trading.hyro_bounded_trial_runner import (
                    target_binding_key,
                )
                binding = target_binding_key(trial_id)
            try:
                report = self._journal.reconcile(reader, binding=binding)
            except Exception:
                return {
                    "ok": False,
                    "error": {"code": "HYRO_JOURNAL_UNREADABLE"},
                }
            payload = report.as_dict()
            self._last_reconciliation = payload
            return {"ok": True, "reconciliation": payload}

    def start(
        self, *, manager: object | None = None,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if self._bound_manager is not None:
                return self.status()
            # Execution entry requires a durable, release-independent journal.
            # A repository-relative fallback would be abandoned by a release
            # switch and could resend an ambiguous order, so it is refused.
            if self._journal is None:
                raise HyroTradingError("HYRO_EXECUTION_JOURNAL_UNCONFIGURED")
            # M1: the API /start ingress must not reopen a run while a prior
            # execution is still unresolved.  The coordinator already enforces
            # this; adding it here closes the direct-adapter/service ingress.
            trial_id = self._config.trial_public_id
            if isinstance(trial_id, str) and trial_id.strip():
                from backend.prop_trading.hyro_bounded_trial_runner import (
                    target_binding_key,
                    unresolved_prior_execution,
                )
                blocker = unresolved_prior_execution(
                    _trial_journal_dir(),
                    binding=target_binding_key(trial_id),
                )
                if blocker is not None:
                    raise HyroTradingError("HYRO_PRIOR_EXECUTION_UNRESOLVED")
                # The engine-route journal is a separate durable record; a
                # restart must not reopen the run while one of its markers is
                # still ambiguous.
                if self._journal is not None:
                    try:
                        route_blocker = self._journal.blocker(
                            binding=target_binding_key(trial_id)
                        )
                    except Exception:
                        raise HyroTradingError(
                            "HYRO_PRIOR_EXECUTION_UNRESOLVED"
                        ) from None
                    if route_blocker is not None:
                        raise HyroTradingError("HYRO_PRIOR_EXECUTION_UNRESOLVED")
            # The account the route executes against must be an explicit,
            # durable operator choice.  A configured store with no binding
            # refuses to start; it never falls back to a constant identifier.
            # This is checked after the prior-execution scan so an ambiguous
            # earlier order is always reported first.
            identity, _identity_source = self._resolve_identity()
            if identity is None:
                raise HyroTradingError("HYRO_EXECUTION_ACCOUNT_UNBOUND")
            manager = manager or self._default_manager()
            # The runtime slot and the captured identity are taken under the
            # cross-process coordination lock, *before* any authority exists.
            # A binding mutation takes the same lock, so the pair is atomic:
            # START cannot capture an account that a concurrent bind is
            # changing, and a bind cannot slip in between the capture and the
            # lease that proves it.
            runtime_id = f"hyro-runtime-{uuid4().hex}"
            lease_store = self._lease_store
            if lease_store is None:
                raise HyroTradingError("HYRO_EXECUTION_BINDING_COORDINATION_UNAVAILABLE")
            # FIX-R11: arming execution requires the governing PROP
            # configuration.  When a provider is wired (the real composition
            # wires the same one the MANUAL path uses), "no single applied and
            # verified configuration" is a refusal, not an implicit "no
            # configuration needed".  The configuration must also name the
            # account being armed, so a contract for another account can never
            # govern this route.
            (
                bound_configuration,
                configuration_binding,
                configuration_provider,
            ) = self.seek_configuration_binding(
                manager, account_id=identity.account_id.value
            )
            if configuration_binding != "BOUND" or bound_configuration is None:
                # FIX-U1: arming requires one applied-and-verified configuration
                # that names this account.  Every other answer refuses:
                #   NOT_CONFIGURED  the authority was never wired (or its
                #                   import wiring failed) -- historically this
                #                   fell through and armed a runtime with no
                #                   contract at all;
                #   UNAVAILABLE     wired but answered with nothing, raised, or
                #                   returned a malformed record;
                #   anything else   a status this build does not understand.
                # Treating "we cannot tell" as "no contract needed" is the one
                # reading that must never be available.
                raise HyroTradingError("HYRO_RUNTIME_CONFIGURATION_NOT_APPLIED")
            contract_account = configuration_key_account(
                str(bound_configuration.get("key") or "")
            )
            if contract_account is None:
                raise HyroTradingError("HYRO_RUNTIME_CONFIGURATION_NOT_APPLIED")
            if contract_account == UNLINKED_ACCOUNT_ID:
                # FIX-U2: a draft contract with no formal account binding is
                # never the contract a runtime runs under, even if someone
                # applied it.  The governing provider already refuses to name
                # it; this is the same answer at the arming boundary.
                raise HyroTradingError("HYRO_RUNTIME_CONFIGURATION_NOT_APPLIED")
            if contract_account != identity.account_id.value:
                raise HyroTradingError(
                    "HYRO_RUNTIME_CONFIGURATION_ACCOUNT_MISMATCH"
                )
            binding_snapshot = self.execution_binding()
            if (
                binding_snapshot.state is not BindingState.BOUND
                or binding_snapshot.binding is None
            ):
                raise HyroTradingError("HYRO_EXECUTION_ACCOUNT_UNBOUND")
            captured_revision = binding_snapshot.binding.binding_revision
            try:
                with coordination_lock(lease_store.path.parent):
                    # Re-read inside the lock: the identity used must be the
                    # one the lease records.
                    fresh = self.execution_binding()
                    if fresh.state is not BindingState.BOUND or fresh.binding is None:
                        raise HyroTradingError("HYRO_EXECUTION_ACCOUNT_UNBOUND")
                    if fresh.binding.account_id != identity.account_id.value:
                        raise HyroTradingError("HYRO_EXECUTION_ACCOUNT_CHANGED")
                    captured_revision = fresh.binding.binding_revision
                    lease_store.acquire(
                        account_id=identity.account_id.value,
                        binding_revision=captured_revision,
                        runtime_id=runtime_id,
                    )
            except RuntimeLeaseError as error:
                raise HyroTradingError(error.safe_code) from None
            engine = getattr(manager, "engine", None)
            if (
                getattr(manager, "lifecycle_state", None) != "RUNNING"
                or engine is None
                or str(getattr(engine, "mode", "")).strip().lower() != "paper"
                or getattr(manager, "loop_state", None) != "STOPPED"
            ):
                self._release_lease(runtime_id)
                raise HyroTradingError("HYRO_BOT_MANAGER_MONITORING_START_REQUIRED")
            from backend.runtime.governance_runtime import governance_state
            if governance_state.get("execution_enabled") is not False:
                self._release_lease(runtime_id)
                raise HyroTradingError("HYRO_BOT_MANAGER_EXECUTION_MUST_BE_DISABLED")
            try:
                self._adapter.start()
                sink = self.install_engine_route(
                    engine, identity, client_order_id=client_order_id,
                )
                loop_result = manager.start_loop()
                if loop_result.get("success") is not True:
                    raise HyroTradingError("HYRO_BOT_MANAGER_LOOP_START_FAILED")
                authority = manager.set_execution_enabled(True)
                if authority.get("success") is not True:
                    raise HyroTradingError("HYRO_BOT_MANAGER_AUTHORITY_START_FAILED")
                self._bound_manager = manager
                self._bound_engine = engine
                self._bound_sink = sink
                self._bound_identity = identity
                self._bound_binding_revision = captured_revision
                self._bound_runtime_id = runtime_id
                self._bound_configuration_provider = configuration_provider
                self._bound_configuration = bound_configuration
                self._configuration_binding = configuration_binding
                setattr(manager, "_hyro_automation_service", self)
                return self.status()
            except Exception as error:
                self._adapter.stop()
                try:
                    manager.set_execution_enabled(False)
                    manager.stop_loop()
                except Exception:
                    pass
                from backend.prop_trading.hyro_strategy_order_bridge import remove_hyro_execution_route
                remove_hyro_execution_route(engine)
                self._reset_bound_state()
                try:
                    self._release_lease(runtime_id)
                except Exception:
                    pass
                if isinstance(error, HyroTradingError):
                    raise
                raise HyroTradingError("HYRO_BOT_MANAGER_WIRING_FAILED") from None

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._adapter.stop()
            manager = self._bound_manager
            engine = self._bound_engine
            # FIX-R10: revoking execution authority is the one step that must be
            # provable.  If it raises, the bound state and the lease are kept so
            # the route stays closed (the adapter is already stopped, and a live
            # lease still blocks a binding mutation), and the caller receives a
            # coded refusal instead of an unstructured 500.  Retrying STOP is
            # the recovery path.
            try:
                if manager is not None:
                    manager.set_execution_enabled(False)
                    manager.stop_loop()
            except Exception:
                raise HyroTradingError("HYRO_RUNTIME_STOP_INCOMPLETE") from None
            if engine is not None:
                try:
                    from backend.prop_trading.hyro_strategy_order_bridge import remove_hyro_execution_route
                    remove_hyro_execution_route(engine)
                except Exception:
                    # The engine route is inert once the adapter is stopped and
                    # the sink's authority check is the real boundary.
                    pass
            if manager is not None and getattr(manager, "_hyro_automation_service", None) is self:
                try:
                    delattr(manager, "_hyro_automation_service")
                except Exception:
                    pass
            runtime_id = self._bound_runtime_id
            # Release the runtime slot only after authority is revoked, so the
            # durable lease never outlives the authority it describes.  Only a
            # lease this process owns is released: a lease left behind by a dead
            # process is cleared by the explicit operator reconciliation
            # (``reconcile_runtime_lease``), never by a bare STOP.
            released = self._release_lease(runtime_id)
            self._reset_bound_state()
            result = self.status()
            if runtime_id is None and not released:
                result["leaseRelease"] = (
                    "NOT_OWNED_BY_THIS_PROCESS"
                    if self._lease_store is not None
                    else "NO_DURABLE_ROOT"
                )
            return result

    def submit_strategy_order(self, intent: HyroStrategyOrder):
        """Internal ingress; never exposed to the browser.  **Refuses to send.**

        Enforces the same fail-closed protection and authority gates as the
        shared-contract adapter, then refuses: it has no durable pre-send
        marker of its own, so a send from here would be an unrecorded route to
        the transport (audit F3).  Callers must use
        ``build_execution_adapter().submit_order`` / ``submit_entry``, which own
        the journal marker and the duplicate-submission blocker.
        """

        from backend.prop_trading.hyro_strategy_order_bridge import (
            entry_protection_code,
            hyro_default_capabilities,
        )

        with self._lock:
            protection_code = entry_protection_code(
                self._capabilities or hyro_default_capabilities()
            )
            if protection_code is not None:
                return HyroOrderResult(
                    client_order_id=intent.client_order_id,
                    state=HyroOrderState.REJECTED,
                    safe_code=(
                        "HYRO_ENTRY_UNPROTECTED"
                        if protection_code is AdapterErrorCode.UNSUPPORTED_CAPABILITY
                        else "HYRO_ENTRY_CAPABILITY_UNCONFIRMED"
                    ),
                    observed_at=datetime.now(timezone.utc),
                )
            # M7: the internal ingress enforces the same account/lease
            # re-check as the engine sink, so no second path can bypass it.
            block = self.entry_authority_block()
            if block:
                return HyroOrderResult(
                    client_order_id=intent.client_order_id,
                    state=HyroOrderState.REJECTED,
                    safe_code=block,
                    observed_at=datetime.now(timezone.utc),
                )
            # AUDIT F3: a send from this ingress would carry no durable
            # pre-send marker (the marker and the duplicate-submission blocker
            # belong to ``HyroExecutionAdapter``).  It has no caller today, and
            # leaving it able to send would keep a second, unrecorded route to
            # the transport alive.  It refuses until it is wired through the
            # journal exactly like ``submit_entry``.
            return HyroOrderResult(
                client_order_id=intent.client_order_id,
                state=HyroOrderState.REJECTED,
                safe_code="HYRO_STRATEGY_ORDER_JOURNAL_REQUIRED",
                observed_at=datetime.now(timezone.utc),
            )

    def build_execution_adapter(self, identity: AccountIdentity):
        """Build the shared-contract adapter for one explicit Hyro account."""

        from backend.prop_trading.hyro_strategy_order_bridge import (
            HyroExecutionAdapter,
        )

        return HyroExecutionAdapter(
            self._adapter,
            identity,
            trial_public_id=self._config.trial_public_id or "",
            capabilities=self._capabilities,
            journal=self._journal,
            entry_authority_check=self.entry_authority_block,
        )

    def install_engine_route(
        self, engine: object, identity: AccountIdentity,
        *, client_order_id: str | None = None,
    ):
        """Install the optional BOT engine sink; no-op for non-Hyro engines.

        This is explicit opt-in.  The default engine has no sink, so the
        existing KuCoin PAPER/LIVE path is unchanged.
        """

        from backend.prop_trading.hyro_strategy_order_bridge import (
            HyroEngineOrderSink,
            install_hyro_execution_route,
        )

        sink = HyroEngineOrderSink(
            self.build_execution_adapter(identity),
            client_order_id=client_order_id,
        )
        install_hyro_execution_route(engine, sink)
        return sink

    def manual_entry_readiness(self, manager: object | None = None) -> dict[str, Any]:
        """Report why a PROP MANUAL entry is (not) eligible right now.

        MANUAL reuses the same engine admission, money-management preapproval,
        protection capability and durable journal as BOT.  This projection is
        informational and grants nothing: an entry still has to pass the same
        final send boundary.
        """

        from backend.prop_trading.hyro_strategy_order_bridge import (
            entry_protection_code,
            hyro_default_capabilities,
        )

        manager = manager or self._bound_manager
        checks: list[dict[str, Any]] = []

        def add(name: str, state: str, code: str | None = None) -> None:
            checks.append({"name": name, "state": state, "code": code})

        engine = getattr(manager, "engine", None)
        if manager is not None and engine is not None and self._bound_sink is not None:
            add("automationRoute", "READY")
        else:
            add("automationRoute", "BLOCKED", "HYRO_AUTOMATION_ROUTE_NOT_BOUND")

        trial_id = self._config.trial_public_id
        has_trial = isinstance(trial_id, str) and trial_id.strip()
        resolved_identity, _identity_source = self._resolve_identity()
        if not has_trial:
            add("accountIdentity", "BLOCKED", "HYRO_TRIAL_ID_UNAVAILABLE")
        elif resolved_identity is None:
            add("accountIdentity", "BLOCKED", "HYRO_EXECUTION_ACCOUNT_UNBOUND")
        else:
            add("accountIdentity", "READY")

        if str(getattr(manager, "control_authority", "")).strip().upper() == "MANUAL":
            add("executionControl", "READY")
        else:
            add("executionControl", "BLOCKED", "MANUAL_CONTROL_REQUIRED")

        protection_code = entry_protection_code(
            self._capabilities or hyro_default_capabilities()
        )
        if protection_code is None:
            add("orderProtection", "READY")
        else:
            add(
                "orderProtection",
                "BLOCKED",
                (
                    "HYRO_ENTRY_CAPABILITY_UNCONFIRMED"
                    if protection_code is AdapterErrorCode.CAPABILITY_UNKNOWN
                    else "HYRO_ENTRY_UNPROTECTED"
                ),
            )

        # There is no observed free-margin field, so MANUAL stays locked rather
        # than substituting balance or equity.
        add("availableMargin", "BLOCKED", "HYRO_AVAILABLE_MARGIN_UNCONFIRMED")

        symbol = str(getattr(engine, "symbol", "") or "").strip().upper()
        if symbol:
            add("instrumentEligibility", "UNCONFIRMED", "HYRO_INSTRUMENT_RULES_UNCONFIRMED")
        else:
            add("instrumentEligibility", "BLOCKED", "CANONICAL_SYMBOL_UNAVAILABLE")

        add("propRules", "UNCONFIRMED", "HYRO_PROP_RULES_UNCONFIRMED")

        # FIX-R11: report the configuration axis the send boundary enforces.
        # FIX-U1: NOT_CONFIGURED is reported as blocked rather than left
        # silent.  "The authority was never wired" cannot be distinguished
        # from "the wiring failed", so it must not read as "no requirement".
        if self._configuration_binding == "BOUND":
            block = self.entry_authority_block()
            if block in _CONFIGURATION_BLOCKS:
                add("propConfiguration", "BLOCKED", block)
            else:
                add("propConfiguration", "READY")
        else:
            add(
                "propConfiguration",
                "BLOCKED",
                "HYRO_ENTRY_CONFIGURATION_UNAVAILABLE",
            )

        if self._journal is not None:
            try:
                unresolved = len(self._journal.unresolved_entries())
                journal_state = "READY" if not unresolved else "BLOCKED"
                add(
                    "executionJournal",
                    journal_state,
                    None if not unresolved else "HYRO_PRIOR_EXECUTION_UNRESOLVED",
                )
            except Exception:
                add("executionJournal", "BLOCKED", "HYRO_JOURNAL_UNREADABLE")
        else:
            add("executionJournal", "BLOCKED", "HYRO_JOURNAL_UNAVAILABLE")

        blockers = [check["code"] for check in checks if check["code"]]
        return {
            "available": not blockers,
            "checks": checks,
            "blockers": blockers,
            "accountSource": _identity_source,
            "accountId": (
                resolved_identity.account_id.value
                if resolved_identity is not None
                else None
            ),
            # FIX-R4: readiness distinguishes the configured document from the
            # account a live route actually captured.
            "effectiveAccountId": self._effective_account()["accountId"],
            "accountDivergence": self._divergence(self.entry_authority_block()),
            "grantsAuthority": False,
        }

    def detach_bot_manager(self, manager: object) -> bool:
        """Revoke Hyro authority before the owning BOT manager stops."""
        with self._lock:
            if self._bound_manager is not manager:
                return False
            self._adapter.stop()
            manager.set_execution_enabled(False)
            manager.stop_loop()
            if self._bound_engine is not None:
                from backend.prop_trading.hyro_strategy_order_bridge import remove_hyro_execution_route
                remove_hyro_execution_route(self._bound_engine)
            if getattr(manager, "_hyro_automation_service", None) is self:
                delattr(manager, "_hyro_automation_service")
            runtime_id = self._bound_runtime_id
            self._release_lease(runtime_id)
            self._reset_bound_state()
            return True


_service: HyroAutomationService | None = None
_service_lock = RLock()


def get_existing_hyro_automation_service() -> HyroAutomationService | None:
    with _service_lock:
        return _service


def get_hyro_automation_service() -> HyroAutomationService:
    global _service
    with _service_lock:
        if _service is None:
            _service = HyroAutomationService()
        return _service

