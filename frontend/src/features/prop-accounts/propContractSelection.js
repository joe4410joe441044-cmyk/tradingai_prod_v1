/* =================================================
   WORK_DD reused asset (read-only, provenance preserved).

   Source: WORK_DD worktree `dd-mm-ui-restructuring`
   Branch: feature/dd-mm-ui-restructuring
   Commit: e241e6f367cc7b92793b418977dac61f340fdfcc
   Original path: frontend/src/features/money-management/view/propContractSelection.js

   Pure contract selection resolver over the HyroTrader contract
   catalog. Resolves provider / program / contract version / account
   size / phase into a display view. It performs no mutation, no
   storage, and no runtime authority. Reused verbatim.
================================================= */

import Decimal from "decimal.js-light";
import { CURRENT_PROP_CONTRACT_VERSION, HYRO_SOURCES, PROP_CONTRACT_PROVIDERS } from "./hyroContractCatalog.js";

export const CONTRACT_RULE_LABELS = {
    dailyLoss: "Daily Loss Limit",
    maximumLoss: "Maximum Loss Limit",
    profitTarget: "Profit Target",
    minimumDays: "Minimum Trading Days",
    maximumLossPerTrade: "Max Loss per Trade",
    firstPayoutDays: "First Payout · Qualifying Days",
    restrictions: "Additional Restrictions",
};

export const INITIAL_PROP_CONTRACT_SELECTION = { versionId: CURRENT_PROP_CONTRACT_VERSION };

const accountFormat = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const amountFormat = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
export const formatAccountSize = (value) => value == null ? "UNKNOWN" : accountFormat.format(value);
export const formatUsdAmount = (value) => value == null ? "UNKNOWN" : amountFormat.format(value);

export function buildPropContractView(selection, providers = PROP_CONTRACT_PROVIDERS) {
    const provider = providers.find(({ id }) => id === selection.providerId) ?? providers[0];
    const program = provider.programs.find(({ id }) => id === selection.programId) ?? provider.programs[0];
    const version = program.versions.find(({ id }) => id === selection.versionId) ?? null;
    const size = program.sizes.find(({ amount }) => amount === selection.accountSize) ?? null;
    const phases = version?.phases ?? program.versions[0].phases;
    const phase = phases.find(({ id }) => id === selection.phaseId) ?? phases[0];
    const ruleRecords = version
        ? version.phases.find(({ id }) => id === phase.id).rules
        : {};
    const scopeWarning = purchaseDateWarning(program.id, version?.id, selection.purchaseDate);
    return {
        provider, program, version, size, phases, phase, scopeWarning,
        price: resolvePrice(size, version),
        purchaseDate: selection.purchaseDate ?? "",
        contractStatus: "UNVERIFIED",
        rules: Object.fromEntries(Object.keys(CONTRACT_RULE_LABELS).map((key) => [
            key,
            ruleWithReference(ruleRecords[key], size),
        ])),
    };
}

export function updatePropContractSelection(selection, changes, providers = PROP_CONTRACT_PROVIDERS) {
    const next = { ...selection, ...changes };
    // A program change selects its public reference and clears a purchase date scoped to the old program.
    const upstream = ("providerId" in changes && changes.providerId !== selection.providerId)
        || ("programId" in changes && changes.programId !== selection.programId);
    if (upstream) {
        const { program } = buildPropContractView(next, providers);
        next.versionId = program.versions[0].id;
        next.purchaseDate = "";
    }
    const view = buildPropContractView(next, providers);
    return {
        providerId: view.provider.id,
        programId: view.program.id,
        versionId: view.version?.id ?? "",
        accountSize: view.size?.amount ?? "",
        phaseId: view.phase.id,
        purchaseDate: view.purchaseDate,
    };
}

function resolvePrice(size, version) {
    if (!size || !version) return null;
    if (version.id === CURRENT_PROP_CONTRACT_VERSION || size.price.status === "OUTDATED") return size.price;
    if (version.id === "one-nov04") return null;
    return {
        ...size.price,
        historicalListPrice: size.price.listPrice,
        listPrice: null,
        status: "OUTDATED",
        evidence: HYRO_SOURCES.legacyPrices,
    };
}

function purchaseDateWarning(programId, versionId, date) {
    if (!versionId) return "契約バージョンが未特定です。購入時の記録・契約書を確認してください。";
    if (!date) return null;
    if (versionId === CURRENT_PROP_CONTRACT_VERSION && (
        (programId === "one-step" && date < "2026-11-05")
        || (programId === "two-step" && date < "2026-11-04")
    )) return "この購入日には旧条件が適用される可能性があります。公開中の条件は参照用です。";
    if (
        (versionId === "one-nov04" && date !== "2026-11-04")
        || (["one-october", "two-october", "zero-october"].includes(versionId) && !date.startsWith("2026-10-"))
    ) return "購入日は選択した公開資料の対象時期と一致しません。参照値の適用可否は未確認です。";
    return null;
}

function ruleWithReference(record, size) {
    if (!record) return { value: null, status: "UNKNOWN", evidence: [], referenceAmount: null };
    // Percentage points (5 means 5%). Use decimal math and round dollar-equivalent amounts half-up to cents.
    const referenceAmount = size && record.status === "VERIFIED" && record.unit === "%"
        ? new Decimal(size.amount).times(record.value).div(100).toDecimalPlaces(2, Decimal.ROUND_HALF_UP).toFixed(2)
        : null;
    return { ...record, referenceAmount };
}

export function formatContractRule(rule) {
    if (rule.value == null) return rule.status;
    if (rule.unit === "%") return `${rule.value}%`;
    if (rule.unit === "days") return `${rule.value} days`;
    return rule.value;
}
