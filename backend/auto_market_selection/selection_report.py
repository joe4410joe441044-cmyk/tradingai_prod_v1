"""Work FF-03 selection report: one read-only, evidence-backed projection.

The report binds together everything a Market Selection consumer needs without
creating a second selection engine:

    provider capability resolution
      -> provider-aware selection (existing FF-02 pipeline)
      -> deterministic explanation (FF-03)
      -> nearby candidate comparison (FF-03)
      -> bounded selection history (FF-03)

``ProviderSelectionReport.to_read_model()`` is a superset of the FF-02
``ProviderSelectionResult.to_read_model()`` projection, so existing consumers
keep working unchanged.

Nothing in this module mutates the active instrument, the account, the trading
mode or the BOT, and ``orderAuthority`` is always ``False``.
"""

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Mapping, Optional, Tuple

from .candidate_ranking import CandidateRankingEngine
from .market_data_resolution import (
    MarketDataResolutionStatus,
    MarketDataSourceRegistry,
    default_market_data_registry,
)
from .market_scanner import MarketScanner
from .nearby_candidates import (
    DEFAULT_NEIGHBOUR_LIMIT,
    CandidateComparison,
    build_candidate_comparison,
)
from .provider_contract import (
    ProviderRegistry,
    ProviderResolution,
    default_provider_registry,
    resolve_provider_registration,
)
from .provider_selection import (
    ProviderSelectionInput,
    ProviderSelectionResult,
    select_provider_market,
)
from .provider_universe import ProviderUniverseSnapshot
from .selection_explanation import (
    ExplanationSubject,
    SelectionExplanation,
    build_selection_explanation,
)
from .selection_history import SelectionHistoryEvent, SelectionHistoryStore


SELECTION_REPORT_CONTRACT_VERSION = "work-ff-03-selection-report/v1"


def _encoded(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, tuple):
        return [_encoded(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): _encoded(item) for key, item in value.items()}
    if hasattr(value, "to_dict"):
        return value.to_dict()
    return value


@dataclass(frozen=True)
class ProviderSelectionReport:
    """Complete FF-03 selection evidence for one evaluation."""

    selection: ProviderSelectionResult
    provider_resolution: ProviderResolution
    market_data_status: str
    market_data_venue: Optional[str]
    market_data_reason_codes: Tuple[str, ...]
    universe: Mapping[str, object]
    explanation: SelectionExplanation
    comparison: CandidateComparison
    selection_mode: str
    history: Optional[Mapping[str, object]] = None
    history_event: Optional[SelectionHistoryEvent] = None
    contract_version: str = SELECTION_REPORT_CONTRACT_VERSION

    @property
    def order_authority(self) -> bool:
        return False

    def to_read_model(self) -> dict:
        base = dict(self.selection.to_read_model())
        base.update({
            "contractVersion": self.contract_version,
            "providerResolution": self.provider_resolution.to_dict(),
            "providerRegistration": (
                self.provider_resolution.registration.to_dict()
                if self.provider_resolution.registration else None
            ),
            "marketData": {
                "status": self.market_data_status,
                "venue": self.market_data_venue,
                "reasonCodes": list(self.market_data_reason_codes),
            },
            "universe": dict(self.universe),
            "explanation": self.explanation.to_read_model(),
            "candidateComparison": self.comparison.to_read_model(),
            "selectionHistory": dict(self.history) if self.history else None,
            "selectionMode": self.selection_mode,
            "executionAuthority": "DISABLED",
            "orderAuthority": False,
            "readOnly": True,
        })
        return base

    def to_dict(self) -> dict:
        payload = self.to_read_model()
        payload["explanation"] = self.explanation.to_dict()
        payload["candidateComparison"] = self.comparison.to_dict()
        if self.history_event is not None:
            payload["historyEvent"] = self.history_event.to_dict()
        return payload


