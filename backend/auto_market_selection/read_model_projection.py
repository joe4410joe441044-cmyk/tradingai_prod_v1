"""Work FF-03 read-model projection for the Market Intelligence status payload.

The projection prefers an authoritative FF-03 ``ProviderSelectionReport``.  When
one is not available it derives the **same** explanation/comparison surfaces from
the selection evidence that already exists in the runtime status payload
(selection audit candidates, scanner/ranking cycles, execution selection).

Deriving from existing evidence is deliberately conservative:

* only fields that are actually present are projected;
* an absent score stays ``None`` (never ``0``);
* an absent provider context stays ``UNAVAILABLE`` instead of falling back to a
  KuCoin assumption;
* the explanation subject is taken from the real selected/active symbol, not
  from the market-data top candidate.
"""

from typing import Mapping, Optional, Tuple

from .nearby_candidates import (
    DEFAULT_NEIGHBOUR_LIMIT,
    build_candidate_comparison,
)
from .selection_explanation import (
    ExplanationSubject,
    build_selection_explanation,
)


def _mapping(value: object) -> dict:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "to_dict"):
        return dict(value.to_dict())
    return {}


def _ranking_document(*, ranking_result, audit_event) -> dict:
    """Return a ranking-shaped mapping from the best available evidence."""

    ranking = _mapping(ranking_result)
    if ranking.get("evaluatedCandidates") or ranking.get("rankedCandidates"):
        return ranking
    audit = _mapping(audit_event)
    candidates = audit.get("candidates")
    if not isinstance(candidates, list):
        return {}
    evaluated = []
    for item in candidates:
        if not isinstance(item, Mapping):
            continue
        evaluated.append({
            "symbol": item.get("symbol"),
            "rank": item.get("rank"),
            "rankingScore": item.get("rankingScore"),
            "rankingFeatures": item.get("rankingFeatures"),
            "rankingEligible": item.get("rankingEligible"),
            "rankingReasonCodes": item.get("rankingReasonCodes") or [],
            "capitalReasonCodes": item.get("capitalReasonCodes") or [],
            "executionEligibility": item.get("executionEligibility"),
            "rejectionReasons": item.get("scannerRejectionReasons") or [],
            "scannerEligible": item.get("scannerEligible"),
            "marketEligible": item.get("marketEligible"),
            "executionEligible": item.get("executionEligible"),
            "evaluatedAt": audit.get("evaluatedAt"),
        })
    ranked = sorted(
        (item for item in evaluated if item.get("rank") is not None),
        key=lambda item: item["rank"],
    )
    return {
        "evaluatedCandidates": evaluated,
        "rankedCandidates": ranked,
        "topCandidate": audit.get("topCandidate"),
        "rankingCycleId": audit.get("rankingCycleId"),
        "scannerCycleId": audit.get("scannerCycleId"),
        "evaluatedAt": audit.get("evaluatedAt"),
        "status": _mapping(audit.get("rankingSummary")).get("rankingStatus"),
        "reasonCodes": [],
    }


def _scanner_document(*, scanner_result, audit_event) -> dict:
    scanner = _mapping(scanner_result)
    if scanner.get("candidates") is not None or scanner.get("rejections") is not None:
        return scanner
    audit = _mapping(audit_event)
    candidates = audit.get("candidates")
    if not isinstance(candidates, list):
        return {}
    accepted, rejected = [], []
    for item in candidates:
        if not isinstance(item, Mapping):
            continue
        entry = {
            "symbol": item.get("symbol"),
            "scannerEligible": item.get("scannerEligible"),
            "marketEligible": item.get("marketEligible"),
            "executionEligible": item.get("executionEligible"),
            "capitalReasonCodes": item.get("capitalReasonCodes") or [],
            "rejectionReasons": item.get("scannerRejectionReasons") or [],
            "rankingReasonCodes": item.get("rankingReasonCodes") or [],
            "executionEligibility": item.get("executionEligibility"),
        }
        (accepted if item.get("scannerEligible") else rejected).append(entry)
    return {
        "candidates": accepted,
        "rejections": rejected,
        "status": _mapping(audit.get("scannerSummary")).get("scannerStatus"),
        "scannerCycleId": audit.get("scannerCycleId"),
        "evaluatedAt": audit.get("evaluatedAt"),
    }


