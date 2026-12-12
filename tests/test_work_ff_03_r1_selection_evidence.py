"""Work FF-03-R1 — selection evidence contract tests (R1-04, R1-06, R1-08, R1-09).

Offline only: no exchange, MCP, credential, order or network call is performed.
Every assertion below is about *evidence*, never about execution permission.
"""

from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from backend.accounts.models import (
    ACCOUNT_IDENTITY_SCHEMA_VERSION,
    AccountId,
    AccountIdentity,
    AccountLifecycleState,
    AccountType,
    ExecutionMode,
    ExecutionVenue,
    PropPhase,
    PropProgram,
)
from backend.auto_market_selection.nearby_candidates import (
    SIMILARITY_MANDATORY_FEATURES,
    SIMILARITY_OPTIONAL_FEATURES,
    SimilarityStatus,
    build_candidate_comparison,
)
from backend.auto_market_selection.provider_contract import (
    IDENTITY_SOURCE_PAPER_RUNTIME,
    CapabilityStatus,
    IDENTITY_SOURCE_REGISTRY,
    IDENTITY_SOURCE_RUNTIME_ACCOUNT,
    ProviderRegistry,
    ProviderResolutionStatus,
    SelectionAccountContext,
    account_context_from_identity,
    build_paper_account_context,
    build_runtime_account_context,
    default_provider_registry,
    resolve_selection_account_context,
)
from backend.auto_market_selection.selection_explanation import (
    ExplanationSubject,
    build_selection_explanation,
)

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
D = Decimal


def kucoin_identity():
    return AccountIdentity(
        schema_version=ACCOUNT_IDENTITY_SCHEMA_VERSION,
        account_id=AccountId.new(),
        account_type=AccountType.NORMAL,
        execution_mode=ExecutionMode.LIVE,
        execution_venue=ExecutionVenue.KUCOIN_FUTURES,
        lifecycle_state=AccountLifecycleState.REGISTERED,
        revision=1,
        created_at=NOW,
        updated_at=NOW,
    )


def hyro_identity():
    return AccountIdentity(
        schema_version=ACCOUNT_IDENTITY_SCHEMA_VERSION,
        account_id=AccountId.new(),
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.BYBIT_DEMO,
        lifecycle_state=AccountLifecycleState.REGISTERED,
        revision=1,
        created_at=NOW,
        updated_at=NOW,
        prop_program=PropProgram.HYROTRADER,
        prop_phase=PropPhase.CHALLENGE,
    )


# ---------------------------------------------------------------------------
# R1-04 — NORMAL PAPER account identity resolves without a registry record
# ---------------------------------------------------------------------------

def test_paper_account_context_resolves_without_registry_identity():
    # Verification is derived from the Money Management capital authority.
    context = build_paper_account_context(capital_source="PAPER_ACCOUNT")

    assert context.resolved is True
    assert context.identity_source == IDENTITY_SOURCE_PAPER_RUNTIME
    assert context.identity_verified is True
    # No account id is invented for the internal PAPER account.
    assert context.account_id is None
    assert context.provider_id == "KUCOIN_FUTURES"
    assert context.execution_venue == "INTERNAL_PAPER"
    assert context.execution_mode == "PAPER"

    resolution = resolve_selection_account_context(context, default_provider_registry())
    assert resolution.status is ProviderResolutionStatus.RESOLVED
    assert resolution.reason_codes == ()
    # Resolution never grants order authority, on any path.
    assert context.to_dict()["orderAuthority"] is False
    assert context.to_dict()["executionAuthority"] == "DISABLED"


def test_paper_identity_is_unverified_without_capital_authority_evidence():
    """A constant `true` would be a claim; the flag must follow the evidence."""

    context = build_paper_account_context()
    assert context.resolved is True
    assert context.identity_verified is False
    assert context.reason_codes == ("PAPER_CAPITAL_AUTHORITY_UNVERIFIED",)

    verified = build_paper_account_context(capital_source="PAPER_ACCOUNT")
    assert verified.identity_verified is True
    assert verified.reason_codes == ()


def test_paper_context_key_is_a_fingerprint_not_an_account_id():
    context = build_paper_account_context()
    assert len(context.context_key) == 64
    assert context.account_id is None
    assert context.context_key not in str(context.account_id)

    # Deterministic for the same scope, different for a different scope.
    assert build_paper_account_context().context_key == context.context_key
    assert (
        build_paper_account_context(provider_id="OTHER_PROVIDER").context_key
        != context.context_key
    )


