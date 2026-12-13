# -*- coding: utf-8 -*-

from backend.runtime.governance_runtime import (
    GovernanceRuntime,
)
from fastapi import (
    FastAPI,
    WebSocket,
)

from fastapi.middleware.cors import (
    CORSMiddleware,
)

import time
import json
import os

import backend.runtime.runtime_registry as registry

from backend.runtime.runtime_debug_snapshot import (
    build_runtime_debug_result,
    extract_value,
    safe_debug,
)



# ============================================================
# LOG
# ============================================================

from backend.utils.log_buffer import (
    add_log,
    logger,
    runtime_debug,
)
from backend.bot_manager.bot_manager import (
    get_bot_manager,
    get_existing_bot_manager,
)
from backend.api.runtime import router as runtime_api_router
from backend.api.ai_advisor import create_advice_router, create_runtime_router
from backend.ai_advisor.credential_loader import EnvironmentCredentialLoader
from backend.ai_advisor.production_composition import (
    ProviderInteractionPolicy,
    build_ai_advisor_production_composition,
)
from backend.ai_advisor.provider_failure_observation import StructuredLoggingProviderFailureObservationSink
from backend.ai_advisor.response_safety_observation import (
    StructuredLoggingResponseSafetyRejectionObservationSink,
)
from backend.ai_advisor.semantic_validation_observation import (
    StructuredLoggingSemanticValidationObservationSink,
)
from backend.ai_advisor.authoritative_knowledge import (
    load_authoritative_specifications,
)
from backend.ai_advisor.production_config_loader import (
    EnvironmentProductionConfigLoader,
)
from backend.ai_advisor.api_rate_limit import (
    AdvisorConcurrencyLimiter,
    AdvisorRateLimiter,
)
from backend.ai_advisor.browser_gateway import (
    AdvisorGatewayPreflightDenyMiddleware,
    AdvisorBrowserGatewayComposition,
    create_browser_gateway_router,
    load_browser_gateway_config,
)
from backend.auth.auth_config import load_operator_auth_config
from backend.auth.operator_session import OperatorSessionManager
from backend.auth.operator_auth import OperatorAuthenticator, hash_operator_credential
from backend.auth.session_middleware import OperatorSessionMiddleware
from backend.auth.csrf import OperatorCsrfProtection
from backend.auth.api import create_operator_auth_router
from backend.api.prop_synthetic_evaluation import create_prop_synthetic_router
from backend.api.prop_configuration import create_prop_configuration_router
from backend.api.prop_paper_protection import create_prop_paper_protection_router
from backend.api.prop_paper_profile import (
    create_prop_paper_profile_router,
    register_paper_profile_runtime,
)
from backend.api.hyro_trial_read import create_hyro_trial_read_router
from backend.api.hyro_observation_read import create_hyro_observation_read_router
from backend.api.account_registry import create_account_registry_router
from backend.api.execution_binding import create_execution_binding_router
from backend.money_management.loss_application_registration import (
    get_money_management_config,
    start_money_management_cash_flow_runtime,
    shutdown_money_management_application,
    startup_money_management_application,
)
from backend.money_management.loss_application_settings import (
    resolve_money_management_timeline_directory,
)
from backend.money_management.loss_runtime_hook import (
    register_money_management_runtime_hook,
    unregister_money_management_runtime_hook,
)
from backend.money_management.loss_execution_integration import (
    register_money_management_execution_entry_gate,
    unregister_money_management_execution_entry_gate,
)
from backend.money_management.loss_http_api import (
    APPLICATION_STATE_ATTRIBUTE as MONEY_MANAGEMENT_HTTP_BOUNDARY_ATTRIBUTE,
    register_money_management_http_boundary,
    unregister_money_management_http_boundary,
)
from backend.money_management.config_persistence import (
    MoneyManagementConfigStore,
    load_or_default_money_management_config,
)
from backend.api.recorder_proxy import (
    create_recorder_proxy_router,
)
from backend.api.trading_trace import router as trading_trace_router
from backend.api.supervisor import router as supervisor_router
from backend.development_command.api import router as development_command_router
from backend.development_command.task_api import router as development_command_task_router

# ============================================================
# GOVERNANCE ROUTER
# ============================================================

from backend.api.governance import (
    router as governance_router
)

# ============================================================
# WEBSOCKET MANAGER
# ============================================================

from backend.websocket import ws_manager

# ============================================================
# EXECUTION COGNITION RUNTIME
# ============================================================

from backend.strategy.MicrostructureEdgeStrategy import (
    MicrostructureEdgeStrategy
)

from backend.runtime.ExecutionRuntime import (
    ExecutionRuntime
)

