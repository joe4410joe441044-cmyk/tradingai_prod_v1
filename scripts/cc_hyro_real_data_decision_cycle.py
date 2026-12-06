#!/usr/bin/env python3
"""One bounded, non-ordering Hyro decision cycle on the registered BTCUSDT scope.

Inputs, hidden on a TTY: Hyro Trading ON token and the current Trial public ID.
No preview, no order, no cancel, no close, no leverage or trial mutation.
Symbol-omitted ``get_instruments`` is not called.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import getpass
import hashlib
import signal
import sys
import time
from pathlib import Path
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.auto_market_selection.hyro_official_data import (
    HyroOfficialUniverseProducer,
)
from backend.auto_market_selection.kucoin_market_data import (
    KUCOIN_MARKET_DATA_VENUE,
)
from backend.execution.hyro_mcp_http_transport import (
    HYRO_OFFICIAL_MCP_ENDPOINT,
    HyroMcpHttpConfig,
    HyroMcpHttpError,
    HyroMcpHttpTransport,
)
from backend.market.kucoin_futures_public import (
    KucoinFuturesPublicClient,
    canonicalize_futures_symbol,
)
from backend.prop_trading.hyro_real_data_decision import (
    _MAX_RESPONSE_KEYS,
    _RESPONSE_KEY_DEPTH,
    response_key_report,
    ISOLATED_MM_POLICY,
    REGISTERED_SCOPE,
    REGISTERED_SCOPE_BASIS,
    REGISTERED_SYMBOLS,
    DecisionCycleError,
    PreSendBoundary,
    acquire_cycle_lock,
    anonymized_display,
    atomic_private_json,
    authority_gap_report,
    conditional_order_completeness,
    capture_field_findings,
    project_discovery,
    identity_for_stage,
    kucoin_observations,
    load_private_json,
    new_cycle_session_id,
    observations_for_universe,
    read_registered_universe,
    release_cycle_lock,
    restart_disposition,
    run_decision,
    trial_fingerprint,
    isolated_policy,
)
from backend.prop_trading.hyro_strategy_session import ObservationOnlyTransport
from scripts.cc_hyro_bounded_trial_runner import _MemoryCredential
from scripts.cc_hyro_universe_observation_runner import (
    OBSERVATION_TOOLS,
    _account_view,
    _decimal,
    _read_pages,
)


MAX_HTTP = 35
MAX_TOOL_CALLS = 32
TIMEOUT_SECONDS = 5
RUN_SECONDS = 180
OUTPUT_DIRECTORY = REPO_ROOT / "tmp" / "chatgpt_reviews"
STATE_PATH = OUTPUT_DIRECTORY / "cc_hyro_real_data_decision_state.json"
LOCK_PATH = OUTPUT_DIRECTORY / ".cc_hyro_real_data_decision.lock"


class _CountingSession:
    """Counts Hyro HTTP attempts before they leave the process."""

    def __init__(self, limit: int) -> None:
        import requests

        self._inner = requests.Session()
        self._inner.trust_env = False
        self.limit = limit
        self.http_requests = 0
        self.trust_env = False
        self.proxies = {}
        self.headers = self._inner.headers
        self.cookies = self._inner.cookies

    def request(self, method: str, url: str, **kwargs: Any):
        if self.http_requests >= self.limit:
            raise DecisionCycleError("HYRO_HTTP_BUDGET")
        self.http_requests += 1
        return self._inner.request(method, url, **kwargs)

    def post(self, url: str, **kwargs: Any):
        return self.request("POST", url, **kwargs)

    def get(self, url: str, **kwargs: Any):
        return self.request("GET", url, **kwargs)


def _encode(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, Mapping):
        return {str(key): _encode(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_encode(item) for item in value]
    if hasattr(value, "value") and not isinstance(value, (str, bytes)):
        return _encode(value.value)
    return value


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


class _CountingKucoinClient:
    """Reuse the existing KuCoin public client and count its HTTP fetches.

    The native Hyro decision cycle opens no WebSocket and constructs no Bybit
    client.  This thin counter wraps the shared ``KucoinFuturesPublicClient``
    (no second poller or fetcher is introduced).
    """

    def __init__(self, client: KucoinFuturesPublicClient) -> None:
        self._client = client
        self.request_count = 0
        self.websocket_count = 0

    def get_all_tickers(self):
        self.request_count += 1
        return self._client.get_all_tickers()


def _time_limit(_signum, _frame):
    raise DecisionCycleError("HYRO_DECISION_TIME_LIMIT")


def _observed_drawdown(metrics: object) -> str | None:
    """Official observed drawdown.  It is not the maximum-drawdown limit."""

    if not isinstance(metrics, Mapping):
        return None
    equity = metrics.get("equityMetrics")
    if not isinstance(equity, Mapping):
        return None
    value = _decimal(equity.get("currentDrawdown"))
    if value is None:
        return None
    return format(value, "f")


def _safe_label(value: object) -> str:
    """Keep a short official status token.  Anything else stays unconfirmed."""

    if not isinstance(value, str):
        return "UNCONFIRMED"
    text = value.strip()
    if not text or len(text) > 32:
        return "UNCONFIRMED"
    if not text.replace("_", "").replace("-", "").isalnum():
        return "UNCONFIRMED"
    return text


def _exception_class_name(error: BaseException) -> str:
    """Class name only.  The exception text is never stored."""

    name = type(error).__name__
    if name.isidentifier() and len(name) <= 64:
        return name
    return "UNCONFIRMED_EXCEPTION"


def _failure_fields(error: BaseException) -> dict[str, Any]:
    if isinstance(error, HyroMcpHttpError):
        classification = getattr(error, "classification", None)
        view: dict[str, Any] = {
            "safeErrorCode": error.safe_code,
            "exceptionClass": "HyroMcpHttpError",
        }
        if classification is not None:
            view["errorCategory"] = classification.category
            view["errorConfidence"] = classification.confidence
            view["errorEvidence"] = list(classification.evidence)
            if classification.http_status is not None:
                view["httpStatus"] = classification.http_status
            if classification.jsonrpc_code is not None:
                view["jsonrpcCode"] = classification.jsonrpc_code
        return view
    if isinstance(error, DecisionCycleError):
        return {
            "safeErrorCode": error.code,
            "exceptionClass": "DecisionCycleError",
        }
    return {
        "safeErrorCode": "HYRO_DECISION_EXCEPTION",
        "exceptionClass": _exception_class_name(error),
    }


def _stopped_payload(
    *,
    now: datetime,
    failed_step: str,
    error: BaseException | None = None,
    challenge_status: str | None = None,
    stage_present: bool | None = None,
    stage_type: str | None = None,
    target_active: bool | None = None,
    trial_id: str | None = None,
    stop_reasons: tuple[str, ...] = (),
    market_reason: str = "NOT_REACHED_PRIOR_READ_FAILED",
) -> dict[str, Any]:
    """Preserve the failure class and any target facts already read."""

    target: dict[str, Any] = {}
    if challenge_status is not None:
        target["challengeStatus"] = challenge_status
    if stage_present is not None:
        target["stagePresent"] = stage_present
    if stage_type is not None:
        target["stageType"] = stage_type
    if target_active is not None:
        target["targetActive"] = target_active
    if trial_id is not None:
        target["trialFingerprint"] = trial_fingerprint(trial_id)
        target["identityVerified"] = True
    fields = _failure_fields(error) if error is not None else {}
    return _encode({
        "source": "HYRO_OFFICIAL_MCP_READ_ONLY",
        "generatedAtUtc": now,
        "cycleStatus": "DATA_UNAVAILABLE",
        "failedStep": failed_step,
        "stopReasons": list(stop_reasons),
        "target": target,
        "marketData": {
            "dataVenue": KUCOIN_MARKET_DATA_VENUE,
            "reached": False,
            "reason": market_reason,
        },
        "orderAuthority": False,
        **fields,
    })


def _build(
    transport: PreSendBoundary,
    trial_id: str,
    market: KucoinFuturesPublicClient,
    *,
    clock,
    sleeper=lambda _seconds: None,
):
    now = clock()
    discovery = transport.initialize_and_list_tools()
    tools = tuple(getattr(discovery, "tools", ()) or ())
    names = {getattr(tool, "name", None) for tool in tools}
    if set(OBSERVATION_TOOLS) - names:
        raise DecisionCycleError("HYRO_DECISION_TOOL_MISSING")
    challenge, _fmt = transport.call_tool_object(
        "get_challenge", {"challengePublicId": trial_id},
    )
    if not isinstance(challenge, Mapping) or challenge.get("publicId") != trial_id:
        raise DecisionCycleError("HYRO_DECISION_IDENTITY_MISMATCH")
    status = str(challenge.get("status") or "").strip()
    stage = challenge.get("currentStage")
    if not isinstance(stage, Mapping):
        stage = challenge.get("stage") if isinstance(challenge.get("stage"), Mapping) else {}
    stage_id = stage.get("publicId") if isinstance(stage, Mapping) else None
    stage_type = stage.get("type") if isinstance(stage, Mapping) else None
    stage_present = isinstance(stage_id, str) and bool(stage_id.strip())
    active = status.lower() == "active" and stage_present
    observed_status = _safe_label(status) if status else "UNCONFIRMED"
    observed_stage_type = (
        _safe_label(stage_type) if isinstance(stage_type, str) else "UNCONFIRMED"
    )
    if not active:
        reasons = []
        if status.lower() != "active":
            reasons.append("CHALLENGE_STATUS_NOT_ACTIVE")
        if not stage_present:
            reasons.append("STAGE_ID_ABSENT")
        return _stopped_payload(
            now=now,
            failed_step="get_challenge",
            challenge_status=observed_status,
            stage_present=stage_present,
            stage_type=observed_stage_type,
            target_active=False,
            trial_id=trial_id,
            stop_reasons=tuple(reasons),
            market_reason="NOT_REACHED_TARGET_NOT_ACTIVE",
        )
    metrics = None
    metrics_reason = None
    try:
        payload, _fmt = transport.call_tool_object(
            "get_stage_metrics",
            {"stagePublicId": stage_id, "period": "all"},
        )
    except Exception as error:
        return _stopped_payload(
            now=now, failed_step="get_stage_metrics", error=error,
            challenge_status=observed_status,
            stage_present=True,
            stage_type=observed_stage_type,
            target_active=True,
            trial_id=trial_id,
        )
    else:
        metrics = payload if isinstance(payload, Mapping) else None
        if metrics is None:
            metrics_reason = "METRICS_CONTAINER_UNCONFIRMED"
    try:
        positions = _read_pages(
            transport, "list_positions",
            {"challengePublicId": trial_id}, max_pages=5,
        )
    except Exception as error:
        return _stopped_payload(
            now=now, failed_step="list_positions", error=error,
            challenge_status=observed_status,
            stage_present=True,
            stage_type=observed_stage_type,
            target_active=True,
            trial_id=trial_id,
        )
    try:
        orders = _read_pages(
            transport, "list_open_orders",
            {"challengePublicId": trial_id}, max_pages=5,
        )
    except Exception as error:
        return _stopped_payload(
            now=now, failed_step="list_open_orders", error=error,
            challenge_status=observed_status,
            stage_present=True,
            stage_type=observed_stage_type,
            target_active=True,
            trial_id=trial_id,
        )
    account, completeness = _account_view(
        challenge=challenge, metrics=metrics, positions_result=positions,
        orders_result=orders, now=now,
    )
    conditional_scope = conditional_order_completeness(
        called=True,
        challenge_argument=True,
        paging_status=orders.get("status") if isinstance(orders, Mapping) else None,
        pages=orders.get("pages") if isinstance(orders, Mapping) else None,
        official_scope_confirmed=False,
    )
    completeness = dict(completeness)
    completeness["conditionalOpenOrders"] = conditional_scope
    completeness["conditionalEvidence"] = {
        "called": True,
        "challengeArgument": True,
        "pagingStatus": orders.get("status") if isinstance(orders, Mapping) else None,
        "pages": orders.get("pages") if isinstance(orders, Mapping) else None,
        "officialScopeConfirmed": False,
    }
    if completeness.get("flatClaim") == "FLAT_CONFIRMED":
        completeness["flatClaim"] = "NORMAL_POSITIONS_FLAT_CONDITIONAL_UNKNOWN"
    identity = identity_for_stage(now, stage_type)
    try:
        legacy = read_registered_universe(
            transport, trial_id=trial_id, clock=clock, symbols=REGISTERED_SYMBOLS,
        )
    except Exception as error:
        return _stopped_payload(
            now=now, failed_step="get_instruments", error=error,
            challenge_status=observed_status,
            stage_present=True,
            stage_type=observed_stage_type,
            target_active=True,
            trial_id=trial_id,
        )
    tickers = ()
    market_reason = None
    if legacy.instruments:
        try:
            # Reuse the existing KuCoin public pipeline (allTickers) for the
            # common market-analysis feed.  A Bybit public client is never
            # constructed for a native Hyro MCP account (CC07-R3-01).
            tickers = tuple(market.get_all_tickers())
        except Exception as error:
            return _stopped_payload(
                now=now, failed_step="public_market", error=error,
                challenge_status=observed_status,
                stage_present=True,
                stage_type=observed_stage_type,
                target_active=True,
                trial_id=trial_id,
                market_reason="KUCOIN_PUBLIC_MARKET_DATA_UNAVAILABLE",
            )
    # Freshness is judged after the reads.  The timestamp taken before
    # discovery is earlier than both the universe observation and the
    # exchange clock, so it must not be reused as the evaluation time.
    evaluated_at = clock()
    discovery_projection = project_discovery(
        tools, observed_at=evaluated_at, source="HYRO_MCP_TOOLS_LIST",
    )
    # KuCoin contract terms are market-data only and must never be used to
    # authorize or size a Hyro execution.  No Bybit/KuCoin instrument spec is
    # matched against the Hyro official contract; official account eligibility
    # stays UNKNOWN and fails closed (analysis-only).
    contracts = {
        canonicalize_futures_symbol(item.symbol): item
        for item in legacy.instruments
    } if legacy.instruments else {}
    producer = HyroOfficialUniverseProducer(
        account_identity=identity,
        universe_reader=_FixedReader(legacy),
        clock=clock,
        universe_revision=f"hyro-restricted-{trial_fingerprint(trial_id)}",
        rule_revision=None,
        instrument_authority=None,
    )
    registered = {canonicalize_futures_symbol(symbol) for symbol in REGISTERED_SYMBOLS}
    scoped_tickers = tuple(
        item for item in tickers
        if canonicalize_futures_symbol(item.exchange_symbol) in registered
    )
    produced = kucoin_observations(
        scoped_tickers,
        execution_venue=identity.execution_venue.value,
        now=evaluated_at,
        contracts=contracts,
    )
    kept = observations_for_universe(produced, legacy.symbols)
    if scoped_tickers and not kept:
        market_reason = "KUCOIN_PUBLIC_MARKET_OBSERVATION_NOT_FRESH"
    session_id = new_cycle_session_id(evaluated_at)
    decision = run_decision(
        identity=identity,
        account=account,
        universe_producer=producer,
        observations=kept,
        now=evaluated_at,
        policy=isolated_policy(),
        session_id=session_id,
        target_active=active and account.target_active,
    )
    return _encode({
        "source": "HYRO_OFFICIAL_MCP_READ_ONLY+KUCOIN_FUTURES_PUBLIC_REST",
        "generatedAtUtc": evaluated_at,
        "target": {
            "identityVerified": True,
            "challengeStatus": status or "UNKNOWN",
            "stageType": stage_type if isinstance(stage_type, str) else "UNKNOWN",
            "trialFingerprint": trial_fingerprint(trial_id),
            "targetActive": active,
        },
        "account": {
            "complete": account.complete,
            "equity": account.equity,
            "currentLoss": account.current_loss,
            "positionCount": len(account.positions),
            "openOrderCount": account.open_order_count,
            "completeness": completeness,
            "metricsReason": metrics_reason,
            "conditionalOpenOrders": conditional_scope,
            "observedCurrentDrawdown": _observed_drawdown(metrics),
        },
        "authorityGaps": list(authority_gap_report()),
        "discoveryProjection": discovery_projection,
        "marketData": {
            "dataVenue": KUCOIN_MARKET_DATA_VENUE,
            "executionVenue": "HYRO_MCP",
            "host": "api-futures.kucoin.com",
            "publicWebsocket": "NOT_OPENED",
            "observationCount": len(kept),
            "reason": market_reason,
            "constraintMatch": None,
            "sequence": None,
            "exchangeTime": None,
            "hyroReferencePrice": "UNAVAILABLE",
            "hyroReferencePriceSource": "PREVIEW_ORDER_NOT_CALLED",
            "priceDeviation": "UNKNOWN_NO_HYRO_REFERENCE_PRICE",
            "replay": None,
            "savedBookRequiredForReplay": False,
            "featureWindow": None,
            "depthAvailable": False,
        },
        "mmAuthority": ISOLATED_MM_POLICY,
        "registeredScope": REGISTERED_SCOPE,
        "registeredScopeBasis": REGISTERED_SCOPE_BASIS,
        "providerWideList": "NOT_REQUESTED",
        **decision,
    })


class _ResponseKeyRecorder:
    """Keeps observation response key names and drops every value."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.reports: dict[str, dict[str, Any]] = {}

    def initialize_and_list_tools(self):
        return self.inner.initialize_and_list_tools()

    def call_tool_object(self, name: str, arguments: Mapping[str, Any]):
        payload, result_format = self.inner.call_tool_object(name, arguments)
        found = response_key_report(
            payload, depth=_RESPONSE_KEY_DEPTH, max_names=_MAX_RESPONSE_KEYS,
        )
        previous = self.reports.get(name)
        if previous is None:
            self.reports[name] = found
        else:
            names = list(dict.fromkeys([*previous["names"], *found["names"]]))
            saved = names[:_MAX_RESPONSE_KEYS]
            overlap = len(set(previous["names"]) & set(found["names"]))
            total = previous["totalCount"] + found["totalCount"] - overlap
            self.reports[name] = {
                "names": saved,
                "savedCount": len(saved),
                "totalCount": total,
                "truncated": total > len(saved),
                "depth": _RESPONSE_KEY_DEPTH,
                "maxNames": _MAX_RESPONSE_KEYS,
            }
        return payload, result_format

    @property
    def keys(self) -> dict[str, list[str]]:
        return {name: list(report["names"]) for name, report in self.reports.items()}


