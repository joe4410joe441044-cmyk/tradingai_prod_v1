#!/usr/bin/env python3
"""Owner-only, close-only-once reconciliation for the current Hyro long.

This runner integrates the previous read-only reconciliation into one
pre-close confirmation and then permits exactly one ``close_position`` call
for a single confirmed BTCUSDT long.  It never places, cancels, protects or
changes leverage.

Safety properties:

* Exactly two hidden TTY inputs: the Trading ON token and the current Trial ID.
* The transport allowlist contains read tools plus ``close_position`` only.
* ``place_order``, cancellation, protection and leverage tools are absent and a
  module-level assertion fails if that ever changes.
* A durable owner-only CLOSE_STARTED journal is written immediately before the
  sole close call.  Any later run never resends, even after timeout or an
  unknown/partial result.
* No raw provider response and no credential is printed or persisted.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import getpass
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
import time
from typing import Any, Callable, Mapping

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.execution.hyro_mcp_http_transport import (
    HYRO_OFFICIAL_MCP_ENDPOINT,
    HyroMcpHttpConfig,
    HyroMcpHttpError,
    HyroMcpHttpTransport,
)
from backend.prop_trading.hyro_bounded_trial_runner import (
    BoundedTrialError,
    CloseAttemptJournal,
    target_binding_key,
)
from scripts.cc_hyro_bounded_trial_runner import _MemoryCredential
from scripts.cc_hyro_reconcile_previous_order_read_only import (
    MAX_PAGES,
    PREVIOUS_ATTEMPT_JOURNAL,
    PREVIOUS_ATTEMPT_JOURNAL_SHA256,
    SYMBOL,
    _attribute_match,
    _decimal,
    _first,
    _inventory,
    _page_rows,
    _parse_time,
    _safe_row,
    _text,
    _trade_pages,
)


EXPECTED_TARGET_KEY = "697e0f4443472051103b2d11a739ed63"
CLOSE_ATTEMPT_JOURNAL = (
    REPO_ROOT / "tmp" / "chatgpt_reviews"
    / f"cc_hyro_close_attempt_{EXPECTED_TARGET_KEY}.json"
)

CLOSE_TOOL = "close_position"
READ_TOOLS = (
    "get_challenge",
    "get_stage_trades",
    "list_open_orders",
    "list_positions",
)
ALLOWED_TOOLS = (*READ_TOOLS, CLOSE_TOOL)

MUTATION_TOOLS = frozenset({
    "place_order", "cancel_order", "cancel_all_orders", "close_position",
    "set_trading_stop", "set_protective_order", "set_leverage", "preview_order",
})
if MUTATION_TOOLS.intersection(READ_TOOLS):
    raise RuntimeError("HYRO_CLOSE_ALLOWLIST_INVALID")
if frozenset(ALLOWED_TOOLS).intersection(MUTATION_TOOLS) != frozenset({CLOSE_TOOL}):
    raise RuntimeError("HYRO_CLOSE_MUTATION_BOUNDARY_INVALID")

CLOSE_CONFIRMATION_ATTEMPTS = 3
CLOSE_CONFIRMATION_DELAY_SECONDS = 1.0


class _CloseFailure(BoundedTrialError):
    def __init__(self, safe_code: str, stage: str) -> None:
        super().__init__(safe_code)
        self.stage = stage


# ``CloseAttemptJournal`` is shared with the single-cycle coordinator so the
# CLOSE_STARTED durability contract has exactly one implementation.


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_previous_attempt(
    path: Path = PREVIOUS_ATTEMPT_JOURNAL,
) -> dict[str, Any]:
    if not path.is_file():
        return {
            "path": str(path),
            "sha256": None,
            "sha256Expected": PREVIOUS_ATTEMPT_JOURNAL_SHA256,
            "sha256MatchesExpected": False,
            "trusted": False,
            "phase": None,
            "recordedAt": None,
            "quantity": None,
            "referencePrice": None,
            "targetKey": None,
            "orderLinkId": None,
        }
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise _CloseFailure("HYRO_CLOSE_PREVIOUS_JOURNAL_INVALID", "journal") from None
    if not isinstance(payload, Mapping):
        raise _CloseFailure("HYRO_CLOSE_PREVIOUS_JOURNAL_INVALID", "journal")
    recorded_at = _parse_time(payload.get("recordedAt"))
    quantity = _decimal(payload.get("quantity"))
    if payload.get("phase") != "SEND_STARTED" or recorded_at is None or quantity is None:
        raise _CloseFailure("HYRO_CLOSE_PREVIOUS_JOURNAL_INVALID", "journal")
    trusted = digest == PREVIOUS_ATTEMPT_JOURNAL_SHA256
    return {
        "path": str(path),
        "sha256": digest,
        "sha256Expected": PREVIOUS_ATTEMPT_JOURNAL_SHA256,
        "sha256MatchesExpected": trusted,
        "trusted": trusted,
        "phase": payload.get("phase"),
        "recordedAt": recorded_at,
        "quantity": quantity,
        "referencePrice": _text(payload.get("referencePrice")),
        "targetKey": _text(payload.get("targetKey")),
        "orderLinkId": _text(
            _first(payload, ("orderLinkId", "order_link_id", "clientOrderId"))
        ),
    }


def _validate_inventory(transport) -> tuple[set[str], dict[str, str]]:
    names, descriptions, inventory_ok = _inventory(transport)
    if not inventory_ok:
        raise _CloseFailure("HYRO_CLOSE_INVENTORY_UNCONFIRMED", "inventory")
    required_reads = ("get_challenge", "list_positions", "list_open_orders", CLOSE_TOOL)
    missing = [name for name in required_reads if name not in names]
    if missing:
        raise _CloseFailure("HYRO_CLOSE_REQUIRED_TOOL_NOT_ADVERTISED", "inventory")
    discovery = transport.initialize_and_list_tools()
    tools = {getattr(tool, "name", None): tool for tool in getattr(discovery, "tools", ())}
    close = tools.get(CLOSE_TOOL)
    schema = getattr(close, "input_schema", None)
    required = schema.get("required") if isinstance(schema, Mapping) else None
    if (
        not isinstance(schema, Mapping)
        or schema.get("type") != "object"
        or not isinstance(required, list)
        or set(required) != {"challengePublicId", "symbol"}
    ):
        raise _CloseFailure("HYRO_CLOSE_CONTRACT_MISMATCH", "inventory")
    return names, descriptions


def _call(transport, name: str, arguments: Mapping[str, Any], calls: list[str]) -> Mapping[str, Any]:
    payload, _result_format = transport.call_tool_object(name, arguments)
    calls.append(name)
    if not isinstance(payload, Mapping):
        raise _CloseFailure("HYRO_CLOSE_RESULT_OBJECT_REQUIRED", name)
    return payload


def _position_size(row: Mapping[str, Any]) -> Decimal | None:
    return _decimal(_first(row, ("size", "qty", "quantity")))


def _position_idx(row: Mapping[str, Any]) -> int | None:
    value = _first(row, ("positionIdx", "position_idx"))
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


def _position_side(row: Mapping[str, Any]) -> str | None:
    return _text(_first(row, ("side", "direction")))


def _read_positions_and_orders(
    transport,
    trial_id: str,
    calls: list[str],
    *,
    max_pages: int = MAX_PAGES,
) -> dict[str, Any]:
    all_positions: list[Mapping[str, Any]] = []
    symbol_positions: list[Mapping[str, Any]] = []
    open_rows: list[Mapping[str, Any]] = []
    positions_complete = False
    orders_complete = False
    conditional_confirmed = False

    try:
        all_positions, _all_pages, all_complete = _page_rows(
            transport,
            "list_positions",
            {"challengePublicId": trial_id},
            max_pages=max_pages,
            calls=calls,
        )
        symbol_positions, _symbol_pages, symbol_complete = _page_rows(
            transport,
            "list_positions",
            {"challengePublicId": trial_id, "symbol": SYMBOL},
            max_pages=max_pages,
            calls=calls,
        )
        positions_complete = all_complete and symbol_complete
    except Exception:
        positions_complete = False

    try:
        open_rows, _open_pages, orders_complete = _page_rows(
            transport,
            "list_open_orders",
            {"challengePublicId": trial_id},
            max_pages=max_pages,
            calls=calls,
            limit=50,
        )
    except Exception:
        open_rows, orders_complete = [], False

    return {
        "positions": all_positions,
        "symbolPositions": symbol_positions,
        "openOrders": open_rows,
        "positionsComplete": positions_complete,
        "ordersComplete": orders_complete,
    }


def _exposed_positions(rows: list[Mapping[str, Any]]) -> tuple[list[Mapping[str, Any]], bool]:
    exposed: list[Mapping[str, Any]] = []
    size_confirmed = True
    for row in rows:
        size = _position_size(row)
        if size is None:
            size_confirmed = False
            continue
        if size != 0:
            exposed.append(row)
    return exposed, size_confirmed


def _order_link_matches(
    rows: list[Mapping[str, Any]], expected: str | None,
) -> list[Mapping[str, Any]]:
    if not expected:
        return []
    return [
        row for row in rows
        if _text(_first(row, ("orderLinkId", "order_link_id", "clientOrderId")))
        == expected
    ]


def _reduce_only_open_orders(rows: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    matches: list[Mapping[str, Any]] = []
    for row in rows:
        symbol = _text(_first(row, ("symbol", "symbolName")))
        if symbol is None or symbol.upper() != SYMBOL:
            continue
        value = _first(row, ("reduceOnly", "reduce_only"))
        if value is True or (
            isinstance(value, str) and value.strip().lower() == "true"
        ):
            matches.append(row)
    return matches


def _history_assessment(
    transport,
    names: set[str],
    stage_id: str | None,
    previous: Mapping[str, Any],
    quantity: Decimal,
    now: datetime,
    calls: list[str],
) -> dict[str, Any]:
    if "get_stage_trades" not in names or not stage_id:
        return {
            "tool": None,
            "complete": False,
            "rowCount": 0,
            "candidates": [],
            "note": "HYRO_CLOSE_HISTORY_UNAVAILABLE",
        }
    try:
        rows, _pages, complete = _trade_pages(transport, stage_id, calls=calls)
    except Exception:
        return {
            "tool": "get_stage_trades",
            "complete": False,
            "rowCount": 0,
            "candidates": [],
            "note": "HYRO_CLOSE_HISTORY_INCOMPLETE",
        }
    match_previous = {
        "quantity": quantity,
        "recordedAt": previous.get("recordedAt") or now,
    }
    candidates = []
    for row in rows:
        match = _attribute_match(row, match_previous, kind="trade", now=now)
        if match["matched"]:
            safe = _safe_row(row, "trade")
            safe.update(match)
            candidates.append(safe)
    return {
        "tool": "get_stage_trades",
        "complete": complete,
        "rowCount": len(rows),
        "candidates": candidates,
        "note": None,
    }


def _safe_close_error(error: Exception) -> str:
    if isinstance(error, HyroMcpHttpError):
        return error.safe_code
    if isinstance(error, PermissionError):
        return "HYRO_CLOSE_PERMISSION_DENIED"
    return "HYRO_CLOSE_CALL_FAILED"


def _confirmation_state(
    transport,
    trial_id: str,
    now: datetime,
    *,
    sleeper: Callable[[float], None],
    attempts: int,
    delay: float,
) -> tuple[dict[str, Any], list[str]]:
    calls: list[str] = []
    last: dict[str, Any] | None = None
    for index in range(max(1, attempts)):
        if index and delay > 0:
            sleeper(delay)
        state = _read_positions_and_orders(transport, trial_id, calls)
        last = state
        exposed, size_confirmed = _exposed_positions(state["positions"])
        if (
            state["positionsComplete"]
            and size_confirmed
            and not exposed
            and state["ordersComplete"]
        ):
            break
    if last is None:
        last = _read_positions_and_orders(transport, trial_id, calls)
    return last, calls


def execute(
    transport,
    trial_id: str,
    previous: Mapping[str, Any],
    now: datetime,
    journal: CloseAttemptJournal,
    *,
    confirmation_attempts: int = CLOSE_CONFIRMATION_ATTEMPTS,
    confirmation_sleeper: Callable[[float], None] = time.sleep,
    confirmation_delay: float = CLOSE_CONFIRMATION_DELAY_SECONDS,
) -> dict[str, Any]:
    binding = target_binding_key(trial_id)
    if binding != EXPECTED_TARGET_KEY:
        raise _CloseFailure("HYRO_CLOSE_TARGET_BINDING_MISMATCH", "target")

    names, _ = _validate_inventory(transport)
    calls: list[str] = []

    challenge = _call(transport, "get_challenge", {"challengePublicId": trial_id}, calls)
    if challenge.get("publicId") != trial_id:
        raise _CloseFailure("HYRO_CLOSE_TARGET_IDENTITY_MISMATCH", "challenge")
    stage = challenge.get("currentStage")
    stage = stage if isinstance(stage, Mapping) else {}
    stage_id = stage.get("publicId") if isinstance(stage.get("publicId"), str) else None

    state = _read_positions_and_orders(transport, trial_id, calls)
    if not state["positionsComplete"]:
        raise _CloseFailure("HYRO_CLOSE_POSITIONS_INCOMPLETE", "positions")
    if not state["ordersComplete"]:
        raise _CloseFailure("HYRO_CLOSE_OPEN_ORDERS_INCOMPLETE", "openOrders")

    exposed, size_confirmed = _exposed_positions(state["positions"])
    if not size_confirmed:
        raise _CloseFailure("HYRO_CLOSE_POSITION_SIZE_UNCONFIRMED", "positions")

    trusted_previous = bool(previous.get("trusted"))
    previous_target = previous.get("targetKey")
    previous_matches_target = previous_target in (None, binding)
    expected_quantity = (
        previous.get("quantity")
        if trusted_previous and previous_matches_target
        else None
    )
    previous_order_link_id = (
        previous.get("orderLinkId")
        if trusted_previous and previous_matches_target
        else None
    )

    if journal.has_attempt():
        journal_existed = True
    else:
        journal_existed = False

    if not exposed:
        return {
            "source": "HYRO_OFFICIAL_MCP_CLOSE_ONLY_ONCE",
            "observedAt": now.isoformat(),
            "target": {
                "bindingKey": binding,
                "identityVerified": True,
                "status": _text(challenge.get("status")),
                "stageType": _text(stage.get("type")),
            },
            "previousAttempt": {
                "path": previous.get("path"),
                "sha256": previous.get("sha256"),
                "sha256MatchesExpected": previous.get("sha256MatchesExpected"),
                "trusted": trusted_previous,
                "targetMatches": previous_matches_target,
                "orderLinkId": "RECORDED" if previous_order_link_id else "NOT_RECORDED",
            },
            "preClose": {
                "positionRowCount": len(state["positions"]),
                "exposed": False,
                "openOrderCount": len(state["openOrders"]),
                "positionsComplete": state["positionsComplete"],
                "ordersComplete": state["ordersComplete"],
            },
            "close": {
                "attempted": bool(journal_existed),
                "callCount": 0,
                "journalPreexisting": journal_existed,
            },
            "postClose": {
                "exposed": False,
                "openOrderCount": len(state["openOrders"]),
                "positions": [_safe_row(row, "position") for row in state["positions"]],
                "openOrders": [_safe_row(row, "order") for row in state["openOrders"]],
            },
            "result": {
                "status": (
                    "NO_RETRY_PREVIOUS_CLOSE_RECORDED_FLAT"
                    if journal_existed
                    else "ALREADY_FLAT_NO_CLOSE"
                ),
                "flat": True,
                "openOrderCount": len(state["openOrders"]),
                "noResend": True,
            },
            "toolCalls": calls,
            "mutationCalls": 0,
            "closeCalls": 0,
            "placeOrderCalls": 0,
            "cancelCalls": 0,
            "protectiveCalls": 0,
            "leverageCalls": 0,
            "rawResponseStored": False,
        }

    if journal_existed:
        position = exposed[0] if len(exposed) == 1 else None
        quantity = _position_size(position) if position is not None else None
        history = _history_assessment(
            transport, names, stage_id, previous,
            quantity if quantity is not None else Decimal("0"), now, calls,
        )
        return {
            "source": "HYRO_OFFICIAL_MCP_CLOSE_ONLY_ONCE",
            "observedAt": now.isoformat(),
            "target": {
                "bindingKey": binding,
                "identityVerified": True,
                "status": _text(challenge.get("status")),
                "stageType": _text(stage.get("type")),
            },
            "previousAttempt": {
                "path": previous.get("path"),
                "sha256": previous.get("sha256"),
                "sha256MatchesExpected": previous.get("sha256MatchesExpected"),
                "trusted": trusted_previous,
                "targetMatches": previous_matches_target,
                "orderLinkId": "RECORDED" if previous_order_link_id else "NOT_RECORDED",
            },
            "preClose": {
                "positionRowCount": len(state["positions"]),
                "exposed": True,
                "exposureCount": len(exposed),
                "quantity": str(quantity) if quantity is not None else None,
                "openOrderCount": len(state["openOrders"]),
                "positionsComplete": state["positionsComplete"],
                "ordersComplete": state["ordersComplete"],
                "position": _safe_row(position, "position") if position is not None else None,
                "orderLinkIdMatchesPrevious": bool(
                    position is not None
                    and previous_order_link_id
                    and _text(_first(position, ("orderLinkId", "order_link_id", "clientOrderId")))
                    == previous_order_link_id
                ),
            },
            "history": history,
            "close": {
                "attempted": True,
                "callCount": 0,
                "journalPreexisting": True,
            },
            "postClose": {
                "exposed": True,
                "openOrderCount": len(state["openOrders"]),
                "positions": [_safe_row(row, "position") for row in state["positions"]],
                "openOrders": [_safe_row(row, "order") for row in state["openOrders"]],
            },
            "result": {
                "status": "NO_RETRY_PREVIOUS_CLOSE_RECORDED_POSITION_OPEN",
                "flat": False,
                "openOrderCount": len(state["openOrders"]),
                "noResend": True,
            },
            "toolCalls": calls,
            "mutationCalls": 0,
            "closeCalls": 0,
            "placeOrderCalls": 0,
            "cancelCalls": 0,
            "protectiveCalls": 0,
            "leverageCalls": 0,
            "rawResponseStored": False,
        }

    if len(exposed) != 1:
        raise _CloseFailure("HYRO_CLOSE_MULTIPLE_EXPOSURES", "positions")
    position = exposed[0]
    symbol = _text(_first(position, ("symbol", "symbolName")))
    if symbol is None or symbol.upper() != SYMBOL:
        raise _CloseFailure("HYRO_CLOSE_SYMBOL_MISMATCH", "positions")
    side = _position_side(position)
    if side is None or side.lower() not in {"buy", "long"}:
        raise _CloseFailure("HYRO_CLOSE_SIDE_NOT_LONG", "positions")
    index = _position_idx(position)
    if index != 0:
        raise _CloseFailure("HYRO_CLOSE_POSITION_IDX_UNCONFIRMED", "positions")
    quantity = _position_size(position)
    if quantity is None or quantity <= 0:
        raise _CloseFailure("HYRO_CLOSE_QUANTITY_UNCONFIRMED", "positions")
    if expected_quantity is not None and quantity != expected_quantity:
        raise _CloseFailure("HYRO_CLOSE_QUANTITY_MISMATCH", "quantity")
    previous_open_matches = _order_link_matches(
        state["openOrders"], previous_order_link_id,
    )
    if previous_open_matches:
        raise _CloseFailure("HYRO_CLOSE_PREVIOUS_ORDER_STILL_OPEN", "openOrders")
    if _reduce_only_open_orders(state["openOrders"]):
        raise _CloseFailure("HYRO_CLOSE_ALREADY_WORKING", "openOrders")

    history = _history_assessment(
        transport, names, stage_id, previous, quantity, now, calls,
    )

    journal.record_started(
        target_key=binding,
        quantity=quantity,
        recorded_at=now,
    )
    close_error: str | None = None
    close_response_state = "RESPONSE_RECEIVED"
    try:
        transport.call_tool_object(
            CLOSE_TOOL,
            {"challengePublicId": trial_id, "symbol": SYMBOL},
        )
        calls.append(CLOSE_TOOL)
    except Exception as error:
        close_error = _safe_close_error(error)
        close_response_state = "CALL_FAILED_OUTCOME_UNKNOWN"

    post, post_calls = _confirmation_state(
        transport,
        trial_id,
        now,
        sleeper=confirmation_sleeper,
        attempts=confirmation_attempts,
        delay=confirmation_delay,
    )
    calls.extend(post_calls)
    post_exposed, post_size_confirmed = _exposed_positions(post["positions"])
    post_flat = (
        post["positionsComplete"]
        and post_size_confirmed
        and not post_exposed
    )
    post_complete = post["positionsComplete"] and post["ordersComplete"]

    if post_flat:
        if close_error:
            status = "FLAT_CONFIRMED_AFTER_CLOSE_UNKNOWN_RESPONSE"
        elif post["openOrders"]:
            status = "FLAT_CONFIRMED_WITH_RESIDUAL_ORDERS"
        else:
            status = "FLAT_CONFIRMED_AFTER_CLOSE"
    elif not post_complete:
        status = "CLOSE_RESULT_UNKNOWN_READ_INCOMPLETE"
    else:
        status = "CLOSE_RESULT_NOT_FLAT_NO_RETRY"

    journal.record_result(
        closeState=close_response_state,
        safeErrorCode=close_error,
        flat=post_flat,
        openOrderCount=len(post["openOrders"]),
        closeCallCount=1,
        noResend=True,
    )

    return {
        "source": "HYRO_OFFICIAL_MCP_CLOSE_ONLY_ONCE",
        "observedAt": now.isoformat(),
        "target": {
            "bindingKey": binding,
            "identityVerified": True,
            "status": _text(challenge.get("status")),
            "stageType": _text(stage.get("type")),
        },
        "previousAttempt": {
            "path": previous.get("path"),
            "sha256": previous.get("sha256"),
            "sha256MatchesExpected": previous.get("sha256MatchesExpected"),
            "trusted": trusted_previous,
            "targetMatches": previous_matches_target,
            "orderLinkId": "RECORDED" if previous_order_link_id else "NOT_RECORDED",
        },
        "preClose": {
            "positionRowCount": len(state["positions"]),
            "exposed": True,
            "quantity": str(quantity),
            "openOrderCount": len(state["openOrders"]),
            "positionsComplete": state["positionsComplete"],
            "ordersComplete": state["ordersComplete"],
            "conditionalScope": (
                "UNCONFIRMED"
            ),
            "position": _safe_row(position, "position"),
            "openOrders": [_safe_row(row, "order") for row in state["openOrders"]],
            "orderLinkIdMatchesPrevious": bool(
                previous_order_link_id
                and _text(_first(position, ("orderLinkId", "order_link_id", "clientOrderId")))
                == previous_order_link_id
            ),
            "previousOrderOpenMatches": [],
        },
        "history": history,
        "close": {
            "attempted": True,
            "callCount": 1,
            "journalPreexisting": False,
            "state": close_response_state,
            "safeErrorCode": close_error,
            "journalPath": str(journal.path) if journal.path is not None else None,
        },
        "postClose": {
            "positionsComplete": post["positionsComplete"],
            "ordersComplete": post["ordersComplete"],
            "exposed": bool(post_exposed),
            "openOrderCount": len(post["openOrders"]),
            "positions": [_safe_row(row, "position") for row in post["positions"]],
            "openOrders": [_safe_row(row, "order") for row in post["openOrders"]],
        },
        "result": {
            "status": status,
            "flat": post_flat,
            "openOrderCount": len(post["openOrders"]),
            "noResend": True,
        },
        "toolCalls": calls,
        "mutationCalls": 1,
        "closeCalls": 1,
        "placeOrderCalls": 0,
        "cancelCalls": 0,
        "protectiveCalls": 0,
        "leverageCalls": 0,
        "rawResponseStored": False,
    }


def write_state(payload: Mapping[str, Any]) -> Path:
    directory = REPO_ROOT / "tmp" / "chatgpt_reviews"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (
        f"cc_hyro_close_existing_long_{datetime.now(timezone.utc):%Y%m%d_%H%M%SZ}.json"
    )
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True)
        handle.write("\n")
    return path


def _interrupted(_signum, _frame):
    raise KeyboardInterrupt


def _run() -> tuple[dict[str, Any], Path]:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise _CloseFailure("TTY_REQUIRED", "input")
    signal.signal(signal.SIGINT, _interrupted)
    signal.signal(signal.SIGTERM, _interrupted)

    token = getpass.getpass("Hyro Trading ON token (hidden, close-only): ")
    trial_id = getpass.getpass("Hyro Trial public ID (hidden): ")
    if not token or not trial_id:
        raise _CloseFailure("HYRO_CLOSE_INPUT_REQUIRED", "input")

    binding = target_binding_key(trial_id)
    if binding != EXPECTED_TARGET_KEY:
        raise _CloseFailure("HYRO_CLOSE_TARGET_BINDING_MISMATCH", "target")

    previous = load_previous_attempt()
    transport = HyroMcpHttpTransport(
        HyroMcpHttpConfig(
            credential_reference="HYRO_MCP_TRADING_TOKEN",
            endpoint=HYRO_OFFICIAL_MCP_ENDPOINT,
            allow_network=True,
            timeout_seconds=10,
        ),
        _MemoryCredential(token),
        allowed_tool_names=ALLOWED_TOOLS,
    )
    now = datetime.now(timezone.utc)
    state = execute(
        transport,
        trial_id,
        previous,
        now,
        CloseAttemptJournal(CLOSE_ATTEMPT_JOURNAL),
    )
    path = write_state(state)
    return state, path


def main() -> int:
    try:
        state, path = _run()
    except BoundedTrialError as error:
        stage = getattr(error, "stage", "unknown")
        print("CLOSE_STATUS=FAILED_SAFE")
        print(f"FAILED_SAFE_CODE={error.safe_code}")
        print(f"FAILURE_STAGE={stage}")
        print("CLOSE_CALL_COUNT=0")
        print("PLACE_ORDER_CALL_COUNT=0")
        print("CANCEL_CALL_COUNT=0")
        journal = CLOSE_ATTEMPT_JOURNAL
        print(f"CLOSE_JOURNAL_EXISTS={str(journal.exists()).upper()}")
        print("NEXT_SAFE_ACTION=Do not resend; inspect the close journal and read-only state.")
        return 2
    except KeyboardInterrupt:
        print("CLOSE_STATUS=FAILED_SAFE")
        print("FAILED_SAFE_CODE=HYRO_CLOSE_INTERRUPTED")
        print("CLOSE_CALL_COUNT=0")
        print("PLACE_ORDER_CALL_COUNT=0")
        print("CANCEL_CALL_COUNT=0")
        print(f"CLOSE_JOURNAL_EXISTS={str(CLOSE_ATTEMPT_JOURNAL.exists()).upper()}")
        print("NEXT_SAFE_ACTION=Do not resend; inspect the close journal and read-only state.")
        return 2
    except Exception:
        print("CLOSE_STATUS=FAILED_SAFE")
        print("FAILED_SAFE_CODE=HYRO_CLOSE_RUNNER_FAILED")
        print("CLOSE_CALL_COUNT=0")
        print("PLACE_ORDER_CALL_COUNT=0")
        print("CANCEL_CALL_COUNT=0")
        print(f"CLOSE_JOURNAL_EXISTS={str(CLOSE_ATTEMPT_JOURNAL.exists()).upper()}")
        print("NEXT_SAFE_ACTION=Do not resend; inspect the close journal and read-only state.")
        return 2

    result = state["result"]
    print(f"CLOSE_STATUS={result['status']}")
    print(f"TARGET_BINDING_KEY={state['target']['bindingKey']}")
    print(f"CURRENT_POSITION_EXPOSED={str(state['preClose']['exposed']).upper()}")
    print(
        "CONFIRMED_QUANTITY="
        + str(state["preClose"].get("quantity", "NONE"))
    )
    print(f"CLOSE_CALL_COUNT={state['closeCalls']}")
    print(f"POST_CLOSE_POSITION_EXPOSED={str(state['postClose'].get('exposed', False)).upper()}")
    print(f"POST_CLOSE_OPEN_ORDER_COUNT={state['postClose'].get('openOrderCount', result.get('openOrderCount', 'UNKNOWN'))}")
    print(f"PREVIOUS_ORDER_LINK_ID={state['previousAttempt']['orderLinkId']}")
    print(f"CLOSE_JOURNAL={CLOSE_ATTEMPT_JOURNAL}")
    print(f"OWNER_STATE_PATH={path}")
    print(f"STATE_SHA256={_sha256(path)}")
    print("PLACE_ORDER_CALL_COUNT=0")
    print("CANCEL_CALL_COUNT=0")
    print("PREVIEW_CALL_COUNT=0")
    print("PROTECTIVE_CALL_COUNT=0")
    print("LEVERAGE_CALL_COUNT=0")
    print("MUTATION_CALL_COUNT=" + str(state["mutationCalls"]))
    if result["status"].startswith("FLAT_CONFIRMED") or result["status"].startswith("ALREADY_FLAT") or result["status"].startswith("NO_RETRY_PREVIOUS_CLOSE_RECORDED_FLAT"):
        print("NEXT_SAFE_ACTION=Flat confirmed; no further close is permitted.")
        return 0
    if result["status"] == "NO_RETRY_PREVIOUS_CLOSE_RECORDED_POSITION_OPEN":
        print("NEXT_SAFE_ACTION=Previous close was attempted and is not resent; review residual position manually.")
        return 3
    print("NEXT_SAFE_ACTION=Close outcome is not confirmed flat; do not resend, review the owner state.")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
