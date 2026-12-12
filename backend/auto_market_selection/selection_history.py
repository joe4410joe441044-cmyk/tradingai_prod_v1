"""Work FF-03 bounded market selection history and evidence.

Selection decisions are recorded so they can be explained retrospectively.  The
store deliberately:

* reuses the existing evidence vocabulary (evaluation ids, scanner/ranking
  cycle ids, provider universe revision, provider/account identity) instead of
  creating a competing knowledge store;
* keeps bounded retention per account and bounded reads;
* separates *preview* evaluations from actual selection changes, so a preview
  never looks like a committed change;
* stores only an allow-listed projection — no credentials, tokens, raw provider
  responses or account secrets can be persisted.

The evidence contract is documented for WORK I / AI Advisor consumers through
``evidence_contract()``.
"""

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from hashlib import sha256
import json
from threading import RLock
from types import MappingProxyType
from typing import Mapping, Optional, Tuple


SELECTION_HISTORY_CONTRACT_VERSION = "work-ff-03-selection-history/v1"
DEFAULT_MAX_EVENTS_PER_ACCOUNT = 50
DEFAULT_MAX_ACCOUNTS = 32
DEFAULT_READ_LIMIT = 10


class SelectionEventKind(str, Enum):
    SELECTION = "SELECTION"
    SELECTION_CHANGE = "SELECTION_CHANGE"
    NO_SELECTION = "NO_SELECTION"
    PREVIEW = "PREVIEW"


_ALLOWED_EVIDENCE_FIELDS = (
    "kind",
    "evaluationId",
    "recordedAt",
    "evaluatedAt",
    "accountId",
    "provider",
    "stage",
    "universeRevision",
    "marketDataVenue",
    "marketDataStatus",
    "selectionMode",
    "selectedSymbol",
    "previousSymbol",
    "selectedRank",
    "fallbackApplied",
    "topCandidates",
    "reasonCodes",
    "changeReason",
    "fallbackReason",
    "noSelectionReason",
    "configurationRevision",
    "scannerCycleId",
    "rankingCycleId",
    "counts",
)


def _encoded(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, tuple):
        return [_encoded(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): _encoded(item) for key, item in value.items()}
    return value


def _mapping(value: object) -> dict:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "to_read_model"):
        return dict(value.to_read_model())
    if hasattr(value, "to_dict"):
        return dict(value.to_dict())
    return {}


@dataclass(frozen=True)
class SelectionHistoryEvent:
    """One bounded, allow-listed selection evidence record."""

    event_id: str
    kind: SelectionEventKind
    evaluation_id: str
    recorded_at: str
    payload: Mapping[str, object]

    def __post_init__(self) -> None:
        if not isinstance(self.kind, SelectionEventKind):
            raise TypeError("SelectionEventKind required")
        sanitized = {
            key: _encoded(value)
            for key, value in dict(self.payload).items()
            if key in _ALLOWED_EVIDENCE_FIELDS
        }
        object.__setattr__(self, "payload", MappingProxyType(sanitized))

    @property
    def account_id(self) -> Optional[str]:
        value = self.payload.get("accountId")
        return str(value) if value else None

    @property
    def selected_symbol(self) -> Optional[str]:
        value = self.payload.get("selectedSymbol")
        return str(value) if value else None

    def to_dict(self) -> dict:
        return {
            "eventId": self.event_id,
            "kind": self.kind.value,
            "recordedAt": self.recorded_at,
            "evidence": dict(self.payload),
        }

    def to_read_model(self) -> dict:
        return {
            "eventId": self.event_id,
            "kind": self.kind.value,
            "recordedAt": self.recorded_at,
            "evaluatedAt": self.payload.get("evaluatedAt"),
            "provider": self.payload.get("provider"),
            "selectionMode": self.payload.get("selectionMode"),
            "selectedSymbol": self.payload.get("selectedSymbol"),
            "previousSymbol": self.payload.get("previousSymbol"),
            "fallbackApplied": self.payload.get("fallbackApplied"),
            "reasonCodes": list(self.payload.get("reasonCodes") or []),
            "noSelectionReason": self.payload.get("noSelectionReason"),
            "changeReason": self.payload.get("changeReason"),
        }