def _derived_selection_document(
    *,
    ranking_document: Mapping,
    audit_event: Mapping,
    selected_symbol: Optional[str],
    market_top_symbol: Optional[str],
    status: Optional[str],
    active_symbol: Optional[str],
    provider: Optional[str],
    stage: Optional[str],
    universe: Mapping,
    market_data: Mapping,
) -> dict:
    ranked = list(ranking_document.get("rankedCandidates") or ())
    selected_rank = None
    skipped = []
    for item in ranked:
        if selected_symbol and str(item.get("symbol") or "").upper() == selected_symbol:
            selected_rank = item.get("rank")
            break
    for item in ranking_document.get("evaluatedCandidates") or ():
        symbol = str(item.get("symbol") or "").upper()
        if not symbol or symbol == selected_symbol:
            continue
        reasons = tuple(dict.fromkeys(
            [str(code) for code in (item.get("capitalReasonCodes") or ()) if code]
            + [str(code) for code in (item.get("rankingReasonCodes") or ()) if code]
            + [str(code) for code in (item.get("rejectionReasons") or ()) if code]
            + [str(code) for code in (item.get("scannerRejectionReasons") or ()) if code]
        ))
        if item.get("scannerEligible") is False:
            outcome = "REJECT"
        elif item.get("executionEligible") is False:
            outcome = "REJECT"
        elif item.get("executionEligible") is True:
            outcome = "PASS"
        else:
            outcome = "UNKNOWN"
        skipped.append({
            "symbol": symbol,
            "rank": item.get("rank"),
            "outcome": outcome,
            "reasonCodes": list(reasons),
        })
    audit = _mapping(audit_event)
    scanner_summary = _mapping(audit.get("scannerSummary"))
    derived_status = status
    if not derived_status:
        if selected_symbol:
            derived_status = "SELECTED"
        elif str(scanner_summary.get("scannerStatus") or "").upper() == "NO_ELIGIBLE_MARKET":
            derived_status = "NO_ELIGIBLE_MARKET"
        else:
            derived_status = "NO_EXECUTABLE_SYMBOL" if audit else "UNAVAILABLE"
    return {
        "status": derived_status,
        "selectedSymbol": selected_symbol,
        "selectedRank": selected_rank,
        "fallbackApplied": bool(
            selected_symbol and market_top_symbol and selected_symbol != market_top_symbol
        ),
        "provider": provider,
        "stage": stage,
        "accountId": audit.get("accountId"),
        "universeRevision": universe.get("universeRevision"),
        "completeness": universe.get("scope") or universe.get("completeness"),
        "evaluatedAt": ranking_document.get("evaluatedAt") or audit.get("evaluatedAt"),
        "marketDataVenue": market_data.get("venue"),
        "marketDataStatus": market_data.get("status"),
        "reasonCodes": list(
            _mapping(audit.get("scannerSummary")).get("globalRejectionReasons") or ()
        ),
        # Aggregate scanner rejections describe the candidates that lost, not
        # the subject of an explanation.
        "rejectionAggregateCodes": list(
            _mapping(audit.get("scannerSummary")).get("globalRejectionReasons") or ()
        ),
        "counts": {
            "universeCount": universe.get("instrumentCount") or universe.get("universeCount"),
            "evaluatedCount": scanner_summary.get("evaluatedCount"),
            "marketEligibleCount": scanner_summary.get("eligibleCount"),
            "executionEligibleCount": None,
            "executionRejectedCount": None,
        },
        "rankedSymbols": [
            item.get("symbol") for item in ranked if item.get("symbol")
        ],
        "skippedCandidates": skipped[:10],
        "propRequired": False,
        "propEligible": False,
        "orderAuthority": False,
    }


