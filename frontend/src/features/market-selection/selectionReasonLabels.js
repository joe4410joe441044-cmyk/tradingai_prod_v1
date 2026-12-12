// Work FF-03-R1 — bilingual labels for selection reason codes.
//
// The Market Selection engine reports machine codes so that the evidence stays
// auditable. The operator still needs to understand them without a decoder
// ring: every label here is a translation of a real code that the engine emits,
// never an invented reason. Unknown codes fall through unchanged so that a new
// backend code is visible instead of silently hidden.

export const SELECTION_REASON_LABELS = Object.freeze({
    OFFICIAL_UNIVERSE_UNAVAILABLE: {
        en: "OFFICIAL INSTRUMENT UNIVERSE NOT ACQUIRED",
        ja: "公式銘柄ユニバース未取得",
        sentence: "公式銘柄ユニバースが未取得のため、選定対象を確定できません。",
    },
    MARKET_DATA_UNAVAILABLE: {
        en: "NO COMPATIBLE MARKET OBSERVATION",
        ja: "互換性のある市場観測なし",
        sentence: "互換性が確認できる市場観測がないため、市場評価を実行できません。",
    },
    CAPITAL_AUTHORITY_UNAVAILABLE: {
        en: "CAPITAL AUTHORITY UNAVAILABLE",
        ja: "資金権限の情報なし",
        sentence: "資金権限（Money Management）の情報が未取得のため、資金適格性を判定できません。",
    },
    ACCOUNT_CONTEXT_UNAVAILABLE: {
        en: "ACCOUNT CONTEXT UNRESOLVED",
        ja: "口座コンテキスト未解決",
        sentence: "口座コンテキストが未解決のため、口座固有の選定を実行できません。",
    },
    ACCOUNT_IDENTITY_UNAVAILABLE: {
        en: "ACCOUNT IDENTITY UNAVAILABLE",
        ja: "口座識別が未解決",
        sentence: "口座識別が未解決のため、銘柄は確定していません。",
    },
    // R1-04/R1-12: an account context exists but its authority was not verified.
    // The engine fails closed; these labels make that fail-closed state legible
    // instead of showing a raw code.
    ACCOUNT_IDENTITY_UNVERIFIED: {
        en: "ACCOUNT IDENTITY UNVERIFIED",
        ja: "口座識別が未確認",
        sentence: "口座識別が確認できていないため、銘柄は確定していません。",
    },
    RUNTIME_ACCOUNT_AUTHORITY_UNVERIFIED: {
        en: "RUNTIME CAPITAL AUTHORITY UNVERIFIED",
        ja: "実行口座の資金権限が未確認",
        sentence: "実行口座の資金権限が未確認のため、資金適格性を確定できません。",
    },
    PAPER_CAPITAL_AUTHORITY_UNVERIFIED: {
        en: "PAPER CAPITAL AUTHORITY UNVERIFIED",
        ja: "ペーパー口座の資金権限が未確認",
        sentence: "ペーパー口座の資金権限が未確認のため、資金適格性を確定できません。",
    },
    // Provider official-universe reads that failed; the evidence names the state
    // rather than implying an empty market.
    UNIVERSE_READ_FAILED: {
        en: "OFFICIAL UNIVERSE READ FAILED",
        ja: "公式銘柄ユニバースの取得に失敗",
        sentence: "公式銘柄ユニバースの取得に失敗したため、選定対象を確定できません。",
    },
    PROVIDER_WIDE_LIST_NOT_CONFIRMED: {
        en: "PROVIDER-WIDE INSTRUMENT LIST NOT CONFIRMED",
        ja: "プロバイダー全体の銘柄リスト未確認",
        sentence: "プロバイダー全体の銘柄リストが確認できていないため、銘柄を推測しません。",
    },
    PROVIDER_REGISTRATION_INVALID: {
        en: "PROVIDER REGISTRATION MISSING",
        ja: "プロバイダー登録なし",
        sentence: "プロバイダー登録が確認できないため、選定を実行できません。",
    },
    HYRO_SNAPSHOT_UNAVAILABLE: {
        en: "NO SAVED PROP SNAPSHOT",
        ja: "PROP保存スナップショットなし",
        sentence: "PROPの保存済みスナップショットがないため、直近の選定証跡を表示できません。",
    },
    AWAITING_OPERATOR_COMMIT_MANUAL_MODE: {
        en: "AWAITING OPERATOR COMMIT (MANUAL MODE)",
        ja: "手動モードのため未確定 — 確定操作待ち",
        sentence: "手動モードのため銘柄は自動確定していません。最有力候補はプレビューで、確定操作は運用者が行います。",
    },
    EXECUTABLE_CANDIDATE_AVAILABLE: {
        en: "EXECUTABLE CANDIDATE AVAILABLE",
        ja: "実行可能な候補あり",
        sentence: "実行可能な候補が存在します。",
    },
    NO_EXECUTABLE_SYMBOL: {
        en: "NO EXECUTABLE SYMBOL",
        ja: "実行可能な銘柄なし",
        sentence: "実行可能な銘柄がありません。",
    },
    CAPITAL_INSUFFICIENT: {
        en: "CAPITAL INSUFFICIENT",
        ja: "資金不足",
        sentence: "資金条件を満たさないため、選定できません。",
    },
    LIQUIDITY_INSUFFICIENT: {
        en: "LIQUIDITY INSUFFICIENT",
        ja: "流動性不足",
        sentence: "流動性が不足しているため、選定できません。",
    },
    MARKET_METADATA_INCOMPLETE: {
        en: "MARKET METADATA INCOMPLETE",
        ja: "市場メタデータ不足",
        sentence: "市場メタデータが不足しているため、評価を完了できません。",
    },
    STALE_EVIDENCE: {
        en: "EVIDENCE STALE",
        ja: "証跡が古い",
        sentence: "証跡が古いため、最新サイクルの再評価が必要です。",
    },
    NO_SIMILAR_MARKET_WITHIN_THRESHOLD: {
        en: "NO SIMILAR MARKET WITHIN THRESHOLD",
        ja: "距離しきい値内に類似銘柄なし",
        sentence: "評価対象は十分にありますが、距離しきい値以内に類似する銘柄はありませんでした。",
    },
    SIMILARITY_EVIDENCE_INSUFFICIENT: {
        en: "SIMILARITY EVIDENCE INSUFFICIENT",
        ja: "類似評価の観測数不足",
        sentence: "比較可能な観測数が不足しているため、類似銘柄を算出できません。",
    },
    PROVIDER_RESOLUTION_UNAVAILABLE: {
        en: "PROVIDER RESOLUTION UNAVAILABLE",
        ja: "プロバイダー解決の証跡なし",
        sentence: "プロバイダー解決の証跡がこの画面に供給されていないため、能力判定を確定できません。",
    },
    SIMILARITY_ANCHOR_FEATURES_INCOMPLETE: {
        en: "SIMILARITY ANCHOR FEATURES INCOMPLETE",
        ja: "基準銘柄の特徴量不足",
        sentence: "基準銘柄の特徴量が不足しているため、類似銘柄を算出できません。",
    },
    PROP_RULE_REJECTED: {
        en: "PROP RULE REJECTED",
        ja: "PROPルールにより不可",
        sentence: "PROPルール評価により対象外となっています。",
    },
    EXECUTION_AUTHORITY_DISABLED: {
        en: "EXECUTION AUTHORITY DISABLED",
        ja: "実行権限は無効",
        sentence: "実行権限は無効です（読み取り専用）。",
    },
    SELECTION_UNAVAILABLE: {
        en: "SELECTION UNAVAILABLE",
        ja: "選定を実行できません",
        sentence: "選定に必要な証跡が揃っていないため、選定を実行できません。",
    },
    // R1-09/R1-11: the compact nearby strip prints a candidate's *status*, not a
    // rejection reason.  These are the engine's own CandidateSelectionStatus
    // values; they carry no Japanese sentence so that the primary-reason
    // sentence is still chosen from real blocking codes only.
    SELECTED: { en: "SELECTED", ja: "選定済み", sentence: null },
    FALLBACK_SELECTED: { en: "FALLBACK SELECTED", ja: "代替選定", sentence: null },
    MARKET_TOP: { en: "MARKET TOP", ja: "市場評価1位", sentence: null },
    EXECUTION_ELIGIBLE: { en: "EXECUTION ELIGIBLE", ja: "実行適格", sentence: null },
    EXECUTION_INELIGIBLE: { en: "EXECUTION INELIGIBLE", ja: "実行不可", sentence: null },
    MARKET_INELIGIBLE: { en: "MARKET INELIGIBLE", ja: "市場評価対象外", sentence: null },
    UNEVALUATED: { en: "UNEVALUATED", ja: "未評価", sentence: null },
});