def _top_candidates(ranking, limit: int = 5) -> Tuple[dict, ...]:
    read = _mapping(ranking)
    entries = read.get("rankedCandidates") or read.get("evaluatedCandidates") or ()
    result = []
    for item in entries:
        if not isinstance(item, Mapping):
            continue
        result.append({
            "rank": item.get("rank"),
            "symbol": item.get("symbol"),
            "score": _encoded(item.get("rankingScore")),
        })
        if len(result) >= limit:
            break
    return tuple(result)


class SelectionHistoryStore:
    """Bounded, account-isolated selection evidence store."""

    def __init__(
        self,
        *,
        max_events_per_account: int = DEFAULT_MAX_EVENTS_PER_ACCOUNT,
        max_accounts: int = DEFAULT_MAX_ACCOUNTS,
        clock=None,
    ) -> None:
        if isinstance(max_events_per_account, bool) or not isinstance(max_events_per_account, int):
            raise TypeError("max_events_per_account must be an integer")
        if max_events_per_account < 1:
            raise ValueError("max_events_per_account must be positive")
        if isinstance(max_accounts, bool) or not isinstance(max_accounts, int) or max_accounts < 1:
            raise ValueError("max_accounts must be a positive integer")
        self._lock = RLock()
        self._max_events = max_events_per_account
        self._max_accounts = max_accounts
        self._by_account = {}
        self._order = deque()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # -- writes ----------------------------------------------------------
    def record(
        self,
        provider_selection,
        *,
        kind: Optional[SelectionEventKind] = None,
        previous_symbol: Optional[str] = None,
        selection_mode: str = "MANUAL",
        configuration_revision: Optional[str] = None,
        ranking=None,
        scanner_cycle_id: Optional[str] = None,
        ranking_cycle_id: Optional[str] = None,
        allow_change: bool = True,
    ) -> Optional[SelectionHistoryEvent]:
        read = _mapping(provider_selection)
        account_id = read.get("accountId")
        if not account_id:
            return None
        account_key = str(account_id)
        selected = read.get("selectedSymbol")
        selected = str(selected).upper() if selected else None
        counts = dict(read.get("counts") or {})
        reason_codes = tuple(str(item) for item in (read.get("reasonCodes") or ()))

        with self._lock:
            recorded_at = self._now()
            prior = self._by_account.get(account_key)
            prior_selection = prior[-1].selected_symbol if prior else None
            baseline_previous = (
                str(previous_symbol).upper() if previous_symbol else prior_selection
            )
            if kind is None:
                if selected is None:
                    kind = SelectionEventKind.NO_SELECTION
                elif not allow_change:
                    kind = SelectionEventKind.PREVIEW
                elif baseline_previous is None:
                    kind = SelectionEventKind.SELECTION
                elif baseline_previous != selected:
                    kind = SelectionEventKind.SELECTION_CHANGE
                else:
                    kind = SelectionEventKind.SELECTION
            change_reason = None
            if kind is SelectionEventKind.SELECTION_CHANGE:
                change_reason = f"{baseline_previous}->{selected}"
            fallback_reason = (
                "FALLBACK_APPLIED" if read.get("fallbackApplied") else None
            )
            payload = {
                "kind": kind,
                "evaluationId": read.get("evaluationId"),
                "recordedAt": recorded_at,
                "evaluatedAt": read.get("evaluatedAt"),
                "accountId": account_key,
                "provider": read.get("provider"),
                "stage": read.get("stage"),
                "universeRevision": read.get("universeRevision"),
                "marketDataVenue": read.get("marketDataVenue"),
                "marketDataStatus": read.get("marketDataStatus"),
                "selectionMode": str(selection_mode or "MANUAL").upper(),
                "selectedSymbol": selected,
                "previousSymbol": baseline_previous,
                "selectedRank": read.get("selectedRank"),
                "fallbackApplied": read.get("fallbackApplied"),
                "topCandidates": _top_candidates(ranking or {}),
                "reasonCodes": reason_codes,
                "changeReason": change_reason,
                "fallbackReason": fallback_reason,
                "noSelectionReason": (
                    str(read.get("status")) if selected is None else None
                ),
                "configurationRevision": configuration_revision,
                "scannerCycleId": scanner_cycle_id,
                "rankingCycleId": ranking_cycle_id,
                "counts": counts,
            }
            identity = json.dumps(
                {
                    "accountId": account_key,
                    "evaluatedAt": payload.get("evaluatedAt"),
                    "kind": kind.value,
                    "selectedSymbol": selected,
                    "reasonCodes": list(reason_codes),
                },
                sort_keys=True,
                separators=(",", ":"),
                default=str,
            )
            event_id = "ams-history-" + sha256(identity.encode("utf-8")).hexdigest()[:20]
            event = SelectionHistoryEvent(
                event_id=event_id,
                kind=kind,
                evaluation_id=str(read.get("evaluationId") or ""),
                recorded_at=recorded_at,
                payload=payload,
            )
            self._ensure_account(account_key)
            bucket = self._by_account[account_key]
            if event.event_id in {item.event_id for item in bucket}:
                return event
            bucket.append(event)
            return event

    def _ensure_account(self, account_key: str) -> None:
        if account_key in self._by_account:
            return
        if len(self._order) >= self._max_accounts:
            evicted = self._order.popleft()
            self._by_account.pop(evicted, None)
        self._order.append(account_key)
        self._by_account[account_key] = deque(maxlen=self._max_events)

    def _now(self) -> str:
        value = self._clock()
        if not isinstance(value, datetime):
            raise TypeError("clock must return a datetime")
        if value.tzinfo is None:
            raise TypeError("clock must return a timezone-aware datetime")
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    # -- reads -----------------------------------------------------------
    def events(self, account_id: object, *, limit: int = DEFAULT_READ_LIMIT) -> Tuple[SelectionHistoryEvent, ...]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a positive integer")
        effective = min(limit, self._max_events)
        key = str(getattr(account_id, "value", account_id) or "")
        if not key:
            return ()
        with self._lock:
            bucket = self._by_account.get(key)
            if not bucket:
                return ()
            return tuple(list(bucket)[-effective:][::-1])

    def to_read_model(self, account_id: object, *, limit: int = DEFAULT_READ_LIMIT) -> dict:
        events = self.events(account_id, limit=limit)
        return {
            "contractVersion": SELECTION_HISTORY_CONTRACT_VERSION,
            "retention": {
                "maxEventsPerAccount": self._max_events,
                "maxAccounts": self._max_accounts,
                "readLimit": min(limit, self._max_events),
            },
            "events": [item.to_read_model() for item in events],
            "count": len(events),
            "readOnly": True,
        }

    def clear(self, account_id: Optional[object] = None) -> None:
        with self._lock:
            if account_id is None:
                self._by_account.clear()
                self._order.clear()
                return
            key = str(getattr(account_id, "value", account_id) or "")
            self._by_account.pop(key, None)
            try:
                self._order.remove(key)
            except ValueError:
                pass


