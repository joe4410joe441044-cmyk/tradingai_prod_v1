#!/usr/bin/env python3
"""Execution-bound, read-only reconciliation of the current Free Trial cycle.

This is the reconciliation entry point for the *current* execution unit
``hyro-exec-20261124t145312z-a69f813c``.  It deliberately does not reuse the
older ``SEND_STARTED``-only journal: that script is bound to the previous
attempt and has no ``clientOrderId``.  Here the send journal already recorded a
``SEND_RESULT_RECORDED`` result and the exact ``clientOrderId``
``hyro-2a835735b77d2673c47a26373e13cb5``, so orders and settled history can be
matched by positive identity (falling back to attribute+window as a *candidate*
only).

The parser, safe-row projector and attribute matcher are reused from
``cc_hyro_reconcile_previous_order_read_only``; the row/pagination parser is the
shared ``backend.execution.hyro_read_payload`` module.

Safety properties (structural):

* Exactly two hidden TTY inputs: the Trading ON token and the current Trial ID.
* Only ``READ_TOOLS`` may be dispatched.  ``preview_order`` and every mutation
  tool are absent and rejected both by this wrapper and by the transport
  allowlist.
* No credential and no raw provider response is printed or persisted.
* Pagination, call-count and timeout ceilings are bounded; reaching a ceiling or
  a partial/failed read is reported as UNKNOWN, never coerced to an empty list.
* No automatic retry of a failed read.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import getpass
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
import uuid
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
from backend.prop_trading.hyro_bounded_trial_runner import (
    BoundedTrialError,
    target_binding_key,
)
from scripts import cc_hyro_reconcile_previous_order_read_only as shared
from scripts.cc_hyro_bounded_trial_runner import _json_default, _MemoryCredential


# The approved immutable binding for the current FREE Trial and execution unit.
EXPECTED_TARGET_KEY = "697e0f4443472051103b2d11a739ed63"
EXECUTION_ID = "hyro-exec-20261124t145312z-a69f813c"
EXPECTED_CLIENT_ORDER_ID = "hyro-2a835735b77d2673c47a26373e13cb5"
EXPECTED_STAGE_PUBLIC_ID = "PrCTSqf7WPJaCGTS0OUw3"
SYMBOL = "BTCUSDT"

SEND_JOURNAL = (
    REPO_ROOT / "tmp" / "chatgpt_reviews"
    / f"cc_hyro_exec_{EXECUTION_ID}_send_attempt.json"
)
SEND_JOURNAL_SHA256 = (
    "80ef885021004bcfc56c45bbfba893a240a46fcb37bd6b1a44aa0c5163bdb112"
)
CLOSE_JOURNAL = (
    REPO_ROOT / "tmp" / "chatgpt_reviews"
    / f"cc_hyro_exec_{EXECUTION_ID}_close_attempt.json"
)
CLOSE_JOURNAL_SHA256 = (
    "d8df4589a2209135157976356e537eef330c7a327410bfb036d31823d5864b26"
)

# Bounded read envelope.  Values are recorded in the output so a reader can see
# exactly when a result was truncated or capped.
MAX_PAGES = 20
MAX_HISTORY_PAGES = 20
HISTORY_PAGE_SIZE = 100
OPEN_ORDER_PAGE_LIMIT = 50
MAX_TOTAL_CALLS = 64
TIMEOUT_SECONDS = 3

# Only these tools may ever be dispatched.  ``get_stage_metrics`` is not needed
# for exposure/order reconciliation and is therefore not called.  Any history
# tool other than the observed ``get_stage_trades`` contract is reported by name
# and never guessed at.
READ_TOOLS = (
    "get_challenge",
    "get_stage_trades",
    "list_open_orders",
    "list_positions",
)
REQUIRED_TOOLS = ("get_challenge", "list_open_orders", "list_positions")
HISTORY_TOOL = "get_stage_trades"

FORBIDDEN_TOOLS = frozenset({
    "place_order", "cancel_order", "cancel_all_orders", "close_position",
    "set_trading_stop", "set_protective_order", "set_leverage", "preview_order",
})
if FORBIDDEN_TOOLS.intersection(READ_TOOLS):
    raise RuntimeError("HYRO_EXEC_RECONCILE_ALLOWLIST_INVALID")

# Match the execution's own recorded window instead of the wall-clock time so a
# much-later reconciliation run cannot sweep unrelated later trades into this
# cycle.  The window below spans send-5min .. max(send, close)+1min.
MATCH_WINDOW_BEFORE = timedelta(minutes=5)

_UNCONFIRMED_HISTORY_HINTS = shared.UNCONFIRMED_READ_HINTS


class _ReconcileFailure(BoundedTrialError):
    def __init__(self, safe_code: str, stage: str) -> None:
        super().__init__(safe_code)
        self.stage = stage


class _ReadOnlyTransport:
    """Structural allowlist + call ceiling in front of the real transport."""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.calls: list[str] = []

    def initialize_and_list_tools(self):
        return self._inner.initialize_and_list_tools()

    def call_tool_object(self, name: str, arguments: Mapping[str, Any]):
        if name not in READ_TOOLS:
            raise _ReconcileFailure("HYRO_RECONCILE_MUTATION_BLOCKED", name)
        if len(self.calls) >= MAX_TOTAL_CALLS:
            raise _ReconcileFailure("HYRO_RECONCILE_CALL_LIMIT", name)
        self.calls.append(name)
        return self._inner.call_tool_object(name, arguments)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _decimal_or_none(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def load_send_journal(path: Path = SEND_JOURNAL) -> dict[str, Any]:
    """Load and strictly bind the current execution's send journal."""

    if not path.is_file():
        raise _ReconcileFailure("HYRO_RECONCILE_EXECUTION_JOURNAL_MISSING", "journal")
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise _ReconcileFailure(
            "HYRO_RECONCILE_EXECUTION_JOURNAL_INVALID", "journal"
        ) from None
    if not isinstance(payload, Mapping):
        raise _ReconcileFailure("HYRO_RECONCILE_EXECUTION_JOURNAL_INVALID", "journal")

    if payload.get("executionId") != EXECUTION_ID:
        raise _ReconcileFailure("HYRO_RECONCILE_EXECUTION_ID_MISMATCH", "journal")
    if payload.get("targetKey") != EXPECTED_TARGET_KEY:
        raise _ReconcileFailure("HYRO_RECONCILE_TARGET_BINDING_MISMATCH", "journal")
    if payload.get("clientOrderId") != EXPECTED_CLIENT_ORDER_ID:
        raise _ReconcileFailure("HYRO_RECONCILE_CLIENT_ORDER_ID_MISMATCH", "journal")
    if payload.get("stagePublicId") != EXPECTED_STAGE_PUBLIC_ID:
        raise _ReconcileFailure("HYRO_RECONCILE_STAGE_ID_MISMATCH", "journal")
    if str(payload.get("symbol") or "").upper() != SYMBOL:
        raise _ReconcileFailure("HYRO_RECONCILE_SYMBOL_MISMATCH", "journal")

    recorded_at = shared._parse_time(payload.get("recordedAt"))
    quantity = _decimal_or_none(payload.get("quantity"))
    if recorded_at is None or quantity is None:
        raise _ReconcileFailure("HYRO_RECONCILE_EXECUTION_JOURNAL_INVALID", "journal")

    return {
        "path": str(path),
        "sha256": digest,
        "sha256Expected": SEND_JOURNAL_SHA256,
        "sha256MatchesExpected": digest == SEND_JOURNAL_SHA256,
        "executionId": payload.get("executionId"),
        "clientOrderId": payload.get("clientOrderId"),
        "stagePublicId": payload.get("stagePublicId"),
        "phase": payload.get("phase"),
        "recordedAt": recorded_at,
        "quantity": quantity,
        "referencePrice": shared._text(payload.get("referencePrice")),
        "side": shared._text(payload.get("side")),
        "targetKey": payload.get("targetKey"),
    }


