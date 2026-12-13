"""Paper/live common, decision-scoped trading trace read model.

This module is diagnostic only.  Recorder failures must never change trading
authority or prevent an order from being evaluated.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
from threading import RLock
from typing import Any, Iterable, Mapping, Optional
from uuid import uuid4


STAGES = (
    "MARKET", "DETECTOR", "FEATURE", "STRATEGY", "AI",
    "MONEY_MANAGEMENT", "GOVERNANCE", "EXECUTION", "POSITION",
    "RESULT", "HISTORY",
)
TERMINAL_CLASSIFICATIONS = {
    "COMPLETE_EXECUTED", "COMPLETE_SUPPRESSED", "COMPLETE_BLOCKED",
    "INCOMPLETE", "FAILED",
}
_SECRET_KEY = re.compile(
    r"(?:api.?key|secret|passphrase|authorization|credential|private.?token|signed.?request)",
    re.IGNORECASE,
)
_MAX_METADATA_BYTES = 8192


def new_trace_id() -> str:
    """Return an opaque, restart-safe correlation identifier."""
    return f"trading-e2e-{uuid4()}"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _clean(value: Any, depth: int = 0) -> Any:
    if depth > 5:
        return "[TRUNCATED]"
    if isinstance(value, Mapping):
        return {
            str(key): _clean(item, depth + 1)
            for key, item in value.items()
            if not _SECRET_KEY.search(str(key))
        }
    if isinstance(value, (list, tuple)):
        return [_clean(item, depth + 1) for item in value[:100]]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def sanitize_metadata(value: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    cleaned = _clean(dict(value or {}))
    encoded = json.dumps(cleaned, sort_keys=True, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > _MAX_METADATA_BYTES:
        return {"truncated": True, "originalBytes": len(encoded.encode("utf-8"))}
    return cleaned


PARAMETER_TRADE_KEYS = (
    "parameterRevision",
    "parameterSetId",
    "parameterScope",
    "featureContract",
    "configuredRevision",
    "effectiveRevision",
    "source",
    "capturedAt",
)


def parameter_authority_metadata(parameter_authority: Any) -> dict[str, Any]:
    """Extract the minimal durable parameter linkage for a completed trade.

    The source is the ENTRY runtime ``parameterAuthority`` snapshot, never the
    current configured/effective revision at close time.  Only canonical
    linkage metadata is retained; the full parameter map is never duplicated
    into the trade record.
    """

    if not isinstance(parameter_authority, Mapping):
        return {}
    effective_revision = parameter_authority.get("effectiveRevision")
    canonical_scope = parameter_authority.get("canonicalScope")
    if canonical_scope is None:
        canonical_scope = parameter_authority.get("scope")
    metadata: dict[str, Any] = {}
    if effective_revision is not None:
        metadata["parameterRevision"] = effective_revision
    if parameter_authority.get("parameterSetId") is not None:
        metadata["parameterSetId"] = parameter_authority.get("parameterSetId")
    if canonical_scope is not None:
        metadata["parameterScope"] = canonical_scope
    if parameter_authority.get("featureContract") is not None:
        metadata["featureContract"] = parameter_authority.get("featureContract")
    if parameter_authority.get("configuredRevision") is not None:
        metadata["configuredRevision"] = parameter_authority.get(
            "configuredRevision"
        )
    if effective_revision is not None:
        metadata["effectiveRevision"] = effective_revision
    if parameter_authority.get("source") is not None:
        metadata["source"] = parameter_authority.get("source")
    if parameter_authority.get("capturedAt") is not None:
        metadata["capturedAt"] = parameter_authority.get("capturedAt")
    return metadata


def _strategy_event_parameter_authority(metadata: Mapping[str, Any]):
    """Return the entry parameter authority from a STRATEGY event metadata.

    Production shape (authoritative): ``metadata["decisionInput"]`` is the
    :func:`strategy_decision_snapshot` payload, which carries
    ``parameterAuthority``.  A legacy/top-level ``metadata["parameterAuthority"]``
    is still accepted as a backward-compatible fallback.  Production shape takes
    precedence when both are present.
    """

    decision_input = metadata.get("decisionInput")
    if isinstance(decision_input, Mapping):
        authority = decision_input.get("parameterAuthority")
        if isinstance(authority, Mapping) and authority:
            return authority
    authority = metadata.get("parameterAuthority")
    if isinstance(authority, Mapping) and authority:
        return authority
    return None


def entry_parameter_metadata(events: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Return the ENTRY parameter linkage from a trace's STRATEGY event.

    Cycle 13 must record the revision the trade actually entered with.  The
    STRATEGY event is captured at the decision/entry boundary, so it is the
    authoritative entry source even after the effective revision changes.  The
    production event stores the snapshot under ``metadata.decisionInput``;
    reading it from there is required for the linkage to attach at all.
    """

    for event in events:
        if str(event.get("stage") or "").upper() != "STRATEGY":
            continue
        metadata = event.get("metadata") or {}
        authority = _strategy_event_parameter_authority(metadata)
        linkage = parameter_authority_metadata(authority)
        if linkage:
            return linkage
    return {}