# ============================================================
# FASTAPI
# ============================================================

app = FastAPI()


def _record_strategy_debug(debug_result, strategy_result):

    strategy_state = extract_value(
        strategy_result,
        "strategy",
    )

    debug_result.update({
        "strategyRuntimeReached": True,
        "strategyOutput": safe_debug(strategy_result),
        "strategySignal": safe_debug(
            extract_value(strategy_state, "signal")
        ),
        "strategyDirection": safe_debug(
            extract_value(strategy_state, "direction")
        ),
        "strategyConfidence": safe_debug(
            extract_value(strategy_state, "confidence")
        ),
        "liquidityInstabilityDebug": safe_debug(
            extract_value(
                strategy_state,
                "liquidityInstabilityDebug",
                debug_result.get(
                    "liquidityInstabilityDebug"
                ),
            )
        ),
        "liquidityDeteriorationDebug": safe_debug(
            extract_value(
                strategy_state,
                "liquidityDeteriorationDebug",
                debug_result.get(
                    "liquidityDeteriorationDebug"
                ),
            )
        ),
    })

    momentum_trace = debug_result.get("momentumTrace")

    if isinstance(momentum_trace, dict):
        missing = object()
        strategy_momentum = missing

        for key in (
            "momentum_score",
            "momentumScore",
            "momentumPersistence",
            "momentum",
        ):
            strategy_momentum = extract_value(
                strategy_state,
                key,
                missing,
            )

            if strategy_momentum is not missing:
                break

        momentum_trace["strategyOutputPresent"] = (
            strategy_momentum is not missing
        )
        momentum_trace["strategyOutputValue"] = safe_debug(
            None
            if strategy_momentum is missing
            else strategy_momentum
        )


def _record_runtime_stage(
    debug_result,
    stage_id,
    status="OK",
    reason=None,
):
    """Record observation-only stage timing for Runtime Health Monitor."""

    debug_result.setdefault("runtimeStageTrace", {})[stage_id] = {
        "reached": True,
        "status": status,
        "reason": safe_debug(reason),
        "timestamp": time.time(),
    }


def _attach_runtime_debug(runtime_result, debug_result):
    """Attach mainline telemetry without evaluating archived AI diagnostics."""

    if not isinstance(runtime_result, dict):
        return runtime_result
    runtime_result.update(debug_result)
    runtime_result["runtimeDebug"] = {
        "tradingAiMode": "OFF",
        "tradingAiStatus": "NOT_INSTALLED",
        "aiRuntimeReached": False,
        "aiDecision": None,
        "aiFallback": None,
        "momentumTrace": safe_debug(debug_result.get("momentumTrace")),
        "priceHistoryTrace": safe_debug(debug_result.get("priceHistoryTrace")),
        "liquidityInstabilityDebug": safe_debug(
            debug_result.get("liquidityInstabilityDebug")
        ),
        "liquidityDeteriorationDebug": safe_debug(
            debug_result.get("liquidityDeteriorationDebug")
        ),
    }
    return runtime_result


# ============================================================
# TRADING RUNTIME
# ============================================================

