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
from backend.prop_trading.hyro_state_paths import hyro_state_root


HYRO_AUTOMATION_ACCOUNT_ID = "acc_20000000000040008000000000000002"
# Durable pre-send journal directory shared with the bounded trial runner and
# the coordinator.  The API /start ingress must fail closed on an unresolved
# prior execution just like the coordinator does.  The location is resolved
# through the shared Hyro state root so a release switch cannot reset it.
_HYRO_JOURNAL_DIR = hyro_state_root()


class HyroAutomationService:
    """Shared BOT/MANUAL execution boundary without a browser order method."""

    def __init__(
        self,
        *,
        adapter: HyroMcpTradingAdapter | None = None,
        config: HyroTradingConfig | None = None,
        capabilities: AdapterCapabilities | None = None,
    ) -> None:
        self._config = config or HyroTradingConfig.from_environment()
        self._adapter = adapter or HyroMcpTradingAdapter(config=self._config)
        self._lock = RLock()
        # Absent an independently confirmed capability set the service stays
        # fail-closed: the shared-contract adapter it builds rejects new
        # entries at the final send boundary.
        self._capabilities = capabilities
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

    def status(self) -> dict[str, Any]:
        with self._lock:
            result = self._adapter.status()
            manager = self._bound_manager
            from backend.runtime.governance_runtime import governance_state
            return {
                **result,
                "configured": self._config.ready,
                "automationEnabled": self._config.enabled,
                "browserOrderSubmissionAllowed": False,
                "fillReconciliationStatus": "UNCONFIRMED_OUTPUT_CONTRACT",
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

    def start(
        self, *, manager: object | None = None,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if self._bound_manager is not None:
                return self.status()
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
                    _HYRO_JOURNAL_DIR,
                    binding=target_binding_key(trial_id),
                )
                if blocker is not None:
                    raise HyroTradingError("HYRO_PRIOR_EXECUTION_UNRESOLVED")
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
                    engine, self._default_identity(), client_order_id=client_order_id,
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