def strategy_decision_snapshot(strategy_state: Mapping[str, Any]) -> dict[str, Any]:
    """Select already-computed Strategy inputs; never re-evaluate a decision."""
    state = dict(strategy_state or {})
    debug = dict(state.get("liquidityInstabilityDebug") or {})
    readiness = dict(state.get("entryReadiness") or {})
    conditions = {
        item.get("code"): item
        for item in readiness.get("conditions", [])
        if isinstance(item, Mapping) and item.get("code")
    }

    def current(code: str) -> Any:
        item = conditions.get(code) or {}
        return item.get("currentValue")

    total_volume = debug.get("totalVolume")
    buy_pressure = debug.get("buyPressure")
    sell_pressure = debug.get("sellPressure")
    pressure_difference = debug.get("pressureDiff")
    if pressure_difference is None and buy_pressure is not None and sell_pressure is not None:
        pressure_difference = abs(float(buy_pressure) - float(sell_pressure))

    raw_parameter_authority = debug.get("parameterAuthority")
    parameter_authority = raw_parameter_authority
    if (
        isinstance(raw_parameter_authority, Mapping)
        and raw_parameter_authority.get("scope") == "PAPER_ONLY"
    ):
        parameter_authority = {
            "schemaVersion": raw_parameter_authority.get("schemaVersion"),
            "calibrationId": raw_parameter_authority.get("calibrationId"),
            "scope": raw_parameter_authority.get("scope"),
            "authority": raw_parameter_authority.get("authority"),
            "parameters": {
                str(name): {
                    "value": item.get("value"),
                    "unit": item.get("unit"),
                }
                for name, item in (
                    raw_parameter_authority.get("parameters") or {}
                ).items()
                if isinstance(item, Mapping)
            },
        }
        # Additive canonical authority metadata (E-PARAM-2).  Present only when
        # the parameterAuthority came from the canonical resolver; legacy
        # PAPER_ONLY dicts keep the original trace shape.
        for canonical_key in (
            "canonicalScope",
            "parameterSetId",
            "configuredRevision",
            "effectiveRevision",
            "source",
            "featureContract",
            "capturedAt",
            "authorityStatus",
            "storeStatus",
            "parameterSetStatus",
        ):
            if canonical_key in raw_parameter_authority:
                parameter_authority[canonical_key] = (
                    raw_parameter_authority.get(canonical_key)
                )
        # Cycle 13 entry linkage: expose the effective revision consumed at the
        # decision boundary under a stable name plus its canonical scope.
        if "effectiveRevision" in raw_parameter_authority:
            parameter_authority["parameterRevision"] = (
                raw_parameter_authority.get("effectiveRevision")
            )
        if "canonicalScope" in raw_parameter_authority:
            parameter_authority["parameterScope"] = (
                raw_parameter_authority.get("canonicalScope")
            )

    return sanitize_metadata({
        "market": {
            "bestBid": debug.get("bestBid"), "bestAsk": debug.get("bestAsk"),
            "midPrice": debug.get("midPrice"), "spread": debug.get("spread"),
            "spreadPct": debug.get("spreadPct"),
        },
        "orderbook": {
            "aggregationDepth": debug.get("orderbookAggregationDepth"),
            "aggregationMode": debug.get("orderbookAggregationMode"),
            "bidDepth": debug.get("strategyBidTotal"),
            "askDepth": debug.get("strategyAskTotal"),
            "totalVolume": total_volume,
        },
        "pressure": {
            "buyPressure": buy_pressure, "sellPressure": sell_pressure,
            "pressureImbalance": pressure_difference,
        },
        "movement": {
            "priceDelta": debug.get("priceDelta"),
            "absPriceDelta": debug.get("absPriceDelta"),
            "priceDeltaPct": debug.get("priceDeltaPct"),
        },
        "liquidity": {"liquidityQuality": current("LIQUIDITY_QUALITY")},
        "detectors": {
            "calibrationReady": debug.get("calibrationReady"),
            "absorptionDetected": debug.get("absorptionDetected"),
            "stagnantHeavyFlow": debug.get("stagnantHeavyFlow"),
            "fakePressureDetected": debug.get("fakePressureDetected"),
            "details": debug.get("detectorDetails"),
        },
        "strategy": {
            "rawCandidate": readiness.get("candidateDirection"),
            "finalDecision": readiness.get("strategyDecision"),
            "confidence": state.get("confidence"), "edge": state.get("edge"),
            "minimumConfidence": state.get("minimumConfidence"),
            "executionAllowed": state.get("executionAllowed"),
            "suppressionReason": state.get("suppressionReason"),
            "momentum": current("MOMENTUM"),
            "momentumDirection": state.get("momentumDirection"),
            "directionPurity": state.get("directionPurity"),
            "activityRatio": state.get("activityRatio"),
            "normalizedMomentum": state.get("normalizedMomentum"),
            "directionAligned": state.get("directionAligned"),
            "normalizedSpreadQuality": state.get("normalizedSpreadQuality"),
            "normalizedLiquidityQuality": state.get(
                "normalizedLiquidityQuality"
            ),
            "hardGateResults": state.get("hardGateResults"),
            "minimumCompositeScore": state.get("minimumCompositeScore"),
            "featureContract": state.get("featureContract"),
            "volatility": current("SPREAD_VOLATILITY"),
        },
        "parameterAuthority": parameter_authority,
    })


