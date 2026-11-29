import assert from "node:assert/strict";
import test from "node:test";

import {
  applyBackendConfiguration,
  createBackendWritePayload,
  createDefaultPropConfiguration,
  createLegacyMigrationCandidate,
  isBackendConfigurationPersisted,
  PROP_ACCOUNT_UNLINKED,
  readLegacyPropConfiguration,
  savePropConfiguration,
} from "./propConfigurationModel.js";

function memoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    removeItem: (key) => map.delete(key),
    setItem: (key, value) => map.set(key, String(value)),
  };
}

const PROFILE = Object.freeze({ provider: "HyroTrader", challenge: "CORE", phase: "EVALUATION" });

function backendConfiguration(overrides = {}) {
  const defaults = createDefaultPropConfiguration(PROFILE);
  return {
    schemaVersion: "tradingai-prop-configuration/v1",
    providerId: PROFILE.provider,
    challengeId: PROFILE.challenge,
    phaseId: PROFILE.phase,
    accountId: PROP_ACCOUNT_UNLINKED,
    configurationRevision: 4,
    configurationStatus: "VALIDATED",
    contractRules: { profitTarget: "12" },
    userPreferences: { ...defaults.settings, riskBudget: "77" },
    contract: {
      contractVersion: "hyro-reference-unverified",
      contractSource: "PRIOR_REFERENCE_UNVERIFIED",
      verificationStatus: "UNVERIFIED",
      verifiedAt: null,
      effectiveDate: null,
    },
    configurationAuthority: { runtimeEffective: "NOT_CONNECTED" },
    updatedAt: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

test("backend configuration maps into the frontend preview without runtime claims", () => {
  const mapped = applyBackendConfiguration(PROFILE, backendConfiguration());
  assert.equal(mapped.revision, 4);
  assert.equal(mapped.configurationSource, "BACKEND_SAVED");
  assert.equal(mapped.runtimeApplication, "NOT_CONNECTED");
  assert.equal(mapped.configurationStatus, "VALIDATED");
  assert.equal(mapped.contractVerificationStatus, "UNVERIFIED");
  assert.equal(mapped.settings.riskBudget, "77");
  assert.equal(mapped.contractRules.profitTarget, "12");
  assert.equal(mapped.contractRuleSource, "USER_ENTERED_UNVERIFIED");
  assert.equal(mapped.savedAt, "2026-01-01T00:00:00Z");
});

test("unknown contract tokens never coerce into invalid frontend values", () => {
  const mapped = applyBackendConfiguration(
    PROFILE,
    backendConfiguration({
      contractRules: {
        profitTarget: "12",
        perTradeProfitCap: "UNKNOWN",
        maximumTotalMargin: "UNKNOWN",
        dayBoundaryTimezone: "UNKNOWN",
        breachPolicy: "UNKNOWN",
        profitSplit: "80",
      },
    }),
  );
  assert.equal(mapped.revision, 4);
  assert.equal(mapped.contractRules.profitTarget, "12");
  assert.equal(mapped.contractRules.dayBoundaryTimezone, "PROVIDER_DEFINED_UNKNOWN");
  assert.equal(mapped.contractRules.breachPolicy, "PROVIDER_DEFINED_UNKNOWN");
  assert.equal(Number.isFinite(Number(mapped.contractRules.perTradeProfitCap)), true);
  assert.equal(mapped.contractRules.profitSplit, undefined);
});

test("NOT_CONFIGURED backend responses stay a preview default", () => {
  const mapped = applyBackendConfiguration(
    PROFILE,
    backendConfiguration({
      configurationRevision: 0,
      configurationStatus: "NOT_CONFIGURED",
      userPreferences: {},
      updatedAt: null,
    }),
  );
  assert.equal(mapped.revision, 0);
  assert.equal(mapped.configurationSource, "SYNTHETIC_PREVIEW_DEFAULT");
  assert.equal(isBackendConfigurationPersisted(backendConfiguration()), true);
  assert.equal(
    isBackendConfigurationPersisted(backendConfiguration({ configurationRevision: 0 })),
    false,
  );
  assert.equal(
    isBackendConfigurationPersisted(backendConfiguration({ configurationStatus: "NOT_CONFIGURED" })),
    false,
  );
});

test("write payload keeps contract rules and preferences separate", () => {
  const draft = createDefaultPropConfiguration(PROFILE);
  const payload = createBackendWritePayload(draft, 3, PROP_ACCOUNT_UNLINKED);
  assert.equal(payload.expectedRevision, 3);
  assert.equal(payload.accountId, PROP_ACCOUNT_UNLINKED);
  assert.equal(payload.providerId, PROFILE.provider);
  assert.ok(Object.hasOwn(payload.contractRules, "profitTarget"));
  assert.ok(Object.hasOwn(payload.userPreferences, "riskBudget"));
  assert.equal(Object.hasOwn(payload.contractRules, "riskBudget"), false);
  assert.equal(Object.hasOwn(payload.userPreferences, "profitTarget"), false);
});

test("legacy local preview is read and offered for explicit migration only", () => {
  const storage = memoryStorage();
  const local = savePropConfiguration(
    storage,
    createDefaultPropConfiguration(PROFILE),
    0,
  );
  const legacy = readLegacyPropConfiguration(storage, PROFILE);
  assert.equal(legacy.revision, local.revision);
  const candidate = createLegacyMigrationCandidate(legacy, PROFILE, PROP_ACCOUNT_UNLINKED);
  assert.equal(candidate.sourceRevision, local.revision);
  assert.equal(candidate.draft.profile.challenge, "CORE");

  const otherProfile = createLegacyMigrationCandidate(
    legacy,
    { ...PROFILE, challenge: "TWO_STEP" },
    PROP_ACCOUNT_UNLINKED,
  );
  assert.equal(otherProfile, null);
  assert.equal(readLegacyPropConfiguration(memoryStorage(), PROFILE), null);
});