def test_registered_identity_context_carries_the_registry_identity():
    identity = kucoin_identity()
    context = account_context_from_identity(identity)

    assert context.identity_source == IDENTITY_SOURCE_REGISTRY
    assert context.account_id == identity.account_id.value
    assert context.context_key != ""
    resolution = resolve_selection_account_context(context)
    assert resolution.status is ProviderResolutionStatus.RESOLVED


def test_runtime_context_is_labelled_as_runtime_not_registry():
    context = build_runtime_account_context()
    assert context.identity_source == IDENTITY_SOURCE_RUNTIME_ACCOUNT
    assert context.account_id is None
    assert context.resolved is True
    # R1-04/R1-12: an unobserved runtime authority is a genuine fail-closed
    # state.  The provider is still named, but eligibility may not be claimed.
    unverified = resolve_selection_account_context(context)
    assert unverified.status is ProviderResolutionStatus.ACCOUNT_IDENTITY_UNVERIFIED
    assert unverified.provider_id == context.provider_id
    assert "RUNTIME_ACCOUNT_AUTHORITY_UNVERIFIED" in unverified.reason_codes
    assert "ACCOUNT_IDENTITY_UNVERIFIED" in unverified.reason_codes
    # An observed authority resolves the same runtime scope.
    verified = resolve_selection_account_context(
        build_runtime_account_context(account_authority_observed=True)
    )
    assert verified.status is ProviderResolutionStatus.RESOLVED
    assert verified.reason_codes == ()


def test_unresolved_account_context_fails_closed():
    resolution = resolve_selection_account_context(None)
    assert resolution.status is ProviderResolutionStatus.ACCOUNT_CONTEXT_UNAVAILABLE
    assert resolution.reason_codes == ("ACCOUNT_CONTEXT_UNAVAILABLE",)
    assert resolution.registration is None


def test_prop_context_without_prop_capability_registration_fails_closed():
    identity = hyro_identity()
    context = account_context_from_identity(identity)
    # A registry that knows the provider id but not its PROP contract.
    registry = ProviderRegistry()
    resolution = resolve_selection_account_context(context, registry)
    assert resolution.status is ProviderResolutionStatus.UNREGISTERED
    assert resolution.reason_codes == ("PROVIDER_NOT_REGISTERED",)


def test_selection_account_context_rejects_unknown_identity_source():
    with pytest.raises(ValueError):
        SelectionAccountContext(
            account_type=AccountType.NORMAL,
            execution_mode="PAPER",
            execution_venue="INTERNAL_PAPER",
            provider_id="KUCOIN_FUTURES",
            stage="NORMAL",
            identity_source="MADE_UP",
            identity_verified=True,
            context_key="x" * 64,
        )


# ---------------------------------------------------------------------------
# R1-06 — deterministic Japanese explanation from real evidence
# ---------------------------------------------------------------------------

def selection_document(**changes):
    base = {
        "status": "SELECTED",
        "provider": "KUCOIN_FUTURES",
        "stage": "NORMAL",
        "selectedSymbol": "BTCUSDT",
        "selectedRank": 1,
        "fallbackApplied": False,
        "universeRevision": "rev-1",
        "accountId": "acc-context",
        "evaluatedAt": "2026-12-12T10:00:00+00:00",
        "counts": {"universeCount": 3, "evaluatedCount": 3,
                   "executionEligibleCount": 1},
    }
    base.update(changes)
    return base


def ranking_document(**anchor_changes):
    anchor = {
        "symbol": "BTCUSDT",
        "rank": 1,
        "rankingScore": D("0.9184"),
        "rankingFeatures": {
            "spreadScore": D("0.92"),
            "liquidityScore": D("0.95"),
            "activityScore": D("0.88"),
        },
    }
    anchor.update(anchor_changes)
    return {
        "topCandidate": {"symbol": "BTCUSDT"},
        "evaluatedCandidates": [
            anchor,
            {"symbol": "ETHUSDT", "rank": 2, "rankingScore": D("0.8000"),
             "rankingFeatures": {"spreadScore": D("0.80"),
                                 "liquidityScore": D("0.81"),
                                 "activityScore": D("0.79")}},
            {"symbol": "SOLUSDT", "rank": 3, "rankingScore": D("0.7000"),
             "rankingFeatures": {"spreadScore": D("0.70"),
                                 "liquidityScore": D("0.71"),
                                 "activityScore": D("0.69")}},
        ],
        "evaluatedAt": "2026-12-12T10:00:00+00:00",
    }