def load_close_journal(path: Path = CLOSE_JOURNAL) -> dict[str, Any]:
    """Load the close journal as *local* evidence; never as provider proof."""

    if not path.is_file():
        return {
            "available": False,
            "path": str(path),
            "safeErrorCode": "HYRO_RECONCILE_CLOSE_JOURNAL_MISSING",
        }
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {
            "available": False,
            "path": str(path),
            "sha256": digest,
            "safeErrorCode": "HYRO_RECONCILE_CLOSE_JOURNAL_INVALID",
        }
    if not isinstance(payload, Mapping):
        return {
            "available": False,
            "path": str(path),
            "sha256": digest,
            "safeErrorCode": "HYRO_RECONCILE_CLOSE_JOURNAL_INVALID",
        }
    bound = (
        payload.get("executionId") == EXECUTION_ID
        and payload.get("targetKey") == EXPECTED_TARGET_KEY
        and payload.get("stagePublicId") == EXPECTED_STAGE_PUBLIC_ID
    )
    recorded_at = shared._parse_time(payload.get("recordedAt"))
    return {
        "available": True,
        "boundToExecution": bound,
        "path": str(path),
        "sha256": digest,
        "sha256Expected": CLOSE_JOURNAL_SHA256,
        "sha256MatchesExpected": digest == CLOSE_JOURNAL_SHA256,
        "phase": shared._safe_enum(payload.get("phase")),
        "closeState": shared._safe_enum(payload.get("closeState")),
        "flat": payload.get("flat"),
        "openOrderCount": payload.get("openOrderCount"),
        "recordedAt": recorded_at.isoformat() if recorded_at is not None else None,
    }


