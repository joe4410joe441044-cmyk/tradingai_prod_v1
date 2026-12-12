"""Work FF-03 nearby candidate comparison and fallback exposure.

This module extends the existing RANKING section.  It is **not** a second
ranking engine: it projects ``CandidateRankingEngine`` output together with the
provider selection outcomes that already exist.

Three informational surfaces are produced:

* ``rows``               — the ordered ranking neighbours around an anchor
  candidate, with actual score, actual score difference and eligibility.
* ``similar_markets``    — market-characteristic similarity with an explicit
  method, observation count and evaluation window.  Ranking proximity alone is
  never treated as similarity, and an unavailable state is returned whenever
  the evidence is insufficient.
* ``fallback_candidates``— deterministically ordered execution-eligible
  candidates other than the selected one, revalidated before any real
  selection.

Everything here is read-only.  Nothing in this module can change the active
instrument, the account, the trading mode, the BOT state or submit an order.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Mapping, Optional, Tuple


CANDIDATE_COMPARISON_CONTRACT_VERSION = "work-ff-03-candidate-comparison/v1"

DEFAULT_NEIGHBOUR_LIMIT = 5
MAXIMUM_NEIGHBOUR_LIMIT = 5
SIMILARITY_METHOD = "RANKING_FEATURE_VECTOR_V1"
SIMILARITY_MINIMUM_OBSERVATIONS = 5
SIMILARITY_MAXIMUM_DISTANCE = Decimal("0.25")


class CandidateSelectionStatus(str, Enum):
    SELECTED = "SELECTED"
    FALLBACK_SELECTED = "FALLBACK_SELECTED"
    MARKET_TOP = "MARKET_TOP"
    EXECUTION_ELIGIBLE = "EXECUTION_ELIGIBLE"
    EXECUTION_INELIGIBLE = "EXECUTION_INELIGIBLE"
    MARKET_INELIGIBLE = "MARKET_INELIGIBLE"
    UNEVALUATED = "UNEVALUATED"


class SimilarityStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"


class ComparisonReason(str, Enum):
    SIMILARITY_EVIDENCE_INSUFFICIENT = "SIMILARITY_EVIDENCE_INSUFFICIENT"
    SIMILARITY_ANCHOR_FEATURES_INCOMPLETE = "SIMILARITY_ANCHOR_FEATURES_INCOMPLETE"
    RANKING_UNAVAILABLE = "RANKING_UNAVAILABLE"
    NO_SELECTION_ANCHOR = "NO_SELECTION_ANCHOR"
    RETURN_CORRELATION_UNAVAILABLE = "RETURN_CORRELATION_UNAVAILABLE"
    NO_SIMILAR_MARKET_WITHIN_THRESHOLD = "NO_SIMILAR_MARKET_WITHIN_THRESHOLD"


def _encoded(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, tuple):
        return [_encoded(item) for item in value]
    return value


def _decimal(value: object) -> Optional[Decimal]:
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _mapping(value: object) -> dict:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "to_dict"):
        return dict(value.to_dict())
    return {}


def _ranking_read(ranking) -> dict:
    return _mapping(ranking)


def _candidate_entries(ranking) -> Tuple[dict, ...]:
    read = _ranking_read(ranking)
    candidates = read.get("evaluatedCandidates")
    if candidates is None:
        candidates = read.get("evaluated_candidates")
    return tuple(dict(item) for item in (candidates or ()) if isinstance(item, Mapping))


def _selection_read(provider_selection) -> dict:
    if provider_selection is None:
        return {}
    if hasattr(provider_selection, "to_read_model"):
        return dict(provider_selection.to_read_model())
    return _mapping(provider_selection)


def _skipped_index(provider_selection) -> dict:
    read = _selection_read(provider_selection)
    index = {}
    for item in read.get("skippedCandidates") or ():
        if isinstance(item, Mapping) and item.get("symbol"):
            index[str(item["symbol"]).upper()] = dict(item)
    return index


def _execution_outcome(
    symbol: str, scanner_entry, skipped: Mapping[str, object], selected: Optional[str], fallback: bool
) -> Tuple[Optional[bool], Tuple[str, ...]]:
    if scanner_entry is not None:
        eligible = scanner_entry.get("executionEligible")
        reasons = tuple(
            str(item)
            for item in (scanner_entry.get("capitalReasonCodes") or ())
        )
        return (eligible if isinstance(eligible, bool) else None, reasons)
    entry = skipped.get(symbol)
    if entry is None:
        return None, ()
    outcome = str(entry.get("outcome") or "").upper()
    reasons = tuple(str(item) for item in (entry.get("reasonCodes") or ()))
    if outcome == "PASS":
        return True, reasons
    if outcome == "UNKNOWN":
        return None, reasons
    return False, reasons


def _scanner_index(scanner) -> dict:
    if scanner is None:
        return {}
    read = _mapping(scanner)
    index = {}
    for key in ("candidates", "rejections"):
        for item in read.get(key) or ():
            if isinstance(item, Mapping) and item.get("symbol"):
                index[str(item["symbol"]).upper()] = dict(item)
    return index


@dataclass(frozen=True)
class CandidateComparisonRow:
    rank: Optional[int]
    symbol: str
    score: Optional[Decimal]
    score_difference: Optional[Decimal]
    market_eligible: Optional[bool]
    execution_eligible: Optional[bool]
    selection_status: str
    reason_codes: Tuple[str, ...] = ()
    is_selected: bool = False
    is_market_top: bool = False
    is_fallback: bool = False
    is_reference: bool = False
    is_committed: bool = False

    @property
    def read_only(self) -> bool:
        return True

    def to_dict(self) -> dict:
        return {
            "rank": self.rank,
            "symbol": self.symbol,
            "score": _encoded(self.score),
            "scoreDifference": _encoded(self.score_difference),
            "marketEligible": self.market_eligible,
            "executionEligible": self.execution_eligible,
            "selectionStatus": self.selection_status,
            "reasonCodes": list(self.reason_codes),
            "isSelected": self.is_selected,
            "isMarketTop": self.is_market_top,
            "isFallback": self.is_fallback,
            "isReference": self.is_reference,
            "isCommitted": self.is_committed,
            "readOnly": True,
        }


@dataclass(frozen=True)
class SimilarMarket:
    symbol: str
    distance: Decimal
    features: Mapping[str, object]
    rank: Optional[int] = None

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "distance": _encoded(self.distance),
            "rank": self.rank,
            "features": {key: _encoded(value) for key, value in self.features.items()},
        }


@dataclass(frozen=True)
class SimilarMarkets:
    status: SimilarityStatus
    method: str
    window_seconds: Optional[float]
    minimum_observations: int
    observations: int
    reason_codes: Tuple[str, ...] = ()
    items: Tuple[SimilarMarket, ...] = ()
    correlation_available: bool = False
    evidence_scope: str = "SINGLE_CYCLE"
    feature_names: Tuple[str, ...] = ()
    missing_features: Tuple[str, ...] = ()
    # Distance threshold actually applied, and how many observations met it.
    # Reported so that "no similar market" is explainable rather than blank.
    maximum_distance: Optional[Decimal] = None
    matched_count: int = 0

    def to_dict(self) -> dict:
        return {
            "status": self.status.value,
            "method": self.method,
            "windowSeconds": self.window_seconds,
            "minimumObservations": self.minimum_observations,
            "observations": self.observations,
            "reasonCodes": list(self.reason_codes),
            "items": [item.to_dict() for item in self.items],
            "correlationAvailable": self.correlation_available,
            "evidenceScope": self.evidence_scope,
            "featureNames": list(self.feature_names),
            "missingFeatures": list(self.missing_features),
            "normalization": "MIN_MAX_WITHIN_CYCLE_0_1",
            "informationalOnly": True,
            "overridesExecutionEligibility": False,
            "maximumDistance": _encoded(self.maximum_distance) if self.maximum_distance is not None else None,
            "matchedCount": self.matched_count,
        }


@dataclass(frozen=True)
class CandidateComparison:
    anchor_symbol: Optional[str]
    anchor_role: str
    rows: Tuple[CandidateComparisonRow, ...]
    fallback_candidates: Tuple[CandidateComparisonRow, ...]
    similar_markets: SimilarMarkets
    total_candidates: int
    returned: int
    truncated: bool
    limit: int
    ranking_contract_version: Optional[str]
    evaluated_at: Optional[str]
    reason_codes: Tuple[str, ...] = ()
    contract_version: str = CANDIDATE_COMPARISON_CONTRACT_VERSION

    @property
    def read_only(self) -> bool:
        return True

    def to_dict(self) -> dict:
        return {
            "contractVersion": self.contract_version,
            "anchorSymbol": self.anchor_symbol,
            "anchorRole": self.anchor_role,
            "rows": [item.to_dict() for item in self.rows],
            "fallbackCandidates": [item.to_dict() for item in self.fallback_candidates],
            "similarMarkets": self.similar_markets.to_dict(),
            "totalCandidates": self.total_candidates,
            "returned": self.returned,
            "truncated": self.truncated,
            "limit": self.limit,
            "rankingContractVersion": self.ranking_contract_version,
            "evaluatedAt": self.evaluated_at,
            "reasonCodes": list(self.reason_codes),
            "readOnly": True,
            "mutatesSelection": False,
            "orderAuthority": False,
        }

    def to_read_model(self) -> dict:
        """Bounded projection used by the collapsed RANKING panel."""

        return {
            "anchorSymbol": self.anchor_symbol,
            "anchorRole": self.anchor_role,
            "rows": [item.to_dict() for item in self.rows],
            "fallbackCandidates": [item.to_dict() for item in self.fallback_candidates],
            "similarMarkets": self.similar_markets.to_dict(),
            "totalCandidates": self.total_candidates,
            "returned": self.returned,
            "truncated": self.truncated,
            "limit": self.limit,
            "reasonCodes": list(self.reason_codes),
            "readOnly": True,
        }


SIMILARITY_MANDATORY_FEATURES = ("spreadScore", "liquidityScore")
SIMILARITY_OPTIONAL_FEATURES = ("activityScore",)


def _feature_vector(row: Mapping[str, object]) -> Optional[Tuple[str, ...]]:
    """Normalized feature vector of one ranked candidate.

    Normalization is the ranking engine's own within-cycle min-max scaling into
    ``[0, 1]`` (``candidate_ranking._normalize``); similarity therefore compares
    *ranked* market characteristics, never raw prices, and must not be described
    as price correlation.

    ``spreadScore`` and ``liquidityScore`` are mandatory — a candidate without
    them has no comparable market profile.  ``activityScore`` is optional
    because 24h activity is not reported by every venue; a candidate that lacks
    it is compared over the mandatory pair only, and the returned vector records
    which feature names it covers so two vectors are only compared when they
    cover the same set.
    """

    features = row.get("rankingFeatures") or {}
    names = []
    values = []
    for name in SIMILARITY_MANDATORY_FEATURES:
        value = _decimal(features.get(name))
        if value is None:
            return None
        names.append(name)
        values.append(value)
    optional_present = [
        name for name in SIMILARITY_OPTIONAL_FEATURES
        if _decimal(features.get(name)) is not None
    ]
    if len(optional_present) == len(SIMILARITY_OPTIONAL_FEATURES):
        for name in optional_present:
            names.append(name)
            values.append(_decimal(features.get(name)))
    return tuple(names)


def _present_feature_names(row: Optional[Mapping[str, object]]) -> set:
    if not row:
        return set()
    features = row.get("rankingFeatures") or {}
    return {
        name for name in SIMILARITY_MANDATORY_FEATURES + SIMILARITY_OPTIONAL_FEATURES
        if _decimal(features.get(name)) is not None
    }


def _vector_distance(left_row: Mapping, right_row: Mapping, names: Tuple[str, ...]) -> Optional[Decimal]:
    """Euclidean distance over one shared, named normalized feature set."""

    total = Decimal("0")
    for name in names:
        left = _decimal((left_row.get("rankingFeatures") or {}).get(name))
        right = _decimal((right_row.get("rankingFeatures") or {}).get(name))
        if left is None or right is None:
            return None
        delta = left - right
        total += delta * delta
    return total.sqrt()


def _similar_markets(anchor_symbol: Optional[str], entries: Tuple[dict, ...], evaluated_at) -> SimilarMarkets:
    if not anchor_symbol:
        return SimilarMarkets(
            status=SimilarityStatus.UNAVAILABLE,
            method=SIMILARITY_METHOD,
            window_seconds=None,
            minimum_observations=SIMILARITY_MINIMUM_OBSERVATIONS,
            observations=0,
            reason_codes=(ComparisonReason.NO_SELECTION_ANCHOR.value,),
        )
    anchor = next(
        (item for item in entries if str(item.get("symbol", "")).upper() == anchor_symbol), None
    )
    anchor_vector = _feature_vector(anchor) if anchor else None
    if anchor_vector is None:
        # The reference candidate has no comparable market profile.  Report the
        # exact features that are missing instead of a bare failure code.
        present = _present_feature_names(anchor)
        missing = [
            name for name in SIMILARITY_MANDATORY_FEATURES if name not in present
        ]
        return SimilarMarkets(
            status=SimilarityStatus.UNAVAILABLE,
            method=SIMILARITY_METHOD,
            window_seconds=None,
            minimum_observations=SIMILARITY_MINIMUM_OBSERVATIONS,
            observations=0,
            reason_codes=(ComparisonReason.SIMILARITY_ANCHOR_FEATURES_INCOMPLETE.value,),
            feature_names=tuple(anchor_vector or ()),
            missing_features=tuple(missing),
        )
    reference = []
    for item in entries:
        if str(item.get("symbol", "")).upper() == anchor_symbol:
            continue
        vector = _feature_vector(item)
        # Only identical feature coverage is comparable: a distance over a
        # different feature set is not the same quantity.
        if vector is None or set(vector) != set(anchor_vector):
            continue
        reference.append((item, vector))
    if len(reference) < SIMILARITY_MINIMUM_OBSERVATIONS:
        return SimilarMarkets(
            status=SimilarityStatus.UNAVAILABLE,
            method=SIMILARITY_METHOD,
            window_seconds=None,
            minimum_observations=SIMILARITY_MINIMUM_OBSERVATIONS,
            observations=len(reference),
            reason_codes=(ComparisonReason.SIMILARITY_EVIDENCE_INSUFFICIENT.value,),
            feature_names=anchor_vector,
            missing_features=(),
        )
    scored = []
    for item, vector in reference:
        distance = _vector_distance(anchor, item, anchor_vector)
        if distance is None:
            continue
        if distance <= SIMILARITY_MAXIMUM_DISTANCE:
            scored.append((distance, item))
    scored.sort(key=lambda pair: (pair[0], str(pair[1].get("symbol"))))
    window = _window_seconds(evaluated_at)
    # "No market is similar" is a real, complete result — not missing evidence.
    # It is named explicitly so the UI never has to explain a blank list with an
    # unrelated correlation code.
    reasons = [ComparisonReason.RETURN_CORRELATION_UNAVAILABLE.value]
    if not scored:
        reasons.append(ComparisonReason.NO_SIMILAR_MARKET_WITHIN_THRESHOLD.value)
    return SimilarMarkets(
        status=SimilarityStatus.AVAILABLE,
        method=SIMILARITY_METHOD,
        window_seconds=window,
        minimum_observations=SIMILARITY_MINIMUM_OBSERVATIONS,
        observations=len(reference),
        reason_codes=tuple(reasons),
        maximum_distance=SIMILARITY_MAXIMUM_DISTANCE,
        matched_count=len(scored),
        items=tuple(
            SimilarMarket(
                symbol=str(item.get("symbol")),
                distance=distance,
                features=dict(item.get("rankingFeatures") or {}),
                rank=item.get("rank"),
            )
            for distance, item in scored[:DEFAULT_NEIGHBOUR_LIMIT]
        ),
        correlation_available=False,
        feature_names=anchor_vector,
        missing_features=(),
    )


def _window_seconds(evaluated_at) -> Optional[float]:
    """Single-cycle snapshot window; never inferred beyond the cycle itself."""

    if not evaluated_at:
        return None
    try:
        parsed = datetime.fromisoformat(str(evaluated_at).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return 0.0


COMMITTED_SYMBOL_UNSET = object()


def build_candidate_comparison(
    provider_selection,
    *,
    ranking=None,
    scanner=None,
    limit: int = DEFAULT_NEIGHBOUR_LIMIT,
    include_market_ineligible: bool = True,
    committed_symbol=COMMITTED_SYMBOL_UNSET,
) -> CandidateComparison:
    """Project ranking neighbours, similarity and fallback candidates.

    Work FF-03-R1 state separation: a *reference candidate* is not a *committed
    instrument*.  When the caller knows which instrument is actually committed
    (the configured active instrument), it passes ``committed_symbol`` and only
    that symbol can carry ``SELECTED``/``FALLBACK_SELECTED``.  Every other
    execution-eligible candidate — including the preview reference — is reported
    as ``EXECUTION_ELIGIBLE`` with ``isSelected`` false.

    ``COMMITTED_SYMBOL_UNSET`` preserves the contract for callers that only have
    a selection document (tests and pure comparison usage); the runtime
    projection always supplies the real committed symbol.
    """

    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit must be an integer")
    if limit < 1:
        raise ValueError("limit must be positive")
    effective_limit = min(limit, MAXIMUM_NEIGHBOUR_LIMIT)

    selection = _selection_read(provider_selection)
    entries = _candidate_entries(ranking)
    scanner_entries = _scanner_index(scanner)
    skipped = _skipped_index(provider_selection)

    selected = selection.get("selectedSymbol")
    selected = str(selected).upper() if selected else None
    market_top = _ranking_read(ranking).get("topCandidate")
    market_top_symbol = (
        str(market_top.get("symbol")).upper()
        if isinstance(market_top, Mapping) and market_top.get("symbol") else None
    )
    fallback = bool(selection.get("fallbackApplied"))

    reason_codes = []
    if not entries:
        reason_codes.append(ComparisonReason.RANKING_UNAVAILABLE.value)
    anchor = selected or market_top_symbol
    if anchor is None:
        reason_codes.append(ComparisonReason.NO_SELECTION_ANCHOR.value)
    committed = (
        None if committed_symbol is COMMITTED_SYMBOL_UNSET
        else (str(committed_symbol).upper() if committed_symbol else None)
    )

    rows = []
    fallback_rows = []
    for entry in entries:
        symbol = str(entry.get("symbol", "")).upper()
        if not symbol:
            continue
        score = _decimal(entry.get("rankingScore"))
        scanner_entry = scanner_entries.get(symbol)
        market_eligible = (
            scanner_entry.get("marketEligible") if scanner_entry is not None
            else (entry.get("scannerEligible") if isinstance(entry.get("scannerEligible"), bool) else None)
        )
        execution_eligible, reasons = _execution_outcome(
            symbol, scanner_entry, skipped, selected, fallback
        )
        if execution_eligible is None:
            reasons = tuple(dict.fromkeys(list(entry.get("rankingReasonCodes") or ()) + list(reasons)))
        if market_eligible is False:
            status = CandidateSelectionStatus.MARKET_INELIGIBLE.value
        elif (
            execution_eligible is True
            and symbol == selected
            and (committed_symbol is COMMITTED_SYMBOL_UNSET or symbol == committed)
        ):
            status = (
                CandidateSelectionStatus.FALLBACK_SELECTED.value if fallback
                else CandidateSelectionStatus.SELECTED.value
            )
        elif execution_eligible is True:
            status = CandidateSelectionStatus.EXECUTION_ELIGIBLE.value
        elif execution_eligible is False:
            status = CandidateSelectionStatus.EXECUTION_INELIGIBLE.value
        elif market_eligible is True:
            status = CandidateSelectionStatus.UNEVALUATED.value
        else:
            status = CandidateSelectionStatus.UNEVALUATED.value
        if symbol == market_top_symbol and status not in (
            CandidateSelectionStatus.SELECTED.value,
            CandidateSelectionStatus.FALLBACK_SELECTED.value,
        ):
            status = CandidateSelectionStatus.MARKET_TOP.value if status == CandidateSelectionStatus.UNEVALUATED.value else status
        if market_eligible is False and not include_market_ineligible:
            continue
        is_committed_selected = bool(
            symbol == selected
            and (committed_symbol is COMMITTED_SYMBOL_UNSET or symbol == committed)
        )
        rows.append(CandidateComparisonRow(
            rank=entry.get("rank"),
            symbol=symbol,
            score=score,
            score_difference=None,
            market_eligible=market_eligible if isinstance(market_eligible, bool) else None,
            execution_eligible=(
                execution_eligible if isinstance(execution_eligible, bool) else None
            ),
            selection_status=status,
            reason_codes=tuple(dict.fromkeys(reasons)),
            is_selected=is_committed_selected,
            is_market_top=symbol == market_top_symbol,
            is_fallback=bool(fallback and is_committed_selected),
            is_reference=symbol == anchor,
            is_committed=symbol == committed,
        ))
        if execution_eligible is True and symbol != selected:
            fallback_rows.append(symbol)

    anchor_row = next((row for row in rows if row.symbol == anchor), None)
    anchor_score = anchor_row.score if anchor_row is not None else None
    if anchor_score is not None:
        rows = [
            CandidateComparisonRow(
                rank=row.rank,
                symbol=row.symbol,
                score=row.score,
                score_difference=(row.score - anchor_score) if row.score is not None else None,
                market_eligible=row.market_eligible,
                execution_eligible=row.execution_eligible,
                selection_status=row.selection_status,
                reason_codes=row.reason_codes,
                is_selected=row.is_selected,
                is_market_top=row.is_market_top,
                is_fallback=row.is_fallback,
                is_reference=row.is_reference,
                is_committed=row.is_committed,
            )
            for row in rows
        ]

    rows.sort(key=lambda row: (
        row.rank is None,
        row.rank if row.rank is not None else 0,
        row.symbol,
    ))
    total = len(rows)
    bounded = tuple(rows[:effective_limit])

    fallback_order = [
        row for row in rows
        if row.symbol in fallback_rows
    ]
    fallback_order.sort(key=lambda row: (row.rank is None, row.rank or 0, row.symbol))

    similar = _similar_markets(anchor, entries, _ranking_read(ranking).get("evaluatedAt"))

    return CandidateComparison(
        anchor_symbol=anchor,
        anchor_role=(
            "COMMITTED_INSTRUMENT"
            if anchor and committed and anchor == committed
            else "PREVIEW_CANDIDATE" if anchor and committed_symbol is not COMMITTED_SYMBOL_UNSET
            else "SELECTED" if selected and not fallback
            else "FALLBACK_SELECTED" if selected and fallback
            else "MARKET_TOP" if market_top_symbol
            else "NONE"
        ),
        rows=bounded,
        fallback_candidates=tuple(fallback_order[:DEFAULT_NEIGHBOUR_LIMIT]),
        similar_markets=similar,
        total_candidates=total,
        returned=len(bounded),
        truncated=total > len(bounded),
        limit=effective_limit,
        ranking_contract_version=_ranking_read(ranking).get("rankingContractVersion"),
        evaluated_at=_ranking_read(ranking).get("evaluatedAt"),
        reason_codes=tuple(dict.fromkeys(reason_codes)),
    )


__all__ = [
    "CANDIDATE_COMPARISON_CONTRACT_VERSION",
    "DEFAULT_NEIGHBOUR_LIMIT",
    "MAXIMUM_NEIGHBOUR_LIMIT",
    "SIMILARITY_METHOD",
    "CandidateSelectionStatus",
    "SimilarityStatus",
    "ComparisonReason",
    "CandidateComparisonRow",
    "SimilarMarket",
    "SimilarMarkets",
    "CandidateComparison",
    "build_candidate_comparison",
]