class TradingRuntime:

    def __init__(self):

        # ----------------------------------------------------
        # Strategy Engine
        # ----------------------------------------------------

        self.strategy_engine = (
            MicrostructureEdgeStrategy()
        )

        # ----------------------------------------------------
        # Execution Runtime
        # ----------------------------------------------------

        self.execution_runtime = (
            ExecutionRuntime()
        )

        self.governance_runtime = (
            GovernanceRuntime()
        )

        # ----------------------------------------------------
        # Runtime State
        # ----------------------------------------------------

        self.runtime_healthy = True

    # ========================================================
    # PROCESS EXECUTION PIPELINE
    # ========================================================

    def process_runtime(
        self,
        microstructure_state,
        active_symbol=None,
        runtime_id=None,
        exchange=None,
        market_type=None,
        exchange_symbol=None,
        runtime_instance_id=None,
    ):

        from backend.runtime.runtime_symbol_context import (
            build_runtime_symbol_context,
        )

        symbol_context = build_runtime_symbol_context(
            active_symbol, runtime_id,
            exchange=exchange,
            market_type=market_type,
            exchange_symbol=exchange_symbol,
            runtime_instance_id=runtime_instance_id or runtime_id,
        )
        symbol_context_payload = (
            symbol_context.to_dict() if symbol_context is not None else None
        )
        microstructure_state = dict(microstructure_state)
        if symbol_context is not None:
            microstructure_state["symbol"] = symbol_context.symbol
            microstructure_state["runtimeId"] = symbol_context.runtime_id
            microstructure_state["runtimeSymbolContext"] = symbol_context_payload

        # WORK I Phase A (observational): observe the confirmed market-data
        # context (Stage 2) and feature/detector output (Stage 3) at the common
        # runtime boundary shared by the WS and PAPER production ingest paths.
        # Disabled by default, never raises and never alters the state.
        try:
            from backend.runtime.cycle_evidence_phase_a import (
                observe_feature_evidence,
                observe_market_context,
            )

            observe_market_context(microstructure_state, runtime=self)
            observe_feature_evidence(microstructure_state, runtime=self)
        except Exception:
            pass

        debug_result = build_runtime_debug_result()
        debug_result["runtimeSymbolContext"] = symbol_context_payload
        _record_runtime_stage(
            debug_result,
            "trading-runtime",
            status="ACTIVE",
        )
        # Strategy telemetry remains available without constructing the
        # archived AI adapter/consensus momentum pipeline.
        debug_result["momentumTrace"] = safe_debug({
            "sourceGenerator": (
                "MicrostructureStateBuilder.compute_momentum_persistence"
            ),
            "sourceField": "microstructure_state.momentumPersistence",
            "sourceValue": extract_value(
                microstructure_state,
                "momentumPersistence",
            ),
            "sourceComputation": extract_value(
                microstructure_state,
                "momentumPersistenceDebug",
            ),
        })
        debug_result["momentumPipelineTrace"] = None
        debug_result["priceHistoryTrace"] = safe_debug(extract_value(
            microstructure_state,
            "priceHistoryGenerationDebug",
        ))
        debug_result["aiMomentumTrace"] = None
        debug_result["liquidityInstabilityDebug"] = safe_debug(
            extract_value(
                microstructure_state,
                "liquidityInstabilityDebug",
            )
        )
        debug_result["liquidityDeteriorationDebug"] = safe_debug(
            extract_value(
                microstructure_state,
                "liquidityDeteriorationDebug",
            )
        )

        runtime_debug(
            "TradingRuntime received type=%s state=%s",
            type(microstructure_state).__name__,
            microstructure_state,
        )

        try:

            # Trading AI is an optional subsystem. No implementation is
            # installed and no archived heuristic is invoked or used as a
            # fallback by the production mainline.
            debug_result.update({
                "tradingAiMode": "OFF",
                "tradingAiStatus": "NOT_INSTALLED",
                "aiRuntimeReached": False,
                "aiDecision": None,
                "aiDirection": None,
                "aiConfidence": None,
                "aiHoldReason": None,
            })

            # ------------------------------------------------
            # Strategy Layer
            # ------------------------------------------------

            strategy_result = (
                self.strategy_engine
                .process_microstructure_strategy(
                    microstructure_state
                )
            )

            _record_strategy_debug(
                debug_result,
                strategy_result,
            )
            _record_runtime_stage(debug_result, "strategy-plugin")

            runtime_debug(
                "[STEP56-6][STRATEGY] %s",
                debug_result["strategyOutput"],
            )

            runtime_debug(
                "Strategy result=%s",
                strategy_result,
            )
            if not strategy_result["valid"]:

                return {
                    "valid": False,
                    "reason": "STRATEGY_FAILED",
                    **debug_result,
                }

            strategy_state = dict(strategy_result["strategy"])
            if symbol_context is not None:
                strategy_state["symbol"] = symbol_context.symbol
                strategy_state["runtimeId"] = symbol_context.runtime_id
                strategy_state["runtimeSymbolContext"] = symbol_context_payload

            # Authoritative mainline: Strategy → Money Management →
            # Governance → Execution. Trading AI is optional, OFF, and not
            # consulted as an approval or fallback authority.
            runtime_result = (
                self.execution_runtime.process_execution_runtime(
                    strategy_state,
                    governance_resolver=(
                        self.governance_runtime.process_governance
                    ),
                    current_exposure=0.0,
                    runtime_symbol_context=symbol_context_payload,
                )
            )

            for key in (
                "moneyManagementReached",
                "moneyManagementDecision",
                "governanceRuntimeReached",
                "governanceOutput",
                "governanceDecision",
                "governanceAllowed",
                "governanceBlockedReason",
            ):
                if key in runtime_result:
                    debug_result[key] = safe_debug(runtime_result.get(key))

            debug_result["governanceInput"] = safe_debug({
                "strategy_state": strategy_state,
                "tradingAiMode": "OFF",
                "runtimeSymbolContext": symbol_context_payload,
            })
            if runtime_result.get("governanceRuntimeReached"):
                _record_runtime_stage(
                    debug_result,
                    "governance-runtime",
                    reason=runtime_result.get("governanceBlockedReason"),
                )
            _record_runtime_stage(
                debug_result,
                "execution-runtime",
                reason=extract_value(
                    extract_value(runtime_result, "runtime", {}),
                    "reason",
                ),
            )

            runtime_debug(
                "Execution result=%s",
                runtime_result,
            )

            return _attach_runtime_debug(
                runtime_result,
                debug_result,
            )

        except Exception as e:

            self.runtime_healthy = False

            add_log(
                f"❌ TradingRuntime Error: {str(e)}",
                "error",
            )

            return {
                "valid": False,
                "reason": str(e),
                **debug_result,
            }


