#!/usr/bin/env python3
"""Owner-only, read-only reconciliation of the previous SEND_STARTED attempt.

This runner exists because the previous one-shot submission recorded
``SEND_STARTED`` but never recorded a provider response.  The venue outcome is
therefore UNKNOWN and must be resolved by reading the account, not by assuming
that a flat account / zero open orders means "not sent".

Safety properties (enforced structurally, not by convention):

* Exactly two hidden TTY inputs: the Trading ON token and the current Trial ID.
* The credential is only used to construct a transport whose tool allowlist is
  ``READ_TOOLS``.  ``HyroMcpHttpTransport`` rejects every other name before a
  request is issued.
* ``preview_order`` is NOT in the allowlist.  No mutation tool is in the
  allowlist.  A module-level assertion fails at import if that ever changes.
* No raw provider response and no credential is printed or persisted.  Only
  recognised, non-secret correlation fields are projected.

The previous attempt's ``orderLinkId`` was never persisted locally, so positive
identity cannot be claimed from it.  Orders/trades are therefore matched by the
recorded attempt time plus symbol/side/quantity attributes.  A match is a
*candidate* (attribute + window), never a venue-identity proof.  Missing or
incomplete history contracts keep the outcome UNKNOWN.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import sys
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.execution.hyro_mcp_http_transport import (
    HYRO_OFFICIAL_MCP_ENDPOINT,
    HyroMcpHttpConfig,
    HyroMcpHttpError,
    HyroMcpHttpTransport,
)
from backend.execution.hyro_read_payload import next_cursor, rows as payload_rows
from backend.prop_trading.hyro_bounded_trial_runner import (
    BoundedTrialError,
    target_binding_key,
)
from scripts.cc_hyro_bounded_trial_runner import _MemoryCredential


SYMBOL = "BTCUSDT"
EXPECTED_TARGET_KEY = "697e0f4443472051103b2d11a739ed63"
PREVIOUS_ATTEMPT_JOURNAL = (
    REPO_ROOT / "tmp" / "chatgpt_reviews"
    / f"cc_hyro_first_order_attempt_{EXPECTED_TARGET_KEY}.json"
)
PREVIOUS_ATTEMPT_JOURNAL_SHA256 = (
    "296c31cc2ce3f56fcbe3275673c255f5d6af63202d1dffcfba8c09fe621ad1b1"
)
ATTEMPT_WINDOW_BEFORE = timedelta(minutes=5)
ATTEMPT_WINDOW_AFTER_SKEW = timedelta(minutes=1)
MAX_PAGES = 20
MAX_HISTORY_PAGES = 20
HISTORY_PAGE_SIZE = 100

# Every history tool this runner knows how to call safely.  Only the observed
# contract (required ``stagePublicId``) is called.  Other advertised read tools
# are reported by name and never guessed at.
HISTORY_TOOL_CONTRACTS = {"get_stage_trades": ("stagePublicId",)}

READ_TOOLS = (
    "get_challenge",
    *sorted(HISTORY_TOOL_CONTRACTS),
    "list_open_orders",
    "list_positions",
)

FORBIDDEN_TOOLS = frozenset({
    "place_order", "cancel_order", "cancel_all_orders", "close_position",
    "set_trading_stop", "set_protective_order", "set_leverage", "preview_order",
})
if FORBIDDEN_TOOLS.intersection(READ_TOOLS):
    raise RuntimeError("HYRO_RECONCILE_ALLOWLIST_INVALID")

# Read-looking tools that are never called because their argument contract is
# not established.  They are only reported as advertised-but-not-called.
UNCONFIRMED_READ_HINTS = (
    "order_history", "orders_history", "execution", "executions", "transactions",
    "closed_orders", "trade_history", "fills", "settlements", "conditional",
    "stop_order", "trigger_order", "pending_order",
)

_SAFE_ENUM = re.compile(r"^[A-Za-z0-9_.:-]{1,48}$")
_SAFE_CODE = re.compile(r"^HYRO_[A-Z0-9_]{1,80}$")


class _ReconcileFailure(BoundedTrialError):
    def __init__(self, safe_code: str, stage: str) -> None:
        super().__init__(safe_code)
        self.stage = stage


def _safe_enum(value: object) -> str:
    if isinstance(value, str) and _SAFE_ENUM.fullmatch(value):
        return value
    return "UNKNOWN"


def _safe_code(value: object) -> str:
    if isinstance(value, str) and _SAFE_CODE.fullmatch(value):
        return value
    return "UNKNOWN"


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _first(row: Mapping[str, Any], names: tuple[str, ...]) -> object:
    for name in names:
        if name in row:
            return row.get(name)
    return None


def _text(value: object) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (str, int, float, Decimal)):
        return str(value)
    return None


def _parse_time(value: object) -> datetime | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            number = Decimal(str(value))
        except (InvalidOperation, ValueError):
            return None
        if number > Decimal("1000000000000"):
            return datetime.fromtimestamp(float(number) / 1000, tz=timezone.utc)
        if number > Decimal("1000000000"):
            return datetime.fromtimestamp(float(number), tz=timezone.utc)
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.isdigit():
            return _parse_time(int(text))
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    return None


_TIME_KEYS = (
    "createdAt", "createdTime", "created_at", "createTime",
    "updatedAt", "updatedTime", "updated_at", "updateTime",
    "closedAt", "closeTime", "closed_at", "execTime", "time", "timestamp",
)


def _row_time(row: Mapping[str, Any]) -> datetime | None:
    for key in _TIME_KEYS:
        parsed = _parse_time(row.get(key))
        if parsed is not None:
            return parsed
    return None


def _safe_row(row: Mapping[str, Any], kind: str) -> dict[str, Any]:
    common = {
        "symbol": _safe_enum(_text(_first(row, ("symbol", "symbolName")))),
        "side": _safe_enum(_text(_first(row, ("side", "direction")))),
        "qty": _text(_first(row, ("qty", "quantity", "orderQty", "size"))),
        "orderLinkId": _text(_first(row, ("orderLinkId", "order_link_id", "clientOrderId"))),
        "orderId": _text(_first(row, ("orderId", "order_id"))),
        "observedTime": (
            _row_time(row).isoformat() if _row_time(row) is not None else None
        ),
    }
    with_kind = dict(common)
    if kind == "order":
        with_kind["orderType"] = _safe_enum(_text(_first(row, ("orderType", "type"))))
        with_kind["status"] = _safe_enum(_text(_first(row, ("status", "orderStatus"))))
        with_kind["reduceOnly"] = _first(row, ("reduceOnly", "reduce_only"))
        with_kind["triggerPrice"] = _text(_first(row, ("triggerPrice", "trigger_price")))
    elif kind == "position":
        with_kind["leverage"] = _text(_first(row, ("leverage",)))
        with_kind["positionIdx"] = _first(row, ("positionIdx", "position_idx"))
    elif kind == "trade":
        with_kind["netPnl"] = _text(_first(row, ("netPnl", "realizedPnl", "pnl")))
        with_kind["accepted"] = _first(row, ("accepted",))
    return with_kind


def _client_order_id_matches(row: Mapping[str, Any], expected: str | None) -> bool:
    if not expected:
        return False
    value = _text(_first(row, ("orderLinkId", "order_link_id", "clientOrderId")))
    return value == expected


def _attribute_match(
    row: Mapping[str, Any], previous: Mapping[str, Any], *, kind: str, now: datetime,
) -> dict[str, Any]:
    quantity = previous["quantity"]
    attempt_at = previous["recordedAt"]
    window_start = attempt_at - ATTEMPT_WINDOW_BEFORE
    window_end = now + ATTEMPT_WINDOW_AFTER_SKEW

    symbol = _text(_first(row, ("symbol", "symbolName")))
    side = _text(_first(row, ("side", "direction")))
    qty = _decimal(_first(row, ("qty", "quantity", "orderQty", "size")))
    order_type = _text(_first(row, ("orderType", "type")))
    moment = _row_time(row)

    symbol_ok = symbol is not None and symbol.upper() == SYMBOL
    side_ok = side is not None and side.lower() in {"buy", "long"}
    qty_ok = qty is not None and qty == quantity
    type_ok = order_type is None or order_type.lower() == "market"
    time_present = moment is not None
    time_ok = time_present and window_start <= moment <= window_end

    if kind == "order":
        # An order can still rest long after the attempt; time is therefore a
        # corroborating signal, not a prerequisite.
        strong = symbol_ok and side_ok and qty_ok and type_ok
        matched = strong
    else:
        # History rows must fall in the attempt window; symbol/side/qty then
        # corroborate.  Missing values never become a positive match.
        strong = time_ok and symbol_ok and side_ok and qty_ok
        matched = time_ok and symbol_ok and (side_ok or side is None) and (
            qty_ok or qty is None
        )
    return {
        "matched": matched,
        "strong": strong,
        "symbolMatch": symbol_ok,
        "sideMatch": side_ok,
        "quantityMatch": qty_ok,
        "typeMatch": type_ok,
        "timePresent": time_present,
        "timeInWindow": time_ok,
    }


def _page_rows(
    transport, tool: str, base_arguments: Mapping[str, Any],
    *, max_pages: int, calls: list[str], limit: int | None = None,
) -> tuple[list[Mapping[str, Any]], int, bool]:
    """Page until a cursor terminal.  ``complete`` is only true then."""

    collected: list[Mapping[str, Any]] = []
    cursor: str | None = None
    seen: set[str] = set()
    pages = 0
    for _ in range(max_pages):
        arguments = dict(base_arguments)
        if limit is not None:
            arguments["limit"] = limit
        if cursor:
            arguments["cursor"] = cursor
        payload, _result_format = transport.call_tool_object(tool, arguments)
        calls.append(tool)
        page = payload_rows(payload)
        if page is None:
            raise _ReconcileFailure("HYRO_RECONCILE_CONTRACT_UNCONFIRMED", tool)
        pages += 1
        collected.extend(page)
        if next_cursor(payload) in (None, ""):
            return collected, pages, True
        candidate = next_cursor(payload)
        if not isinstance(candidate, str) or candidate in seen:
            raise _ReconcileFailure("HYRO_RECONCILE_PAGING_UNCONFIRMED", tool)
        seen.add(candidate)
        cursor = candidate
    return collected, pages, False


def _trade_pages(
    transport, stage_id: str, *, calls: list[str],
    max_pages: int = MAX_HISTORY_PAGES,
) -> tuple[list[Mapping[str, Any]], int, bool]:
    collected: list[Mapping[str, Any]] = []
    pages = 0
    complete = False
    for page_number in range(1, max_pages + 1):
        payload, _result_format = transport.call_tool_object(
            "get_stage_trades",
            {
                "stagePublicId": stage_id, "period": "all",
                "page": page_number, "pageSize": HISTORY_PAGE_SIZE,
            },
        )
        calls.append("get_stage_trades")
        page = payload_rows(payload)
        if page is None:
            raise _ReconcileFailure("HYRO_RECONCILE_HISTORY_CONTRACT_UNCONFIRMED", "history")
        pages += 1
        collected.extend(page)
        total = payload.get("totalPages")
        current = payload.get("page")
        if type(total) is int and type(current) is int:
            if current != page_number:
                break
            if page_number >= total:
                complete = total <= max_pages
                break
        else:
            # No declared paging: the page itself is the terminal read.
            complete = True
            break
    return collected, pages, complete


def load_previous_attempt(
    path: Path = PREVIOUS_ATTEMPT_JOURNAL,
) -> dict[str, Any]:
    if not path.is_file():
        raise _ReconcileFailure("HYRO_RECONCILE_PREVIOUS_JOURNAL_MISSING", "journal")
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise _ReconcileFailure("HYRO_RECONCILE_PREVIOUS_JOURNAL_INVALID", "journal") from None
    if not isinstance(payload, Mapping):
        raise _ReconcileFailure("HYRO_RECONCILE_PREVIOUS_JOURNAL_INVALID", "journal")
    recorded_at = _parse_time(payload.get("recordedAt"))
    quantity = _decimal(payload.get("quantity"))
    if payload.get("phase") != "SEND_STARTED" or recorded_at is None or quantity is None:
        raise _ReconcileFailure("HYRO_RECONCILE_PREVIOUS_JOURNAL_INVALID", "journal")
    return {
        "path": str(path),
        "sha256": digest,
        "sha256Expected": PREVIOUS_ATTEMPT_JOURNAL_SHA256,
        "sha256MatchesExpected": digest == PREVIOUS_ATTEMPT_JOURNAL_SHA256,
        "phase": payload.get("phase"),
        "recordedAt": recorded_at,
        "quantity": quantity,
        "referencePrice": _text(payload.get("referencePrice")),
        "targetKey": _text(payload.get("targetKey")),
        # The launcher never persisted the generated client order id, so it is
        # not recoverable locally and must not be guessed.
        "orderLinkId": None,
    }


def _inventory(transport) -> tuple[set[str], dict[str, str], bool]:
    discovery = transport.initialize_and_list_tools()
    tools = {getattr(tool, "name", None): tool for tool in getattr(discovery, "tools", ())}
    names = {name for name in tools if isinstance(name, str)}
    descriptions = {
        name: (getattr(tool, "description", None) or "")
        for name, tool in tools.items() if isinstance(name, str)
    }
    return names, descriptions, bool(tools)


def _conditional_scope(description: str) -> bool:
    text = description.lower() if isinstance(description, str) else ""
    return all(marker in text for marker in ("resting", "untriggered", "nextpagecursor"))


def reconcile(transport, trial_id: str, previous: Mapping[str, Any], now: datetime) -> dict[str, Any]:
    names, descriptions, inventory_ok = _inventory(transport)
    if not inventory_ok:
        raise _ReconcileFailure("HYRO_RECONCILE_INVENTORY_UNCONFIRMED", "inventory")

    tool_calls: list[str] = []
    blockers: list[str] = []

    def call(name: str, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
        payload, _result_format = transport.call_tool_object(name, arguments)
        tool_calls.append(name)
        if not isinstance(payload, Mapping):
            raise _ReconcileFailure("HYRO_RECONCILE_RESULT_OBJECT_REQUIRED", name)
        return payload

    challenge = call("get_challenge", {"challengePublicId": trial_id})
    if challenge.get("publicId") != trial_id:
        raise _ReconcileFailure("HYRO_RECONCILE_TARGET_IDENTITY_MISMATCH", "challenge")
    stage = challenge.get("currentStage")
    stage = stage if isinstance(stage, Mapping) else {}
    stage_id = stage.get("publicId")
    if not isinstance(stage_id, str) or not stage_id:
        raise _ReconcileFailure("HYRO_RECONCILE_STAGE_ID_UNCONFIRMED", "challenge")

    # --- positions (all symbols plus the target symbol) ---------------------
    all_positions: list[Mapping[str, Any]] = []
    symbol_positions: list[Mapping[str, Any]] = []
    positions_complete = False
    try:
        all_positions, _all_pages, all_complete = _page_rows(
            transport, "list_positions", {"challengePublicId": trial_id},
            max_pages=MAX_PAGES, calls=tool_calls,
        )
        symbol_positions, _symbol_pages, symbol_complete = _page_rows(
            transport, "list_positions",
            {"challengePublicId": trial_id, "symbol": SYMBOL},
            max_pages=MAX_PAGES, calls=tool_calls,
        )
        positions_complete = all_complete and symbol_complete
        if not positions_complete:
            blockers.append("HYRO_RECONCILE_POSITIONS_INCOMPLETE")
    except (_ReconcileFailure, HyroMcpHttpError):
        positions_complete = False
        blockers.append("HYRO_RECONCILE_POSITIONS_INCOMPLETE")

    def size_of(row: Mapping[str, Any]) -> Decimal:
        return _decimal(_first(row, ("size", "qty", "quantity"))) or Decimal("0")

    exposed_rows = [row for row in all_positions if size_of(row) != 0]
    positions_state = "CONFIRMED" if positions_complete else "UNKNOWN"

    # --- open orders (resting + untriggered / normal + conditional) ---------
    open_complete = False
    open_rows: list[Mapping[str, Any]] = []
    conditional_confirmed = False
    try:
        open_rows, _open_pages, open_complete = _page_rows(
            transport, "list_open_orders", {"challengePublicId": trial_id},
            max_pages=MAX_PAGES, calls=tool_calls, limit=50,
        )
        conditional_confirmed = _conditional_scope(descriptions.get("list_open_orders", ""))
        if not open_complete:
            blockers.append("HYRO_RECONCILE_OPEN_ORDERS_INCOMPLETE")
    except (_ReconcileFailure, HyroMcpHttpError):
        open_rows, open_complete = [], False
        blockers.append("HYRO_RECONCILE_OPEN_ORDERS_INCOMPLETE")

    # --- history (only observed contracts) ----------------------------------
    advertised_history = [name for name in HISTORY_TOOL_CONTRACTS if name in names]
    not_called_history = sorted(
        name for name in names
        if name not in HISTORY_TOOL_CONTRACTS
        and name not in READ_TOOLS
        and any(hint in name for hint in UNCONFIRMED_READ_HINTS)
    )
    history_rows: list[Mapping[str, Any]] = []
    history_complete = False
    history_tool: str | None = None
    if advertised_history:
        history_tool = advertised_history[0]
        try:
            history_rows, _history_pages, history_complete = _trade_pages(
                transport, stage_id, calls=tool_calls,
            )
            if not history_complete:
                blockers.append("HYRO_RECONCILE_HISTORY_INCOMPLETE")
        except (_ReconcileFailure, HyroMcpHttpError):
            history_complete = False
            blockers.append("HYRO_RECONCILE_HISTORY_INCOMPLETE")
    else:
        blockers.append("HYRO_RECONCILE_HISTORY_CONTRACT_UNAVAILABLE")

    # --- matching -----------------------------------------------------------
    open_candidates = []
    for row in open_rows:
        match = _attribute_match(row, previous, kind="order", now=now)
        if match["matched"]:
            safe = _safe_row(row, "order")
            safe.update(match)
            safe["orderLinkIdMatchesPrevious"] = _client_order_id_matches(
                row, previous.get("orderLinkId")
            )
            open_candidates.append(safe)

    history_candidates = []
    for row in history_rows:
        match = _attribute_match(row, previous, kind="trade", now=now)
        if match["matched"]:
            safe = _safe_row(row, "trade")
            safe.update(match)
            safe["orderLinkIdMatchesPrevious"] = _client_order_id_matches(
                row, previous.get("orderLinkId")
            )
            history_candidates.append(safe)

    strong_open = [row for row in open_candidates if row["strong"]]
    strong_history = [row for row in history_candidates if row["strong"]]

    if len(strong_open) == 1:
        acceptance = "ACCEPTED_OPEN_CANDIDATE"
        fill = "UNFILLED_OPEN_CANDIDATE"
    elif len(strong_open) > 1:
        acceptance = "AMBIGUOUS_OPEN_CANDIDATE"
        fill = "MULTIPLE_OPEN_CANDIDATES"
    elif strong_history:
        acceptance = "ACCEPTED_SETTLED_CANDIDATE"
        fill = "FILLED_SETTLED_CANDIDATE"
    elif exposed_rows:
        acceptance = "UNKNOWN"
        fill = "POSITION_EXPOSED_LINK_UNCONFIRMED"
    elif (
        history_complete and open_complete and positions_complete
        and not open_candidates and not history_candidates
    ):
        # Complete absence is still not proof that nothing was ever sent.
        acceptance = "NO_MATCH_OBSERVED_NOT_PROOF"
        fill = "NO_FILL_OBSERVED_HISTORY_COMPLETE"
    else:
        acceptance = "UNKNOWN"
        fill = "UNKNOWN_HISTORY_INCOMPLETE" if not history_complete else "UNKNOWN"

    unknowns: list[str] = []
    if not previous.get("orderLinkId"):
        unknowns.append("PREVIOUS_ORDER_LINK_ID_NOT_RECORDED")
    if not history_complete:
        unknowns.append("HISTORY_INCOMPLETE_OR_UNAVAILABLE")
    if not open_complete:
        unknowns.append("OPEN_ORDERS_INCOMPLETE")
    if not positions_complete:
        unknowns.append("POSITIONS_INCOMPLETE")
    if not conditional_confirmed:
        unknowns.append("CONDITIONAL_ORDER_SCOPE_UNCONFIRMED")
    if not previous.get("sha256MatchesExpected"):
        unknowns.append("PREVIOUS_JOURNAL_HASH_DIFFERS_FROM_EXPECTED")

    return {
        "source": "HYRO_OFFICIAL_MCP_RECONCILE_READ_ONLY",
        "observedAt": now.isoformat(),
        "target": {
            "bindingKey": target_binding_key(trial_id),
            "identityVerified": True,
            "status": _safe_enum(challenge.get("status")),
            "stageType": _safe_enum(stage.get("type")),
        },
        "previousAttempt": {
            "path": previous["path"],
            "sha256": previous["sha256"],
            "sha256Expected": previous["sha256Expected"],
            "sha256MatchesExpected": previous["sha256MatchesExpected"],
            "phase": previous["phase"],
            "recordedAt": previous["recordedAt"].isoformat(),
            "quantity": str(previous["quantity"]),
            "referencePrice": previous.get("referencePrice"),
            "targetKey": previous.get("targetKey"),
            "orderLinkId": "NOT_RECORDED",
        },
        "read": {
            "positions": {
                "allRowCount": len(all_positions),
                "symbolRowCount": len(symbol_positions),
                "exposedRowCount": len(exposed_rows),
                "exposed": bool(exposed_rows),
                "complete": positions_complete,
                "state": positions_state,
                "rows": [_safe_row(row, "position") for row in all_positions],
            },
            "openOrders": {
                "rowCount": len(open_rows),
                "complete": open_complete,
                "conditionalScope": "CONFIRMED" if conditional_confirmed else "UNKNOWN",
                "rows": [_safe_row(row, "order") for row in open_rows],
            },
            "history": {
                "tool": history_tool,
                "advertisedTools": sorted(advertised_history),
                "advertisedButNotCalled": not_called_history,
                "rowCount": len(history_rows),
                "pagesRead": len([c for c in tool_calls if c == history_tool]) if history_tool else 0,
                "complete": history_complete,
                "rows": [_safe_row(row, "trade") for row in history_rows],
            },
        },
        "toolInventory": {
            "advertised": sorted(names),
            "previewAdvertised": "preview_order" in names,
            "forbiddenAdvertised": sorted(FORBIDDEN_TOOLS.intersection(names)),
            "allowlist": list(READ_TOOLS),
        },
        "match": {
            "previousOrderLinkId": "NOT_RECORDED",
            "openCandidates": open_candidates,
            "historyCandidates": history_candidates,
        },
        "assessment": {
            "previousOrderAcceptance": acceptance,
            "fillAndHistoryEvidence": fill,
            "completeness": "COMPLETE" if not unknowns else "PARTIAL",
            "unknowns": unknowns,
            "blockers": blockers,
            "note": (
                "A flat account with zero open orders is not proof that the "
                "previous send never reached the venue."
            ),
        },
        "toolCalls": tool_calls,
        "toolCallCount": len(tool_calls),
        "mutationCalls": 0,
        "previewCalls": 0,
        "orderCalls": 0,
    }


def write_state(payload: Mapping[str, Any]) -> Path:
    directory = REPO_ROOT / "tmp" / "chatgpt_reviews"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (
        f"cc_hyro_reconcile_{datetime.now(timezone.utc):%Y%m%d_%H%M%SZ}.json"
    )
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True)
        handle.write("\n")
    return path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _interrupted(_signum, _frame):
    raise KeyboardInterrupt


def _run() -> tuple[dict[str, Any], Path]:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise _ReconcileFailure("TTY_REQUIRED", "input")
    signal.signal(signal.SIGINT, _interrupted)
    signal.signal(signal.SIGTERM, _interrupted)

    token = getpass.getpass("Hyro Trading ON token (hidden, read-only): ")
    trial_id = getpass.getpass("Hyro Trial public ID (hidden): ")
    if not token or not trial_id:
        raise _ReconcileFailure("HYRO_RECONCILE_INPUT_REQUIRED", "input")

    binding = target_binding_key(trial_id)
    if binding != EXPECTED_TARGET_KEY:
        raise _ReconcileFailure("HYRO_RECONCILE_TARGET_BINDING_MISMATCH", "target")

    previous = load_previous_attempt()
    if previous.get("targetKey") != binding:
        raise _ReconcileFailure("HYRO_RECONCILE_PREVIOUS_TARGET_MISMATCH", "journal")

    transport = HyroMcpHttpTransport(
        HyroMcpHttpConfig(
            credential_reference="HYRO_MCP_TRADING_TOKEN",
            endpoint=HYRO_OFFICIAL_MCP_ENDPOINT,
            allow_network=True,
            timeout_seconds=3,
        ),
        _MemoryCredential(token),
        allowed_tool_names=READ_TOOLS,
    )
    now = datetime.now(timezone.utc)
    state = reconcile(transport, trial_id, previous, now)
    path = write_state(state)
    return state, path


def main() -> int:
    try:
        state, path = _run()
    except BoundedTrialError as error:
        stage = getattr(error, "stage", "unknown")
        print("RECONCILE_STATUS=FAILED_SAFE")
        print(f"FAILED_SAFE_CODE={error.safe_code}")
        print(f"FAILURE_STAGE={stage}")
        print("MUTATION_CALL_COUNT=0")
        print("PREVIEW_CALL_COUNT=0")
        print("ORDER_CALL_COUNT=0")
        return 2
    except KeyboardInterrupt:
        print("RECONCILE_STATUS=FAILED_SAFE")
        print("FAILED_SAFE_CODE=HYRO_RECONCILE_INTERRUPTED")
        print("MUTATION_CALL_COUNT=0")
        print("PREVIEW_CALL_COUNT=0")
        print("ORDER_CALL_COUNT=0")
        return 2
    except Exception:
        print("RECONCILE_STATUS=FAILED_SAFE")
        print("FAILED_SAFE_CODE=HYRO_RECONCILE_FAILED")
        print("MUTATION_CALL_COUNT=0")
        print("PREVIEW_CALL_COUNT=0")
        print("ORDER_CALL_COUNT=0")
        return 2

    assessment = state["assessment"]
    print("RECONCILE_STATUS=OK")
    print(f"TARGET_BINDING_KEY={state['target']['bindingKey']}")
    print(f"PREVIOUS_ORDER_LINK_ID={state['match']['previousOrderLinkId']}")
    print(f"PREVIOUS_ATTEMPT_AT={state['previousAttempt']['recordedAt']}")
    print(f"CURRENT_POSITION_COUNT={state['read']['positions']['allRowCount']}")
    print(f"CURRENT_POSITION_EXPOSED={str(state['read']['positions']['exposed']).upper()}")
    print(f"OPEN_ORDER_COUNT={state['read']['openOrders']['rowCount']}")
    print(f"CONDITIONAL_ORDER_SCOPE={state['read']['openOrders']['conditionalScope']}")
    print(f"HISTORY_TOOL={state['read']['history']['tool']}")
    print(f"HISTORY_COMPLETE={str(state['read']['history']['complete']).upper()}")
    print(f"MATCHED_OPEN_CANDIDATES={len(state['match']['openCandidates'])}")
    print(f"MATCHED_HISTORY_CANDIDATES={len(state['match']['historyCandidates'])}")
    print(f"PREVIOUS_ORDER_ACCEPTANCE={assessment['previousOrderAcceptance']}")
    print(f"FILL_AND_HISTORY_EVIDENCE={assessment['fillAndHistoryEvidence']}")
    print(f"COMPLETENESS={assessment['completeness']}")
    print("UNKNOWNS=" + ",".join(assessment["unknowns"]))
    print("MUTATION_CALL_COUNT=0")
    print("PREVIEW_CALL_COUNT=0")
    print("ORDER_CALL_COUNT=0")
    print(f"OWNER_STATE_PATH={path}")
    print(f"STATE_SHA256={_sha256(path)}")
    print("NEXT_SAFE_ACTION=Report acceptance/fill/residual from this read; keep UNKNOWN where history is incomplete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
