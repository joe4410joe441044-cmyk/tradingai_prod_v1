"""AMS-2D deterministic, read-only Dashboard status projection."""

from copy import deepcopy
from decimal import Decimal, InvalidOperation
from typing import Mapping

from .read_model_projection import build_ff03_selection_view


def _mapping(value):
    return value if isinstance(value, Mapping) else {}


def _value(source, key, default=None):
    value = source.get(key, default)
    return deepcopy(value)


def build_auto_market_selection_status(
    *, active_symbol=None, selection_mode="MANUAL", requested_symbol=None,
    audit_event=None, proposal=None, switch_result=None, cycle=None, lifecycle=None,
    live_observation=None, live_auto_runtime=None, live_account_authority=None,
    capital_eligibility=None, production_integration=None,
    executability_settings=None, execution_selection=None,
    scanner_result=None, ranking_result=None, observation_context=None,
    provider_selection=None,
):
    audit = _mapping(audit_event.to_dict() if hasattr(audit_event, "to_dict") else audit_event)
    proposal_data = _mapping(proposal.to_dict() if hasattr(proposal, "to_dict") else proposal)
    switch = _mapping(switch_result.to_dict() if hasattr(switch_result, "to_dict") else switch_result)
    cycle_data = _mapping(cycle.to_dict() if hasattr(cycle, "to_dict") else cycle)
    lifecycle_data = _mapping(lifecycle)
    live_data = _mapping(
        live_observation.to_dict() if hasattr(live_observation, "to_dict")
        else live_observation
    )
    live_auto_data = _mapping(live_auto_runtime)
    account_data = _mapping(live_account_authority)
    integration_data = _mapping(production_integration)
    executability_data = _mapping(executability_settings)
    execution_data = _mapping(execution_selection)
    context_data = _mapping(observation_context)
    canonical_scanner = _mapping(
        scanner_result.to_dict() if hasattr(scanner_result, "to_dict")
        else scanner_result
    )
    canonical_ranking = _mapping(
        ranking_result.to_dict() if hasattr(ranking_result, "to_dict")
        else ranking_result
    )
    provider_data = _mapping(
        provider_selection.to_read_model()
        if hasattr(provider_selection, "to_read_model")
        else provider_selection
    )
    # Work FF-03: universal provider + explainable selection projection.
    # Absent evidence stays absent (never a fabricated empty object).
    provider_explanation = deepcopy(provider_data.get("explanation")) if provider_data else None
    ff03_view_source = "PROVIDER_SELECTION_REPORT" if provider_explanation else None
    candidate_comparison = (
        deepcopy(provider_data.get("candidateComparison")) if provider_data else None
    )
    selection_history = (
        deepcopy(provider_data.get("selectionHistory")) if provider_data else None
    )
    provider_universe = deepcopy(provider_data.get("universe")) if provider_data else None
    provider_resolution = (
        deepcopy(provider_data.get("providerResolution")) if provider_data else None
    )
    scanner = _mapping(audit.get("scannerSummary"))
    ranking = _mapping(audit.get("rankingSummary"))
    capital = _mapping(audit.get("capitalSnapshot")) or _mapping(capital_eligibility)
    universe = _mapping(audit.get("universeSummary"))
    top = _mapping(audit.get("topCandidate"))
    candidates = audit.get("candidates") if isinstance(audit.get("candidates"), list) else []
    top_entry = next((item for item in candidates
                      if isinstance(item, Mapping) and item.get("rank") == 1), {})
    features = _mapping(top_entry.get("rankingFeatures"))
    timestamps = _mapping(audit.get("timestamps"))
    live_auto = deepcopy(live_auto_data)
    candidate_score = live_data.get("candidateScore") or live_data.get("topScore")
    active_market_score = live_data.get("activeMarketScore")
    live_auto.setdefault("candidateScore", candidate_score)
    live_auto.setdefault("activeMarketScore", active_market_score)
    live_auto.setdefault("rankingCycleId", live_data.get("rankingCycleId"))
    live_auto.setdefault("observationId", live_data.get("observationId"))
    live_auto.setdefault("rankingEvaluatedAt", live_data.get("rankingEvaluatedAt"))
    if live_auto.get("scoreAdvantage") is None:
        try:
            live_auto["scoreAdvantage"] = format(
                Decimal(candidate_score) - Decimal(active_market_score), "f"
            )
        except (InvalidOperation, TypeError, ValueError):
            live_auto["scoreAdvantage"] = None

    scanner_status = (
        scanner.get("scannerStatus")
        or canonical_scanner.get("status")
        or ("COMPLETED" if live_data.get("scannerCycleId") else "UNAVAILABLE")
    )
    ranking_status = (
        ranking.get("rankingStatus")
        or canonical_ranking.get("status")
        or ("COMPLETED" if live_data.get("rankingCycleId") else "UNAVAILABLE")
    )
    capital_available = bool(capital)
    capital_eligible = (
        "ELIGIBLE" if capital.get("executionEntryAllowed") is True
        and capital.get("authorityFresh") is True
        and capital.get("remainingPositionCapacity") not in (None, 0)
        else "BLOCKED" if capital_available else "UNAVAILABLE"
    )
    reasons = []
    for source in (
        proposal_data.get("reasonCodes"), scanner.get("globalRejectionReasons"),
        top_entry.get("capitalReasonCodes"), top_entry.get("rankingReasonCodes"),
        switch.get("reasonCodes"),
    ):
        if isinstance(source, (list, tuple)):
            reasons.extend(str(item) for item in source if item)
    reasons = list(dict.fromkeys(reasons))

    # --- Work FF: MARKET_ELIGIBLE vs EXECUTION_ELIGIBLE (distinct domains) ---
    candidate_entries = [
        item for item in candidates if isinstance(item, Mapping)
    ]
    audit_has_summary = bool(
        audit.get("scannerSummary") or audit.get("rankingSummary")
        or isinstance(audit.get("candidates"), list)
    )
    scanner_completed = str(canonical_scanner.get("status") or "").upper() in {
        "CANDIDATES_AVAILABLE", "NO_ELIGIBLE_MARKET",
    }
    # A completed canonical scan/audit establishes a real evaluated result,
    # including a real zero.  Absence of one is *not* zero and must stay null.
    evaluation_completed = bool(
        scanner_completed or audit_has_summary or execution_data
    )

    def count(predicate):
        return sum(1 for item in candidate_entries if predicate(item))

    def _capital_is_eligible(item):
        value = item.get("capitalEligible")
        if value is None:
            return item.get("executionEligible") is True
        return value is True

    def _capital_is_rejected(item):
        value = item.get("capitalEligible")
        if value is None:
            return (
                item.get("executionEligible") is False
                and item.get("marketEligible") is not False
            )
        return value is False

    if evaluation_completed:
        market_eligible_count = count(
            lambda item: item.get("marketEligible") is True
        )
        market_rejected_count = count(
            lambda item: item.get("marketEligible") is False
        )
        execution_eligible_count = count(
            lambda item: item.get("executionEligible") is True
        )
        execution_rejected_count = count(
            lambda item: item.get("executionEligible") is False
        )
        capital_eligible_count = count(_capital_is_eligible)
        capital_rejected_count = count(_capital_is_rejected)
        evaluated_count = canonical_scanner.get("evaluatedCount")
        if evaluated_count is None:
            evaluated_count = scanner.get("evaluatedCount")
        if evaluated_count is None:
            evaluated_count = len(candidate_entries)
    else:
        market_eligible_count = market_rejected_count = None
        execution_eligible_count = execution_rejected_count = None
        capital_eligible_count = capital_rejected_count = None
        evaluated_count = None

    if execution_data:
        # Authoritative execution selection (may be NO_EXECUTABLE_SYMBOL with
        # no selected symbol). Never fall back to the ineligible market top.
        selected_symbol = execution_data.get("selectedSymbol")
    elif evaluation_completed:
        # Only an actual proposal counts as a selection.  The market top is a
        # ranking result, not a committed selection, so it is never promoted.
        selected_symbol = proposal_data.get("proposedSymbol")
    else:
        selected_symbol = None
    selected_entry = next(
        (item for item in candidate_entries
         if item.get("symbol") == selected_symbol),
        {},
    )
    selected_evidence = _mapping(selected_entry.get("executionEligibility"))
    canonical_top = canonical_ranking.get("topCandidate")
    canonical_top_symbol = (
        canonical_top.get("symbol") if isinstance(canonical_top, Mapping) else None
    )
    market_top_symbol = (
        execution_data.get("marketTopSymbol")
        or top.get("symbol")
        or canonical_top_symbol
    )
    if market_top_symbol is None and not evaluation_completed:
        market_top_symbol = live_data.get("topCandidate")
    execution_candidates = []
    if evaluation_completed:
        for item in candidate_entries:
            evidence = _mapping(item.get("executionEligibility"))
            execution_candidates.append({
                "symbol": item.get("symbol"),
                "rank": item.get("rank"),
                "marketEligible": item.get("marketEligible"),
                "executionEligible": item.get("executionEligible"),
                "eligibility": evidence.get("eligibility"),
                "minimumQuantity": evidence.get("minimumQuantity"),
                "minimumOrderNotional": evidence.get("minimumOrderNotional"),
                "estimatedLoss": evidence.get("estimatedLoss"),
                "requiredMargin": evidence.get("requiredMargin"),
                "marginSufficient": evidence.get("marginSufficient"),
                "riskBudgetSufficient": evidence.get("riskBudgetSufficient"),
                "liquidityStatus": evidence.get("liquidityStatus"),
                "rejectionReason": (
                    evidence.get("rejectionReason")
                    or (item.get("capitalReasonCodes") or [None])[0]
                ),
            })
    execution_evidence_reasons = tuple(dict.fromkeys(
        [str(item["rejectionReason"]) for item in execution_candidates
         if item.get("rejectionReason")]
        + [str(item) for item in (execution_data.get("reasonCodes") or []) if item]
        + [str(item) for item in (scanner.get("globalRejectionReasons") or []) if item]
    ))
    if not evaluation_completed:
        derived_status = "UNAVAILABLE"
        market_status = "UNAVAILABLE"
        execution_availability = "UNAVAILABLE"
        candidate_list_status = "UNAVAILABLE"
    else:
        if execution_eligible_count > 0:
            derived_status = "ELIGIBLE"
        elif str(scanner.get("scannerStatus") or canonical_scanner.get("status")
                 or "").upper() == "NO_ELIGIBLE_MARKET":
            derived_status = "NO_ELIGIBLE_MARKET"
        elif str(ranking.get("rankingStatus")
                 or canonical_ranking.get("status") or "").upper() == "NO_RANKABLE_MARKET":
            derived_status = "NO_RANKABLE_MARKET"
        else:
            derived_status = "NO_EXECUTABLE_SYMBOL"
        market_status = (
            "ELIGIBLE" if market_eligible_count > 0
            else "INELIGIBLE"
        )
        execution_availability = "AVAILABLE"
        candidate_list_status = "AVAILABLE" if execution_candidates else "EMPTY"
    execution_status = execution_data.get("status") or derived_status
    if execution_data.get("fallbackApplied") is not None:
        fallback_applied = bool(execution_data.get("fallbackApplied"))
    elif evaluation_completed:
        fallback_applied = bool(
            market_top_symbol and selected_symbol
            and market_top_symbol != selected_symbol
        )
    else:
        fallback_applied = None
    evaluation_scope = {
        "countsSource": (
            "CANONICAL_AUDIT" if audit_has_summary
            else "CANONICAL_SCANNER" if scanner_completed
            else "CANONICAL_EXECUTION" if execution_data
            else "UNAVAILABLE"
        ),
        "accountContext": (
            context_data.get("accountContext")
            or capital.get("sourceAuthority")
            or capital.get("inputAuthority")
            or (
                "PAPER" if capital.get("capitalSource") == "PAPER_ACCOUNT"
                else "REAL" if capital.get("capitalSource") == "LIVE_ACCOUNT"
                else "UNKNOWN"
            )
        ),
        "capitalSource": capital.get("capitalSource"),
        "capitalAuthority": capital.get("capitalAuthority"),
        "capitalEvaluatedAt": capital.get("evaluatedAt"),
        "freshnessBasis": capital.get("freshnessBasis"),
        "sourceUpdatedAt": capital.get("sourceUpdatedAt"),
        "scannerCycleId": (
            audit.get("scannerCycleId")
            or canonical_scanner.get("scannerCycleId")
            or scanner.get("scannerCycleId")
        ),
        "rankingCycleId": (
            audit.get("rankingCycleId")
            or canonical_ranking.get("rankingCycleId")
            or ranking.get("rankingCycleId")
        ),
        "auditEventId": audit.get("eventId"),
        "evaluatedAt": (
            audit.get("evaluatedAt")
            or canonical_scanner.get("evaluatedAt")
            or execution_data.get("evaluatedAt")
            or context_data.get("evaluatedAt")
        ),
        "readOnly": True,
    }
    execution_eligibility = {
        "availability": execution_availability,
        "status": execution_status,
        "derivedStatus": derived_status,
        "marketStatus": market_status,
        "marketTopSymbol": market_top_symbol,
        "selectedSymbol": selected_symbol,
        "fallbackApplied": fallback_applied,
        "countsAvailable": evaluation_completed,
        "candidateListStatus": candidate_list_status,
        "evaluatedCount": evaluated_count,
        "zeroEvaluated": bool(
            evaluation_completed and evaluated_count == 0
        ),
        "marketEligibleCount": market_eligible_count,
        "marketRejectedCount": market_rejected_count,
        "executionEligibleCount": execution_eligible_count,
        "executionRejectedCount": execution_rejected_count,
        "capitalEligibleCount": capital_eligible_count,
        "capitalRejectedCount": capital_rejected_count,
        "equity": selected_evidence.get("equity") or capital.get("equity"),
        "availableCapital": (
            selected_evidence.get("availableCapital")
            or capital.get("availableCapital")
        ),
        "riskPercent": executability_data.get("riskPercent"),
        "stopLossPercent": executability_data.get("stopLossPercent"),
        "effectiveLeverage": executability_data.get("effectiveLeverage"),
        "riskBudget": (
            selected_evidence.get("riskBudget") or capital.get("riskBudget")
        ),
        "configuration": deepcopy(executability_data),
        "evaluationScope": evaluation_scope,
        "selectedCandidate": {
            "symbol": selected_symbol,
            "marketEligible": selected_entry.get("marketEligible"),
            "executionEligible": selected_entry.get("executionEligible"),
            "eligibility": selected_evidence.get("eligibility"),
            "minimumQuantity": selected_evidence.get("minimumQuantity"),
            "minimumOrderNotional": selected_evidence.get("minimumOrderNotional"),
            "estimatedStopLoss": selected_evidence.get("estimatedStopLoss"),
            "estimatedFees": selected_evidence.get("estimatedFees"),
            "estimatedSlippage": selected_evidence.get("estimatedSlippage"),
            "estimatedLoss": selected_evidence.get("estimatedLoss"),
            "requiredMargin": selected_evidence.get("requiredMargin"),
            "availableMargin": selected_evidence.get("availableMargin"),
            "marginSufficient": selected_evidence.get("marginSufficient"),
            "riskBudgetSufficient": selected_evidence.get("riskBudgetSufficient"),
            "liquidityStatus": selected_evidence.get("liquidityStatus"),
            "estimatedMinimumEquity": selected_evidence.get("estimatedMinimumEquity"),
            "rejectionReason": selected_evidence.get("rejectionReason"),
            "provenance": deepcopy(selected_evidence.get("provenance")),
        },
        "candidates": execution_candidates,
        "reasonCodes": list(execution_evidence_reasons)[:10],
        "orderAuthority": False,
        "readOnly": True,
    }

    # --- Work FF-03: explainable selection + candidate comparison ----------
    # When no authoritative provider selection report exists (for example a
    # read-only KuCoin venue observation with no provider account binding), the
    # same explanation/comparison surfaces are derived from the selection
    # evidence that does exist.  Absent evidence still produces an explicit
    # *unavailable* explanation, never an invented one.
    if provider_explanation is None and (audit_has_summary or canonical_ranking):
        derived_view = build_ff03_selection_view(
            provider_selection=provider_data or None,
            audit_event=audit or None,
            ranking_result=canonical_ranking or None,
            scanner_result=canonical_scanner or None,
            selection_mode=selection_mode,
            active_symbol=active_symbol,
            selected_symbol=selected_symbol,
            market_top_symbol=market_top_symbol,
            status=execution_status,
            provider=(provider_data or {}).get("provider"),
            stage=(provider_data or {}).get("stage"),
            universe=provider_universe,
            provider_resolution=provider_resolution,
            history=selection_history,
        )
        provider_explanation = derived_view.get("explanation")
        candidate_comparison = derived_view.get("candidateComparison")
        provider_universe = (
            derived_view.get("providerUniverse") or provider_universe
        )
        provider_resolution = (
            derived_view.get("providerResolution") or provider_resolution
        )
        if derived_view:
            ff03_view_source = derived_view.get("source")
    return {
        "selectionMode": str(selection_mode or "MANUAL").upper(),
        "activeSymbol": str(active_symbol).upper() if active_symbol else None,
        "requestedSymbol": str(requested_symbol).upper() if requested_symbol else None,
        "autoRuntime": {
            "mode": live_data.get("mode") or lifecycle_data.get("amsMode") or cycle_data.get("mode") or "MANUAL",
            "runtimeState": "OBSERVING" if live_data else lifecycle_data.get("amsRuntimeState") or "STOPPED",
            "cycleId": cycle_data.get("autoSelectionCycleId"),
            "status": cycle_data.get("status") or "IDLE",
            "currentActiveSymbol": cycle_data.get("currentActiveSymbol"),
            "topCandidateSymbol": cycle_data.get("topCandidateSymbol"),
            "proposedSymbol": cycle_data.get("proposedSymbol"),
            "finalActiveSymbol": cycle_data.get("finalActiveSymbol"),
            "evaluatedAt": cycle_data.get("evaluatedAt"),
            "reasonCodes": deepcopy(
                lifecycle_data.get("reasonCodes") or cycle_data.get("reasonCodes") or []
            ),
            "lastCycleId": lifecycle_data.get("lastCycleId"),
            "lastCycleStatus": lifecycle_data.get("lastCycleStatus"),
        },
        "liveReadOnly": deepcopy(live_data) if live_data else None,
        "liveAuto": live_auto,
        "providerSelection": deepcopy(provider_data) if provider_data else None,
        "selectionExplanation": provider_explanation,
        "selectionExplanationSource": ff03_view_source,
        "candidateComparison": candidate_comparison,
        "selectionHistory": selection_history,
        "providerUniverse": provider_universe,
        "providerResolution": provider_resolution,
        "productionIntegration": deepcopy(integration_data),
        "executabilitySettings": deepcopy(executability_data),
        "liveAccountAuthority": deepcopy(account_data) if account_data else None,
        "scanner": {
            "status": scanner_status,
            "universeCount": (
                canonical_scanner.get("universeCount")
                if canonical_scanner else _value(
                    universe, "universeCount", live_data.get("universeCount")
                )
            ),
            "evaluatedCount": (
                canonical_scanner.get("evaluatedCount")
                if canonical_scanner else _value(
                    scanner, "evaluatedCount", live_data.get("evaluatedCount")
                )
            ),
            "eligibleCount": (
                canonical_scanner.get("eligibleCount")
                if canonical_scanner else _value(
                    scanner, "eligibleCount", live_data.get("eligibleCount")
                )
            ),
            "rejectedCount": (
                canonical_scanner.get("rejectedCount")
                if canonical_scanner else _value(
                    scanner, "rejectedCount", live_data.get("rejectedCount")
                )
            ),
            "evaluatedAt": (
                canonical_scanner.get("evaluatedAt")
                if canonical_scanner else _value(
                    timestamps, "scannerEvaluatedAt", live_data.get("timestamp")
                )
            ),
        },
        "ranking": {
            "status": ranking_status,
            "rankedCount": (
                canonical_ranking.get("rankedCandidateCount")
                if canonical_ranking else _value(
                    ranking, "rankedCandidateCount",
                    len(live_data.get("rankedCandidates") or []),
                )
            ),
            "evaluatedAt": (
                canonical_ranking.get("evaluatedAt")
                if canonical_ranking else _value(
                    timestamps, "rankingEvaluatedAt",
                    live_data.get("rankingEvaluatedAt"),
                )
            ),
        },
        "topCandidate": {
            "symbol": (
                top.get("symbol") or canonical_top_symbol
                or live_data.get("topCandidate")
            ),
            "score": top.get("score") or live_data.get("topScore"),
            "rank": top.get("rank"),
            "spreadScore": features.get("spreadScore"),
            "liquidityScore": features.get("liquidityScore"),
            "activityScore": features.get("activityScore"),
        },
        "executionEligibility": execution_eligibility,
        "evaluationScope": evaluation_scope,
        "capitalEligibility": {
            "status": capital_eligible,
            "availableCapital": capital.get("availableCapital"),
            "riskBudget": capital.get("riskBudget"),
            "remainingExposure": capital.get("remainingExposure"),
            "remainingPositionCapacity": capital.get("remainingPositionCapacity"),
            "mmRegime": capital.get("mmRegime"),
            "evaluatedAt": capital.get("evaluatedAt"),
            "observedAt": capital.get("observedAt"),
            "sourceUpdatedAt": capital.get("sourceUpdatedAt"),
            "freshnessBasis": capital.get("freshnessBasis"),
            "capitalAuthority": capital.get("capitalAuthority"),
            "capitalSource": capital.get("capitalSource"),
            "inputAuthority": capital.get("inputAuthority"),
            "authorityFresh": capital.get("authorityFresh"),
        },
        "switch": {
            "state": switch.get("state") or "IDLE",
            "transactionId": switch.get("switchTransactionId"),
            "previousSymbol": switch.get("previousSymbol"),
            "proposedSymbol": switch.get("proposedSymbol"),
            "committedSymbol": switch.get("committedSymbol"),
            "entryPaused": switch.get("entryPaused"),
            "reasonCodes": deepcopy(switch.get("reasonCodes") or []),
        },
        "reasons": reasons,
        "freshness": {
            "universe": "FRESH" if live_data.get("universeEvaluatedAt")
            else "FRESH" if universe.get("universeFresh") is True
            else "STALE" if universe.get("universeFresh") is False else "UNKNOWN",
            "scanner": "FRESH" if scanner_status != "UNAVAILABLE"
            and (timestamps.get("scannerEvaluatedAt") or live_data.get("timestamp"))
            else "UNKNOWN",
            "ranking": "FRESH" if ranking_status != "UNAVAILABLE"
            and (timestamps.get("rankingEvaluatedAt")
                 or live_data.get("rankingEvaluatedAt")) else "UNKNOWN",
            "mm": "FRESH" if capital.get("authorityFresh") is True
            else "STALE" if capital.get("authorityFresh") is False else "UNKNOWN",
        },
        "readOnly": True,
    }