# ============================================================
# GLOBAL TRADING RUNTIME
# ============================================================

registry.trading_runtime = (
    TradingRuntime()
)
# ============================================================
# HEALTH CHECK
# ============================================================

@app.get("/health")
def health():

    return {

        "status": "ok",

        "runtimeHealthy": (
            registry.trading_runtime
            .runtime_healthy
        ),
    }

# ============================================================
# STARTUP EVENT
# ============================================================

@app.on_event("startup")
async def startup_event():
    add_log("🔥 API STARTED")
    add_log("🧠 Production Execution Cognition Runtime Active")
    mm_config_store = MoneyManagementConfigStore()
    startup_money_management_application(
        app,
        base_configuration_factory=(
            lambda: load_or_default_money_management_config(
                store=mm_config_store
            )
        ),
        logger=logger,
    )
    start_money_management_cash_flow_runtime(app, logger=logger)
    saved_mm_config_provider = lambda: get_money_management_config(app)
    get_bot_manager().configure_money_management_config_provider(
        saved_mm_config_provider
    )
    from backend.money_management.authority import get_authority

    get_bot_manager().configure_money_management_authority_provider(
        lambda: get_authority(app)
    )
    get_bot_manager().configure_production_ams_read_model(
        saved_mm_config_provider
    )
    from backend.auto_market_selection.paper_production import (
        attach_production_paper_auto_selection,
    )
    attach_production_paper_auto_selection(get_bot_manager())
    try:
        from pathlib import Path
        from backend.prop_trading.runtime_binding import prepare_prop_paper_runtime
        from backend.prop_trading.paper_profile_runtime import PaperProfileRuntime
        from backend.prop_trading.paper_profile_store import PaperProfileStore

        prop_paper_base_dir = Path(
            os.environ.get("TRADINGAI_PROP_PAPER_RUNTIME_DIR")
            or "/home/joe4410joe/tradingai_prod_v1.runtime"
        )
        # The profile must outlive a release switch, so it is pinned to the
        # stable runtime root instead of the versioned release directory.
        profile_path = os.environ.get(
            "TRADINGAI_PROP_PAPER_PROFILE_PATH"
        ) or str(prop_paper_base_dir / "prop_paper_profile.json")
        paper_profile_runtime = PaperProfileRuntime(
            app,
            store=PaperProfileStore(profile_path),
            engine_provider=lambda: getattr(get_bot_manager(), "engine", None),
            base_dir=prop_paper_base_dir,
        )
        register_paper_profile_runtime(app, paper_profile_runtime)
        prepare_prop_paper_runtime(
            app,
            getattr(get_bot_manager(), "engine", None),
            base_dir=prop_paper_base_dir,
        )
        paper_profile_runtime.restore()
    except Exception as exc:
        logger.error("PROP_PAPER_RUNTIME_BIND_FAILED: %s", exc)
    register_money_management_runtime_hook(
        app,
        get_bot_manager,
        logger=logger,
    )
    register_money_management_http_boundary(
        app,
        timeline_directory=resolve_money_management_timeline_directory(),
        capital_authority_provider=(
            lambda: get_bot_manager().get_official_mm_capital_authority()
        ),
        position_sizing_authority_provider=(
            lambda: get_bot_manager()
            .get_money_management_position_sizing_authority()
        ),
        config_store=mm_config_store,
    )
    register_money_management_execution_entry_gate(
        app,
        get_bot_manager,
    )
    try:
        from backend.supervisor.supervisor_control_plane import get_control_plane
        get_control_plane().start()
    except Exception as exc:
        logger.error("SUPERVISOR_MONITORING_START_FAILED: %s", exc)
    try:
        from backend.development_command.executor import get_task_controller
        get_task_controller().start()
    except Exception as exc:
        logger.error("DEVELOPMENT_COMMAND_WORKER_START_FAILED: %s", exc)


