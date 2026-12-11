"""Process-local lifecycle for the bounded Hyro MCP automation adapter."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any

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
            return {
                **result,
                "configured": self._config.ready,
                "automationEnabled": self._config.enabled,
                "browserOrderSubmissionAllowed": False,
                "fillReconciliationStatus": "UNCONFIRMED_OUTPUT_CONTRACT",
                "persistentJournal": journal_state,
                "journalRoot": self._journal_root,
                "unresolvedExecutionCount": unresolved,
                "executionAccountSource": identity_source,
                "executionAccountId": (
                    identity.account_id.value if identity is not None else None
                ),
                "executionBinding": binding_snapshot.to_dict(),
                "executionAccountResolved": identity is not None,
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
            engine = getattr(manager, "engine", None)
            if (
                getattr(manager, "lifecycle_state", None) != "RUNNING"
                or engine is None
                or str(getattr(engine, "mode", "")).strip().lower() != "paper"
                or getattr(manager, "loop_state", None) != "STOPPED"
            ):
                raise HyroTradingError("HYRO_BOT_MANAGER_MONITORING_START_REQUIRED")
            from backend.runtime.governance_runtime import governance_state
            if governance_state.get("execution_enabled") is not False:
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
                if isinstance(error, HyroTradingError):
                    raise
                raise HyroTradingError("HYRO_BOT_MANAGER_WIRING_FAILED") from None

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._adapter.stop()
            manager = self._bound_manager
            engine = self._bound_engine
            if manager is not None:
                manager.set_execution_enabled(False)
                manager.stop_loop()
            if engine is not None:
                from backend.prop_trading.hyro_strategy_order_bridge import remove_hyro_execution_route
                remove_hyro_execution_route(engine)
            if manager is not None and getattr(manager, "_hyro_automation_service", None) is self:
                delattr(manager, "_hyro_automation_service")
            self._bound_manager = None
            self._bound_engine = None
            self._bound_sink = None
            return self.status()

    def submit_strategy_order(self, intent: HyroStrategyOrder):
        """Internal BOT/MANUAL-common ingress; never exposed to the browser.

        Enforces the same fail-closed protection gate as the shared-contract
        adapter so no internal entry can bypass the HIGH-1/HIGH-3 barrier.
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
            return self._adapter.submit_strategy_order(intent)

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
            self._bound_manager = None
            self._bound_engine = None
            self._bound_sink = None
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

