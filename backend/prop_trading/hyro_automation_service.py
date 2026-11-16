"""Process-local lifecycle for the bounded Hyro MCP automation adapter."""

from __future__ import annotations

from threading import RLock
from typing import Any

from backend.accounts.models import AccountIdentity
from backend.execution.hyro_mcp_trading_adapter import (
    HyroMcpTradingAdapter,
    HyroStrategyOrder,
    HyroTradingConfig,
)


class HyroAutomationService:
    """Shared BOT/MANUAL execution boundary without a browser order method."""

    def __init__(
        self,
        *,
        adapter: HyroMcpTradingAdapter | None = None,
        config: HyroTradingConfig | None = None,
    ) -> None:
        self._config = config or HyroTradingConfig.from_environment()
        self._adapter = adapter or HyroMcpTradingAdapter(config=self._config)
        self._lock = RLock()

    def status(self) -> dict[str, Any]:
        with self._lock:
            result = self._adapter.status()
            return {
                **result,
                "configured": self._config.ready,
                "automationEnabled": self._config.enabled,
                "browserOrderSubmissionAllowed": False,
                "fillReconciliationStatus": "UNCONFIRMED_OUTPUT_CONTRACT",
            }

    def start(self) -> dict[str, Any]:
        with self._lock:
            self._adapter.start()
            return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._adapter.stop()
            return self.status()

    def submit_strategy_order(self, intent: HyroStrategyOrder):
        """Internal BOT/MANUAL-common ingress; never exposed to the browser."""

        with self._lock:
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
        )

    def install_engine_route(self, engine: object, identity: AccountIdentity):
        """Install the optional BOT engine sink; no-op for non-Hyro engines.

        This is explicit opt-in.  The default engine has no sink, so the
        existing KuCoin PAPER/LIVE path is unchanged.
        """

        from backend.prop_trading.hyro_strategy_order_bridge import (
            HyroEngineOrderSink,
            install_hyro_execution_route,
        )

        sink = HyroEngineOrderSink(self.build_execution_adapter(identity))
        install_hyro_execution_route(engine, sink)
        return sink


_service: HyroAutomationService | None = None
_service_lock = RLock()


def get_hyro_automation_service() -> HyroAutomationService:
    global _service
    with _service_lock:
        if _service is None:
            _service = HyroAutomationService()
        return _service