class _FixedReader:
    def __init__(self, snapshot: Any) -> None:
        self.snapshot = snapshot

    def fetch(self, *, now=None):
        return self.snapshot


def main(argv: list[str] | None = None) -> int:
    del argv
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        print("FAILED_SAFE_CODE=TTY_REQUIRED", file=sys.stderr)
        return 2
    previous = load_private_json(STATE_PATH)
    if restart_disposition(previous) == "RECONCILE_ONLY":
        print("FAILED_SAFE_CODE=RECONCILE_ONLY_UNRESOLVED_SEND", file=sys.stderr)
        return 2
    try:
        lock = acquire_cycle_lock(LOCK_PATH)
    except Exception:
        print("FAILED_SAFE_CODE=SESSION_ALREADY_ACTIVE", file=sys.stderr)
        return 2
    signal.signal(signal.SIGALRM, _time_limit)
    signal.alarm(RUN_SECONDS)
    token = getpass.getpass("Hyro Trading ON token (hidden): ")
    trial_id = getpass.getpass("Hyro Trial public ID (hidden): ")
    if not token or not trial_id:
        signal.alarm(0)
        release_cycle_lock(lock)
        print("FAILED_SAFE_CODE=HYRO_DECISION_INPUT_REQUIRED", file=sys.stderr)
        return 2
    session = _CountingSession(MAX_HTTP)
    # Native Hyro MCP market analysis reuses the existing KuCoin public
    # pipeline; no Bybit public client is constructed (CC07-R3-01).
    market = _CountingKucoinClient(
        KucoinFuturesPublicClient(timeout=TIMEOUT_SECONDS),
    )
    key_recorder = _ResponseKeyRecorder(ObservationOnlyTransport(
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
            session=session,
        )
    ))
    boundary = PreSendBoundary(key_recorder)
    send_state = "NOT_SENT"
    result_code = 0
    try:
        if len(boundary.calls) > MAX_TOOL_CALLS:
            raise DecisionCycleError("HYRO_TOOL_BUDGET")
        payload = _build(
            boundary, trial_id, market,
            clock=lambda: datetime.now(timezone.utc),
            sleeper=time.sleep,
        )
    except DecisionCycleError as error:
        payload = {
            "cycleStatus": "DATA_UNAVAILABLE",
            "safeErrorCode": error.code,
            "exceptionClass": "DecisionCycleError",
            "failedStep": boundary.calls[-1] if boundary.calls else "DISCOVERY",
            "orderAuthority": False,
        }
        if boundary.mutation_calls or boundary.preview_calls:
            send_state = "UNKNOWN_SEND"
        result_code = 2
    except Exception as error:
        payload = _stopped_payload(
            now=datetime.now(timezone.utc),
            failed_step=boundary.calls[-1] if boundary.calls else "DISCOVERY",
            error=error,
        )
        result_code = 2
    finally:
        signal.alarm(0)
    payload = _encode(payload)
    payload["authenticatedExternalCallCount"] = len(boundary.calls)
    payload["hyroHttpRequestCount"] = session.http_requests
    payload["publicMarketHttpCount"] = market.request_count
    payload["publicWebsocketCount"] = market.websocket_count
    payload["previewCallCount"] = boundary.preview_calls
    payload["tradingMutationCallCount"] = boundary.mutation_calls
    payload["toolCalls"] = list(boundary.calls)
    payload["rejectedTools"] = list(boundary.rejected)
    payload["sendState"] = send_state
    payload["productionImpact"] = "NONE"
    payload["responseKeys"] = {
        "source": "OBSERVATION_TOOL_KEYS_ONLY",
        "valuesStored": False,
        "maxNames": _MAX_RESPONSE_KEYS,
        "depth": _RESPONSE_KEY_DEPTH,
        "tools": key_recorder.reports,
    }
    payload["captureFindings"] = capture_field_findings(
        payload.get("discoveryProjection") or {},
        payload["responseKeys"],
    )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
    artifact = atomic_private_json(
        OUTPUT_DIRECTORY / f"cc_hyro_real_data_decision_{stamp}.json", payload,
    )
    display = anonymized_display(payload)
    display_path = atomic_private_json(
        OUTPUT_DIRECTORY / f"cc_hyro_real_data_decision_{stamp}_DISPLAY.json",
        display,
    )
    atomic_private_json(STATE_PATH, {
        "sendState": send_state,
        "sessionId": payload.get("sessionId"),
        "artifact": artifact.name,
        "mutationCalls": boundary.mutation_calls,
        "previewCalls": boundary.preview_calls,
    })
    release_cycle_lock(lock)
    print(f"CYCLE_STATUS={payload.get('cycleStatus')}")
    print(f"SAFE_ERROR_CODE={payload.get('safeErrorCode')}")
    print(f"EXCEPTION_CLASS={payload.get('exceptionClass')}")
    print(f"FAILED_STEP={payload.get('failedStep')}")
    print(f"STOP_REASONS={','.join(payload.get('stopReasons') or [])}")
    print(f"PROVIDER_SELECTION_STATUS={payload.get('providerSelection', {}).get('status')}")
    print(f"MICRO_EDGE_STATUS={payload.get('microEdge', {}).get('status')}")
    print(f"REGISTERED_SCOPE={REGISTERED_SCOPE}")
    print("ORDER_AUTHORITY=NONE")
    print(f"ARTIFACT={artifact}")
    print(f"ARTIFACT_SHA256={_sha256(artifact)}")
    print(f"DISPLAY={display_path}")
    print(f"AUTHENTICATED_EXTERNAL_CALL_COUNT={len(boundary.calls)}")
    print(f"HYRO_HTTP_REQUEST_COUNT={session.http_requests}")
    print(f"PUBLIC_MARKET_HTTP_COUNT={market.request_count}")
    print(f"PUBLIC_WEBSOCKET_COUNT={market.websocket_count}")
    print(f"PREVIEW_CALL_COUNT={boundary.preview_calls}")
    print(f"TRADING_MUTATION_CALL_COUNT={boundary.mutation_calls}")
    return result_code


if __name__ == "__main__":
    raise SystemExit(main())
