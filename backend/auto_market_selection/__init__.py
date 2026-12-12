"""Deterministic AUTO MARKET SELECTION contracts."""

from .market_scanner import (
    MarketScanner,
    ScannerCandidate,
    ScannerCycleResult,
    ScannerInput,
    ScannerRejectionReason,
    ScannerStatus,
    TickerSnapshot,
)
from .candidate_ranking import (
    CandidateRankingEngine, MarketScoreComparison, RANKING_CONTRACT_VERSION,
    EffectiveWeights,
    RankingCandidate,
    RankingCycleResult,
    RankingFeatures,
    RankingReason,
    RankingStatus,
)
from .execution_selection import (
    EXECUTION_SELECTION_CONTRACT_VERSION, ExecutionSelectionResult,
    ExecutionSelectionStatus, execution_selection_identity,
    select_execution_candidate,
)
from .provider_universe import (
    HYRO_EXECUTION_VENUES, HYRO_PROVIDER, KUCOIN_MARKET_DATA_VENUES,
    PROVIDER_UNIVERSE_SCHEMA_VERSION, ProviderInstrument,
    ProviderInstrumentReason, ProviderUniverseSnapshot, QuantityUnit,
    UniverseCompleteness, account_stage, normalize_provider_symbol,
    provider_identity,
)
from .provider_selection import (
    PROVIDER_SELECTION_CONTRACT_VERSION, MarketDataCompatibility,
    MarketDataCompatibilityStatus, ProviderSelectionContext,
    ProviderSelectionInput, ProviderSelectionRegistry, ProviderSelectionResult,
    ProviderSelectionStatus, build_market_data_compatibility,
    select_provider_market, selection_is_current,
)
from .selection_audit import (
    SELECTION_AUDIT_EVENT_TYPE, CandidateAuditEntry,
    RejectedCandidateAuditEntry, SelectionAuditEvent,
    build_selection_audit_event,
)
from .provider_contract import (
    PROVIDER_CONTRACT_VERSION, KUCOIN_FUTURES_PROVIDER,
    CapabilityStatus, ProviderCapability, ProviderRegistration,
    ProviderRegistrationError, ProviderRegistry, ProviderResolution,
    ProviderResolutionStatus, default_provider_registry,
    provider_capability_matrix, resolve_provider_registration,
)
from .market_data_resolution import (
    MARKET_DATA_CONTRACT_VERSION, HYRO_NATIVE_OBSERVATION_VENUE,
    KUCOIN_FUTURES_PUBLIC_VENUE, MarketDataReason, MarketDataResolution,
    MarketDataResolutionStatus, MarketDataSourceRegistration,
    MarketDataSourceRegistry, default_market_data_registry,
    verify_instrument_market_data,
)
from .selection_explanation import (
    EXPLANATION_CONTRACT_VERSION, EvaluationStage, ExplanationComponent,
    ExplanationSubject, SelectionExplanation, StageOutcome, StageOutcomeEntry,
    build_selection_explanation,
)
from .nearby_candidates import (
    CANDIDATE_COMPARISON_CONTRACT_VERSION, DEFAULT_NEIGHBOUR_LIMIT,
    MAXIMUM_NEIGHBOUR_LIMIT, CandidateComparison, CandidateComparisonRow,
    CandidateSelectionStatus, SimilarMarket, SimilarMarkets, SimilarityStatus,
    build_candidate_comparison,
)
from .selection_history import (
    SELECTION_HISTORY_CONTRACT_VERSION, SelectionEventKind,
    SelectionHistoryEvent, SelectionHistoryStore, evidence_contract,
)
from .selection_report import (
    SELECTION_REPORT_CONTRACT_VERSION, ProviderSelectionReport,
    SelectionReportBuilder,
)
from .selection_proposal import (
    PendingOrderState, PositionState, ProposalStatus, SelectionMode,
    SelectionProposal, SelectionProposalReason, build_selection_proposal,
    snapshot_active_symbol_authority,
)
from .safe_switch import (
    InitialSymbolCommit, SafeSymbolSwitch, SnapshotNotReady, SwitchReason,
    SwitchResult, SwitchState,
)
from .bot_manager_switch_runtime import (
    BotManagerSwitchRuntime, InitialBotManagerCommitRuntime, PreparedFeed,
)
from .dashboard_status import build_auto_market_selection_status
from .recorder_integration import (
    AMS_RANKING, AMS_RECORDER_PAYLOAD_VERSION, AMS_SCAN, AMS_SELECTION_AUDIT,
    AMS_SELECTION_PROPOSAL, AMS_SYMBOL_SWITCH, AMSRecorderIntegration,
    RecorderWriteResult, ranking_event, scanner_event, selection_audit_event,
    selection_proposal_event, symbol_switch_event,
)
from .auto_selection_runtime import (
    AutoMarketSelectionRuntime, AutoSelectionCycleResult,
    AutoSelectionCycleStatus, AutoSelectionRuntimeMode,
)
from .paper_e2e import (
    PaperAutoSelectionE2E, PaperAutoSelectionE2EResult,
    PaperAutoSelectionE2EStatus,
)
from .lifecycle import AutoSelectionLifecycleState, PaperAutoSelectionLifecycle
from .long_run_validation import (
    LongRunCycleRecord, LongRunPaperValidationHarness, LongRunValidationResult,
)
from .live_read_only import LiveReadOnlyObservation, LiveReadOnlyValidation
from .live_calibration import (
    CalibrationObservation, LiveCalibrationCampaign, analyze_calibration,
    distribution, simulate_hypothetical_switches, simulate_anti_flapping,
    simulate_anti_flapping_grid,
)
from .live_account_authority import (
    ExistingKucoinLiveAccountAuthority, LiveAccountAuthoritySnapshot,
)
from .live_auto_calibration import (
    LiveAutoActivationApproval, LiveAutoSelectionCalibration,
    LiveSwitchEligibility, LiveSwitchEligibilityTracker, LiveSwitchObservation,
)
from .live_auto_runtime import (
    LiveActivationBoundaryResult,
    LiveActivationProposal,
    LiveAutoRuntimeObservation,
    LiveAutoRuntimeState,
    LiveAutoSelectionRuntime,
    ValidationOnlySafeSwitchAdapter,
)
from .live_safe_switch import (
    LimitedLiveSafeSwitchAdapter, LiveSymbolSwitchPermission,
)
from .micro_edge_suitability import (
    MicroEdgeSuitabilityContract,
    MicroEdgeSuitabilityEvidence,
    MicroEdgeSuitabilityReason,
    MicroEdgeSuitabilityStatus,
    evaluate_micro_edge_suitability,
    revalidate_micro_edge_suitability,
)