@dataclass(frozen=True)
class TraceEvent:
    traceId: str
    eventId: str
    timestamp: str
    mode: str
    stage: str
    status: str
    symbol: Optional[str] = None
    runtimeId: Optional[str] = None
    observationId: Optional[str] = None
    decisionId: Optional[str] = None
    reasonCode: Optional[str] = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def make_event(*, trace_id: str, mode: str, stage: str, status: str,
               symbol: Optional[str] = None, runtime_id: Optional[str] = None,
               observation_id: Optional[str] = None,
               decision_id: Optional[str] = None,
               reason_code: Optional[str] = None,
               metadata: Optional[Mapping[str, Any]] = None,
               timestamp: Optional[str] = None) -> TraceEvent:
    normalized_mode = str(mode).upper()
    normalized_stage = str(stage).upper()
    if normalized_mode not in {"PAPER", "LIVE"}:
        raise ValueError("trace mode must be PAPER or LIVE")
    if normalized_stage not in STAGES:
        raise ValueError(f"unknown trace stage: {stage}")
    if not str(trace_id).startswith("trading-e2e-"):
        raise ValueError("invalid traceId")
    return TraceEvent(
        traceId=str(trace_id), eventId=f"trace-event-{uuid4()}",
        timestamp=timestamp or _utc_now(), mode=normalized_mode,
        stage=normalized_stage, status=str(status).upper(), symbol=symbol,
        runtimeId=runtime_id, observationId=observation_id,
        decisionId=decision_id, reasonCode=reason_code,
        metadata=sanitize_metadata(metadata),
    )