@app.on_event("shutdown")
async def shutdown_event():
    try:
        from backend.supervisor.supervisor_control_plane import get_control_plane
        get_control_plane().stop()
    except Exception as exc:
        logger.error("SUPERVISOR_MONITORING_STOP_FAILED: %s", exc)
    try:
        from backend.development_command.executor import get_task_controller
        get_task_controller().stop()
    except Exception as exc:
        logger.error("DEVELOPMENT_COMMAND_WORKER_STOP_FAILED: %s", exc)
    unregister_money_management_execution_entry_gate(app)
    unregister_money_management_http_boundary(app)
    unregister_money_management_runtime_hook(app, logger=logger)
    bot_manager = get_existing_bot_manager()
    if bot_manager is None:
        add_log("SHUTDOWN_SNAPSHOT_NOT_AVAILABLE: BOT_MANAGER_UNAVAILABLE")
        shutdown_money_management_application(app, logger=logger)
        return

    try:
        result = bot_manager.shutdown()
        safe_result = {
            "eventId": (
                result.get("eventId")
                if isinstance(result, dict)
                else "STOPPED_PAPER_SHUTDOWN_CAPTURE"
            ),
            "success": result.get("success") is True
            if isinstance(result, dict) else False,
            "completed": result.get("completed") is True
            if isinstance(result, dict) else False,
            "durablePersisted": result.get("durablePersisted") is True
            if isinstance(result, dict) else False,
            "stateUnknown": result.get("stateUnknown") is not False
            if isinstance(result, dict) else True,
            "reason": result.get("reason")
            if isinstance(result, dict) else "SHUTDOWN_RESULT_INVALID",
            "captureAttempted": result.get("captureAttempted") is True
            if isinstance(result, dict) else False,
            "captureSucceeded": result.get("captureSucceeded") is True
            if isinstance(result, dict) else False,
            "shutdownRuntimeInstanceId": result.get(
                "shutdownRuntimeInstanceId"
            ) if isinstance(result, dict) else None,
            "evidenceRuntimeInstanceId": result.get(
                "evidenceRuntimeInstanceId"
            ) if isinstance(result, dict) else None,
            "runtimeInstanceId": result.get("runtimeInstanceId")
            if isinstance(result, dict) else None,
            "generation": result.get("generation")
            if isinstance(result, dict) else None,
            "capturedAt": result.get("capturedAt")
            if isinstance(result, dict) else None,
            "originMode": result.get("originMode")
            if isinstance(result, dict) else "NO_DURABLE_EVIDENCE",
            "evidenceReused": result.get("evidenceReused") is True
            if isinstance(result, dict) else False,
        }
        logger.info(
            "Shutdown safety capture: %s",
            json.dumps(safe_result, sort_keys=True, separators=(",", ":")),
        )
    except Exception as exc:
        logger.error("SNAPSHOT_PERSIST_FAILED during shutdown: %s", exc)

    shutdown_money_management_application(app, logger=logger)


# ============================================================
# CORS
# ============================================================

app.add_middleware(
    CORSMiddleware,

    allow_origins=[

        "*",

    ],

    allow_credentials=True,

    allow_methods=["*"],

    allow_headers=["*"],
)

# ============================================================
# OPERATOR AUTHENTICATION
# ============================================================

_auth_config = load_operator_auth_config()
_auth_configured = (
    _auth_config.credential_hash is not None
    and _auth_config.session_secret is not None
)

if _auth_configured:
    try:
        _session_manager = OperatorSessionManager(
            _auth_config.session_secret,
            _auth_config.session_ttl_seconds,
        )
        _authenticator = OperatorAuthenticator(_auth_config.credential_hash)
    except ValueError:
        _auth_configured = False

