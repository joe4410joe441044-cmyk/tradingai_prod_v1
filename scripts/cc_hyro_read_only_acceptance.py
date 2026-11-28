#!/usr/bin/env python3
"""Bounded authenticated read-only acceptance for the Hyro runtime wiring.

This entrypoint exercises the *already accepted* Work CC pipeline with official
Hyro reads and the frozen FF-02 selection boundary:

    official challenge/account
    -> official instrument universe
    -> explicit Bybit Demo market-data availability gate
    -> authoritative MM/PROP inputs
    -> select_provider_market (ranked selection)
    -> execution-time revalidation
    -> existing Micro Edge decision

It is decision-only.  It cannot preview, place, cancel or close anything: the
transport is doubly wrapped by an explicit read allowlist and the accepted
``ObservationOnlyTransport`` boundary.  No Bybit credential is read, no order
adapter is constructed and no Production state is touched.

The Bybit Demo public market-data source is intentionally *not* manufactured here.
The repository has no verified live market-data adapter, so the acceptance run
records ``MARKET_DATA_SOURCE_UNAVAILABLE`` and the selection correctly fails
closed to ``NO_EXECUTABLE_SYMBOL`` instead of inventing prices or forcing a
symbol.  A non-selected result is a valid acceptance outcome when the evidence
is complete and the reason codes are explicit.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
import getpass
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
from typing import Any, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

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
from backend.auto_market_selection.hyro_official_data import (
    BYBIT_DEMO_DATA_VENUE,
    BybitDemoMarketDataProducer,
    HyroOfficialUniverseProducer,
    account_environment,
)
from backend.execution.hyro_mcp_http_transport import (
    HYRO_OFFICIAL_MCP_ENDPOINT,
    HyroMcpHttpConfig,
    HyroMcpHttpTransport,
)
from backend.prop_trading.hyro_bounded_trial_runner import BoundedTrialError
from backend.prop_trading.hyro_market_strategy_cycle import (
    HyroUniverseProvider,
    UNIVERSE_SCOPE_PROVIDER,
    plan_entry_decision,
)
from backend.prop_trading.hyro_provider_runtime import (
    HyroProviderSelectionRuntime,
    OfficialAccountDetail,
    official_account_inputs,
)
from backend.prop_trading.hyro_strategy_session import (
    ObservationOnlyTransport,
    SESSION_MODE_OBSERVATION,
    StrategySessionPolicy,
)
from scripts.cc_hyro_bounded_trial_runner import _MemoryCredential
from scripts.cc_hyro_universe_observation_runner import (
    FORBIDDEN_TOOLS,
    OBSERVATION_TOOLS,
    _account_view,
    _read_pages,
)


MAX_TOOL_CALLS = 32
MAX_INSTRUMENT_PAGES = 5
MAX_LIST_PAGES = 5
TIMEOUT_SECONDS = 5
ACCEPTANCE_TIMEOUT_SECONDS = 180
MARKET_DATA_SOURCE_REASON = "BYBIT_DEMO_PUBLIC_MARKET_DATA_SOURCE_UNAVAILABLE"
OFFICIAL_READ_VENUE = "HYRO_MCP"
OUTPUT_DIRECTORY = REPO_ROOT / "tmp" / "chatgpt_reviews"


class AcceptanceError(RuntimeError):
    def __init__(self, safe_code: str) -> None:
        self.safe_code = safe_code
        super().__init__(safe_code)


class BoundedReadOnlyTransport:
    """Hard read allowlist plus a total tool-call bound; no retry."""

    read_only = True

    def __init__(self, inner: Any, *, max_calls: int = MAX_TOOL_CALLS) -> None:
        self._inner = inner
        self._max_calls = int(max_calls)
        self.calls: list[str] = []
        self.rejected: list[str] = []
        self.preview_calls = 0
        self.mutation_calls = 0

    def initialize_and_list_tools(self):
        return self._inner.initialize_and_list_tools()

    def call_tool_object(self, name: str, arguments: Mapping[str, Any]):
        if name in FORBIDDEN_TOOLS:
            self.rejected.append(name)
            if name == "preview_order":
                self.preview_calls += 1
            else:
                self.mutation_calls += 1
            raise AcceptanceError("HYRO_ACCEPTANCE_MUTATION_BLOCKED")
        if name not in OBSERVATION_TOOLS:
            self.rejected.append(name)
            raise AcceptanceError("HYRO_ACCEPTANCE_TOOL_NOT_ALLOWED")
        if len(self.calls) >= self._max_calls:
            raise AcceptanceError("HYRO_ACCEPTANCE_CALL_LIMIT")
        self.calls.append(name)
        return self._inner.call_tool_object(name, arguments)


class UnavailableBybitDemoSource:
    """Explicit unavailable source: never invents or relabels market data."""

    data_venue = BYBIT_DEMO_DATA_VENUE
    reason = MARKET_DATA_SOURCE_REASON

    def snapshot(
        self, symbols: Sequence[str], *, now: datetime,
    ) -> Mapping[str, Any]:
        return {}


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise TypeError("timezone-aware datetime required")
    return value.astimezone(timezone.utc)


def _phase_from_stage(stage_type: object) -> PropPhase:
    text = str(stage_type or "").strip().upper()
    if "FREE" in text:
        return PropPhase.FREE_TRIAL
    if "CHALLENGE" in text or "EVALUATION" in text:
        return PropPhase.CHALLENGE
    if "VERIF" in text:
        return PropPhase.VERIFICATION
    if "FUND" in text:
        return PropPhase.FUNDED
    return PropPhase.UNKNOWN


def _identity(now: datetime, *, phase: PropPhase) -> AccountIdentity:
    return AccountIdentity(
        schema_version="tradingai-account-identity/v1",
        account_id=AccountId.new(),
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.BYBIT_DEMO,
        lifecycle_state=AccountLifecycleState.REGISTERED,
        revision=1,
        created_at=now,
        updated_at=now,
        prop_program=PropProgram.HYROTRADER,
        prop_phase=phase,
    )


def _encode(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return _utc(value).isoformat().replace("+00:00", "Z")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return {str(key): _encode(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_encode(item) for item in value]
    return value


def _provider_selection_summary(result: Any) -> dict:
    return _encode({
        "status": getattr(getattr(result, "status", None), "value", None),
        "provider": getattr(result, "provider", None),
        "executionVenue": getattr(result, "execution_venue", None),
        "marketDataVenue": getattr(result, "market_data_venue", None),
        "stage": getattr(result, "stage", None),
        "ruleRevision": getattr(result, "rule_revision", None),
        "universeRevision": getattr(result, "universe_revision", None),
        "completeness": getattr(result, "completeness", None),
        "selectedSymbol": getattr(result, "selected_symbol", None),
        "selectedRank": getattr(result, "selected_rank", None),
        "fallbackApplied": getattr(result, "fallback_applied", None),
        "propRequired": getattr(result, "prop_required", None),
        "propEligible": getattr(result, "prop_eligible", None),
        "rankedSymbols": list(getattr(result, "ranked_symbols", ()) or ()),
        "reasonCodes": list(getattr(result, "reason_codes", ()) or ()),
        "orderAuthority": False,
        "orderCreated": False,
        "orderSubmitted": False,
        "requiresExecutionTimeRevalidation": True,
    })


def _trial_fingerprint(trial_id: str) -> str:
    return hashlib.sha256(trial_id.encode("utf-8")).hexdigest()[:16]


def build_acceptance(
    transport: BoundedReadOnlyTransport,
    trial_id: str,
    *,
    clock=lambda: datetime.now(timezone.utc),
) -> dict:
    now = _utc(clock())
    discovery = transport.initialize_and_list_tools()
    tool_names = {
        getattr(tool, "name", None) for tool in getattr(discovery, "tools", ())
    }
    missing = sorted(set(OBSERVATION_TOOLS) - tool_names)
    if missing:
        raise AcceptanceError("HYRO_ACCEPTANCE_TOOL_MISSING")

    challenge, _format = transport.call_tool_object(
        "get_challenge", {"challengePublicId": trial_id},
    )
    if not isinstance(challenge, Mapping) or challenge.get("publicId") != trial_id:
        raise AcceptanceError("HYRO_ACCEPTANCE_IDENTITY_MISMATCH")
    challenge_status = str(challenge.get("status") or "").strip()
    if challenge_status.lower() != "active":
        raise AcceptanceError("HYRO_ACCEPTANCE_CHALLENGE_NOT_ACTIVE")
    stage = challenge.get("currentStage")
    if not isinstance(stage, Mapping):
        stage = challenge.get("stage")
    stage_id = stage.get("publicId") if isinstance(stage, Mapping) else None
    stage_type = stage.get("type") if isinstance(stage, Mapping) else None
    if not isinstance(stage_id, str) or not stage_id.strip():
        raise AcceptanceError("HYRO_ACCEPTANCE_STAGE_UNKNOWN")

    metrics: Mapping[str, Any] | None = None
    metrics_reason = None
    try:
        payload, _format = transport.call_tool_object(
            "get_stage_metrics",
            {"stagePublicId": stage_id, "period": "all"},
        )
    except AcceptanceError:
        raise
    except Exception:
        metrics_reason = "METRICS_READ_FAILED"
    else:
        if isinstance(payload, Mapping):
            metrics = payload
        else:
            metrics_reason = "METRICS_CONTAINER_UNCONFIRMED"

    positions_result = _read_pages(
        transport, "list_positions",
        {"challengePublicId": trial_id}, max_pages=MAX_LIST_PAGES,
    )
    orders_result = _read_pages(
        transport, "list_open_orders",
        {"challengePublicId": trial_id}, max_pages=MAX_LIST_PAGES,
    )
    account, completeness = _account_view(
        challenge=challenge,
        metrics=metrics,
        positions_result=positions_result,
        orders_result=orders_result,
        now=now,
    )

    identity = _identity(now, phase=_phase_from_stage(stage_type))
    reader = HyroUniverseProvider(
        transport,
        trial_public_id=trial_id,
        clock=clock,
        allowlist=(),
        scope=UNIVERSE_SCOPE_PROVIDER,
        max_pages=MAX_INSTRUMENT_PAGES,
    )
    universe_producer = HyroOfficialUniverseProducer(
        account_identity=identity,
        universe_reader=reader,
        clock=clock,
        universe_revision=f"hyro-provider-read-{_trial_fingerprint(trial_id)}",
        rule_revision=None,
        instrument_authority=None,
        max_age_seconds=120,
    )
    universe = universe_producer.fetch(now=now)

    source = UnavailableBybitDemoSource()
    market_producer = BybitDemoMarketDataProducer(
        source, execution_venue=identity.execution_venue.value,
    )
    observations = tuple(
        market_producer.produce(universe.execution_symbols, now=now).values()
    )

    detail = OfficialAccountDetail(
        available_margin=None,
        open_exposure=None,
        position_capacity=None,
        pending_orders=account.open_order_count,
        challenge_eligible=(
            bool(account.target_active) if account.complete else None
        ),
        daily_loss_limit=None,
        maximum_drawdown=None,
        maximum_leverage=None,
        observed_at=account.observed_at,
        freshness="FRESH" if account.complete else "UNKNOWN",
        provenance="HYRO_OFFICIAL_ACCOUNT_READ_OBSERVATION",
        reason_codes=(
            "AVAILABLE_MARGIN_UNKNOWN",
            "OPEN_EXPOSURE_UNKNOWN",
            "POSITION_CAPACITY_UNKNOWN",
            "PROP_RULE_AUTHORITY_UNAVAILABLE",
        ),
    )

    policy = StrategySessionPolicy(
        max_cycles=1,
        max_session_seconds=120,
        max_monitor_seconds=30,
        session_mode=SESSION_MODE_OBSERVATION,
        symbol_allowlist=tuple(universe.execution_symbols),
    )

    def account_inputs_provider(*, identity, account, now):
        return official_account_inputs(
            account_identity=identity,
            account=account,
            detail=detail,
            rule_revision=None,
            now=now,
        )

    runtime = HyroProviderSelectionRuntime(
        account_identity=identity,
        universe_producer=universe_producer,
        market_data_venue=BYBIT_DEMO_DATA_VENUE,
        account_inputs_provider=account_inputs_provider,
        prop_evaluation_provider=None,
        policy=policy,
        clock=clock,
    )
    try:
        provider_result = runtime.evaluate(
            account=account, universe=universe,
            observations=observations, now=now,
        )
        gate = runtime.revalidate(
            provider_result, account=account, observations=observations,
            universe=universe, now=now,
        )
        if not gate.get("actionable", False):
            provider_result = runtime.block(
                provider_result, gate.get("reasons", ()),
            )
        decision = plan_entry_decision(
            observations, account=account, now=now, policy=policy,
            provider_selection=provider_result,
        )
    except Exception:
        raise AcceptanceError("HYRO_ACCEPTANCE_PIPELINE_FAILED") from None

    return _encode({
        "acceptanceVersion": "cc-hyro-read-only-acceptance/v1",
        "source": "HYRO_OFFICIAL_MCP_READ_ONLY",
        "generatedAtUtc": now,
        "target": {
            "provider": "HYROTRADER",
            "accountType": identity.account_type.value,
            "executionMode": identity.execution_mode.value,
            "executionVenue": identity.execution_venue.value,
            "officialReadVenue": OFFICIAL_READ_VENUE,
            "accountEnvironment": account_environment(identity),
            "propProgram": identity.prop_program.value,
            "propPhase": identity.prop_phase.value,
            "accountScope": "CURRENT_TRIAL_ONLY",
            "trialFingerprint": _trial_fingerprint(trial_id),
            "identityVerified": True,
            "challengeStatus": challenge_status,
            "stagePresent": True,
            "stageType": stage_type if isinstance(stage_type, str) else "UNKNOWN",
        },
        "universe": {
            "status": universe.status,
            "scope": universe.scope,
            "source": universe.source,
            "accountScope": universe.account_scope,
            "accountVerified": universe.account_verified,
            "completeness": universe.provider_snapshot.completeness.value,
            "providerComplete": universe.provider_complete,
            "instrumentCount": len(universe.instruments),
            "symbols": list(universe.symbols),
            "rejections": {
                str(symbol): list(reasons)
                for symbol, reasons in dict(universe.rejections).items()
            },
            "pages": universe.pages,
            "reasonCodes": list(universe.reason_codes),
            "restrictionRevision": universe.restriction_revision,
        },
        "instrumentMetadata": {
            "officialFieldsAvailable": [
                "symbol", "exchangeSymbol", "contractType", "qtyStep",
                "minOrderQty", "maxOrderQty", "maxMarketOrderQty",
                "minNotional", "tickSize", "statusAtRead", "observedAt",
            ],
            "officialFieldsUnavailable": [
                "category", "quantityUnit", "baseAsset", "quoteAsset",
                "settleAsset", "contractMultiplier", "maximumLeverage",
                "makerFee", "takerFee", "accountEligible",
                "perAccountInstrumentRestriction",
            ],
            "bybitInstrumentMetadata": "UNSUPPORTED_NO_VERIFIED_ENDPOINT",
        },
        "marketData": {
            "executionVenue": identity.execution_venue.value,
            "dataVenue": BYBIT_DEMO_DATA_VENUE,
            "available": bool(observations),
            "reason": None if observations else MARKET_DATA_SOURCE_REASON,
            "observationCount": len(observations),
            "compatibilityEvaluated": 0,
            "compatibilityStatus": "UNKNOWN",
            "kuCoinDataUsed": False,
        },
        "account": {
            "complete": account.complete,
            "targetActive": account.target_active,
            "equity": account.equity,
            "currentLoss": account.current_loss,
            "violationCount": account.violation_count,
            "openOrderCount": account.open_order_count,
            "positionCount": len(account.positions),
            "availableMargin": None,
            "exposure": None,
            "reasons": list(account.reasons),
            "completeness": completeness,
            "metricsReason": metrics_reason,
        },
        "prop": {
            "authority": "UNAVAILABLE",
            "ruleRevision": None,
            "reason": "PROP_RULE_AUTHORITY_UNAVAILABLE",
        },
        "providerSelection": _provider_selection_summary(provider_result),
        "executionRevalidation": _encode(gate),
        "microEdge": {
            "status": decision.status,
            "reason": decision.reason,
            "signal": decision.signal.to_dict() if decision.signal else None,
            "sizing": decision.sizing.to_dict() if decision.sizing else None,
            "orderSent": False,
        },
        "orderAuthority": False,
        "safety": {
            "previewCallCount": transport.preview_calls,
            "mutationCallCount": transport.mutation_calls,
            "orderCallCount": 0,
            "cancelCallCount": 0,
            "closeCallCount": 0,
            "protectionCallCount": 0,
            "leverageChangeCount": 0,
            "productionImpact": "NONE",
            "rawPayloadStored": False,
            "bybitCredentialRead": False,
        },
        "limits": {
            "maxToolCalls": MAX_TOOL_CALLS,
            "maxInstrumentPages": MAX_INSTRUMENT_PAGES,
            "maxListPages": MAX_LIST_PAGES,
            "timeoutSeconds": TIMEOUT_SECONDS,
            "acceptanceTimeoutSeconds": ACCEPTANCE_TIMEOUT_SECONDS,
            "maxDiscoveryRequests": 3,
            "maxAuthenticatedRequests": MAX_TOOL_CALLS,
            "autoRetry": "NONE",
            "concurrentConnections": 1,
        },
    })


def _failure_payload(
    error: AcceptanceError,
    transport: BoundedReadOnlyTransport,
    *,
    clock=lambda: datetime.now(timezone.utc),
) -> dict:
    return _encode({
        "acceptanceVersion": "cc-hyro-read-only-acceptance/v1",
        "source": "HYRO_OFFICIAL_MCP_READ_ONLY",
        "generatedAtUtc": _utc(clock()),
        "safeStatus": "FAILED_SAFE",
        "safeErrorCode": error.safe_code,
        "authority": "NONE",
        "orderAuthority": False,
        "safety": {
            "previewCallCount": transport.preview_calls,
            "mutationCallCount": transport.mutation_calls,
            "orderCallCount": 0,
            "cancelCallCount": 0,
            "closeCallCount": 0,
            "productionImpact": "NONE",
            "rawPayloadStored": False,
            "bybitCredentialRead": False,
        },
    })


def write_acceptance_state(
    payload: Mapping[str, Any],
    *,
    directory: Path | None = None,
    stamp: str | None = None,
) -> Path:
    directory = directory or OUTPUT_DIRECTORY
    directory.mkdir(parents=True, exist_ok=True)
    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
    base = f"cc_hyro_read_only_acceptance_{stamp}"
    body = (json.dumps(payload, sort_keys=True) + "\n").encode("utf-8")
    temporary = directory / f".{base}.{os.getpid()}.tmp"
    descriptor = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600,
    )
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    suffix = 0
    while True:
        name = f"{base}{'' if suffix == 0 else f'_{suffix}'}.json"
        path = directory / name
        if not path.exists():
            temporary.replace(path)
            return path
        suffix += 1


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _interrupted(_signum, _frame):
    raise KeyboardInterrupt


def _time_limit(_signum, _frame):
    raise AcceptanceError("HYRO_ACCEPTANCE_TIME_LIMIT")


def main(argv: Sequence[str] | None = None) -> int:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        print("FAILED_SAFE_CODE=TTY_REQUIRED", file=sys.stderr)
        return 2
    signal.signal(signal.SIGINT, _interrupted)
    signal.signal(signal.SIGTERM, _interrupted)
    signal.signal(signal.SIGALRM, _time_limit)
    signal.alarm(ACCEPTANCE_TIMEOUT_SECONDS)
    token = getpass.getpass("Hyro Trading ON token (hidden): ")
    trial_id = getpass.getpass("Hyro Trial public ID (hidden): ")
    if not token or not trial_id:
        signal.alarm(0)
        print("FAILED_SAFE_CODE=HYRO_ACCEPTANCE_INPUT_REQUIRED", file=sys.stderr)
        return 2
    bounded = BoundedReadOnlyTransport(ObservationOnlyTransport(
        HyroMcpHttpTransport(
            HyroMcpHttpConfig(
                credential_reference="HYRO_MCP_TRADING_TOKEN",
                endpoint=HYRO_OFFICIAL_MCP_ENDPOINT,
                allow_network=True,
                timeout_seconds=TIMEOUT_SECONDS,
                max_tool_pages=1,
            ),
            _MemoryCredential(token),
            allowed_tool_names=OBSERVATION_TOOLS,
        )
    ))
    try:
        payload = build_acceptance(bounded, trial_id)
    except AcceptanceError as error:
        payload = _failure_payload(error, bounded)
        result = 2
    except KeyboardInterrupt:
        signal.alarm(0)
        print("FAILED_SAFE_CODE=HYRO_ACCEPTANCE_INTERRUPTED", file=sys.stderr)
        return 2
    except Exception:
        payload = _failure_payload(
            AcceptanceError("HYRO_ACCEPTANCE_FAILED"), bounded,
        )
        result = 2
    else:
        payload["toolCallCount"] = len(bounded.calls)
        payload["toolCalls"] = ",".join(bounded.calls) or "NONE"
        payload["authenticatedExternalCallCount"] = len(bounded.calls)
        payload["safeStatus"] = (
            "ACCEPTED_READ_ONLY"
            if payload["providerSelection"]["status"]
            in {
                "SELECTED", "NO_EXECUTABLE_SYMBOL", "NO_RANKABLE_MARKET",
                "NO_ELIGIBLE_MARKET", "UNAVAILABLE",
            }
            else "OBSERVED_PARTIAL"
        )
        result = 0
    signal.alarm(0)
    path = write_acceptance_state(payload)
    print(f"ACCEPTANCE_STATUS={payload.get('safeStatus')}")
    print(
        "IDENTITY_VERIFIED="
        + str(payload.get("target", {}).get("identityVerified", False))
    )
    print(
        "PROVIDER_SELECTION_STATUS="
        + str(payload.get("providerSelection", {}).get("status"))
    )
    print(
        "SELECTED_SYMBOL="
        + str(payload.get("providerSelection", {}).get("selectedSymbol"))
    )
    print("ORDER_AUTHORITY=NONE")
    print(f"OWNER_STATE_PATH={path}")
    print(f"STATE_SHA256={_sha256(path)}")
    print(f"AUTHENTICATED_EXTERNAL_CALL_COUNT={len(bounded.calls)}")
    print(f"PREVIEW_CALL_COUNT={bounded.preview_calls}")
    print(f"MUTATION_CALL_COUNT={bounded.mutation_calls}")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