const normalize = (code) => (typeof code === "string" ? code.trim().toUpperCase() : "");

/** Return the bilingual label for a code, or `null` when it is not known. */
export function reasonLabel(code) {
    const key = normalize(code);
    if (!key) return null;
    return SELECTION_REASON_LABELS[key] || null;
}

/**
 * Render `CODE · 日本語ラベル` for the primary reason cell.
 *
 * Unknown codes are returned unchanged: an untranslated code is still truthful
 * evidence, whereas a guessed label would not be.
 */
export function describeReason(code) {
    const key = normalize(code);
    if (!key) return "";
    const label = SELECTION_REASON_LABELS[key];
    return label ? `${key} · ${label.ja}` : key;
}

/** Deterministic Japanese sentence explaining a code, or `null`. */
export function reasonSentenceJa(code) {
    const key = normalize(code);
    if (!key) return null;
    const label = SELECTION_REASON_LABELS[key];
    return label ? label.sentence : null;
}

/**
 * Pick the first code that has a Japanese explanation.
 *
 * Order is the evidence order reported by the engine, so the sentence always
 * describes the primary blocker rather than an arbitrary one.
 */
export function primaryReasonSentenceJa(codes) {
    if (!Array.isArray(codes)) return null;
    for (const code of codes) {
        const sentence = reasonSentenceJa(code);
        if (sentence) return sentence;
    }
    return null;
}