def test_japanese_summary_is_evidence_derived_and_deterministic():
    explanation = build_selection_explanation(
        selection_document(),
        ranking=ranking_document(),
        selection_mode="MANUAL",
    )
    summary = explanation.summary_ja

    assert summary
    assert summary.endswith("。")
    assert "BTCUSDT" in summary
    # Evidence the explanation is allowed to use.
    assert "1位" in summary
    # Determinism: the same evidence produces the same sentence.
    again = build_selection_explanation(
        selection_document(),
        ranking=ranking_document(),
        selection_mode="MANUAL",
    )
    assert again.summary_ja == summary
    # No English prose leaks into the Japanese sentence.
    assert "is the" not in summary and "candidate at" not in summary


def test_japanese_summary_does_not_invent_a_commit_when_none_exists():
    explanation = build_selection_explanation(
        selection_document(selectedSymbol=None, status="NO_EXECUTABLE_SYMBOL"),
        ranking=ranking_document(),
        selection_mode="MANUAL",
    )
    assert explanation.subject is not ExplanationSubject.ACTIVE_SELECTED_INSTRUMENT
    assert "確定" not in explanation.summary_ja or "選定されていません" in explanation.summary_ja


def test_japanese_summary_names_an_account_blocker_without_blaming_the_market():
    document = selection_document(
        status="UNAVAILABLE",
        selectedSymbol=None,
        blockingReasonCodes=["ACCOUNT_IDENTITY_UNAVAILABLE"],
    )
    explanation = build_selection_explanation(
        document,
        ranking=ranking_document(),
        selection_mode="MANUAL",
    )
    assert "ACCOUNT_IDENTITY_UNAVAILABLE" not in explanation.summary_ja
    assert "口座" in explanation.summary_ja
    # The code stays machine-readable for diagnostics.
    assert "ACCOUNT_IDENTITY_UNAVAILABLE" in explanation.blocking_reason_codes


def test_explanation_serializes_four_decimal_scores_and_japanese_summary():
    explanation = build_selection_explanation(
        selection_document(),
        ranking=ranking_document(),
        selection_mode="MANUAL",
    )
    payload = explanation.to_dict()
    # The nested contract and the compact read model both publish the sentence.
    assert payload["levels"]["summaryJa"] == explanation.summary_ja
    read_model = explanation.to_read_model()
    assert read_model["summaryJa"] == explanation.summary_ja
    assert payload["blockingReasonCodes"] == list(explanation.blocking_reason_codes)
    assert payload["llmRequired"] is False
    assert payload["orderAuthority"] is False
    # Scores are presented with four decimals, not 28.
    rendered = str(payload)
    assert "0.9184" in rendered
    assert "0.91840000000000000001" not in rendered


# ---------------------------------------------------------------------------
# R1-08 — similarity: mandatory vs optional features, explicit gaps
# ---------------------------------------------------------------------------

def comparison_entries(activity=True, spread=True, liquidity=True):
    entries = []
    for index, symbol in enumerate(("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT",
                                    "ADAUSDT", "DOTUSDT")):
        features = {}
        if spread:
            features["spreadScore"] = D(f"0.{9 - index}0")
        if liquidity:
            features["liquidityScore"] = D(f"0.{8 - index}0")
        if activity:
            features["activityScore"] = D(f"0.{7 - index}0")
        entries.append({
            "symbol": symbol,
            "rank": index + 1,
            "rankingScore": D(f"0.{9 - index}000"),
            "rankingFeatures": features,
        })
    return entries


def build_comparison(entries, selected="BTCUSDT"):
    return build_candidate_comparison(
        {"selectedSymbol": selected, "status": "SELECTED"},
        ranking={"evaluatedCandidates": entries,
                 "topCandidate": {"symbol": entries[0]["symbol"]}},
        scanner={"candidates": entries, "rejections": []},
    )


def test_similarity_uses_mandatory_features_when_activity_is_absent():
    comparison = build_comparison(comparison_entries(activity=False))
    similar = comparison.similar_markets

    assert similar.status is SimilarityStatus.AVAILABLE
    assert similar.correlation_available is False
    # The normalized feature set is published, never implied.
    assert tuple(similar.feature_names) == SIMILARITY_MANDATORY_FEATURES
    assert similar.to_dict()["normalization"] == "MIN_MAX_WITHIN_CYCLE_0_1"
    assert "SIMILARITY_ANCHOR_FEATURES_INCOMPLETE" not in similar.reason_codes


