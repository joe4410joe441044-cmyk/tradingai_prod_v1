"""Work FF-03 deterministic market selection explanation.

Every explanation is derived from evidence that already exists on the selection
result, the scanner cycle, the ranking cycle and the capital/PROP contracts.
Nothing here invents a score, a weight, a rank or a market condition.

Three levels are produced:

* LEVEL 1 ``summary``    — one operator-readable sentence.
* LEVEL 2 ``structured`` — the evaluated components, eligibility checks and
  rejection reasons for the explanation subject.
* LEVEL 3 ``diagnostics`` — provenance, source identifiers, timestamps and
  missing evidence.

The correct explanation *subject* is carried explicitly.  A rejected candidate
is never explained as if it were the top executable candidate, and a preview
candidate is never presented as an active selected instrument.

No LLM is involved.  AI Advisor analysis remains a separate, non-authoritative
surface.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from enum import Enum
from types import MappingProxyType
from typing import Mapping, Optional, Tuple


EXPLANATION_CONTRACT_VERSION = "work-ff-03-selection-explanation/v1"


class ExplanationSubject(str, Enum):
    ACTIVE_SELECTED_INSTRUMENT = "ACTIVE_SELECTED_INSTRUMENT"
    TOP_CANDIDATE_PREVIEW = "TOP_CANDIDATE_PREVIEW"
    CURRENT_EVALUATED_CANDIDATE = "CURRENT_EVALUATED_CANDIDATE"
    REJECTED_CANDIDATE = "REJECTED_CANDIDATE"
    PREVIOUS_SELECTED_INSTRUMENT = "PREVIOUS_SELECTED_INSTRUMENT"
    MARKET_VIEW_INSTRUMENT = "MARKET_VIEW_INSTRUMENT"
    NO_ACTIVE_SELECTION = "NO_ACTIVE_SELECTION"


class EvaluationStage(str, Enum):
    PROVIDER_RESOLUTION = "PROVIDER_RESOLUTION"
    INSTRUMENT_UNIVERSE = "INSTRUMENT_UNIVERSE"
    MARKET_DATA_COMPATIBILITY = "MARKET_DATA_COMPATIBILITY"
    MARKET_INTELLIGENCE = "MARKET_INTELLIGENCE"
    MARKET_RANKING = "MARKET_RANKING"
    CAPITAL_AND_MM = "CAPITAL_AND_MM"
    PROP_RULES = "PROP_RULES"
    EXECUTION_ELIGIBILITY = "EXECUTION_ELIGIBILITY"
    SELECTION = "SELECTION"
    MICROSTRUCTURE_EDGE = "MICROSTRUCTURE_EDGE"


class StageOutcome(str, Enum):
    PASS = "PASS"
    REJECT = "REJECT"
    UNKNOWN = "UNKNOWN"
    NOT_EVALUATED = "NOT_EVALUATED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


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


def _as_mapping(value: object) -> dict:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "to_dict"):
        return dict(value.to_dict())
    return {}


@dataclass(frozen=True)
class ExplanationComponent:
    """One actually-evaluated selection component."""

    key: str
    label_en: str
    label_ja: str
    value: object
    unit: Optional[str]
    available: bool
    stage: EvaluationStage
    provenance: str
    reason_codes: Tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "label": {"en": self.label_en, "ja": self.label_ja},
            "value": _encoded(self.value),
            "unit": self.unit,
            "available": self.available,
            "stage": self.stage.value,
            "provenance": self.provenance,
            "reasonCodes": list(self.reason_codes),
        }


@dataclass(frozen=True)
class StageOutcomeEntry:
    stage: EvaluationStage
    outcome: StageOutcome
    detail: str
    reason_codes: Tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "stage": self.stage.value,
            "outcome": self.outcome.value,
            "detail": self.detail,
            "reasonCodes": list(self.reason_codes),
        }


@dataclass(frozen=True)
class SelectionExplanation:
    subject: ExplanationSubject
    subject_symbol: Optional[str]
    summary: str
    structured: Mapping[str, object]
    diagnostics: Mapping[str, object]
    components: Tuple[ExplanationComponent, ...]
    stages: Tuple[StageOutcomeEntry, ...]
    reason_codes: Tuple[str, ...]
    evaluation_id: str
    evaluated_at: Optional[str]
    provider: Optional[str]
    account_id: Optional[str]
    stage_label: Optional[str]
    selection_mode: str
    universe_revision: Optional[str]
    summary_ja: str = ""
    blocking_reason_codes: Tuple[str, ...] = ()
    contract_version: str = EXPLANATION_CONTRACT_VERSION
    order_authority: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.subject, ExplanationSubject):
            raise TypeError("ExplanationSubject required")
        object.__setattr__(self, "structured", MappingProxyType(dict(self.structured)))
        object.__setattr__(self, "diagnostics", MappingProxyType(dict(self.diagnostics)))
        object.__setattr__(
            self, "blocking_reason_codes",
            tuple(str(item) for item in (self.blocking_reason_codes or ())),
        )
        object.__setattr__(self, "order_authority", False)

    def to_dict(self) -> dict:
        return {
            "contractVersion": self.contract_version,
            "subject": self.subject.value,
            "subjectSymbol": self.subject_symbol,
            "selectionMode": self.selection_mode,
            "levels": {
                "summary": self.summary,
                "summaryJa": self.summary_ja,
                "structured": _encoded(dict(self.structured)),
                "diagnostics": _encoded(dict(self.diagnostics)),
            },
            "components": [item.to_dict() for item in self.components],
            "stages": [item.to_dict() for item in self.stages],
            "reasonCodes": list(self.reason_codes),
            "blockingReasonCodes": list(self.blocking_reason_codes),
            "provenance": {
                "evaluationId": self.evaluation_id,
                "evaluatedAt": self.evaluated_at,
                "provider": self.provider,
                "accountId": self.account_id,
                "stage": self.stage_label,
                "universeRevision": self.universe_revision,
            },
            "orderAuthority": False,
            "deterministic": True,
            "llmRequired": False,
        }

    def to_read_model(self) -> dict:
        """Compact projection used by the Market Selection card."""

        return {
            "subject": self.subject.value,
            "subjectSymbol": self.subject_symbol,
            "summary": self.summary,
            "summaryJa": self.summary_ja,
            "components": [item.to_dict() for item in self.components],
            "stages": [item.to_dict() for item in self.stages],
            "reasonCodes": list(self.reason_codes),
            "blockingReasonCodes": list(self.blocking_reason_codes),
            "structured": _encoded(dict(self.structured)),
            "diagnostics": _encoded(dict(self.diagnostics)),
            "evaluationId": self.evaluation_id,
            "evaluatedAt": self.evaluated_at,
            "deterministic": True,
            "llmRequired": False,
            "orderAuthority": False,
            "contractVersion": self.contract_version,
        }


def _format_decimal(value: object, places: int = 6) -> Optional[str]:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = Decimal(value)
        except (ArithmeticError, ValueError):
            return None
    elif not isinstance(value, Decimal):
        if isinstance(value, int):
            value = Decimal(value)
        elif isinstance(value, float):
            value = Decimal(str(value))
        else:
            return None
    if not value.is_finite():
        return None
    quantized = format(value, "f")
    if "." in quantized:
        whole, fraction = quantized.split(".", 1)
        fraction = fraction[:places].rstrip("0")
        return f"{whole}.{fraction}" if fraction else whole
    return quantized


def _unique(values) -> Tuple[str, ...]:
    return tuple(dict.fromkeys(str(item) for item in values if item))


def _ranking_cycle_id(ranking) -> Optional[str]:
    if ranking is None:
        return None
    if isinstance(ranking, Mapping):
        return ranking.get("rankingCycleId")
    return getattr(ranking, "ranking_cycle_id", None)


def _ranking_index(ranking) -> dict:
    if ranking is None:
        return {}
    evaluated = getattr(ranking, "evaluated_candidates", None)
    if evaluated is None and isinstance(ranking, Mapping):
        evaluated = ranking.get("evaluatedCandidates")
    index = {}
    for item in evaluated or ():
        if isinstance(item, Mapping):
            symbol = item.get("symbol")
            if symbol:
                index[str(symbol).upper()] = dict(item)
        else:
            symbol = getattr(item, "symbol", None)
            if symbol:
                index[str(symbol).upper()] = _as_mapping(item)
    return index


def _scanner_index(scanner) -> dict:
    if scanner is None:
        return {}
    entries = []
    for name in ("candidates", "rejections"):
        value = getattr(scanner, name, None)
        if value is None and isinstance(scanner, Mapping):
            value = scanner.get(name)
        entries.extend(value or ())
    index = {}
    for item in entries:
        if isinstance(item, Mapping):
            symbol = item.get("symbol")
        else:
            symbol = getattr(item, "symbol", None)
        if symbol:
            index[str(symbol).upper()] = item if not isinstance(item, Mapping) else dict(item)
    return index


def _scanner_value(entry, key: str, default=None):
    if entry is None:
        return default
    if isinstance(entry, Mapping):
        return entry.get(key, default)
    return getattr(entry, key, default)


def _reason_from(entry) -> Tuple[str, ...]:
    if entry is None:
        return ()
    if isinstance(entry, Mapping):
        return _unique(
            list(entry.get("rejectionReasons") or ())
            + list(entry.get("capitalReasonCodes") or ())
            + list(entry.get("rankingReasonCodes") or ())
        )
    reasons = []
    for name in ("rejection_reasons", "capital_reason_codes", "ranking_reason_codes"):
        for item in getattr(entry, name, ()) or ():
            reasons.append(getattr(item, "value", item))
    return _unique(reasons)


def _format_score(value, places: int = 4) -> Optional[str]:
    """Presentation-only score formatting, rounded to ``places`` decimals.

    Never feeds a calculation: ranking, eligibility and risk keep full internal
    precision; only the displayed string is shortened.
    """

    text_value = _format_decimal_raw(value)
    if text_value is None:
        return None
    try:
        quantized = Decimal(text_value).quantize(
            Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP
        )
    except (InvalidOperation, ValueError):
        return text_value
    return format(quantized, "f")


# Japanese phrases for reason codes that are *account/provider* blockers rather
# than instrument rejections.  Any code without an entry is rendered verbatim so
# an unknown blocker is never silently translated into something misleading.
_JA_BLOCKERS = {
    "ACCOUNT_CONTEXT_UNAVAILABLE": "口座コンテキストが未確認",
    "ACCOUNT_IDENTITY_UNAVAILABLE": "口座識別が未確認",
    "PROVIDER_NOT_REGISTERED": "プロバイダーが未登録",
    "PROVIDER_ACCOUNT_TYPE_UNSUPPORTED": "口座種別がプロバイダー未対応",
    "PROVIDER_EXECUTION_VENUE_UNSUPPORTED": "執行会場がプロバイダー未対応",
    "PROVIDER_EXECUTION_VENUE_UNAVAILABLE": "執行会場が利用不可",
    "PROVIDER_REGISTRATION_INVALID": "プロバイダー登録が無効",
    "PROVIDER_PROP_RULE_CAPABILITY_UNAVAILABLE": "PROPルール機能が利用不可",
    "MARKET_DATA_UNAVAILABLE": "市場データが未検証",
    "OFFICIAL_UNIVERSE_UNAVAILABLE": "公式ユニバースが未確認",
    "INSTRUMENT_UNIVERSE_UNAVAILABLE": "銘柄ユニバースが未確認",
    "MARKET_DATA_INCOMPATIBLE": "市場データの互換性が未検証",
    "CAPITAL_AUTHORITY_STALE": "資金情報が古い",
    "CAPITAL_AUTHORITY_INCOMPLETE": "資金情報が不完全",
    "EXTERNAL_PROVIDER_UNAVAILABLE": "外部プロバイダーに接続できません",
    "NO_EXECUTABLE_SYMBOL": "執行可能な銘柄がない",
    "NO_ELIGIBLE_MARKET": "適格な市場がない",
    "NO_RANKABLE_MARKET": "ランキング可能な市場がない",
    "MANUAL_SELECTION_REQUIRED": "手動選定が必要",
}


def _ja_phrase(code: str) -> str:
    return _JA_BLOCKERS.get(code, code)


def _japanese_summary(
    *,
    subject: ExplanationSubject,
    subject_symbol: Optional[str],
    rank,
    score,
    features: Mapping[str, object],
    market_eligible,
    execution_eligible,
    capital_eligible,
    committed: bool,
    blocking_codes,
    rejection_codes,
    status: str,
) -> str:
    """Deterministic Japanese sentence built only from evaluated evidence.

    The sentence never claims a state the evidence does not support: a candidate
    is described as *preview* unless an instrument is actually committed, and an
    uncommitted selection always names the real blocking condition.
    """

    if subject is ExplanationSubject.REJECTED_CANDIDATE:
        if not subject_symbol:
            return "却下候補の説明を生成できません（対象銘柄が特定されていません）。"
        reasons = ", ".join(_ja_phrase(code) for code in (rejection_codes or ()))
        return (
            f"{subject_symbol} は評価の結果除外されました"
            + (f"（{reasons}）。" if reasons else "（理由コードの記録がありません）。")
        )

    if subject is ExplanationSubject.NO_ACTIVE_SELECTION and not subject_symbol:
        if status in ("NO_EXECUTABLE_SYMBOL", "NO_ELIGIBLE_MARKET", "NO_RANKABLE_MARKET"):
            return f"選定可能な銘柄がありません（状態: {status}）。"
        reasons = ", ".join(_ja_phrase(code) for code in (blocking_codes or ()))
        if reasons:
            return f"市場選定はまだ実行されていません（{reasons}）。"
        return "市場選定はまだ実行されていません。"

    parts = []
    if subject is ExplanationSubject.ACTIVE_SELECTED_INSTRUMENT:
        parts.append(f"{subject_symbol} が選定済みの銘柄です。")
    elif subject is ExplanationSubject.TOP_CANDIDATE_PREVIEW:
        head = f"市場ランキング{rank}位" if rank is not None else "市場ランキング上位"
        parts.append(f"{head}の候補は {subject_symbol} です。")
    elif subject is ExplanationSubject.PREVIOUS_SELECTED_INSTRUMENT:
        parts.append(f"{subject_symbol} は以前に選定されていた銘柄です。")
    elif subject is ExplanationSubject.MARKET_VIEW_INSTRUMENT:
        parts.append(f"{subject_symbol} は市場表示中の銘柄です。")
    else:
        seen = f"ランキング{rank}位" if rank is not None else "ランキング対象"
        parts.append(f"{subject_symbol} は{seen}として評価されました。")

    # Positive factors, from actually evaluated normalized scores.
    good = []
    if _score_at_least(features.get("spreadScore"), "0.7"):
        good.append("スプレッド")
    if _score_at_least(features.get("liquidityScore"), "0.7"):
        good.append("流動性")
    if _score_at_least(features.get("activityScore"), "0.7"):
        good.append("市場の活発さ")
    if score is not None:
        parts.append(f"総合スコアは {_format_score(score)} です。")
    if good:
        parts.append(f"{'・'.join(good)}の評価が良好です。")

    if capital_eligible is True:
        parts.append("資金条件の予備評価を通過しています。")
    elif capital_eligible is False:
        parts.append("資金条件の予備評価を満たしていません。")

    if market_eligible is False:
        parts.append("市場適格の判定を満たしていません。")
    elif execution_eligible is False:
        reasons = ", ".join(_ja_phrase(code) for code in (rejection_codes or ()))
        parts.append(
            "執行適格の判定を満たしていません"
            + (f"（{reasons}）" if reasons else "")
            + "。"
        )
    elif execution_eligible is True and not committed:
        parts.append("執行適格の判定は満たしていますが、注文権限はありません。")

    if subject is ExplanationSubject.TOP_CANDIDATE_PREVIEW and not committed:
        reasons = ", ".join(_ja_phrase(code) for code in (blocking_codes or ()))
        if reasons:
            parts.append(f"ただし、{reasons}のため銘柄は確定していません。")
        else:
            parts.append("ただし、手動選定のため銘柄は確定していません。")
    return "".join(parts)


def _score_at_least(value, threshold: str) -> bool:
    try:
        return value is not None and Decimal(str(value)) >= Decimal(threshold)
    except (InvalidOperation, ValueError):
        return False


def _format_decimal_raw(value) -> Optional[str]:
    """Numeric text of one evidence value; accepts numbers and numeric strings."""

    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, int):
        return format(Decimal(value), "f")
    if isinstance(value, float):
        return format(Decimal(str(value)), "f")
    if isinstance(value, str):
        candidate = value.strip()
        if not candidate:
            return None
        try:
            return format(Decimal(candidate), "f")
        except (InvalidOperation, ValueError):
            return None
    return None


def _components_for(symbol: str, ranking_entry, scanner_entry, capital, prop) -> Tuple[ExplanationComponent, ...]:
    components = []
    features = {}

    if ranking_entry:
        features = ranking_entry.get("rankingFeatures") or {}
        score = ranking_entry.get("rankingScore")
        components.append(ExplanationComponent(
            key="ranking_score",
            label_en="RANKING SCORE",
            label_ja="ランキングスコア",
            value=score,
            unit="0..1",
            available=score is not None,
            stage=EvaluationStage.MARKET_RANKING,
            provenance="CANDIDATE_RANKING_ENGINE",
            reason_codes=_unique(ranking_entry.get("rankingReasonCodes") or ()),
        ))
        for key, label_en, label_ja in (
            ("rawSpreadPercent", "SPREAD %", "スプレッド%"),
            ("spreadScore", "SPREAD SCORE", "スプレッドスコア"),
            ("liquidityScore", "LIQUIDITY SCORE", "流動性スコア"),
            ("activityScore", "ACTIVITY SCORE", "活動スコア"),
            ("rawTopBookLiquidity", "TOP-BOOK LIQUIDITY", "板情報流動性"),
        ):
            if key in features:
                components.append(ExplanationComponent(
                    key=key,
                    label_en=label_en,
                    label_ja=label_ja,
                    value=features.get(key),
                    unit=None,
                    available=features.get(key) is not None,
                    stage=EvaluationStage.MARKET_RANKING,
                    provenance="CANDIDATE_RANKING_ENGINE",
                ))
        components.append(ExplanationComponent(
            key="market_score_rank",
            label_en="MARKET SCORE RANK",
            label_ja="市場スコア順位",
            value=ranking_entry.get("rank"),
            unit=None,
            available=ranking_entry.get("rank") is not None,
            stage=EvaluationStage.MARKET_RANKING,
            provenance="CANDIDATE_RANKING_ENGINE",
        ))

    if scanner_entry is not None:
        components.append(ExplanationComponent(
            key="market_eligible",
            label_en="MARKET ELIGIBLE",
            label_ja="市場適格",
            value=_scanner_value(scanner_entry, "marketEligible"),
            unit=None,
            available=_scanner_value(scanner_entry, "marketEligible") is not None,
            stage=EvaluationStage.MARKET_INTELLIGENCE,
            provenance="MARKET_SCANNER",
        ))
        components.append(ExplanationComponent(
            key="execution_eligible",
            label_en="EXECUTION ELIGIBLE",
            label_ja="実行適格",
            value=_scanner_value(scanner_entry, "executionEligible"),
            unit=None,
            available=_scanner_value(scanner_entry, "executionEligible") is not None,
            stage=EvaluationStage.EXECUTION_ELIGIBILITY,
            provenance="MARKET_SCANNER",
            reason_codes=_reason_from(scanner_entry),
        ))

    capital_data = _as_mapping(capital)
    for key, label_en, label_ja, unit in (
        ("availableCapital", "AVAILABLE CAPITAL", "利用可能資金", None),
        ("riskBudget", "RISK BUDGET", "リスク予算", None),
        ("remainingPositionCapacity", "POSITION CAPACITY", "建玉余力", None),
    ):
        if capital_data and key in capital_data:
            components.append(ExplanationComponent(
                key=key,
                label_en=label_en,
                label_ja=label_ja,
                value=capital_data.get(key),
                unit=unit,
                available=capital_data.get(key) is not None,
                stage=EvaluationStage.CAPITAL_AND_MM,
                provenance="MONEY_MANAGEMENT",
            ))

    prop_data = _as_mapping(prop)
    if prop_data:
        components.append(ExplanationComponent(
            key="prop_entry_allowed",
            label_en="PROP ENTRY ALLOWED",
            label_ja="PROPエントリー許可",
            value=prop_data.get("entryAllowed"),
            unit=None,
            available=prop_data.get("entryAllowed") is not None,
            stage=EvaluationStage.PROP_RULES,
            provenance="PROP_RULE_ENGINE",
            reason_codes=_unique(prop_data.get("blockingRuleCodes") or ()),
        ))
    return tuple(components)


def build_selection_explanation(
    provider_selection,
    *,
    ranking=None,
    scanner=None,
    capital=None,
    prop_evaluation=None,
    selection_mode: str = "MANUAL",
    active_symbol: Optional[str] = None,
    previous_symbol: Optional[str] = None,
    subject: Optional[ExplanationSubject] = None,
    subject_symbol: Optional[str] = None,
    micro_edge_available: Optional[bool] = None,
) -> SelectionExplanation:
    """Build the deterministic three-level explanation from actual evidence."""

    result = provider_selection
    read = (
        result.to_read_model() if hasattr(result, "to_read_model")
        else (dict(result) if isinstance(result, Mapping) else {})
    )
    status = str(read.get("status") or "UNAVAILABLE").upper()
    selected = read.get("selectedSymbol")
    selected = str(selected).upper() if selected else None
    provider = read.get("provider")
    stage_label = read.get("stage")
    universe_revision = read.get("universeRevision")
    account_id = read.get("accountId")
    evaluated_at = read.get("evaluatedAt")
    fallback = read.get("fallbackApplied")
    counts = dict(read.get("counts") or {})
    universe_count = counts.get("universeCount")
    evaluated_count = counts.get("evaluatedCount")
    execution_eligible_count = counts.get("executionEligibleCount")

    ranking_index = _ranking_index(ranking)
    scanner_index = _scanner_index(scanner)

    requested_symbol = (
        str(subject_symbol).upper().strip() if subject_symbol else None
    )
    # An explicit subject must not inherit another subject's symbol: falling
    # back to the selected instrument here is exactly how a rejected
    # candidate ends up described with the selected candidate's evidence.
    subject_symbol = requested_symbol or (selected if subject is None else None)
    if subject is None:
        normalized_active = str(active_symbol).upper() if active_symbol else None
        if selected and normalized_active == selected:
            subject = ExplanationSubject.ACTIVE_SELECTED_INSTRUMENT
        elif selected:
            subject = ExplanationSubject.TOP_CANDIDATE_PREVIEW
        elif previous_symbol:
            subject = ExplanationSubject.PREVIOUS_SELECTED_INSTRUMENT
            subject_symbol = str(previous_symbol).upper()
        else:
            subject = ExplanationSubject.NO_ACTIVE_SELECTION
            subject_symbol = (
                str(active_symbol).upper() if active_symbol else None
            )

    anchor_ranking = ranking_index.get(subject_symbol or "", {})
    anchor_scanner = scanner_index.get(subject_symbol or "")
    components = _components_for(
        subject_symbol or "", anchor_ranking, anchor_scanner, capital, prop_evaluation
    )

    skipped = list(read.get("skippedCandidates") or ())
    skipped_reasons = []
    for item in skipped:
        skipped_reasons.extend(item.get("reasonCodes") or ())
    result_reasons = _unique(list(read.get("reasonCodes") or ()) + skipped_reasons)

    # ---- LEVEL 1: summary -------------------------------------------------
    market_eligible = _scanner_value(anchor_scanner, "marketEligible")
    execution_eligible = _scanner_value(anchor_scanner, "executionEligible")
    selected_candidate = read.get("selectedCandidate")
    if isinstance(selected_candidate, Mapping) and subject_symbol and str(
        selected_candidate.get("symbol") or ""
    ).upper() == subject_symbol:
        if execution_eligible is None and selected_candidate.get("executionEligible") is not None:
            execution_eligible = bool(selected_candidate.get("executionEligible"))
        if market_eligible is None and selected_candidate.get("marketEligible") is not None:
            market_eligible = bool(selected_candidate.get("marketEligible"))
    # Eligibility must come from the subject's own evaluated evidence when the
    # scanner document does not carry it.  It is never inferred from commitment.
    if execution_eligible is None and anchor_ranking.get("executionEligible") is not None:
        execution_eligible = bool(anchor_ranking.get("executionEligible"))
    if market_eligible is None and anchor_ranking.get("scannerEligible") is not None:
        market_eligible = bool(anchor_ranking.get("scannerEligible"))
    anchor_rejections = _unique(_reason_from(anchor_scanner))
    # R1-05: only the configured active instrument is committed.  The engine
    # status (including EXECUTABLE_CANDIDATE_AVAILABLE) and its selectedSymbol
    # are a preview candidate, so they must never mark the subject as committed.
    normalized_active_for_commit = str(active_symbol).upper() if active_symbol else None
    committed = bool(subject_symbol) and normalized_active_for_commit == subject_symbol
    if execution_eligible is True or (execution_eligible is None and committed):
        eligibility_phrase = "market and execution eligible"
    elif execution_eligible is False:
        eligibility_phrase = "not execution eligible"
        if anchor_rejections:
            eligibility_phrase += f" ({', '.join(anchor_rejections)})"
    elif market_eligible is False:
        eligibility_phrase = "not market eligible"
    else:
        eligibility_phrase = "execution eligibility unknown"

    top_skipped = next(
        (item for item in skipped if item.get("outcome") in {"REJECT", "UNKNOWN"}), None
    )
    if subject in (ExplanationSubject.ACTIVE_SELECTED_INSTRUMENT, ExplanationSubject.TOP_CANDIDATE_PREVIEW):
        score = _format_decimal(anchor_ranking.get("rankingScore"))
        rank = anchor_ranking.get("rank") or read.get("selectedRank")
        if subject is ExplanationSubject.ACTIVE_SELECTED_INSTRUMENT:
            role_phrase = "selected"
        elif fallback:
            role_phrase = "is the highest execution-eligible candidate"
        else:
            role_phrase = "is the top candidate"
        summary = (
            f"{subject_symbol} {role_phrase}"
            f"{f' at rank {rank}' if rank is not None else ''}"
            f"{f' (score {_format_score(score)})' if score is not None else ''}"
        )
        if fallback:
            summary += "; fallback applied because a higher-ranked market was not execution eligible"
            if top_skipped:
                summary += f" ({top_skipped.get('symbol')}: {', '.join(top_skipped.get('reasonCodes') or ['UNSPECIFIED'])})"
        else:
            summary += f" — {eligibility_phrase}"
        if subject is ExplanationSubject.TOP_CANDIDATE_PREVIEW:
            summary += " (preview only — not the active instrument)"
    elif subject is ExplanationSubject.CURRENT_EVALUATED_CANDIDATE:
        if not subject_symbol:
            summary = "Evaluated candidate explanation unavailable: no candidate identity was supplied"
        else:
            rank = anchor_ranking.get("rank")
            summary = (
                f"{subject_symbol} was evaluated"
                f"{f' at rank {rank}' if rank is not None else ''}"
                f" — {eligibility_phrase}"
            )
    elif subject is ExplanationSubject.REJECTED_CANDIDATE:
        if not subject_symbol:
            summary = "Rejected candidate explanation unavailable: no candidate identity was supplied"
        else:
            reasons = anchor_rejections or tuple(read.get("reasonCodes") or ())
            summary = f"{subject_symbol} was rejected: {', '.join(reasons) if reasons else 'NO_REASON_RECORDED'}"
    elif subject is ExplanationSubject.MARKET_VIEW_INSTRUMENT:
        if not subject_symbol:
            summary = "Market view instrument explanation unavailable: no instrument identity was supplied"
        else:
            summary = f"{subject_symbol} is the instrument shown in the market view — {eligibility_phrase}"
    elif subject is ExplanationSubject.PREVIOUS_SELECTED_INSTRUMENT:
        if not subject_symbol:
            summary = "Previous selection explanation unavailable: no instrument identity was supplied"
        else:
            summary = f"{subject_symbol} was the previously selected instrument — {eligibility_phrase}"
    else:
        evaluated_label = evaluated_count if evaluated_count is not None else "UNKNOWN"
        eligible_label = (
            execution_eligible_count if execution_eligible_count is not None else "UNKNOWN"
        )
        if status == "NO_EXECUTABLE_SYMBOL":
            summary = (
                f"No executable symbol: {evaluated_label} instruments evaluated, "
                f"{eligible_label} execution eligible"
            )
        elif status == "NO_ELIGIBLE_MARKET":
            summary = f"No eligible market: {evaluated_label} instruments evaluated"
        elif status == "NO_RANKABLE_MARKET":
            summary = "No rankable market: no candidate produced complete ranking evidence"
        else:
            summary = f"Selection unavailable ({status})"
        if result_reasons:
            summary += f" ({', '.join(list(result_reasons)[:4])})"

    # A subject that is not identified cannot carry another candidate's outcome.
    if subject_symbol is None and subject is not ExplanationSubject.NO_ACTIVE_SELECTION:
        result_reasons = _unique(list(result_reasons) + ["SUBJECT_SYMBOL_UNRESOLVED"])

    # Account/provider blockers are evidence about the *scope*, not about the
    # candidate: they must never be presented as a market rejection.
    blocking_codes = tuple(
        str(item).upper() for item in (read.get("blockingReasonCodes") or ())
    )
    if not blocking_codes:
        resolution_status = str(read.get("providerResolutionStatus") or "").upper()
        if resolution_status and resolution_status not in ("RESOLVED", "AVAILABLE"):
            blocking_codes = tuple(
                str(item).upper() for item in (read.get("providerResolutionReasonCodes") or ())
            ) or (resolution_status,)
    capital_eligible = None
    capital_data = _as_mapping(capital)
    if capital_data:
        for key in ("executionEntryAllowed", "entryAllowed", "eligible"):
            if isinstance(capital_data.get(key), bool):
                capital_eligible = capital_data[key]
                break
    summary_ja = _japanese_summary(
        subject=subject,
        subject_symbol=subject_symbol,
        rank=(anchor_ranking.get("rank") or read.get("selectedRank")),
        score=anchor_ranking.get("rankingScore"),
        features=dict(anchor_ranking.get("rankingFeatures") or {}),
        market_eligible=market_eligible,
        execution_eligible=execution_eligible,
        capital_eligible=capital_eligible,
        committed=committed,
        blocking_codes=blocking_codes,
        rejection_codes=anchor_rejections,
        status=status,
    )

    # ---- LEVEL 2: structured ---------------------------------------------
    checks = []
    for check, outcome, detail in (
        ("PROVIDER_REGISTRATION", read.get("providerResolutionStatus") or None, provider),
        ("INSTRUMENT_UNIVERSE", read.get("completeness"), universe_revision),
        ("MARKET_DATA_SOURCE", read.get("marketDataStatus") or None, read.get("marketDataVenue")),
        ("PROP_RULES", "PASS" if read.get("propEligible") else ("REJECT" if read.get("propRequired") else "NOT_APPLICABLE"), stage_label),
    ):
        if outcome is None or outcome == "":
            continue
        checks.append({"check": check, "outcome": str(outcome).upper(), "detail": detail})

    structured = {
        "status": status,
        "selectedSymbol": selected,
        "fallbackApplied": fallback,
        "selectedRank": read.get("selectedRank"),
        "rankingScore": anchor_ranking.get("rankingScore"),
        "marketEligible": _scanner_value(anchor_scanner, "marketEligible"),
        "executionEligible": _scanner_value(anchor_scanner, "executionEligible"),
        "eligibilityChecks": checks,
        "components": [item.to_dict() for item in components],
        "rejectionReasons": list(result_reasons),
        "skippedCandidates": skipped[:5],
        "counts": counts,
    }

    # ---- LEVEL 3: diagnostics -------------------------------------------
    diagnostics = {
        "evaluationId": read.get("evaluationId"),
        "evaluatedAt": evaluated_at,
        "provider": provider,
        "accountId": account_id,
        "universeRevision": universe_revision,
        "marketDataVenue": read.get("marketDataVenue"),
        "marketDataStatus": read.get("marketDataStatus"),
        "selectionMode": str(selection_mode).upper(),
        "activeSymbol": str(active_symbol).upper() if active_symbol else None,
        "previousSymbol": str(previous_symbol).upper() if previous_symbol else None,
        "rankingProvenance": {
            "cycleId": _ranking_cycle_id(ranking),
            "contractVersion": getattr(ranking, "ranking_contract_version", None),
            "source": "CANDIDATE_RANKING_ENGINE",
        },
        "scannerProvenance": {
            "cycleId": getattr(scanner, "scanner_cycle_id", None),
            "source": "MARKET_SCANNER",
        },
        "reasonCodes": list(result_reasons),
        "readOnly": True,
        "orderAuthority": False,
        "microstructureEdge": (
            "DOWNSTREAM_OF_SELECTION" if micro_edge_available is None
            else ("EVALUATED_AFTER_SELECTION" if micro_edge_available else "NOT_EVALUATED")
        ),
    }

    resolution_status = str(read.get("providerResolutionStatus") or "").upper()
    if resolution_status in ("RESOLVED", "AVAILABLE"):
        provider_outcome = StageOutcome.PASS
    elif resolution_status in ("UNAVAILABLE", "UNRESOLVED", "FAILED"):
        provider_outcome = StageOutcome.REJECT
    else:
        provider_outcome = StageOutcome.UNKNOWN
    if universe_count is None:
        universe_outcome = StageOutcome.NOT_EVALUATED
    elif universe_count == 0:
        universe_outcome = StageOutcome.REJECT
    else:
        universe_outcome = StageOutcome.PASS
    if execution_eligible is True or status in ("SELECTED", "FALLBACK_SELECTED", "EXECUTABLE_CANDIDATE_AVAILABLE"):
        execution_outcome = StageOutcome.PASS
    elif execution_eligible is False or status == "EXECUTION_INELIGIBLE":
        execution_outcome = StageOutcome.REJECT
    else:
        execution_outcome = StageOutcome.UNKNOWN

    stages = []
    for stage, outcome, detail, reasons in (
        (EvaluationStage.PROVIDER_RESOLUTION, provider_outcome, f"{provider or 'UNRESOLVED'} ({resolution_status or 'UNRESOLVED'})", ()),
        (EvaluationStage.INSTRUMENT_UNIVERSE, universe_outcome, f"{universe_count} instruments" if universe_count is not None else "UNAVAILABLE", ()),
        (EvaluationStage.MARKET_DATA_COMPATIBILITY, StageOutcome.PASS if read.get("marketDataStatus") == "AVAILABLE" else (StageOutcome.UNKNOWN if read.get("marketDataStatus") in (None, "UNKNOWN") else StageOutcome.REJECT), str(read.get("marketDataStatus") or "NOT_EVALUATED"), ()),
        (EvaluationStage.MARKET_RANKING, StageOutcome.PASS if ranking_index else StageOutcome.NOT_EVALUATED, f"{len(ranking_index)} ranked" if ranking_index else "UNAVAILABLE", ()),
        (EvaluationStage.CAPITAL_AND_MM, StageOutcome.PASS if capital is not None else StageOutcome.UNKNOWN, "MM authority consumed" if capital is not None else "UNAVAILABLE", ()),
        (EvaluationStage.PROP_RULES, StageOutcome.PASS if read.get("propEligible") else (StageOutcome.REJECT if read.get("propRequired") else StageOutcome.NOT_APPLICABLE), stage_label or "", ()),
        (EvaluationStage.EXECUTION_ELIGIBILITY, execution_outcome, status, result_reasons),
        (EvaluationStage.SELECTION, StageOutcome.PASS if selected else StageOutcome.REJECT, selected or status, ()),
        (EvaluationStage.MICROSTRUCTURE_EDGE, StageOutcome.NOT_EVALUATED, "DOWNSTREAM_OF_SELECTION", ()),
    ):
        stages.append(StageOutcomeEntry(stage, outcome, detail, tuple(reasons)))

    return SelectionExplanation(
        subject=subject,
        subject_symbol=subject_symbol,
        summary=summary,
        summary_ja=summary_ja,
        blocking_reason_codes=blocking_codes,
        structured=structured,
        diagnostics=diagnostics,
        components=components,
        stages=tuple(stages),
        reason_codes=result_reasons,
        evaluation_id=str(read.get("evaluationId") or read.get("selectionId") or f"{provider or 'UNKNOWN'}:{evaluated_at or 'NA'}:{selected or status}"),
        evaluated_at=evaluated_at,
        provider=provider,
        account_id=account_id,
        stage_label=stage_label,
        selection_mode=str(selection_mode).upper(),
        universe_revision=universe_revision,
    )


__all__ = [
    "EXPLANATION_CONTRACT_VERSION",
    "ExplanationSubject",
    "EvaluationStage",
    "StageOutcome",
    "ExplanationComponent",
    "StageOutcomeEntry",
    "SelectionExplanation",
    "build_selection_explanation",
]
