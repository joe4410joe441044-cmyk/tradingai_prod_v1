"""Work FF — pure execution-eligible candidate selection.

The scanner/ranking architecture keeps capital as a pre-ranking gate, so the
market-quality top candidate is normally already execution eligible. This layer
adds defense-in-depth: it re-checks the scanner's explicit ``execution_eligible``
evidence for each ranked candidate in rank order and falls back to the next
ranked execution-eligible candidate if the top candidate is not executable
(for example because its evidence went stale between scan and selection).

It never creates, authorizes or submits an order.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from hashlib import sha256
import json
from typing import Optional, Tuple

from .candidate_ranking import RankingCycleResult
from .market_scanner import ScannerCycleResult


EXECUTION_SELECTION_CONTRACT_VERSION = "work-ff-execution-selection/v1"


class ExecutionSelectionStatus(str, Enum):
    EXECUTABLE_CANDIDATE_AVAILABLE = "EXECUTABLE_CANDIDATE_AVAILABLE"
    NO_EXECUTABLE_SYMBOL = "NO_EXECUTABLE_SYMBOL"


def _utc(value):
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise TypeError("timezone-aware datetime required")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class ExecutionSelectionResult:
    status: ExecutionSelectionStatus
    market_top_symbol: Optional[str]
    selected_symbol: Optional[str]
    selected_rank: Optional[int]
    fallback_applied: bool
    skipped_candidates: Tuple[dict, ...]
    reason_codes: Tuple[str, ...]
    executable_count: int
    considered_count: int
    evaluated_at: datetime
    contract_version: str = EXECUTION_SELECTION_CONTRACT_VERSION
    order_authority: bool = False

    def to_dict(self):
        return {
            "status": self.status.value,
            "marketTopSymbol": self.market_top_symbol,
            "selectedSymbol": self.selected_symbol,
            "selectedRank": self.selected_rank,
            "fallbackApplied": self.fallback_applied,
            "skippedCandidates": [dict(item) for item in self.skipped_candidates],
            "reasonCodes": list(self.reason_codes),
            "executableCount": self.executable_count,
            "consideredCount": self.considered_count,
            "evaluatedAt": _utc(self.evaluated_at).isoformat().replace("+00:00", "Z"),
            "contractVersion": self.contract_version,
            "orderAuthority": False,
            "orderCreated": False,
        }


def _scanner_observations(scanner_result):
    observations = {}
    for item in tuple(scanner_result.candidates) + tuple(scanner_result.rejections):
        observations[item.symbol] = item
    return observations


def _rejection_reason(observation):
    evidence = getattr(observation, "execution_eligibility", None)
    if isinstance(evidence, dict):
        reason = evidence.get("rejectionReason")
        if reason:
            return str(reason)
    reasons = tuple(getattr(observation, "capital_reason_codes", ()) or ())
    if reasons:
        return str(reasons[0])
    rejection_reasons = tuple(getattr(observation, "rejection_reasons", ()) or ())
    if rejection_reasons:
        first = rejection_reasons[0]
        return str(getattr(first, "value", first))
    return "EXECUTION_INELIGIBLE"


def select_execution_candidate(ranking_result, scanner_result, *, evaluated_at=None):
    """Return the highest-ranked candidate with valid execution eligibility."""
    if not isinstance(ranking_result, RankingCycleResult):
        raise TypeError("RankingCycleResult required")
    if not isinstance(scanner_result, ScannerCycleResult):
        raise TypeError("ScannerCycleResult required")
    if ranking_result.scanner_cycle_id != scanner_result.scanner_cycle_id:
        raise ValueError("ranking/scanner cycle mismatch")
    now = _utc(evaluated_at or ranking_result.evaluated_at)
    observations = _scanner_observations(scanner_result)
    market_top = (
        ranking_result.top_candidate.symbol
        if ranking_result.top_candidate is not None else None
    )
    ranked = tuple(ranking_result.ranked_candidates)
    executable_count = sum(
        1 for item in ranked
        if observations.get(item.symbol) is not None
        and observations[item.symbol].execution_eligible
    )
    skipped = []
    selected = None
    for item in ranked:
        observation = observations.get(item.symbol)
        if observation is None:
            skipped.append({
                "symbol": item.symbol, "rank": item.rank,
                "rejectionReason": "SCANNER_OBSERVATION_UNAVAILABLE",
            })
            continue
        if observation.execution_eligible is not True:
            skipped.append({
                "symbol": item.symbol, "rank": item.rank,
                "rejectionReason": _rejection_reason(observation),
            })
            continue
        selected = item
        break

    if selected is None:
        reasons = tuple(dict.fromkeys(
            item["rejectionReason"] for item in skipped
        )) or (
            "NO_RANKABLE_MARKET" if not ranked else "NO_EXECUTABLE_SYMBOL",
        )
        return ExecutionSelectionResult(
            ExecutionSelectionStatus.NO_EXECUTABLE_SYMBOL,
            market_top, None, None, False, tuple(skipped), tuple(reasons),
            executable_count, len(ranked), now,
        )

    fallback = bool(market_top is not None and selected.symbol != market_top)
    reasons = ("EXECUTION_FALLBACK_APPLIED",) if fallback else ()
    return ExecutionSelectionResult(
        ExecutionSelectionStatus.EXECUTABLE_CANDIDATE_AVAILABLE,
        market_top, selected.symbol, selected.rank, fallback,
        tuple(skipped), reasons, executable_count, len(ranked), now,
    )


def execution_selection_identity(result):
    """Deterministic identity for evidence correlation (no state mutation)."""
    if not isinstance(result, ExecutionSelectionResult):
        raise TypeError("ExecutionSelectionResult required")
    payload = json.dumps(result.to_dict(), sort_keys=True, separators=(",", ":"))
    return "work-ff-selection-" + sha256(payload.encode("utf-8")).hexdigest()[:20]