if _auth_configured:
    app.add_middleware(
        OperatorSessionMiddleware,
        session_manager=_session_manager,
        config=_auth_config,
    )

    _csrf_protected = frozenset({
        "/api/development-command/tasks",
        "/api/development-command/bc-ingestion/run",
        "/api/development-command/development-tasks",
        # Supervisor monitoring manual trigger (default OFF; CSRF required).
        "/api/supervisor/monitoring/run-once",
        "/api/auth/logout",
        "/api/ai-advisor/conversation",
        "/api/bot/start",
        "/api/bot/stop",
        "/api/bot/loop/start",
        "/api/bot/loop/stop",
        "/api/bot/live-auto/approve",
        "/api/bot/live-auto/start",
        "/api/bot/live-auto/stop",
        "/api/bot/live-order-entry/arm",
        "/api/bot/live-order-entry/disarm",
        "/api/bot/control",
        "/api/bot/manual-trade",
        # FIX-R5: execution read surfaces are operator-session protected.  They
        # are GET-only, so the CSRF layer never applies to them (safe methods
        # bypass it); they are listed so this set stays a superset of the
        # operator-protected surface, which keeps the invariant test exact.
        "/api/bot/status",
        "/api/bot/manual-trade/preparation",
        "/api/bot/saved-mode",
        "/api/bot/set_mode",
        "/api/bot/paper-account/capital",
        "/api/money-management/configuration",
        "/api/money-management/recovery/live-peak-authority",
        "/api/parameter-settings/configuration",
        "/api/parameter-settings/persist-baseline",
        "/api/governance/mode",
        "/api/governance/execution",
        "/api/governance/risk-profile",
        "/api/governance/emergency-stop",
        "/api/governance/emergency-orchestrate",
        "/api/governance/emergency/unlock",
        "/api/governance/emergency/retry",
        "/api/runtime/stopped-paper-safety/refresh",
        "/api/runtime/paper-auto/start",
        "/api/runtime/paper-auto/cycle",
        "/api/runtime/paper-auto/stop",
        "/api/runtime/paper-auto/observe",
        "/api/runtime/paper-auto/reselect",
        "/api/prop-accounts/synthetic/accounts",
        "/api/prop-accounts/synthetic/accounts/revise",
        "/api/prop-accounts/synthetic/evaluate",
        "/api/prop-accounts/hyro-trial/refresh",
        "/api/prop-configuration/configuration",
        # Account registry mutations (operator session + CSRF required).
        "/api/accounts/registry/register",
        "/api/accounts/registry/verify",
        "/api/accounts/registry/refresh",
        "/api/accounts/registry/lifecycle",
        # Explicit Hyro execution-account binding (operator session + CSRF).
        "/api/prop-accounts/execution-binding",
        "/api/prop-accounts/execution-binding/clear",
        # Hyro automation lifecycle (operator session + CSRF).  START/STOP and
        # reconcile change runtime authority, so they are protected exactly like
        # the BOT lifecycle routes above.
        "/api/prop-accounts/hyro-automation/start",
        "/api/prop-accounts/hyro-automation/stop",
        "/api/prop-accounts/hyro-automation/reconcile",
        # PROP runtime application record (operator session + CSRF).
        "/api/prop-configuration/configuration/apply",
        # Knowledge Hub operator-login maintenance (write authorization).
        "/api/knowledge-hub/g12/approve",
        "/api/knowledge-hub/g12/import",
        "/api/knowledge-hub/sources",
    })
    app.add_middleware(
        OperatorCsrfProtection,
        csrf_required_paths=_csrf_protected,
    )
else:
    _session_manager = None
    _authenticator = None

# ============================================================
# API IMPORTS
# ============================================================

# ------------------------------------------------------------
# API
# ------------------------------------------------------------

from backend.api import bot_api
from backend.api import summary_api
from backend.api import risk as risk_api
from backend.api import websocket as websocket_api
from backend.api import result as result_api
from backend.api.money_management import (
    router as money_management_router,
)

from backend.api.parameter_settings import (
    router as parameter_settings_router,
)

from backend.api.trade_history import (
    router as trade_history_router,
)

from backend.api.trade_preview import (
    router as preview_router
)

from backend.api.logs import (
    router as logs_router
)

# ------------------------------------------------------------
# ROUTERS
# ------------------------------------------------------------

from backend.routers.mode import (
    router as mode_router
)

from backend.routers.portfolio import (
    router as portfolio_router
)

from backend.routers.config import (
    router as config_router
)

from backend.routers import positions
# ============================================================
# ROUTER REGISTRATION
# ============================================================

# ------------------------------------------------------------
# GOVERNANCE
# ------------------------------------------------------------

app.include_router(
    governance_router
)

app.include_router(
    runtime_api_router
)

app.include_router(
    money_management_router
)

app.include_router(
    parameter_settings_router
)

app.include_router(
    trade_history_router
)

app.include_router(
    create_recorder_proxy_router()
)

app.include_router(create_prop_synthetic_router())
app.include_router(create_prop_configuration_router())
app.include_router(create_prop_paper_protection_router())
app.include_router(create_prop_paper_profile_router())
app.include_router(create_hyro_trial_read_router())
app.include_router(create_hyro_observation_read_router())
app.include_router(create_account_registry_router())
# Explicit operation-account binding for the Hyro route.  It names one
# registered PROP account; it starts nothing and grants no authority.
app.include_router(create_execution_binding_router())
# PROP BOT lifecycle (BOT / MANUAL shared execution boundary). The service is
# fail-closed: /start requires a RUNNING paper BotManager with execution
# disabled, no unresolved prior journal entry, and provider capabilities that
# admit entries. Mounting the router does not grant any execution authority.

