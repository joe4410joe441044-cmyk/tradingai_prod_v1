// Work FF-03-R1 — presentation-only numeric formatting for Market Selection.
//
// Every helper here is display-only: the engine's Decimal values travel through
// the payload unchanged, and nothing in this module feeds ranking, eligibility,
// risk or order quantity.
//
// Rounding is performed on the decimal *string* rather than on a JavaScript
// Number, so a 28-digit ranking score is never corrupted by float conversion.

const DASH = "—";
const UNAVAILABLE = "UNAVAILABLE";

export const isPresent = (value) => value !== null && value !== undefined && value !== "";

const splitDecimal = (value) => {
    if (!isPresent(value)) return null;
    if (typeof value === "boolean") return null;
    const raw = typeof value === "string" ? value.trim() : String(value);
    if (!/^[+-]?(\d+(\.\d*)?|\.\d+)$/.test(raw)) return null;
    const negative = raw.startsWith("-");
    const unsigned = raw.replace(/^[+-]/, "");
    const [whole = "0", fraction = ""] = unsigned.split(".");
    return {
        negative,
        whole: whole === "" ? "0" : whole,
        fraction,
    };
};

/** Round a decimal string to `places` decimals, half-up, without float math. */
export const roundDecimalString = (value, places) => {
    const parts = splitDecimal(value);
    if (!parts) return null;
    const { negative, whole, fraction } = parts;
    if (places <= 0) {
        const carry = Number(fraction.charAt(0) || "0") >= 5 ? 1 : 0;
        const rounded = (BigInt(whole) + BigInt(carry)).toString();
        return `${negative ? "-" : ""}${rounded}`;
    }
    const padded = fraction.padEnd(places + 1, "0");
    const kept = padded.slice(0, places);
    const nextDigit = Number(padded.charAt(places));
    let scaled = BigInt(`${whole}${kept}`);
    if (nextDigit >= 5) scaled += 1n;
    const digits = scaled.toString().padStart(places + 1, "0");
    const head = digits.slice(0, digits.length - places);
    const tail = digits.slice(digits.length - places);
    return `${negative ? "-" : ""}${head}.${tail}`;
};

const trimToMinimum = (text, minimum) => {
    if (!text || !text.includes(".")) return text;
    const [head, tail] = text.split(".");
    let trimmed = tail;
    while (trimmed.length > minimum && trimmed.endsWith("0")) {
        trimmed = trimmed.slice(0, -1);
    }
    return `${head}.${trimmed}`;
};

/** Ranking score / score delta — four decimal places, as specified. */
export const formatScore = (value) => {
    const rounded = roundDecimalString(value, 4);
    return rounded === null ? UNAVAILABLE : rounded;
};

/** Percentage — two to four decimals, trailing zeros beyond two removed. */
export const formatPercent = (value) => {
    const rounded = roundDecimalString(value, 4);
    if (rounded === null) return UNAVAILABLE;
    return trimToMinimum(rounded, 2);
};

/** Capital / risk budget — currency precision. */
export const formatMoney = (value) => {
    const rounded = roundDecimalString(value, 2);
    if (rounded === null) return UNAVAILABLE;
    return trimToMinimum(rounded, 2);
};

/**
 * Capital and risk budget.
 *
 * Two decimals is the normal currency presentation, but a small account must
 * not lose real money to rounding (7.9184 must not become 7.92), so up to four
 * decimals are preserved and only trailing zeros are trimmed.
 */
export const formatCapital = (value) => {
    const rounded = roundDecimalString(value, 4);
    if (rounded === null) return UNAVAILABLE;
    return trimToMinimum(rounded, 2);
};

/**
 * Quantities, prices and minimum notionals.
 *
 * Small minimum notionals (< 1) keep enough significant digits that they never
 * collapse to a misleading `0.00`; larger values use currency precision.
 */
export const formatQuantity = (value) => {
    const parts = splitDecimal(value);
    if (!parts) return UNAVAILABLE;
    const magnitude = Number(`${parts.whole}.${parts.fraction || "0"}`);
    if (!Number.isFinite(magnitude)) return UNAVAILABLE;
    if (magnitude === 0) return "0";
    if (magnitude >= 1) return trimToMinimum(roundDecimalString(value, 4), 2);
    // Preserve 6 significant digits for sub-unit values.
    const leadingZeros = (parts.fraction.match(/^0*/) || [""])[0].length;
    const places = Math.min(16, leadingZeros + 6);
    // Trim trailing zeros, never the significant digits themselves.
    return trimToMinimum(roundDecimalString(value, places), 2);
};

export const formatSignedDelta = (value) => {
    const rounded = roundDecimalString(value, 4);
    if (rounded === null) return UNAVAILABLE;
    if (/^-/.test(rounded) || Number(rounded) === 0) return rounded;
    return `+${rounded}`;
};

/** Bilingual boolean/status label — never a bare `true`/`false`. */
export const bilingualBoolean = (value, labels) => {
    const { yes, no, unknown = "UNAVAILABLE / 不明" } = labels || {};
    if (value === true) return yes || "YES / はい";
    if (value === false) return no || "NO / いいえ";
    return unknown;
};

export const YES_NO_LABELS = Object.freeze({
    yes: "YES / はい",
    no: "NO / いいえ",
    unknown: "UNAVAILABLE / 不明",
});

export const AVAILABLE_LABELS = Object.freeze({
    yes: "AVAILABLE / 利用可",
    no: "UNAVAILABLE / 利用不可",
    unknown: "UNKNOWN / 不明",
});

export const SUFFICIENT_LABELS = Object.freeze({
    yes: "SUFFICIENT / 十分",
    no: "INSUFFICIENT / 不足",
    unknown: "UNAVAILABLE / 不明",
});

export const displayOrDash = (value) => (isPresent(value) ? String(value) : DASH);
export const displayOrUnavailable = (value) => (isPresent(value) ? String(value) : UNAVAILABLE);

/** Whole-count formatting; `null` is unknown, never zero. */
export const formatCount = (value) => (
    typeof value === "number" && Number.isFinite(value) ? String(value) : UNAVAILABLE
);