class SelectionReportBuilder:
    """Shared builder holding the provider/market-data/history registries."""

    def __init__(
        self,
        *,
        provider_registry: Optional[ProviderRegistry] = None,
        market_data_registry: Optional[MarketDataSourceRegistry] = None,
        history_store: Optional[SelectionHistoryStore] = None,
        scanner: Optional[MarketScanner] = None,
        ranking_engine: Optional[CandidateRankingEngine] = None,
    ) -> None:
        self.provider_registry = provider_registry or default_provider_registry()
        self.market_data_registry = market_data_registry or default_market_data_registry()
        self.history_store = history_store or SelectionHistoryStore()
        self.scanner = scanner or MarketScanner()
        self.ranking_engine = ranking_engine or CandidateRankingEngine()

    # -- construction ----------------------------------------------------
    def bind(self, request: ProviderSelectionInput) -> ProviderSelectionInput:
        """Return the request with FF-03 registries attached (idempotent)."""

        return replace(
            request,
            provider_registry=request.provider_registry or self.provider_registry,
            market_data_registry=request.market_data_registry or self.market_data_registry,
            enforce_provider_capabilities=True,
        )

    def build(
        self,
        request: ProviderSelectionInput,
        *,
        ranking=None,
        scanner=None,
        capital=None,
        prop_evaluation=None,
        selection_mode: str = "MANUAL",
        active_symbol: Optional[str] = None,
        previous_symbol: Optional[str] = None,
        comparison_limit: int = DEFAULT_NEIGHBOUR_LIMIT,
        record_history: bool = True,
        allow_history_change: bool = True,
        configuration_revision: Optional[str] = None,
        subject: Optional[ExplanationSubject] = None,
        micro_edge_available: Optional[bool] = None,
    ) -> ProviderSelectionReport:
        request = self.bind(request)
        evidence = {}
        result = select_provider_market(request, evidence_out=evidence)
        ranking = ranking if ranking is not None else evidence.get("ranking")
        scanner = scanner if scanner is not None else evidence.get("scanner")
        registration = evidence.get("registration")
        market_data_by_symbol = evidence.get("market_data") or {}

        resolution = resolve_provider_registration(
            request.context.account_identity, self.provider_registry
        )
        if registration is None:
            registration = resolution.registration

        summary_symbol = result.selected_symbol
        if summary_symbol is None:
            ranked = list(result.ranked_symbols)
            summary_symbol = ranked[0] if ranked else None
        # Only the summary symbol's own resolution may be reported.  Borrowing
        # another instrument's document would describe a different instrument.
        summary_resolution = market_data_by_symbol.get(summary_symbol) if summary_symbol else None
        market_data_status = (
            summary_resolution.status.value
            if summary_resolution is not None
            else MarketDataResolutionStatus.UNKNOWN.value
        )

        explanation = build_selection_explanation(
            result,
            ranking=ranking,
            scanner=scanner,
            capital=capital if capital is not None else request.capital,
            prop_evaluation=(
                prop_evaluation if prop_evaluation is not None else request.prop_evaluation
            ),
            selection_mode=selection_mode,
            active_symbol=active_symbol,
            previous_symbol=previous_symbol,
            subject=subject,
            micro_edge_available=micro_edge_available,
        )
        comparison = build_candidate_comparison(
            result, ranking=ranking, scanner=scanner, limit=comparison_limit,
            # R1-05: only the configured active instrument is committed.
            committed_symbol=(str(active_symbol).upper() if active_symbol else None),
        )

        history_event = None
        history = None
        if record_history:
            history_event = self.history_store.record(
                result,
                previous_symbol=previous_symbol,
                selection_mode=selection_mode,
                configuration_revision=configuration_revision,
                ranking=ranking,
                scanner_cycle_id=getattr(scanner, "scanner_cycle_id", None),
                ranking_cycle_id=getattr(ranking, "ranking_cycle_id", None),
                allow_change=allow_history_change,
            )
            history = self.history_store.to_read_model(
                request.context.account_id, limit=10
            )

        return ProviderSelectionReport(
            selection=result,
            provider_resolution=resolution,
            market_data_status=market_data_status,
            market_data_venue=(
                summary_resolution.venue_id if summary_resolution is not None else None
            ),
            market_data_reason_codes=(
                tuple(summary_resolution.reason_codes) if summary_resolution is not None else ()
            ),
            universe=self._universe_summary(request.universe, registration),
            explanation=explanation,
            comparison=comparison,
            selection_mode=str(selection_mode).upper(),
            history=history,
            history_event=history_event,
        )

    @staticmethod
    def _universe_summary(universe: ProviderUniverseSnapshot, registration) -> dict:
        summary = universe.summary()
        if registration is not None:
            summary["supportedAssetClasses"] = [
                item.value for item in registration.supported_asset_classes
            ]
            summary["providerDisplayName"] = registration.display_name
            unsupported = [
                item.symbol for item in universe.instruments
                if item.has_declared_asset_class
                and not registration.supports_asset_class(item.asset_class)
            ]
            summary["unsupportedAssetClassSymbols"] = unsupported[:50]
            summary["unsupportedAssetClassCount"] = len(unsupported)
        else:
            summary.setdefault("supportedAssetClasses", [])
            summary.setdefault("providerDisplayName", None)
            summary.setdefault("unsupportedAssetClassSymbols", [])
            summary.setdefault("unsupportedAssetClassCount", None)
        return summary

    # -- reads -----------------------------------------------------------
    def history_for(self, account_id: object, *, limit: int = 10) -> dict:
        return self.history_store.to_read_model(account_id, limit=limit)

    def provider_matrix(self) -> dict:
        return self.provider_registry.to_dict()

    def market_data_matrix(self) -> dict:
        return self.market_data_registry.to_dict()


__all__ = [
    "SELECTION_REPORT_CONTRACT_VERSION",
    "ProviderSelectionReport",
    "SelectionReportBuilder",
]