# FIX-R2 wiring: a Hyro-routed MANUAL entry must name the PROP configuration
# revision it was built against.  The provider resolves at most one
# applied-and-verified configuration; anything else (none, several, unreadable)
# returns None and the entry is denied instead of executing against an unknown
# contract.
#
# FIX-U1: this block used to swallow every failure with a bare ``pass``, which
# left the manager with no provider and no way to tell "never attempted" from
# "attempted and failed".  The outcome is now recorded as a non-secret status
# and logged, so an operator can see *that* wiring failed without learning any
# value from it.  Both routes refuse without the provider: MANUAL denies an
# entry, and (FIX-U1) BOT start refuses because the binding is NOT_CONFIGURED.
# A partially configured environment still must not fail the whole application.
PROP_CONFIGURATION_AUTHORITY_STATUS = "prop_configuration_authority_status"


def wire_prop_configuration_authority(target_app) -> str:
    """Wire the PROP configuration authority and record the outcome.

    Returns ``"WIRED"`` or ``"WIRING_FAILED"`` and mirrors that value onto
    ``target_app.state`` so a read-only status surface can report it.  Only the
    exception *class* is logged: a message can carry a path, an identifier or a
    secret, and this value is meant to be safe to expose.
    """

    try:
        from backend.bot_manager import get_bot_manager as _get_bot_manager
        from backend.prop_trading.configuration_store import (
            PropConfigurationStore as _PropConfigurationStore,
        )
        from backend.prop_trading.prop_runtime_application import (
            resolve_application_store as _resolve_application_store,
        )
        from backend.prop_trading.prop_runtime_authority import (
            build_configuration_authority_provider as _build_config_authority,
        )
        from backend.prop_trading.execution_account_binding import (
            resolve_store as _resolve_binding_store,
        )

        _get_bot_manager().set_configuration_authority_provider(
            _build_config_authority(
                configuration_store=_PropConfigurationStore(),
                application_store=_resolve_application_store(),
                # The armed account is the only source of truth for "which
                # account is this runtime?", so the MANUAL gate compares the
                # request's contract against *that* account's contract instead
                # of trusting the account the request names.
                execution_binding_store=_resolve_binding_store(),
            )
        )
    except Exception as _wiring_error:
        # The manager keeps its fail-closed default (no provider => Hyro MANUAL
        # entries are denied and Hyro START is refused).
        setattr(
            target_app.state, PROP_CONFIGURATION_AUTHORITY_STATUS, "WIRING_FAILED"
        )
        logger.warning(
            "PROP configuration authority not wired (%s); Hyro START and MANUAL "
            "entry will refuse with HYRO_RUNTIME_CONFIGURATION_NOT_APPLIED / "
            "CONFIGURATION_CONTEXT_UNAVAILABLE.",
            type(_wiring_error).__name__,
        )
        return "WIRING_FAILED"
    setattr(target_app.state, PROP_CONFIGURATION_AUTHORITY_STATUS, "WIRED")
    return "WIRED"


wire_prop_configuration_authority(app)

app.include_router(trading_trace_router)

app.include_router(supervisor_router)
app.include_router(development_command_router)
app.include_router(development_command_task_router)

_ai_advisor_production = build_ai_advisor_production_composition(
    provider_interaction_policy=ProviderInteractionPolicy.INTERACTIVE,
    config_loader=EnvironmentProductionConfigLoader(),
    authentication_credential_loader=EnvironmentCredentialLoader(
        ("AI_ADVISOR_AUTH_TOKEN",),
    ),
    provider_credential_loader=EnvironmentCredentialLoader(
        ("OPENAI_API_KEY",),
    ),
    allowed_authentication_credential_ids=(
        "AI_ADVISOR_AUTH_TOKEN",
    ),
    allowed_provider_credential_ids=(
        "OPENAI_API_KEY",
    ),
    failure_observation_sink=StructuredLoggingProviderFailureObservationSink(),
    semantic_validation_observation_sink=(
        StructuredLoggingSemanticValidationObservationSink()
    ),
    response_safety_observation_sink=(
        StructuredLoggingResponseSafetyRejectionObservationSink()
    ),
)

app.include_router(
    create_runtime_router(
        _ai_advisor_production.apiComposition,
    ),
    prefix="/api/ai-advisor",
)

app.include_router(
    create_advice_router(
        _ai_advisor_production.apiComposition,
    ),
    prefix="/api/ai-advisor",
)