__all__ = [
    "MarketScanner",
    "ScannerCandidate",
    "ScannerCycleResult",
    "ScannerInput",
    "ScannerRejectionReason",
    "ScannerStatus",
    "TickerSnapshot",
    "CandidateRankingEngine",
    "MarketScoreComparison",
    "RANKING_CONTRACT_VERSION",
    "EffectiveWeights",
    "RankingCandidate",
    "RankingCycleResult",
    "RankingFeatures",
    "RankingReason",
    "RankingStatus",
    "ExecutionSelectionResult",
    "ExecutionSelectionStatus",
    "EXECUTION_SELECTION_CONTRACT_VERSION",
    "select_execution_candidate",
    "execution_selection_identity",
    "PROVIDER_UNIVERSE_SCHEMA_VERSION",
    "HYRO_PROVIDER",
    "HYRO_EXECUTION_VENUES",
    "KUCOIN_MARKET_DATA_VENUES",
    "ProviderInstrument",
    "ProviderInstrumentReason",
    "ProviderUniverseSnapshot",
    "QuantityUnit",
    "UniverseCompleteness",
    "account_stage",
    "normalize_provider_symbol",
    "provider_identity",
    "PROVIDER_SELECTION_CONTRACT_VERSION",
    "MarketDataCompatibility",
    "MarketDataCompatibilityStatus",
    "ProviderSelectionContext",
    "ProviderSelectionInput",
    "ProviderSelectionRegistry",
    "ProviderSelectionResult",
    "ProviderSelectionStatus",
    "build_market_data_compatibility",
    "select_provider_market",
    "selection_is_current",
    "PROVIDER_CONTRACT_VERSION",
    "KUCOIN_FUTURES_PROVIDER",
    "CapabilityStatus",
    "ProviderCapability",
    "ProviderRegistration",
    "ProviderRegistrationError",
    "ProviderRegistry",
    "ProviderResolution",
    "ProviderResolutionStatus",
    "default_provider_registry",
    "provider_capability_matrix",
    "resolve_provider_registration",
    "MARKET_DATA_CONTRACT_VERSION",
    "KUCOIN_FUTURES_PUBLIC_VENUE",
    "HYRO_NATIVE_OBSERVATION_VENUE",
    "MarketDataReason",
    "MarketDataResolution",
    "MarketDataResolutionStatus",
    "MarketDataSourceRegistration",
    "MarketDataSourceRegistry",
    "default_market_data_registry",
    "verify_instrument_market_data",
    "EXPLANATION_CONTRACT_VERSION",
    "EvaluationStage",
    "ExplanationComponent",
    "ExplanationSubject",
    "SelectionExplanation",
    "StageOutcome",
    "StageOutcomeEntry",
    "build_selection_explanation",
    "CANDIDATE_COMPARISON_CONTRACT_VERSION",
    "DEFAULT_NEIGHBOUR_LIMIT",
    "MAXIMUM_NEIGHBOUR_LIMIT",
    "CandidateComparison",
    "CandidateComparisonRow",
    "CandidateSelectionStatus",
    "SimilarMarket",
    "SimilarMarkets",
    "SimilarityStatus",
    "build_candidate_comparison",
    "SELECTION_HISTORY_CONTRACT_VERSION",
    "SelectionEventKind",
    "SelectionHistoryEvent",
    "SelectionHistoryStore",
    "evidence_contract",
    "SELECTION_REPORT_CONTRACT_VERSION",
    "ProviderSelectionReport",
    "SelectionReportBuilder",
    "SELECTION_AUDIT_EVENT_TYPE",
    "CandidateAuditEntry",
    "RejectedCandidateAuditEntry",
    "SelectionAuditEvent",
    "build_selection_audit_event",
    "PendingOrderState",
    "PositionState",
    "ProposalStatus",
    "SelectionMode",
    "SelectionProposal",
    "SelectionProposalReason",
    "build_selection_proposal",
    "snapshot_active_symbol_authority",
    "SafeSymbolSwitch",
    "InitialSymbolCommit",
    "SwitchReason",
    "SwitchResult",
    "SwitchState",
    "SnapshotNotReady",
    "BotManagerSwitchRuntime",
    "InitialBotManagerCommitRuntime",
    "PreparedFeed",
    "build_auto_market_selection_status",
    "AMS_SCAN", "AMS_RANKING", "AMS_SELECTION_AUDIT",
    "AMS_SELECTION_PROPOSAL", "AMS_SYMBOL_SWITCH",
    "AMS_RECORDER_PAYLOAD_VERSION", "AMSRecorderIntegration",
    "RecorderWriteResult", "scanner_event", "ranking_event",
    "selection_audit_event", "selection_proposal_event", "symbol_switch_event",
    "AutoMarketSelectionRuntime", "AutoSelectionCycleResult",
    "AutoSelectionCycleStatus", "AutoSelectionRuntimeMode",
    "PaperAutoSelectionE2E", "PaperAutoSelectionE2EResult",
    "PaperAutoSelectionE2EStatus",
    "AutoSelectionLifecycleState", "PaperAutoSelectionLifecycle",
    "LongRunCycleRecord", "LongRunPaperValidationHarness",
    "LongRunValidationResult",
    "LiveReadOnlyObservation", "LiveReadOnlyValidation",
    "CalibrationObservation", "LiveCalibrationCampaign",
    "analyze_calibration", "distribution", "simulate_hypothetical_switches",
    "simulate_anti_flapping", "simulate_anti_flapping_grid",
    "ExistingKucoinLiveAccountAuthority", "LiveAccountAuthoritySnapshot",
    "LiveAutoActivationApproval", "LiveAutoSelectionCalibration",
    "LiveSwitchEligibility", "LiveSwitchEligibilityTracker",
    "LiveAutoRuntimeObservation", "LiveAutoRuntimeState",
    "LiveAutoSelectionRuntime", "LiveActivationProposal",
    "LiveActivationBoundaryResult", "ValidationOnlySafeSwitchAdapter",
    "LiveSwitchObservation",
    "LimitedLiveSafeSwitchAdapter", "LiveSymbolSwitchPermission",
    "MicroEdgeSuitabilityContract", "MicroEdgeSuitabilityEvidence",
    "MicroEdgeSuitabilityReason", "MicroEdgeSuitabilityStatus",
    "evaluate_micro_edge_suitability",
    "revalidate_micro_edge_suitability",
]