def build_ff03_selection_view(
    *,
    provider_selection=None,
    audit_event=None,
    ranking_result=None,
    scanner_result=None,
    selection_mode: str = "MANUAL",
    active_symbol: Optional[str] = None,
    previous_symbol: Optional[str] = None,
    selected_symbol: Optional[str] = None,
    market_top_symbol: Optional[str] = None,
    status: Optional[str] = None,
    provider: Optional[str] = None,
    stage: Optional[str] = None,
    universe: Optional[Mapping] = None,
    market_data: Optional[Mapping] = None,
    provider_resolution: Optional[Mapping] = None,
    history: Optional[Mapping] = None,
    comparison_limit: int = DEFAULT_NEIGHBOUR_LIMIT,
) -> dict:
    """Build the FF-03 projection.

    Returns ``{}`` when there is no selection evidence at all, so the UI keeps
    showing an explicit ``UNAVAILABLE`` state rather than a fabricated one.
    """

    selection = _mapping(provider_selection)
    explanation = selection.get("explanation")
    comparison = selection.get("candidateComparison")
    if explanation and comparison:
        return {
            "providerSelection": selection,
            "explanation": explanation,
            "candidateComparison": comparison,
            "providerUniverse": selection.get("universe"),
            "providerResolution": selection.get("providerResolution"),
            "selectionHistory": selection.get("selectionHistory"),
            "source": "PROVIDER_SELECTION_REPORT",
        }
    ranking_document = _ranking_document(
        ranking_result=ranking_result, audit_event=audit_event
    )
    scanner_document = _scanner_document(
        scanner_result=scanner_result, audit_event=audit_event
    )
    if not selection and not ranking_document:
        return {}

    normalized_selected = str(selected_symbol).upper() if selected_symbol else None
    normalized_active = str(active_symbol).upper() if active_symbol else None
    normalized_top = str(market_top_symbol).upper() if market_top_symbol else None

    universe_doc = dict(universe or {})
    market_data_doc = dict(market_data or {})

    derived = _derived_selection_document(
        ranking_document=ranking_document,
        audit_event=_mapping(audit_event),
        selected_symbol=normalized_selected,
        market_top_symbol=normalized_top,
        status=status,
        active_symbol=normalized_active,
        provider=provider,
        stage=stage,
        universe=universe_doc,
        market_data=market_data_doc,
    )
    if selection:
        # A supplied provider-selection document without explanation is a
        # *context* document (for example the read-only venue context).  Its
        # provider-level facts are authoritative; its absent selection state
        # must not overwrite the observed selection state.
        merged = dict(derived)
        for key in (
            "provider", "stage", "accountId", "universeRevision",
            "completeness", "marketDataVenue", "marketDataStatus",
            "providerResolutionStatus", "evaluationId",
        ):
            value = selection.get(key)
            # ``UNKNOWN`` is a fact and must survive the merge; only absence is
            # skipped.  Otherwise an explicit unknown becomes indistinguishable
            # from "never evaluated".
            if value is not None and value != "":
                merged[key] = value
        counts = dict(derived.get("counts") or {})
        for key, value in (selection.get("counts") or {}).items():
            if counts.get(key) is None and value is not None:
                counts[key] = value
        merged["counts"] = counts
        resolution = _mapping(selection.get("providerResolution"))
        if resolution.get("status"):
            # The account context document is the authority for provider
            # resolution: it describes the scope this evaluation ran in.
            merged["providerResolutionStatus"] = resolution.get("status")
            merged["providerResolutionReasonCodes"] = [
                str(item) for item in (resolution.get("reasonCodes") or ()) if item
            ]
        merged["reasonCodes"] = list(dict.fromkeys(
            list(derived.get("reasonCodes") or ())
            + [str(item) for item in (selection.get("reasonCodes") or ()) if item]
        ))
        # Provider/account codes supplied by the context document are blockers
        # for turning an eligible candidate into the active instrument.
        merged["blockingReasonCodes"] = [
            str(item) for item in (selection.get("reasonCodes") or ()) if item
        ]
        merged["rejectionAggregateCodes"] = list(
            derived.get("rejectionAggregateCodes") or ()
        )
        for key in ("propRequired", "propEligible", "orderAuthority",
                    "executionAuthority", "interpretation"):
            if selection.get(key) is not None:
                merged[key] = selection[key]
        if not ranking_document:
            merged["status"] = selection.get("status") or derived.get("status")
            merged["selectedSymbol"] = selection.get("selectedSymbol")
        selection = merged
    else:
        selection = derived

    selected_for_subject = normalized_selected or selection.get("selectedSymbol")
    if selected_for_subject:
        selected_for_subject = str(selected_for_subject).upper()

    explanation_model = build_selection_explanation(
        selection,
        ranking=ranking_document,
        scanner=scanner_document,
        capital=None,
        prop_evaluation=None,
        selection_mode=selection_mode,
        active_symbol=normalized_active,
        previous_symbol=previous_symbol,
        subject=_derive_subject(
            selected_for_subject, normalized_active, previous_symbol
        ),
        subject_symbol=(
            selected_for_subject
            or normalized_active
            or (str(previous_symbol).upper() if previous_symbol else None)
        ),
    )
    comparison_model = build_candidate_comparison(
        selection,
        ranking=ranking_document,
        scanner=scanner_document,
        limit=comparison_limit,
        # Only the configured active instrument is a committed selection; a
        # preview reference candidate must never be labelled SELECTED.
        committed_symbol=normalized_active,
    )
    comparison_read = comparison_model.to_read_model()
    explanation_read = _scope_blocking_reasons(
        explanation_model.to_read_model(), comparison_read, selection
    )
    universe_view = universe_doc or _universe_document(selection)
    resolution = provider_resolution or selection.get("providerResolution")
    return {
        "providerSelection": selection,
        "explanation": explanation_read,
        "candidateComparison": comparison_read,
        "providerUniverse": universe_view,
        "providerResolution": dict(resolution) if resolution else None,
        "selectionHistory": dict(history) if history else None,
        "source": "DERIVED_FROM_SELECTION_EVIDENCE",
    }