def test_similarity_uses_the_optional_feature_when_it_is_present():
    comparison = build_comparison(comparison_entries(activity=True))
    similar = comparison.similar_markets

    assert similar.status is SimilarityStatus.AVAILABLE
    expected = SIMILARITY_MANDATORY_FEATURES + SIMILARITY_OPTIONAL_FEATURES
    assert tuple(similar.feature_names) == expected


def test_similarity_reports_the_exact_missing_mandatory_features():
    comparison = build_comparison(comparison_entries(spread=False))
    similar = comparison.similar_markets

    assert similar.status is SimilarityStatus.UNAVAILABLE
    assert "SIMILARITY_ANCHOR_FEATURES_INCOMPLETE" in similar.reason_codes
    assert similar.missing_features == ("spreadScore",)
    assert similar.observations == 0


def test_similarity_never_fabricates_results_without_an_anchor():
    comparison = build_candidate_comparison(
        {"selectedSymbol": None},
        ranking={"evaluatedCandidates": comparison_entries()},
        scanner={"candidates": comparison_entries(), "rejections": []},
    )
    similar = comparison.similar_markets
    assert similar.status is SimilarityStatus.UNAVAILABLE
    assert similar.observations == 0
    assert "NO_SELECTION_ANCHOR" in similar.reason_codes


def test_similar_markets_are_not_described_as_price_correlation():
    similar = build_comparison(comparison_entries()).similar_markets
    payload = similar.to_dict()
    assert payload["correlationAvailable"] is False
    # The absence of return correlation is stated, never implied by silence.
    assert "RETURN_CORRELATION_UNAVAILABLE" in similar.reason_codes
    assert payload["method"] == "RANKING_FEATURE_VECTOR_V1"
    assert payload["evidenceScope"] == "SINGLE_CYCLE"


# ---------------------------------------------------------------------------
# R1-09 — presentation formatting is 4dp and never changes the value
# ---------------------------------------------------------------------------

def test_score_formatting_keeps_four_decimals_without_touching_precision():
    from backend.auto_market_selection.selection_explanation import _format_score

    # 28-digit engine precision is presented at four decimals.
    assert _format_score(D("0.9184000000000000000000000001")) == "0.9184"
    assert _format_score(D("0.91845")) == "0.9185"       # half-up
    assert _format_score(None) is None
    # The internal Decimal is untouched.
    assert D("0.9184000000000000000000000001").as_tuple().exponent == -28


# ---------------------------------------------------------------------------
# R1-03 — shared market observations are declared, never assumed
# ---------------------------------------------------------------------------

def test_hyrotrader_declares_kucoin_public_as_a_compatible_observation_venue():
    registration = default_provider_registry().resolve_registration("HYROTRADER")
    assert registration is not None

    # The shared-observation design is explicit: KuCoin public data *may* feed a
    # Hyro instrument once compatibility is verified.
    assert "KUCOIN_FUTURES_PUBLIC" in registration.compatible_market_data_venues
    # ...but it is not Hyro's own venue, and verification is still required.
    assert "KUCOIN_FUTURES_PUBLIC" not in registration.market_data_venues
    assert registration.instrument_compatibility_verification_required is True
    # A declared compatible venue never grants execution or order authority.
    assert registration.execution_authority is False
    assert registration.prop_rule_capability is CapabilityStatus.AVAILABLE


def test_unverified_hyro_observation_capability_fails_closed():
    registration = default_provider_registry().resolve_registration("HYROTRADER")
    # The official universe is unverified in this deployment, so the provider's
    # own observation/universe/metadata capabilities stay unknown and the
    # pipeline must not borrow another venue's proof of tradability.
    assert registration.observation_capability is CapabilityStatus.UNKNOWN
    assert registration.instrument_universe_capability is CapabilityStatus.UNKNOWN
    assert registration.instrument_metadata_capability is CapabilityStatus.UNKNOWN


