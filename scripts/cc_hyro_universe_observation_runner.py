#!/usr/bin/env python3
"""Bounded, read-only Hyro universe + decision-only observation runner.

This runner is the real-data counterpart of the existing strategy-session
observation mode.  It:

* prompts for the Trading ON token and the current Trial id exactly once on a
  hidden TTY (no expiry prompt, no execution id prompt),
* calls only ``get_challenge``, ``get_stage_metrics``, ``get_instruments``,
  ``list_positions`` and ``list_open_orders``,
* paginates with a hard page cap and never retries a failed identical request,
* never treats a partial/failed read as an empty list or as FLAT,
* rejects every mutation and every preview tool *before* the wrapped transport,
* records Hyro universe scope/completeness/eligibility separately from market
  data venue and execution venue,
* runs Market Selection -> Microstructure Edge -> MM as a decision-only step
  on the same snapshot and never sends an order,
* writes a JSON-safe, atomically created owner-only result.

No live market data feed is confirmed for the Hyro universe, so the live
Microstructure Edge eligibility is reported as UNKNOWN/BLOCKED rather than
inventing a feed or relabelling an external venue as Hyro.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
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

from backend.execution.hyro_mcp_http_transport import (
    HYRO_OFFICIAL_MCP_ENDPOINT,
    HyroMcpHttpConfig,
    HyroMcpHttpTransport,
)
from backend.execution.hyro_read_payload import next_cursor, rows
from backend.prop_trading.hyro_bounded_trial_runner import BoundedTrialError
from backend.prop_trading.hyro_market_strategy_cycle import (
    AccountView,
    DECISION_DATA_UNAVAILABLE,
    HyroUniverseProvider,
    PositionView,
    UNIVERSE_SCOPE_PROVIDER,
    UNIVERSE_SCOPE_REGISTERED,
    plan_entry_decision,
)
from backend.prop_trading.hyro_strategy_session import (
    SESSION_MODE_OBSERVATION,
    StrategySessionPolicy,
)
from scripts.cc_hyro_bounded_trial_runner import _MemoryCredential


SYMBOL = "BTCUSDT"
OBSERVATION_TOOLS = (
    "get_challenge",
    "get_stage_metrics",
    "get_instruments",
    "list_open_orders",
    "list_positions",
)
FORBIDDEN_TOOLS = frozenset({
    "preview_order", "place_order", "cancel_order", "cancel_all_orders",
    "close_position", "set_trading_stop", "set_protective_order",
    "set_leverage",
})
if FORBIDDEN_TOOLS.intersection(OBSERVATION_TOOLS):
    raise RuntimeError("HYRO_OBSERVATION_ALLOWLIST_INVALID")

MAX_TOOL_CALLS = 48
MAX_INSTRUMENT_PAGES = 5
MAX_LIST_PAGES = 5
TIMEOUT_SECONDS = 5
MARKET_SNAPSHOT_SECONDS_CAP = 60
MARKET_CONNECTION_SERIES_CAP = 1

FF_CONTRACT_FILENAME = "WORK_FF_HYRO_SELECTION_CONTRACT.json"


class ReadOnlyTransport:
    """Structural allowlist: mutation and preview tools never reach the inner."""

    read_only = True

    def __init__(self, inner: Any) -> None:
        self._inner = inner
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
            raise BoundedTrialError("HYRO_OBSERVATION_MUTATION_BLOCKED")
        if name not in OBSERVATION_TOOLS:
            self.rejected.append(name)
            raise BoundedTrialError("HYRO_OBSERVATION_TOOL_NOT_ALLOWED")
        if len(self.calls) >= MAX_TOOL_CALLS:
            raise BoundedTrialError("HYRO_OBSERVATION_CALL_LIMIT")
        self.calls.append(name)
        return self._inner.call_tool_object(name, arguments)


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise TypeError("timezone-aware datetime required")
    return value.astimezone(timezone.utc)


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _first_decimal(payload: Mapping[str, Any], names: Sequence[str]) -> Decimal | None:
    for name in names:
        value = _decimal(payload.get(name))
        if value is not None:
            return value
    return None


def _read_pages(
    transport: ReadOnlyTransport,
    name: str,
    arguments: Mapping[str, Any],
    *,
    max_pages: int,
) -> dict[str, Any]:
    """Read at most ``max_pages`` pages; never retry and never guess empty."""

    collected: list[Mapping[str, Any]] = []
    cursor: str | None = None
    seen: set[str] = set()
    pages = 0
    while pages < max_pages:
        call_arguments = dict(arguments)
        if cursor is not None:
            call_arguments["cursor"] = cursor
        payload, _result_format = transport.call_tool_object(name, call_arguments)
        if not isinstance(payload, Mapping) or "nextPageCursor" not in payload:
            return {
                "status": "PAGING_UNCONFIRMED", "rows": None, "pages": pages,
                "duplicateCursors": len(seen),
            }
        page = rows(payload)
        if page is None:
            return {
                "status": "CONTAINER_UNCONFIRMED", "rows": None, "pages": pages,
                "duplicateCursors": len(seen),
            }
        pages += 1
        collected.extend(page)
        following = next_cursor(payload)
        if following in (None, ""):
            return {
                "status": "CONFIRMED_TERMINAL", "rows": collected, "pages": pages,
                "duplicateCursors": len(seen),
            }
        following_text = str(following)
        if following_text in seen:
            return {
                "status": "CURSOR_REPEATED", "rows": None, "pages": pages,
                "duplicateCursors": len(seen) + 1,
            }
        seen.add(following_text)
        cursor = following_text
    return {
        "status": "PAGE_LIMIT_EXCEEDED", "rows": None, "pages": pages,
        "duplicateCursors": len(seen),
    }


def _account_view(
    *,
    challenge: Mapping[str, Any],
    metrics: Mapping[str, Any] | None,
    positions_result: Mapping[str, Any],
    orders_result: Mapping[str, Any],
    now: datetime,
) -> tuple[AccountView, dict[str, Any]]:
    reasons: list[str] = []
    status = str(challenge.get("status") or "").strip().lower()
    target_active = status == "active"
    equity = None
    current_loss = None
    violations = None
    if metrics is None:
        reasons.append("ACCOUNT_METRICS_UNKNOWN")
    else:
        equity_metrics = metrics.get("equityMetrics")
        if isinstance(equity_metrics, Mapping):
            equity = _first_decimal(
                equity_metrics,
                ("equity", "currentEquity", "balance", "accountBalance"),
            )
            current_loss = _decimal(equity_metrics.get("currentLoss"))
            raw_violations = metrics.get("violations")
            if isinstance(raw_violations, list):
                violations = len(raw_violations)
            elif type(equity_metrics.get("violationCount")) is int:
                violations = int(equity_metrics["violationCount"])
        else:
            reasons.append("ACCOUNT_METRICS_UNKNOWN")

    position_rows = positions_result.get("rows")
    if position_rows is None:
        reasons.append("POSITIONS_UNCONFIRMED")
    order_rows = orders_result.get("rows")
    if order_rows is None:
        reasons.append("OPEN_ORDERS_UNCONFIRMED")

    positions: list[PositionView] = []
    positions_usable = True
    if position_rows is not None:
        for row in position_rows:
            size = _decimal(row.get("size"))
            if size is None:
                reasons.append("ACCOUNT_POSITION_SIZE_UNKNOWN")
                positions_usable = False
                break
            if size == 0:
                continue
            side = str(
                row.get("positionSide") or row.get("side") or ""
            ).strip().upper()
            positions.append(PositionView(
                symbol=str(row.get("symbol") or "").strip().upper(),
                side=side,
                size=size,
                entry_price=_decimal(
                    row.get("entryPrice")
                    if row.get("entryPrice") is not None
                    else row.get("avgPrice")
                ),
                opened_at=_decimal(
                    row.get("openedAt")
                    if row.get("openedAt") is not None
                    else row.get("createdAt")
                ),
            ))

    complete = not reasons and target_active
    account = AccountView(
        complete=complete,
        observed_at=now,
        equity=equity,
        current_loss=current_loss,
        violation_count=violations,
        target_active=target_active,
        positions=tuple(positions),
        open_order_count=(len(order_rows) if order_rows is not None else None),
        reasons=tuple(dict.fromkeys(reasons)),
    )

    if position_rows is None or not positions_usable:
        flat_claim = "UNKNOWN_NOT_ASSERTED"
    elif any(position.size != 0 for position in positions):
        flat_claim = "POSITION_OPEN"
    else:
        flat_claim = "FLAT_CONFIRMED"
    completeness = {
        "positions": (
            "UNKNOWN" if position_rows is None
            else "COMPLETE" if positions_result.get("status") == "CONFIRMED_TERMINAL"
            else "PARTIAL"
        ),
        "openOrders": (
            "UNKNOWN" if order_rows is None
            else "COMPLETE" if orders_result.get("status") == "CONFIRMED_TERMINAL"
            else "PARTIAL"
        ),
        "conditionalOpenOrders": "UNCONFIRMED_NOT_CALLED",
        "flatClaim": flat_claim,
        "positionsPages": positions_result.get("pages"),
        "openOrdersPages": orders_result.get("pages"),
    }
    return account, completeness


def _ff_contract_status() -> str:
    path = REPO_ROOT / "tmp" / "chatgpt_reviews" / FF_CONTRACT_FILENAME
    return "PRESENT_REQUIRES_REVIEW" if path.exists() else "ABSENT_PROPOSAL_ONLY"


def _market_data_source() -> dict[str, Any]:
    return {
        "executionVenue": "HYRO_MCP",
        "dataVenue": "UNKNOWN",
        "producerKindsImplemented": ["SYNTHETIC", "SAVED_REPLAY"],
        "liveObservationProducerImplemented": False,
        "officialReadOnlyMarketFeedConfirmed": False,
        "snapshotTaken": False,
        "snapshotSecondsCap": MARKET_SNAPSHOT_SECONDS_CAP,
        "connectionSeriesCap": MARKET_CONNECTION_SERIES_CAP,
        "liveEligibility": "UNKNOWN_BLOCKED",
        "reason": "NO_CONFIRMED_LIVE_MARKET_FEED_FOR_HYRO_UNIVERSE",
        "externalVenueRelabelledAsHyro": False,
    }


def build_observation(
    transport: ReadOnlyTransport,
    trial_id: str,
    *,
    clock=lambda: datetime.now(timezone.utc),
) -> dict[str, Any]:
    now = _utc(clock())
    discovery = transport.initialize_and_list_tools()
    tool_names = {
        getattr(tool, "name", None) for tool in getattr(discovery, "tools", ())
    }
    missing = sorted(set(OBSERVATION_TOOLS) - tool_names)
    if missing:
        raise BoundedTrialError("HYRO_OBSERVATION_TOOL_MISSING")

    challenge, _format = transport.call_tool_object(
        "get_challenge", {"challengePublicId": trial_id},
    )
    if not isinstance(challenge, Mapping) or challenge.get("publicId") != trial_id:
        raise BoundedTrialError("HYRO_OBSERVATION_IDENTITY_MISMATCH")
    challenge_status = str(challenge.get("status") or "").strip()
    stage = challenge.get("currentStage")
    if not isinstance(stage, Mapping):
        stage = challenge.get("stage")
    stage_id = stage.get("publicId") if isinstance(stage, Mapping) else None
    stage_type = stage.get("type") if isinstance(stage, Mapping) else None
    stage_present = isinstance(stage_id, str) and bool(stage_id.strip())

    provider_universe = HyroUniverseProvider(
        transport,
        trial_public_id=trial_id,
        clock=clock,
        allowlist=(SYMBOL,),
        scope=UNIVERSE_SCOPE_PROVIDER,
        max_pages=MAX_INSTRUMENT_PAGES,
    ).fetch(now=now)
    registered_universe = HyroUniverseProvider(
        transport,
        trial_public_id=trial_id,
        clock=clock,
        allowlist=(SYMBOL,),
        scope=UNIVERSE_SCOPE_REGISTERED,
        max_pages=MAX_INSTRUMENT_PAGES,
    ).fetch(now=now)

    positions_result = _read_pages(
        transport, "list_positions",
        {"challengePublicId": trial_id}, max_pages=MAX_LIST_PAGES,
    )
    orders_result = _read_pages(
        transport, "list_open_orders",
        {"challengePublicId": trial_id}, max_pages=MAX_LIST_PAGES,
    )

    metrics: Mapping[str, Any] | None = None
    metrics_reason = None
    if stage_present:
        try:
            payload, _format = transport.call_tool_object(
                "get_stage_metrics",
                {"stagePublicId": stage_id, "period": "all"},
            )
        except BoundedTrialError:
            raise
        except Exception:
            metrics_reason = "METRICS_READ_FAILED"
        else:
            if isinstance(payload, Mapping):
                metrics = payload
            else:
                metrics_reason = "METRICS_CONTAINER_UNCONFIRMED"
    else:
        metrics_reason = "STAGE_UNKNOWN"

    account, completeness = _account_view(
        challenge=challenge,
        metrics=metrics,
        positions_result=positions_result,
        orders_result=orders_result,
        now=now,
    )

    policy = StrategySessionPolicy(
        max_cycles=1,
        max_session_seconds=60,
        max_monitor_seconds=30,
        session_mode=SESSION_MODE_OBSERVATION,
        symbol_allowlist=(SYMBOL,),
    )
    decision = plan_entry_decision(
        (), account=account, now=now, policy=policy,
    )

    ff_status = _ff_contract_status()
    provider_symbols = list(provider_universe.symbols)
    restricted_symbols = list(registered_universe.symbols)
    read_complete = (
        challenge_status.lower() == "active"
        and registered_universe.status == "RESTRICTED_REGISTERED_UNIVERSE"
        and completeness["positions"] == "COMPLETE"
        and completeness["openOrders"] == "COMPLETE"
        and metrics is not None
    )
    any_read = bool(
        provider_symbols or restricted_symbols
        or completeness["positions"] != "UNKNOWN"
        or metrics is not None
    )
    safe_status = (
        "OBSERVED_COMPLETE" if read_complete
        else "OBSERVED_PARTIAL" if any_read
        else "OBSERVED_UNKNOWN"
    )

    return {
        "observationVersion": "cc-hyro-universe-observation/v0.1",
        "source": "HYRO_OFFICIAL_MCP_READ_ONLY",
        "generatedAtUtc": now.isoformat().replace("+00:00", "Z"),
        "safeStatus": safe_status,
        "autopilotReady": False,
        "ffContractStatus": ff_status,
        "liveOrderAccepted": False,
        "target": {
            "accountScope": "CURRENT_TRIAL_ONLY",
            "provider": "HYRO",
            "executionVenue": "HYRO_MCP",
            "identityVerified": True,
            "trialFingerprint": hashlib.sha256(
                trial_id.encode("utf-8")
            ).hexdigest()[:16],
            "challengeStatus": challenge_status or "UNKNOWN",
            "stagePresent": stage_present,
            "stageType": stage_type if isinstance(stage_type, str) else "UNKNOWN",
        },
        "universe": {
            "providerScopeCall": provider_universe.to_dict(),
            "registeredScopeCall": registered_universe.to_dict(),
            "providerSymbols": provider_symbols,
            "registeredSymbols": restricted_symbols,
            "symbolOmittedAccepted": provider_universe.pages > 0,
            "providerComplete": False,
            "accountEligibilityIsNotListing": True,
            "btcPresentInProviderList": SYMBOL in provider_symbols,
            "btcPresentInRegisteredList": SYMBOL in restricted_symbols,
            "scopeNote": "provider list is not automatically a complete provider-wide or account-eligible list",
        },
        "account": {
            "complete": account.complete,
            "targetActive": account.target_active,
            "equity": account.equity,
            "currentLoss": account.current_loss,
            "violationCount": account.violation_count,
            "openOrderCount": account.open_order_count,
            "positionCount": len(account.positions),
            "reasons": list(account.reasons),
            "completeness": completeness,
            "metricsReason": metrics_reason,
        },
        "marketData": _market_data_source(),
        "decisionOnly": {
            "status": decision.status,
            "reason": decision.reason,
            "selectionStatus": decision.selection.status,
            "signal": decision.signal.to_dict() if decision.signal else None,
            "sizing": decision.sizing.to_dict() if decision.sizing else None,
            "orderSent": False,
            "mutations": {"place": 0, "cancel": 0, "close": 0},
            "marketDataUnavailableBlocksLive": (
                decision.status == DECISION_DATA_UNAVAILABLE
            ),
        },
        "limits": {
            "maxToolCalls": MAX_TOOL_CALLS,
            "maxInstrumentPages": MAX_INSTRUMENT_PAGES,
            "maxListPages": MAX_LIST_PAGES,
            "timeoutSeconds": TIMEOUT_SECONDS,
            "marketSnapshotSecondsCap": MARKET_SNAPSHOT_SECONDS_CAP,
            "marketConnectionSeriesCap": MARKET_CONNECTION_SERIES_CAP,
            "autoRetry": "NONE",
        },
        "safety": {
            "previewCallCount": 0,
            "mutationCallCount": 0,
            "orderCallCount": 0,
            "cancelCallCount": 0,
            "closeCallCount": 0,
            "protectionCallCount": 0,
            "leverageChangeCount": 0,
            "productionImpact": "NONE",
            "rawPayloadStored": False,
        },
    }


def _failure_payload(
    error: BoundedTrialError,
    transport: ReadOnlyTransport,
    *,
    clock=lambda: datetime.now(timezone.utc),
) -> dict[str, Any]:
    now = _utc(clock())
    return {
        "observationVersion": "cc-hyro-universe-observation/v0.1",
        "source": "HYRO_OFFICIAL_MCP_READ_ONLY",
        "generatedAtUtc": now.isoformat().replace("+00:00", "Z"),
        "safeStatus": "FAILED_SAFE",
        "safeErrorCode": getattr(error, "safe_code", "HYRO_OBSERVATION_FAILED"),
        "autopilotReady": False,
        "ffContractStatus": _ff_contract_status(),
        "liveOrderAccepted": False,
        "marketData": _market_data_source(),
        "safety": {
            "previewCallCount": transport.preview_calls,
            "mutationCallCount": transport.mutation_calls,
            "productionImpact": "NONE",
            "rawPayloadStored": False,
        },
    }


def _json_default(value: object) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return _utc(value).isoformat().replace("+00:00", "Z")
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def write_state(
    payload: Mapping[str, Any],
    *,
    directory: Path | None = None,
    stamp: str | None = None,
) -> Path:
    directory = directory or (REPO_ROOT / "tmp" / "chatgpt_reviews")
    directory.mkdir(parents=True, exist_ok=True)
    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
    base = f"cc_hyro_universe_observation_{stamp}"
    body = (json.dumps(payload, sort_keys=True, default=_json_default) + "\n").encode("utf-8")
    temporary = directory / f".{base}.{os.getpid()}.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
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


def main(argv: Sequence[str] | None = None) -> int:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        print("FAILED_SAFE_CODE=TTY_REQUIRED", file=sys.stderr)
        return 2
    signal.signal(signal.SIGINT, _interrupted)
    signal.signal(signal.SIGTERM, _interrupted)
    token = getpass.getpass("Hyro Trading ON token (hidden): ")
    trial_id = getpass.getpass("Hyro Trial public ID (hidden): ")
    if not token or not trial_id:
        print("FAILED_SAFE_CODE=HYRO_OBSERVATION_INPUT_REQUIRED", file=sys.stderr)
        return 2
    transport = ReadOnlyTransport(HyroMcpHttpTransport(
        HyroMcpHttpConfig(
            credential_reference="HYRO_MCP_TRADING_TOKEN",
            endpoint=HYRO_OFFICIAL_MCP_ENDPOINT,
            allow_network=True,
            timeout_seconds=TIMEOUT_SECONDS,
        ),
        _MemoryCredential(token),
        allowed_tool_names=OBSERVATION_TOOLS,
    ))
    try:
        payload = build_observation(transport, trial_id)
    except BoundedTrialError as error:
        payload = _failure_payload(error, transport)
        result = 2
    except KeyboardInterrupt:
        print("FAILED_SAFE_CODE=HYRO_OBSERVATION_INTERRUPTED", file=sys.stderr)
        return 2
    except Exception:
        payload = _failure_payload(
            BoundedTrialError("HYRO_OBSERVATION_FAILED"), transport,
        )
        result = 2
    else:
        result = 0 if payload["safeStatus"] in (
            "OBSERVED_COMPLETE", "OBSERVED_PARTIAL",
        ) else 3

    payload["toolCallCount"] = len(transport.calls)
    payload["toolCalls"] = ",".join(transport.calls) or "NONE"
    payload["previewCallCount"] = transport.preview_calls
    payload["mutationCallCount"] = transport.mutation_calls
    path = write_state(payload)
    print(f"OBSERVATION_STATUS={payload.get('safeStatus')}")
    print(f"FF_CONTRACT_STATUS={payload.get('ffContractStatus')}")
    print(f"AUTOPILOT_READY={payload.get('autopilotReady')}")
    print(f"OWNER_STATE_PATH={path}")
    print(f"STATE_SHA256={_sha256(path)}")
    print(f"REAL_READ_CALL_COUNT={len(transport.calls)}")
    print(f"PREVIEW_CALL_COUNT={transport.preview_calls}")
    print(f"MUTATION_CALL_COUNT={transport.mutation_calls}")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