def _scope_blocking_reasons(
    explanation: Mapping, comparison: Mapping, selection: Mapping
) -> dict:
    """Separate account-level blockers from a subject's own rejection codes.

    An eligible candidate can still be blocked from becoming the active
    instrument by an account/provider condition.  Reporting that condition as
    the candidate's ``rejectionReasons`` contradicts ``executionEligible`` in
    the same payload, so it is surfaced as an explicit blocker instead.
    """

    result = dict(explanation or {})
    if not result:
        return result
    subject = str(result.get("subject") or "").upper()
    if subject not in ("TOP_CANDIDATE_PREVIEW", "ACTIVE_SELECTED_INSTRUMENT"):
        return result
    symbol = str(result.get("subjectSymbol") or "").upper()
    row = None
    for item in (comparison or {}).get("rows") or ():
        if str(item.get("symbol") or "").upper() == symbol:
            row = item
            break
    # Eligibility authority is the selection document; the comparison row is a
    # secondary source because it is only populated when the scanner evidence
    # was supplied to the projection.
    status = str((selection or {}).get("status") or "").upper()
    eligible = (row is not None and row.get("executionEligible") is True) or (
        status in ("SELECTED", "EXECUTABLE_CANDIDATE_AVAILABLE")
        and str((selection or {}).get("selectedSymbol") or "").upper() == symbol
    )
    if not eligible:
        return result
    structured = dict(result.get("structured") or {})
    rejections = list(structured.get("rejectionReasons") or ())
    if not rejections:
        return result
    aggregate = {
        str(code) for code in ((selection or {}).get("rejectionAggregateCodes") or ())
    }
    declared = [
        str(code) for code in ((selection or {}).get("blockingReasonCodes") or ())
    ]
    blockers = list(dict.fromkeys(declared)) or [code for code in rejections if code not in aggregate]
    structured["rejectionReasons"] = []
    if blockers:
        structured["blockingReasons"] = blockers
    result["structured"] = structured
    result["reasonCodes"] = []
    result["blockingReasonCodes"] = blockers
    return result


def _universe_document(selection: Mapping) -> Optional[dict]:
    """Summarize the provider universe from the selection evidence only."""

    if not selection:
        return None
    counts = dict(selection.get("counts") or {})
    document = {
        "provider": selection.get("provider"),
        "scope": selection.get("completeness") or "UNKNOWN",
        "completeness": selection.get("completeness") or "UNKNOWN",
        "universeRevision": selection.get("universeRevision"),
        "instrumentCount": counts.get("universeCount"),
        "evaluatedInstrumentCount": counts.get("evaluatedCount"),
        "marketEligibleCount": counts.get("marketEligibleCount"),
        "eligibleCandidateCount": counts.get("executionEligibleCount"),
        "evaluatedAt": selection.get("evaluatedAt"),
        "marketDataVenue": selection.get("marketDataVenue"),
        "marketDataStatus": selection.get("marketDataStatus"),
        "source": selection.get("interpretation") or "SELECTION_EVIDENCE",
        "assetClasses": [],
        "readOnly": True,
    }
    populated = (
        document["instrumentCount"], document["evaluatedInstrumentCount"],
        document["eligibleCandidateCount"], document["universeRevision"],
    )
    if all(value is None for value in populated):
        return None
    return document


def _derive_subject(
    selected_symbol: Optional[str],
    active_symbol: Optional[str],
    previous_symbol: Optional[str],
) -> Optional[ExplanationSubject]:
    if selected_symbol and active_symbol == selected_symbol:
        return ExplanationSubject.ACTIVE_SELECTED_INSTRUMENT
    if selected_symbol:
        return ExplanationSubject.TOP_CANDIDATE_PREVIEW
    if previous_symbol:
        return ExplanationSubject.PREVIOUS_SELECTED_INSTRUMENT
    return ExplanationSubject.NO_ACTIVE_SELECTION


__all__ = ["build_ff03_selection_view"]