def classify_trace(events: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    ordered = list(events)
    if not ordered:
        return {"classification": "INCOMPLETE", "failurePoint": "STRATEGY", "primaryReason": "NO_EVENTS"}
    failed = next((e for e in ordered if e.get("status") in {"FAILED", "REJECTED", "ERROR"}), None)
    if failed:
        return {"classification": "FAILED", "failurePoint": failed.get("stage"), "primaryReason": failed.get("reasonCode")}
    terminal = next((e for e in reversed(ordered) if e.get("stage") == "RESULT"), None)
    if terminal:
        status = terminal.get("status")
        classification = {
            "EXECUTED": "COMPLETE_EXECUTED", "CLOSED": "COMPLETE_EXECUTED",
            "SUPPRESSED": "COMPLETE_SUPPRESSED", "BLOCKED": "COMPLETE_BLOCKED",
        }.get(status)
        if classification:
            return {"classification": classification, "failurePoint": None, "primaryReason": terminal.get("reasonCode")}

    by_stage = {e.get("stage"): e for e in ordered}
    strategy = by_stage.get("STRATEGY")
    if not strategy:
        missing = "STRATEGY"
    elif strategy.get("status") in {"HOLD", "SUPPRESSED"}:
        missing = "STRATEGY → RESULT"
    elif by_stage.get("AI", {}).get("status") in {"HOLD", "SUPPRESSED"}:
        missing = "AI → RESULT"
    elif by_stage.get("MONEY_MANAGEMENT", {}).get("status") == "BLOCKED":
        missing = "MONEY_MANAGEMENT → RESULT"
    elif by_stage.get("GOVERNANCE", {}).get("status") == "BLOCKED":
        missing = "GOVERNANCE → RESULT"
    elif by_stage.get("GOVERNANCE", {}).get("status") in {"ALLOW", "ALLOWED"} and "EXECUTION" not in by_stage:
        missing = "GOVERNANCE → EXECUTION"
    elif "EXECUTION" in by_stage and "POSITION" not in by_stage and by_stage["EXECUTION"].get("status") in {"FILLED", "PAPER_FILLED"}:
        missing = "EXECUTION → POSITION"
    else:
        missing = f"{ordered[-1].get('stage')} → RESULT"
    return {"classification": "INCOMPLETE", "failurePoint": missing, "primaryReason": "EXPECTED_STAGE_MISSING"}


class TradingTraceStore:
    def __init__(
        self,
        jsonl_path: Optional[Path] = None,
        max_events: int = 10000,
        *,
        max_bytes: int = 0,
        backup_count: int = 0,
        retention_days: int = 0,
        hold_sample_seconds: float = 0.0,
    ):
        self._events: list[dict[str, Any]] = []
        self._lock = RLock()
        self.jsonl_path = Path(jsonl_path) if jsonl_path else None
        self.max_events = max_events
        self.persistence_errors = 0
        # A diagnostic stream must never be able to fill the volume. A cap of
        # 0 keeps the historical unbounded behaviour for callers that manage
        # their own file lifecycle (tests, ad-hoc stores).
        self.max_bytes = int(max_bytes) if int(max_bytes) > 0 else 0
        self.backup_count = max(0, int(backup_count))
        self.retention_days = max(0, int(retention_days))
        self.hold_sample_seconds = max(0.0, float(hold_sample_seconds))
        self.rotations = 0
        self.bytes_written = 0
        self._last_hold_at: dict[tuple, float] = {}
        self._durable = self.jsonl_path is not None
        if self._durable:
            self._prune_expired()
            self.bytes_written = self._current_size()

    def _current_size(self) -> int:
        if self.jsonl_path is None:
            return 0
        try:
            return int(self.jsonl_path.stat().st_size)
        except OSError:
            return 0

    def _prune_expired(self) -> None:
        """Drop rotated files older than the retention window (mtime based)."""

        if self.retention_days <= 0 or self.jsonl_path is None:
            return
        cutoff = time.time() - self.retention_days * 86400
        for candidate in self._rotation_candidates():
            try:
                if candidate.stat().st_mtime < cutoff:
                    candidate.unlink()
            except OSError:
                continue

    def _rotation_candidates(self):
        if self.jsonl_path is None:
            return []
        directory = self.jsonl_path.parent
        name = self.jsonl_path.name
        pattern = re.compile(
            r"^" + re.escape(name) + r"\.(\d+)$"
        )
        try:
            entries = list(directory.iterdir())
        except OSError:
            return []
        found = []
        for entry in entries:
            match = pattern.match(entry.name)
            if match:
                found.append(entry)
        return found

    def _rotate(self) -> None:
        path = self.jsonl_path
        if path is None:
            return
        if self.backup_count <= 0:
            # No backup budget configured: the cap is enforced by starting a
            # fresh stream. The previous content is never silently kept.
            try:
                path.unlink()
            except OSError:
                pass
            self.bytes_written = 0
            self.rotations += 1
            return
        oldest = Path(f"{path}.{self.backup_count}")
        try:
            if oldest.exists():
                oldest.unlink()
        except OSError:
            pass
        for index in range(self.backup_count - 1, 0, -1):
            source = Path(f"{path}.{index}")
            target = Path(f"{path}.{index + 1}")
            if source.exists():
                try:
                    source.replace(target)
                except OSError:
                    continue
        try:
            path.replace(Path(f"{path}.1"))
        except OSError:
            pass
        self.bytes_written = 0
        self.rotations += 1
        self._prune_expired()

    def _hold_sampled_out(self, payload: Mapping[str, Any]) -> bool:
        """Bound the volume of "nothing happened" decision cycles.

        A suppressed decision is the dominant trace volume in normal operation
        and carries no trade evidence. ``hold_sample_seconds`` keeps a periodic
        sample so the reason is still observable while the file stays small.
        """

        if self.hold_sample_seconds <= 0:
            return False
        status = str(payload.get("status") or "").upper()
        stage = str(payload.get("stage") or "").upper()
        if status not in {"HOLD", "SUPPRESSED", "SKIPPED"}:
            return False
        key = (stage, status)
        now = time.time()
        previous = self._last_hold_at.get(key)
        if previous is not None and now - previous < self.hold_sample_seconds:
            return True
        self._last_hold_at[key] = now
        return False

    def _write_durable(self, encoded: str) -> None:
        path = self.jsonl_path
        if path is None:
            return
        size = len(encoded.encode("utf-8")) + 1
        if self.max_bytes and self.bytes_written + size > self.max_bytes:
            self._rotate()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(encoded + "\n")
        self.bytes_written += size


    def _attach_entry_parameter_linkage(self, payload: dict) -> dict:
        """Attach ENTRY parameter linkage to a completed trade event.

        The linkage comes from the same trace's STRATEGY event (the decision
        boundary), never from the current configured/effective revision at
        close time.  This makes the persisted HISTORY/RESULT trade record
        self-describing for Cycle 13 without redesigning trade history.
        """

        metadata = dict(payload.get("metadata") or {})
        if "parameterRevision" in metadata or "parameter" in metadata:
            return payload
        linkage = entry_parameter_metadata(self._events_for_trace(payload.get("traceId")))
        if not linkage:
            return payload
        metadata.update(linkage)
        metadata["parameter"] = dict(linkage)
        updated = dict(payload)
        updated["metadata"] = sanitize_metadata(metadata)
        return updated

    def _events_for_trace(self, trace_id: Any) -> list[dict[str, Any]]:
        if not trace_id:
            return []
        with self._lock:
            return [dict(e) for e in self._events if e.get("traceId") == trace_id]

    def record(self, event: TraceEvent) -> None:
        payload = event.to_dict()
        if str(payload.get("stage") or "").upper() in ("HISTORY", "RESULT"):
            try:
                payload = self._attach_entry_parameter_linkage(payload)
            except Exception:
                pass
        if self._hold_sampled_out(payload):
            return
        with self._lock:
            self._events.append(payload)
            if len(self._events) > self.max_events:
                self._events = self._events[-self.max_events:]
        if self.jsonl_path:
            try:
                encoded = json.dumps(
                    payload, sort_keys=True, separators=(",", ":")
                )
                self._write_durable(encoded)
            except (OSError, TypeError, ValueError):
                self.persistence_errors += 1

    def durability_state(self) -> dict[str, Any]:
        """Report the effective retention policy for this stream."""

        return {
            "durable": bool(self._durable),
            "path": str(self.jsonl_path) if self.jsonl_path else None,
            "maxBytes": self.max_bytes,
            "backupCount": self.backup_count,
            "retentionDays": self.retention_days,
            "holdSampleSeconds": self.hold_sample_seconds,
            "bytesWritten": self.bytes_written,
            "rotations": self.rotations,
            "persistenceErrors": self.persistence_errors,
        }

    def events(self, trace_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(e) for e in self._events if e["traceId"] == trace_id]

    def reset(self) -> None:
        """Clear the in-memory trace buffer (test isolation only).

        The durable JSONL stream is deliberately left untouched so a test can
        never truncate a Production trace file.  Clearing only the in-memory
        buffer prevents one test module's INCOMPLETE traces from leaking into
        an unrelated module's ``session()`` completeness assertions.
        """
        with self._lock:
            self._events = []

    def trace(self, trace_id: str) -> Optional[dict[str, Any]]:
        events = self.events(trace_id)
        if not events:
            return None
        result = classify_trace(events)
        first, last = events[0], events[-1]
        result_event = next((e for e in reversed(events) if e["stage"] == "RESULT"), {})
        execution = next((e for e in reversed(events) if e["stage"] == "EXECUTION"), {})
        history_event = next((e for e in reversed(events) if e["stage"] == "HISTORY"), {})
        ids = {}
        for event in events:
            for key in ("runtimeId", "observationId", "decisionId"):
                ids[key] = event.get(key) or ids.get(key)
            for key in ("rankingCycleId", "orderId", "exchangeOrderId", "positionId", "markerId"):
                ids[key] = event.get("metadata", {}).get(key) or ids.get(key)
        parameter_performance = self._parameter_performance(
            trace_id, events, history_event, result_event
        )
        return {
            "traceId": trace_id, "mode": first["mode"], "symbol": first.get("symbol"),
            "startedAt": first["timestamp"], "updatedAt": last["timestamp"],
            "finalDecision": result_event.get("metadata", {}).get("decision") or first.get("metadata", {}).get("decision"),
            "finalStatus": result["classification"], "primaryReason": result["primaryReason"],
            "failurePoint": result["failurePoint"], "executionStatus": execution.get("status"),
            "netPnL": result_event.get("metadata", {}).get("netPnL"),
            "parameterPerformance": parameter_performance,
            **ids, "events": events,
        }

    @staticmethod
    def _parameter_performance(
        trace_id: str,
        events: list[dict[str, Any]],
        history_event: Mapping[str, Any],
        result_event: Mapping[str, Any],
    ) -> Optional[dict[str, Any]]:
        """Cycle 13 linkage: which parameter revision produced this trade.

        The linkage is read from the persisted HISTORY/RESULT trade record,
        falling back to the ENTRY STRATEGY snapshot for legacy traces.  It is
        never derived from the latest effective revision at settlement time.
        """

        metadata = history_event.get("metadata") or result_event.get("metadata") or {}
        linkage = {
            key: metadata.get(key)
            for key in PARAMETER_TRADE_KEYS
            if metadata.get(key) is not None
        }
        if not linkage:
            linkage = entry_parameter_metadata(events)
        if not linkage:
            return None
        return {
            "tradeId": metadata.get("tradeId"),
            "traceId": trace_id,
            **linkage,
        }

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            ids = list(dict.fromkeys(e["traceId"] for e in reversed(self._events)))[:max(1, min(limit, 200))]
        return [trace for trace_id in ids if (trace := self.trace(trace_id))]

    def session(self, *, mode: Optional[str] = None, runtime_id: Optional[str] = None) -> dict[str, Any]:
        traces = self.recent(200)
        if mode:
            traces = [t for t in traces if t["mode"] == mode.upper()]
        if runtime_id:
            traces = [t for t in traces if t.get("runtimeId") == runtime_id]
        classifications = Counter(t["finalStatus"] for t in traces)
        reasons = Counter(t["primaryReason"] for t in traces if t.get("primaryReason"))
        events = [event for trace in traces for event in trace["events"]]
        return {
            "tradingAiMode": "OFF",
            "tradingAiStatus": "NOT_INSTALLED",
            "tradingAiRequired": False,
            "observedDecisions": len(traces),
            "strategy": dict(Counter(e["status"] for e in events if e["stage"] == "STRATEGY")),
            "ai": dict(Counter(e["status"] for e in events if e["stage"] == "AI")),
            "moneyManagement": dict(Counter(e["status"] for e in events if e["stage"] == "MONEY_MANAGEMENT")),
            "governance": dict(Counter(e["status"] for e in events if e["stage"] == "GOVERNANCE")),
            "executionAttempted": sum(e["stage"] == "EXECUTION" for e in events),
            "executedTrades": classifications["COMPLETE_EXECUTED"],
            "completeTraces": sum(v for k, v in classifications.items() if k.startswith("COMPLETE_")),
            "incompleteTraces": classifications["INCOMPLETE"], "failedTraces": classifications["FAILED"],
            "classificationCounts": dict(classifications), "primaryBlockReasonCounts": dict(reasons),
        }


_TRUTHY = frozenset(("1", "true", "yes", "on", "enabled"))
_FALSY = frozenset(("0", "false", "no", "off", "disabled", "none"))


def _env_flag(raw: Optional[str]) -> Optional[bool]:
    value = str(raw or "").strip().lower()
    if value in _TRUTHY:
        return True
    if value in _FALSY:
        return False
    return None


def _env_int(raw: Optional[str], default: int) -> int:
    try:
        parsed = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return parsed if parsed >= 0 else default


def _env_float(raw: Optional[str], default: float) -> float:
    try:
        parsed = float(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return parsed if parsed >= 0 else default


DEFAULT_TRACE_MAX_BYTES = 64 * 1024 * 1024
DEFAULT_TRACE_BACKUPS = 2
DEFAULT_TRACE_RETENTION_DAYS = 7


@dataclass(frozen=True)
class TraceDurabilityConfig:
    """Explicit opt-in policy for the durable E2E trace stream."""

    enabled: bool
    path: Optional[Path]
    max_bytes: int
    backup_count: int
    retention_days: int
    hold_sample_seconds: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "path": str(self.path) if self.path else None,
            "maxBytes": self.max_bytes,
            "backupCount": self.backup_count,
            "retentionDays": self.retention_days,
            "holdSampleSeconds": self.hold_sample_seconds,
        }


def trace_durability_config(environ: Optional[Mapping[str, str]] = None) -> TraceDurabilityConfig:
    """Resolve the durable trace policy from the environment.

    Durable E2E tracing is OFF unless explicitly requested, either by setting
    ``TRADING_E2E_TRACE_PATH`` (historical opt-in) or
    ``TRADING_E2E_TRACE_ENABLED=true``. The old default path made tracing
    permanent, which is how an unbounded 183 GB diagnostic file accumulated in
    normal operation.
    """

    env = os.environ if environ is None else environ
    explicit = _env_flag(env.get("TRADING_E2E_TRACE_ENABLED"))
    raw_path = str(env.get("TRADING_E2E_TRACE_PATH") or "").strip()
    enabled = explicit is True or (explicit is None and bool(raw_path))
    if explicit is False:
        enabled = False
    if raw_path and raw_path.lower() in _FALSY:
        enabled = False
    path = None
    if enabled:
        path = (
            Path(raw_path)
            if raw_path and raw_path.lower() not in _FALSY
            else Path("logs/runtime/trading_e2e_trace.jsonl")
        )
    return TraceDurabilityConfig(
        enabled=enabled,
        path=path,
        max_bytes=_env_int(
            env.get("TRADING_E2E_TRACE_MAX_BYTES"), DEFAULT_TRACE_MAX_BYTES
        ),
        backup_count=_env_int(
            env.get("TRADING_E2E_TRACE_BACKUPS"), DEFAULT_TRACE_BACKUPS
        ),
        retention_days=_env_int(
            env.get("TRADING_E2E_TRACE_RETENTION_DAYS"),
            DEFAULT_TRACE_RETENTION_DAYS,
        ),
        hold_sample_seconds=_env_float(
            env.get("TRADING_E2E_TRACE_HOLD_SAMPLE_SECONDS"), 0.0
        ),
    )


TRACE_DURABILITY = trace_durability_config()

trace_store = TradingTraceStore(
    TRACE_DURABILITY.path,
    max_bytes=TRACE_DURABILITY.max_bytes,
    backup_count=TRACE_DURABILITY.backup_count,
    retention_days=TRACE_DURABILITY.retention_days,
    hold_sample_seconds=TRACE_DURABILITY.hold_sample_seconds,
)


def trace_retention_state() -> dict[str, Any]:
    """Single read-only view of the effective trace durability policy."""

    state = TRACE_DURABILITY.to_dict()
    state.update(trace_store.durability_state())
    return state


def safe_record(**kwargs: Any) -> Optional[TraceEvent]:
    """Best-effort boundary: tracing cannot affect the trading path."""
    try:
        event = make_event(**kwargs)
        trace_store.record(event)
        return event
    except Exception:
        trace_store.persistence_errors += 1
        return None