def evidence_contract() -> dict:
    """Documented evidence contract for WORK I / AI Advisor consumption."""

    return {
        "contractVersion": SELECTION_HISTORY_CONTRACT_VERSION,
        "fields": list(_ALLOWED_EVIDENCE_FIELDS),
        "eventKinds": [item.value for item in SelectionEventKind],
        "retention": {
            "boundedPerAccount": True,
            "boundedReads": True,
            "defaultMaxEventsPerAccount": DEFAULT_MAX_EVENTS_PER_ACCOUNT,
            "defaultMaxAccounts": DEFAULT_MAX_ACCOUNTS,
            "defaultReadLimit": DEFAULT_READ_LIMIT,
        },
        "excluded": [
            "CREDENTIALS",
            "TOKENS",
            "RAW_PROVIDER_RESPONSES",
            "HIGH_FREQUENCY_MARKET_OBSERVATIONS",
        ],
        "previewSeparatedFromSelectionChanges": True,
        "authoritative": False,
        "note": "Consumed by WORK I / AI Advisor; FF-03 owns production only.",
    }

__all__ = [
    "SELECTION_HISTORY_CONTRACT_VERSION",
    "DEFAULT_MAX_EVENTS_PER_ACCOUNT",
    "DEFAULT_MAX_ACCOUNTS",
    "DEFAULT_READ_LIMIT",
    "SelectionEventKind",
    "SelectionHistoryEvent",
    "SelectionHistoryStore",
    "evidence_contract",
]