def test_similarity_reports_an_empty_result_as_a_threshold_fact_not_a_blank_list():
    """Live production shape: 346 comparable observations, zero within 0.25.

    The result is complete evidence, not missing evidence, so the reason must
    name the threshold instead of reusing the unrelated correlation code.
    """

    entries = [{
        "symbol": "BTCUSDT",
        "rank": 1,
        "rankingScore": D("0.9"),
        "rankingFeatures": {"spreadScore": D("1"), "liquidityScore": D("1")},
    }]
    for index, symbol in enumerate(("ETHUSDT", "SOLUSDT", "XRPUSDT", "ADAUSDT", "DOTUSDT")):
        entries.append({
            "symbol": symbol,
            "rank": index + 2,
            "rankingScore": D("0.5"),
            "rankingFeatures": {"spreadScore": D("0"), "liquidityScore": D("0")},
        })
    similar = build_comparison(entries).similar_markets

    assert similar.status is SimilarityStatus.AVAILABLE
    assert similar.items == ()
    assert similar.matched_count == 0
    assert similar.maximum_distance == D("0.25")
    assert similar.observations == 5
    assert "NO_SIMILAR_MARKET_WITHIN_THRESHOLD" in similar.reason_codes
    payload = similar.to_dict()
    assert payload["maximumDistance"] == "0.25"
    assert payload["matchedCount"] == 0


def test_similarity_counts_the_matches_it_returns():
    similar = build_comparison(comparison_entries()).similar_markets

    assert similar.status is SimilarityStatus.AVAILABLE
    assert similar.matched_count == len(similar.items) > 0
    assert "NO_SIMILAR_MARKET_WITHIN_THRESHOLD" not in similar.reason_codes
    assert similar.to_dict()["maximumDistance"] == "0.25"


def test_runtime_selection_context_reads_the_capital_authority():
    """R1-04/R1-12 regression: the venue context must not read absent keys.

    ``LiveReadOnlyObservation.to_dict`` carries no capital fields, so deriving
    ``account_authority_observed`` from that projection made a live runtime
    permanently unverified.  The authority object is the evidence source: fresh
    authority resolves, stale authority fails closed with both evidence codes.
    """

    from types import SimpleNamespace

    from backend.bot_manager.bot_manager import BotManager

    manager = BotManager.__new__(BotManager)
    live = SimpleNamespace(to_dict=lambda: {
        "universeCount": 356,
        "tickerEvaluatedAt": "2026-12-12T11:52:59Z",
    })

    fresh = manager._ff03_venue_selection_context(
        live=live,
        capital=SimpleNamespace(authority_fresh=True, capital_source="LIVE_ACCOUNT"),
        paper_mode=False,
    )
    assert fresh["status"] == "AVAILABLE"
    assert fresh["reasonCodes"] == []
    assert fresh["accountContext"]["identityVerified"] is True

    stale = manager._ff03_venue_selection_context(
        live=live,
        capital=SimpleNamespace(authority_fresh=False, capital_source="LIVE_ACCOUNT"),
        paper_mode=False,
    )
    assert stale["status"] == "UNAVAILABLE"
    assert "RUNTIME_ACCOUNT_AUTHORITY_UNVERIFIED" in stale["reasonCodes"]
    assert "ACCOUNT_IDENTITY_UNVERIFIED" in stale["reasonCodes"]
    # R1-12: the fail-closed state is published as evidence, not just as a status
    # string, so the card can name the blocker and cannot claim a universe or
    # market data it never observed.
    assert stale["providerResolution"]["status"] == "ACCOUNT_IDENTITY_UNVERIFIED"
    assert stale["providerResolution"]["identityVerified"] is False
    assert stale["universeStatus"] == "UNKNOWN"
    assert stale["marketDataStatus"] == "UNKNOWN"

    # PAPER keeps its authoritative capital-contract verification.
    paper = manager._ff03_venue_selection_context(
        live=live,
        capital=SimpleNamespace(authority_fresh=True, capital_source="PAPER_ACCOUNT"),
        paper_mode=True,
    )
    assert paper["status"] == "AVAILABLE"
    assert paper["identitySource"] == "PAPER_RUNTIME_CONTEXT"
    assert paper["accountContext"]["identityVerified"] is True

    # A PAPER account without the capital contract fails closed with its own
    # code: a missing authority is never reported as a verified PAPER account.
    unbacked = manager._ff03_venue_selection_context(
        live=live,
        capital=SimpleNamespace(authority_fresh=False, capital_source=None),
        paper_mode=True,
    )
    assert unbacked["status"] == "UNAVAILABLE"
    assert "PAPER_CAPITAL_AUTHORITY_UNVERIFIED" in unbacked["reasonCodes"]
    assert unbacked["accountContext"]["identityVerified"] is False