_ai_advisor_browser_config = load_browser_gateway_config()
app.include_router(
    create_browser_gateway_router(
        AdvisorBrowserGatewayComposition(
            config=_ai_advisor_browser_config,
            service=_ai_advisor_production.apiComposition.service,
            rateLimiter=AdvisorRateLimiter(
                limit=_ai_advisor_production.apiComposition.config.rateLimitRequests,
                window_seconds=(
                    _ai_advisor_production.apiComposition.config.rateLimitWindowSeconds
                ),
                clock=time.monotonic,
            ),
            concurrencyLimiter=AdvisorConcurrencyLimiter(
                limit=_ai_advisor_production.apiComposition.config.concurrencyLimit,
                acquire_timeout_seconds=(
                    _ai_advisor_production.apiComposition.config
                    .concurrencyAcquireTimeoutSeconds
                ),
            ),
            externalStatus=(
                "AVAILABLE"
                if (
                    _ai_advisor_production.operationalStatus.networkReady is True
                    and _ai_advisor_production.operationalStatus.providerReady is True
                )
                else "OFFLINE"
            ),
            approvedSpecifications=load_authoritative_specifications(),
            runtimeMmBoundaryProvider=lambda: getattr(
                getattr(app, "state", None),
                MONEY_MANAGEMENT_HTTP_BOUNDARY_ATTRIBUTE,
                None,
            ),
        )
    )
)
app.add_middleware(AdvisorGatewayPreflightDenyMiddleware)

if _auth_configured and _authenticator is not None and _session_manager is not None:
    app.include_router(
        create_operator_auth_router(
            _authenticator,
            _session_manager,
            _auth_config,
        ),
    )

# ------------------------------------------------------------
# KNOWLEDGE HUB OPERATOR MAINTENANCE
# Disabled by default. When enabled, uses the existing Operator
# session + CSRF path, not a separate password or manual HMAC.
# ------------------------------------------------------------

from backend.knowledge_hub.operator_ops import (
    create_knowledge_hub_ops_router,
    load_knowledge_hub_ops_config,
)

_knowledge_ops_config = load_knowledge_hub_ops_config()
if (
    _auth_configured
    and _authenticator is not None
    and _session_manager is not None
    and _knowledge_ops_config.enabled
):
    app.include_router(
        create_knowledge_hub_ops_router(_knowledge_ops_config),
    )

# ------------------------------------------------------------
# BOT
# ------------------------------------------------------------

app.include_router(
    bot_api.router,
    prefix="/api/bot"
)

app.include_router(
    summary_api.router,
    prefix="/api/bot"
)

app.include_router(
    result_api.router,
    prefix="/api/bot"
)

# ------------------------------------------------------------
# MODE
# ------------------------------------------------------------

app.include_router(
    mode_router,
    prefix="/api/bot"
)

# ------------------------------------------------------------
# PORTFOLIO
# ------------------------------------------------------------

app.include_router(
    portfolio_router,
    prefix="/api/bot"
)

# ------------------------------------------------------------
# POSITIONS
# ------------------------------------------------------------

app.include_router(
    positions.router,
    prefix="/api"
)

# ------------------------------------------------------------
# TRADE PREVIEW
# ------------------------------------------------------------

app.include_router(
    preview_router,
    prefix="/api/bot"
)

# ------------------------------------------------------------
# RISK
# ------------------------------------------------------------

try:

    app.include_router(
        risk_api.router,
        prefix="/api/bot"
    )

except Exception:

    pass

# ------------------------------------------------------------
# CONFIG
# ------------------------------------------------------------

app.include_router(
    config_router
)

# ------------------------------------------------------------
# WEBSOCKET
# ------------------------------------------------------------

app.include_router(
    websocket_api.router
)

# ------------------------------------------------------------
# LOGS
# ------------------------------------------------------------

app.include_router(
    logs_router,
    prefix="/api"
)

# ------------------------------------------------------------
# OBSERVATION OIDC
# Registration is not activation.  The loader enables the feature
# only when TRADINGAI_OBSERVATION_OIDC_ENABLED is exactly "true"
# and the remaining settings validate.  Credentials alone do not
# turn it on.  No secret file is read here.
# ------------------------------------------------------------

from backend.observation_auth.oidc_mount import mount_observation_oidc
from backend.observation_auth.oidc_settings import load_observation_oidc_settings

mount_observation_oidc(app, load_observation_oidc_settings().config)

# ------------------------------------------------------------
# AI CONTEXT
# Read-only operator routes. Registration does not start runtime.
# ------------------------------------------------------------

from backend.context.api_router import context_router

app.include_router(context_router)

# ============================================================
# ROOT
# ============================================================

@app.get("/")
def root():

    return {

        "status": "ok",

        "runtime": (
            "production_execution_cognition"
        ),
    }