def _match_reference(binding: Mapping[str, Any], close: Mapping[str, Any]) -> datetime:
    moments = [binding["recordedAt"]]
    close_at = shared._parse_time(close.get("recordedAt"))
    if close_at is not None:
        moments.append(close_at)
    return max(moments)


def _candidate(
    row: Mapping[str, Any], binding: Mapping[str, Any], *, kind: str,
    match_at: datetime,
) -> dict[str, Any]:
    identity = shared._client_order_id_matches(row, EXPECTED_CLIENT_ORDER_ID)
    attribute = shared._attribute_match(row, binding, kind=kind, now=match_at)
    matched = identity or attribute["matched"]
    if not matched:
        return {}
    safe = shared._safe_row(row, kind)
    safe.update(attribute)
    safe["clientOrderIdMatch"] = identity
    safe["orderLinkIdMatchesExecution"] = identity
    return safe


def _collect_advertised_history(names: set[str]) -> tuple[list[str], list[str]]:
    advertised = [name for name in (HISTORY_TOOL,) if name in names]
    not_called = sorted(
        name for name in names
        if name not in READ_TOOLS
        and any(hint in name for hint in _UNCONFIRMED_HISTORY_HINTS)
    )
    return advertised, not_called


def reconcile(
    transport,
    trial_id: str,
    binding: Mapping[str, Any],
    close: Mapping[str, Any],
    now: datetime,
) -> dict[str, Any]:
    names, descriptions, inventory_ok = shared._inventory(transport)
    if not inventory_ok:
        raise _ReconcileFailure("HYRO_RECONCILE_INVENTORY_UNCONFIRMED", "inventory")

    missing = [tool for tool in REQUIRED_TOOLS if tool not in names]
    if missing:
        raise _ReconcileFailure(
            "HYRO_RECONCILE_REQUIRED_TOOL_MISSING", "inventory"
        )

    bookkeeping: list[str] = []
    blockers: list[str] = []
    unknowns: list[str] = []

    def call(name: str, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
        payload, _fmt = transport.call_tool_object(name, arguments)
        if not isinstance(payload, Mapping):
            raise _ReconcileFailure("HYRO_RECONCILE_RESULT_OBJECT_REQUIRED", name)
        return payload

    # --- target identity + latest stage --------------------------------------
    challenge = call("get_challenge", {"challengePublicId": trial_id})
    if challenge.get("publicId") != trial_id:
        raise _ReconcileFailure("HYRO_RECONCILE_TARGET_IDENTITY_MISMATCH", "challenge")
    # The trial id -> EXPECTED_TARGET_KEY binding is enforced in ``_run`` before
    # any network call (the raw trial id is never persisted here).  This method
    # additionally proves the official challenge echoes the same id.
    binding_key = target_binding_key(trial_id)
    stage = challenge.get("currentStage")
    stage = stage if isinstance(stage, Mapping) else {}
    stage_id = stage.get("publicId")
    if not isinstance(stage_id, str) or not stage_id:
        raise _ReconcileFailure("HYRO_RECONCILE_STAGE_ID_UNCONFIRMED", "challenge")
    if stage_id != EXPECTED_STAGE_PUBLIC_ID:
        raise _ReconcileFailure("HYRO_RECONCILE_STAGE_ID_MISMATCH", "challenge")

    # --- positions (all symbols and the target symbol) -----------------------
    all_positions: list[Mapping[str, Any]] = []
    symbol_positions: list[Mapping[str, Any]] = []
    positions_complete = False
    try:
        all_positions, _ap, all_complete = shared._page_rows(
            transport, "list_positions", {"challengePublicId": trial_id},
            max_pages=MAX_PAGES, calls=bookkeeping,
        )
        symbol_positions, _sp, symbol_complete = shared._page_rows(
            transport, "list_positions",
            {"challengePublicId": trial_id, "symbol": SYMBOL},
            max_pages=MAX_PAGES, calls=bookkeeping,
        )
        positions_complete = all_complete and symbol_complete
        if not positions_complete:
            blockers.append("HYRO_RECONCILE_POSITIONS_INCOMPLETE")
    except (_ReconcileFailure, HyroMcpHttpError):
        positions_complete = False
        blockers.append("HYRO_RECONCILE_POSITIONS_INCOMPLETE")

    def size_of(row: Mapping[str, Any]) -> Decimal:
        return shared._decimal(shared._first(row, ("size", "qty", "quantity"))) or Decimal("0")

    exposed_rows = [row for row in all_positions if size_of(row) != 0]

    # --- open orders (resting + untriggered = normal + conditional) ----------
    open_complete = False
    open_rows: list[Mapping[str, Any]] = []
    conditional_confirmed = False
    try:
        open_rows, _op, open_complete = shared._page_rows(
            transport, "list_open_orders", {"challengePublicId": trial_id},
            max_pages=MAX_PAGES, calls=bookkeeping,
            limit=OPEN_ORDER_PAGE_LIMIT,
        )
        conditional_confirmed = shared._conditional_scope(
            descriptions.get("list_open_orders", "")
        )
        if not open_complete:
            blockers.append("HYRO_RECONCILE_OPEN_ORDERS_INCOMPLETE")
    except (_ReconcileFailure, HyroMcpHttpError):
        open_rows, open_complete = [], False
        blockers.append("HYRO_RECONCILE_OPEN_ORDERS_INCOMPLETE")

    # --- history (only the observed get_stage_trades contract) ---------------
    advertised_history, not_called_history = _collect_advertised_history(names)
    history_rows: list[Mapping[str, Any]] = []
    history_complete = False
    history_tool: str | None = None
    if advertised_history:
        history_tool = HISTORY_TOOL
        try:
            history_rows, _hp, history_complete = shared._trade_pages(
                transport, stage_id, calls=bookkeeping, max_pages=MAX_HISTORY_PAGES,
            )
            if not history_complete:
                blockers.append("HYRO_RECONCILE_HISTORY_INCOMPLETE")
        except (_ReconcileFailure, HyroMcpHttpError):
            history_complete = False
            blockers.append("HYRO_RECONCILE_HISTORY_INCOMPLETE")
    else:
        blockers.append("HYRO_RECONCILE_HISTORY_CONTRACT_UNAVAILABLE")

    # --- matching (clientOrderId identity first, attributes as candidate) ----
    match_at = _match_reference(binding, close)
    open_candidates = [
        candidate for row in open_rows
        if (candidate := _candidate(row, binding, kind="order", match_at=match_at))
    ]
    history_candidates = [
        candidate for row in history_rows
        if (candidate := _candidate(row, binding, kind="trade", match_at=match_at))
    ]

    # --- classification ------------------------------------------------------
    if not binding.get("sha256MatchesExpected"):
        unknowns.append("SEND_JOURNAL_HASH_DIFFERS_FROM_EXPECTED")
    if not positions_complete:
        unknowns.append("POSITIONS_INCOMPLETE")
    if not open_complete:
        unknowns.append("OPEN_ORDERS_INCOMPLETE")
    if not conditional_confirmed:
        unknowns.append("CONDITIONAL_ORDER_SCOPE_UNCONFIRMED")
    if history_tool is None:
        unknowns.append("HISTORY_CONTRACT_UNAVAILABLE")
    elif not history_complete:
        unknowns.append("HISTORY_INCOMPLETE")
    if not close.get("available") or not close.get("boundToExecution"):
        unknowns.append("CLOSE_JOURNAL_UNCONFIRMED")

    flat = positions_complete and not exposed_rows
    orders_empty = open_complete and not open_rows
    if exposed_rows:
        current_exposure = "EXPOSURE_PRESENT"
    elif open_rows:
        current_exposure = "OPEN_ORDERS_PRESENT"
    elif flat and orders_empty and conditional_confirmed:
        current_exposure = "CURRENT_EXPOSURE_CLEAR"
    else:
        current_exposure = "UNKNOWN"

    identity_history = [c for c in history_candidates if c["clientOrderIdMatch"]]
    if identity_history:
        history_match = "CLIENT_ORDER_ID_MATCH"
    elif history_candidates:
        history_match = "ATTRIBUTE_CANDIDATE_ONLY"
    elif history_complete:
        history_match = "NO_MATCH_OBSERVED_IN_COMPLETE_HISTORY"
    else:
        history_match = "UNKNOWN"

    notes = [
        "A flat account with zero open orders proves current exposure only; it "
        "does not prove the entry/close history attribution.",
        "A history/order match by symbol/side/qty/time is a candidate, not a "
        "venue-identity proof. Only a clientOrderId match is identity.",
        "Closed-trade rows are not the same as dedicated fill statements; a PnL "
        "difference is not assumed to be fees.",
    ]

    return {
        "source": "HYRO_OFFICIAL_MCP_EXECUTION_RECONCILE_READ_ONLY",
        "observedAt": now.isoformat(),
        "execution": {
            "executionId": EXECUTION_ID,
            "targetBindingKey": EXPECTED_TARGET_KEY,
            "clientOrderId": EXPECTED_CLIENT_ORDER_ID,
            "expectedStagePublicId": EXPECTED_STAGE_PUBLIC_ID,
        },
        "target": {
            "bindingKey": binding_key,
            "bindingKeyMatchesExpected": binding_key == EXPECTED_TARGET_KEY,
            "identityVerified": True,
            "status": shared._safe_enum(challenge.get("status")),
            "stageType": shared._safe_enum(stage.get("type")),
            "stagePublicId": stage_id,
            "stageMatchesExpected": stage_id == EXPECTED_STAGE_PUBLIC_ID,
        },
        "localEvidence": {
            "sendJournal": {
                "path": binding["path"],
                "sha256": binding["sha256"],
                "sha256Expected": binding["sha256Expected"],
                "sha256MatchesExpected": binding["sha256MatchesExpected"],
                "executionId": binding["executionId"],
                "clientOrderId": binding["clientOrderId"],
                "phase": binding["phase"],
                "recordedAt": binding["recordedAt"].isoformat(),
                "quantity": str(binding["quantity"]),
                "referencePrice": binding["referencePrice"],
                "side": binding["side"],
            },
            "closeJournal": close,
        },
        "read": {
            "positions": {
                "allRowCount": len(all_positions),
                "symbolRowCount": len(symbol_positions),
                "exposedRowCount": len(exposed_rows),
                "exposed": bool(exposed_rows),
                "complete": positions_complete,
                "state": "CONFIRMED" if positions_complete else "UNKNOWN",
                "rows": [shared._safe_row(row, "position") for row in all_positions],
            },
            "openOrders": {
                "rowCount": len(open_rows),
                "complete": open_complete,
                "conditionalScope": "CONFIRMED" if conditional_confirmed else "UNKNOWN",
                "rows": [shared._safe_row(row, "order") for row in open_rows],
            },
            "history": {
                "tool": history_tool,
                "advertisedTools": advertised_history,
                "advertisedButNotCalled": not_called_history,
                "rowCount": len(history_rows),
                "pagesRead": bookkeeping.count(history_tool) if history_tool else 0,
                "complete": history_complete,
                "rows": [shared._safe_row(row, "trade") for row in history_rows],
            },
        },
        "toolInventory": {
            "advertised": sorted(names),
            "required": list(REQUIRED_TOOLS),
            "requiredMissing": missing,
            "previewAdvertised": "preview_order" in names,
            "forbiddenAdvertised": sorted(FORBIDDEN_TOOLS.intersection(names)),
            "allowlist": list(READ_TOOLS),
        },
        "limits": {
            "maxPages": MAX_PAGES,
            "maxHistoryPages": MAX_HISTORY_PAGES,
            "historyPageSize": HISTORY_PAGE_SIZE,
            "openOrderPageLimit": OPEN_ORDER_PAGE_LIMIT,
            "maxTotalCalls": MAX_TOTAL_CALLS,
            "timeoutSeconds": TIMEOUT_SECONDS,
            "autoRetry": "NONE",
        },
        "match": {
            "executionClientOrderId": EXPECTED_CLIENT_ORDER_ID,
            "matchWindowReference": match_at.isoformat(),
            "openCandidates": open_candidates,
            "historyCandidates": history_candidates,
        },
        "assessment": {
            "currentExposure": current_exposure,
            "positionsFlat": flat if positions_complete else None,
            "openOrdersEmpty": orders_empty if open_complete else None,
            "conditionalScope": "CONFIRMED" if conditional_confirmed else "UNKNOWN",
            "completeness": "COMPLETE" if not unknowns else "PARTIAL",
            "historyMatch": history_match,
            "unknowns": unknowns,
            "blockers": blockers,
            "notes": notes,
        },
        "toolCalls": list(transport.calls),
        "toolCallCount": len(transport.calls),
        "mutationCalls": 0,
        "previewCalls": 0,
        "orderCalls": 0,
    }


def _state_directory() -> Path:
    return REPO_ROOT / "tmp" / "chatgpt_reviews"


def _fsync_directory(directory: Path) -> None:
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_state(payload: Mapping[str, Any], directory: Path | None = None) -> Path:
    """Serialize fully, then publish atomically without leaving partial files."""

    target_directory = directory or _state_directory()
    target_directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
    base = f"cc_hyro_execution_reconcile_{EXECUTION_ID}_{stamp}"
    body = (json.dumps(payload, sort_keys=True, default=_json_default) + "\n").encode("utf-8")
    temporary = target_directory / f".{base}.{uuid.uuid4().hex}.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        suffix = 0
        while True:
            name = f"{base}{'' if suffix == 0 else f'_{suffix}'}.json"
            path = target_directory / name
            if not path.exists():
                try:
                    os.link(temporary, path)
                except FileExistsError:
                    suffix += 1
                    continue
                try:
                    _fsync_directory(target_directory)
                except OSError:
                    pass
                return path
            suffix += 1
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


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

    if target_binding_key(trial_id) != EXPECTED_TARGET_KEY:
        raise _ReconcileFailure("HYRO_RECONCILE_TARGET_BINDING_MISMATCH", "target")

    binding = load_send_journal()
    close = load_close_journal()

    transport = _ReadOnlyTransport(HyroMcpHttpTransport(
        HyroMcpHttpConfig(
            credential_reference="HYRO_MCP_TRADING_TOKEN",
            endpoint=HYRO_OFFICIAL_MCP_ENDPOINT,
            allow_network=True,
            timeout_seconds=TIMEOUT_SECONDS,
        ),
        _MemoryCredential(token),
        allowed_tool_names=READ_TOOLS,
    ))
    now = datetime.now(timezone.utc)
    state = reconcile(transport, trial_id, binding, close, now)
    path = write_state(state)
    return state, path


def main() -> int:
    try:
        state, path = _run()
    except BoundedTrialError as error:
        print("RECONCILE_STATUS=FAILED_SAFE")
        print(f"FAILED_SAFE_CODE={error.safe_code}")
        print(f"FAILURE_STAGE={getattr(error, 'stage', 'unknown')}")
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
    print(f"EXECUTION_ID={state['execution']['executionId']}")
    print(f"TARGET_BINDING_KEY={state['target']['bindingKey']}")
    print(f"STAGE_MATCHES_EXPECTED={str(state['target']['stageMatchesExpected']).upper()}")
    print(f"CLIENT_ORDER_ID={state['execution']['clientOrderId']}")
    print(f"CURRENT_EXPOSURE={assessment['currentExposure']}")
    print(f"CURRENT_POSITION_COUNT={state['read']['positions']['allRowCount']}")
    print(f"CURRENT_POSITION_EXPOSED={str(state['read']['positions']['exposed']).upper()}")
    print(f"POSITIONS_COMPLETE={str(state['read']['positions']['complete']).upper()}")
    print(f"OPEN_ORDER_COUNT={state['read']['openOrders']['rowCount']}")
    print(f"OPEN_ORDERS_COMPLETE={str(state['read']['openOrders']['complete']).upper()}")
    print(f"CONDITIONAL_ORDER_SCOPE={state['read']['openOrders']['conditionalScope']}")
    print(f"HISTORY_TOOL={state['read']['history']['tool']}")
    print(f"HISTORY_COMPLETE={str(state['read']['history']['complete']).upper()}")
    print(f"HISTORY_MATCH={assessment['historyMatch']}")
    print(f"MATCHED_OPEN_CANDIDATES={len(state['match']['openCandidates'])}")
    print(f"MATCHED_HISTORY_CANDIDATES={len(state['match']['historyCandidates'])}")
    print(f"COMPLETENESS={assessment['completeness']}")
    print("UNKNOWNS=" + ",".join(assessment["unknowns"]))
    print(f"TOOL_CALL_COUNT={state['toolCallCount']}")
    print("MUTATION_CALL_COUNT=0")
    print("PREVIEW_CALL_COUNT=0")
    print("ORDER_CALL_COUNT=0")
    print(f"OWNER_STATE_PATH={path}")
    print(f"STATE_SHA256={_sha256(path)}")
    print("NEXT_SAFE_ACTION=Report leftover position/orders and history attribution from this read; keep UNKNOWN where reads are incomplete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
