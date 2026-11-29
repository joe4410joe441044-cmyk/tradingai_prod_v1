import assert from "node:assert/strict";
import test from "node:test";

import {
  buildMoneyManagementConfigurationPayload,
  configurationDraftFromAuthoritative,
  createSafeMoneyManagementStatus,
  MONEY_MANAGEMENT_CONFIGURATION_SOURCE,
  MoneyManagementContractError,
  normalizeConfigurationUpdateResponse,
  normalizeMoneyManagementConfiguration,
  normalizeMoneyManagementStatus,
  normalizeRecoveryResponse,
  validateMoneyManagementConfigurationDraft,
} from "./moneyManagementContracts.js";
import {
  validConfiguration,
  validRecoveryResponse,
  validStatus,
  validUpdateResponse,
} from "./moneyManagementFixtures.js";

test("valid status preserves Decimal strings, reason order, and revisions", () => {
  const raw = validStatus({
    riskState: "CAUTION",
    warningReasons: [
      "WEEKLY_LOSS_WARNING",
      "DAILY_LOSS_WARNING",
    ],
    metrics: {
      ...validStatus().metrics,
      dailyPnl: "-12.50",
      equity: null,
      availableCapital: null,
      exposureLimit: null,
      exposureUtilization: null,
      openPositionState: "UNKNOWN",
      riskUtilization: null,
    },
  });
  const status = normalizeMoneyManagementStatus(raw);
  assert.equal(status.metrics.dailyPnl, "-12.50");
  assert.equal(status.metrics.equity, null);
  assert.equal(status.metrics.availableCapital, null);
  assert.equal(status.metrics.exposureLimit, null);
  assert.equal(status.metrics.exposureUtilization, null);
  assert.equal(status.metrics.openPositionState, "UNKNOWN");
  assert.equal(status.metrics.riskUtilization, null);
  assert.deepEqual(status.warningReasons, [
    "WEEKLY_LOSS_WARNING",
    "DAILY_LOSS_WARNING",
  ]);
  assert.equal(status.revision, 11);
  assert.equal(status.sequence, 12);
  assert.equal(typeof status.metrics.dailyPnl, "string");
});

test("known backend safe reasons remain diagnostic reasons, not UNKNOWN", () => {
  const status = normalizeMoneyManagementStatus(validStatus({
    diagnosticReasons: [
      "AUTHORITATIVE_EVALUATION_NOT_ESTABLISHED",
      "AUTHORITATIVE_EVALUATION_FAILED",
      "RUNTIME_MODE_AUTHORITY_UNAVAILABLE",
      "CASH_FLOW_AUTHORITY_UNAVAILABLE",
      "LIVE_MM_EQUITY_NOT_RECONCILED",
    ],
  }));
  assert.deepEqual(status.diagnosticReasons, [
    "AUTHORITATIVE_EVALUATION_NOT_ESTABLISHED",
    "AUTHORITATIVE_EVALUATION_FAILED",
    "RUNTIME_MODE_AUTHORITY_UNAVAILABLE",
    "CASH_FLOW_AUTHORITY_UNAVAILABLE",
    "LIVE_MM_EQUITY_NOT_RECONCILED",
  ]);
  assert.ok(!status.diagnosticReasons.includes("UNKNOWN"));
  assert.ok(!status.diagnosticReasons.includes("UNKNOWN_DIAGNOSTICREASONS"));
});

test("unknown enum is retained as UNKNOWN with diagnostics and fail closed", () => {
  const raw = normalizeMoneyManagementStatus(
    validStatus({ riskState: "FUTURE_RISK_STATE" }),
  );
  assert.equal(raw.riskState, "UNKNOWN");
  assert.ok(raw.diagnosticReasons.includes("UNKNOWN_RISK_STATE"));
  const safe = createSafeMoneyManagementStatus(raw, {
    pollingState: "RUNNING",
  });
  assert.equal(safe.available, false);
  assert.equal(safe.executionEntryAllowed, false);
});

test("monitoring capital status remains distinct from runtime-cycle metrics", () => {
  const status = normalizeMoneyManagementStatus(validStatus({
    available: false,
    metricsStatus: "UNAVAILABLE",
    metrics: { ...validStatus().metrics, status: "UNAVAILABLE" },
    capitalAuthorityStatus: "AVAILABLE",
    runtimeTradingMetricsStatus: "UNAVAILABLE",
    capitalEligibility: { authorityFresh: true, capitalSource: "REAL_LIVE_ACCOUNT" },
  }));

  assert.equal(status.capitalAuthorityStatus, "AVAILABLE");
  assert.equal(status.runtimeTradingMetricsStatus, "UNAVAILABLE");
  assert.equal(status.capitalEligibility.capitalSource, "REAL_LIVE_ACCOUNT");
});

test("missing required fields, invalid timestamps, and reason shapes reject", () => {
  const missing = validStatus();
  delete missing.available;
  for (const raw of [
    missing,
    validStatus({ generatedAt: "2026-02-30T00:00:00Z" }),
    validStatus({ warningReasons: "DAILY_LOSS_WARNING" }),
    validStatus({
      metrics: {
        ...validStatus().metrics,
        dailyPnl: 0,
      },
    }),
  ]) {
    assert.throws(
      () => normalizeMoneyManagementStatus(raw),
      MoneyManagementContractError,
    );
  }
});

test("unavailable, inconsistent, stale, and polling stop states fail closed", () => {
  const cases = [
    normalizeMoneyManagementStatus(
      validStatus({ metrics: null }),
    ),
    normalizeMoneyManagementStatus(
      validStatus({
        metricsStatus: "PARTIAL",
        metrics: {
          ...validStatus().metrics,
          status: "PARTIAL",
          equity: null,
        },
      }),
    ),
    normalizeMoneyManagementStatus(
      validStatus({
        configurationRevision: 8,
      }),
    ),
    normalizeMoneyManagementStatus(
      validStatus({ enabled: false }),
    ),
    normalizeMoneyManagementStatus(
      validStatus({ lifecycleState: "STOPPED" }),
    ),
    normalizeMoneyManagementStatus(
      validStatus({
        riskState: "LOCKED",
        executionEntryAllowed: true,
      }),
    ),
    normalizeMoneyManagementStatus(
      validStatus({
        riskState: "LOCKED",
        recommendedAction: "CONTINUE",
        executionEntryAllowed: false,
        projectionStatus: "BLOCK",
      }),
    ),
  ];
  for (const raw of cases) {
    const safe = createSafeMoneyManagementStatus(raw, {
      pollingState: "RUNNING",
    });
    assert.equal(safe.executionEntryAllowed, false);
  }
  const valid = normalizeMoneyManagementStatus(validStatus());
  for (const client of [
    { pollingState: "RUNNING", clientStale: true },
    { pollingState: "RUNNING", requestFailed: true },
    { pollingState: "STOPPED" },
    { pollingState: "RUNNING", configurationUpdating: true },
    { pollingState: "RUNNING", recoveryRunning: true },
    { pollingState: "RUNNING", configurationConflict: true },
  ]) {
    const safe = createSafeMoneyManagementStatus(valid, client);
    assert.equal(safe.riskState, "UNKNOWN");
    assert.equal(safe.executionEntryAllowed, false);
  }
});

test("configuration normalization and payload retain string decimals", () => {
  const configuration = normalizeMoneyManagementConfiguration(
    validConfiguration(),
  );
  const draft = configurationDraftFromAuthoritative(configuration);
  const payload = buildMoneyManagementConfigurationPayload(
    draft,
    configuration.revision,
  );
  assert.equal(payload.dailyWarningPercent, "1.00");
  assert.equal(payload.maximumDrawdownPercent, "5.00");
  assert.equal(payload.totalExposurePercent, "20.00");
  assert.equal(configuration.maximumLeverage, "5");
  assert.equal(configuration.compoundingEnabled, false);
  assert.equal(payload.compoundingEnabled, false);
  assert.equal(typeof payload.dailyWarningPercent, "string");
  assert.equal(payload.expectedRevision, 7);
});

test("compounding requires a strict saved boolean", () => {
  for (const value of [null, 0, 1, "true", "false"]) {
    assert.throws(() => normalizeMoneyManagementConfiguration(
      validConfiguration({ compoundingEnabled: value }),
    ));
  }
});

test("maximum leverage normalization follows the active Backend value", () => {
  assert.equal(
    normalizeMoneyManagementConfiguration(
      validConfiguration({ maximumLeverage: "3.5" }),
    ).maximumLeverage,
    "3.5",
  );
});

test("configuration source accepts DEFAULT, RUNTIME_OVERRIDE, and PERSISTED", () => {
  assert.deepEqual(
    [...MONEY_MANAGEMENT_CONFIGURATION_SOURCE],
    ["DEFAULT", "RUNTIME_OVERRIDE", "PERSISTED"],
  );
  for (const source of ["DEFAULT", "RUNTIME_OVERRIDE", "PERSISTED"]) {
    const normalized = normalizeMoneyManagementConfiguration(
      validConfiguration({ source }),
    );
    assert.equal(normalized.source, source);
  }
});

test("persisted source with an approved Small Account profile normalizes", () => {
  const raw = validConfiguration({
    source: "PERSISTED",
    revision: 2,
    smallAccountMinimumContractMode: true,
    smallAccountAllowedSymbol: "XRPUSDTM",
    smallAccountMaxContracts: "1",
    smallAccountMaxRiskPercent: "2.0",
    smallAccountMaxAbsoluteRiskUsdt: "0.158",
    smallAccountMaxLeverage: "3",
    smallAccountRequireIsolated: true,
    smallAccountRequireFlatBeforeEntry: true,
    smallAccountRequireNoPending: true,
    smallAccountRequireManualSelection: true,
  });
  const normalized = normalizeMoneyManagementConfiguration(raw);
  assert.equal(normalized.source, "PERSISTED");
  assert.equal(normalized.revision, 2);
  assert.equal(normalized.smallAccountMinimumContractMode, true);
  assert.equal(normalized.smallAccountAllowedSymbol, "XRPUSDTM");
  assert.equal(normalized.smallAccountMaxContracts, "1");
  assert.equal(normalized.smallAccountMaxRiskPercent, "2.0");
  assert.equal(normalized.smallAccountMaxAbsoluteRiskUsdt, "0.158");
  assert.equal(normalized.smallAccountMaxLeverage, "3");
});

test("status with embedded persisted configuration normalizes", () => {
  const normalized = normalizeMoneyManagementStatus(validStatus({
    configurationRevision: 2,
    configuration: validConfiguration({
      source: "PERSISTED",
      revision: 2,
    }),
  }));
  assert.equal(normalized.configuration.source, "PERSISTED");
  assert.equal(normalized.configuration.revision, 2);
});

test("unknown configuration sources remain rejected", () => {
  for (const source of [
    "UNKNOWN",
    "FILE",
    "DISK",
    "LOCAL",
    "persisted",
    "Default",
    "",
    0,
    null,
    {},
  ]) {
    assert.throws(
      () => normalizeMoneyManagementConfiguration(validConfiguration({ source })),
      MoneyManagementContractError,
      `source=${JSON.stringify(source)} must be rejected`,
    );
  }
});

test("configuration normalization does not mutate the raw response", () => {
  const raw = validConfiguration({ source: "PERSISTED", revision: 2 });
  const snapshot = JSON.stringify(raw);
  normalizeMoneyManagementConfiguration(raw);
  normalizeMoneyManagementStatus(validStatus({
    configurationRevision: 2,
    configuration: raw,
  }));
  assert.equal(JSON.stringify(raw), snapshot);
});

test("configuration validation matches Backend strict threshold contract", () => {
  const valid = configurationDraftFromAuthoritative(
    normalizeMoneyManagementConfiguration(validConfiguration()),
  );
  const invalidValues = [
    "",
    " ",
    "-1",
    "101",
    "NaN",
    "Infinity",
    "1e2",
    1,
  ];
  for (const value of invalidValues) {
    assert.equal(
      validateMoneyManagementConfigurationDraft(
        { ...valid, dailyWarningPercent: value },
        7,
      ).valid,
      false,
    );
  }
  for (const dailyWarningPercent of ["1.50", "2.00"]) {
    assert.equal(
      validateMoneyManagementConfigurationDraft(
        {
          ...valid,
          dailyWarningPercent,
          dailyBlockPercent: "1.50",
        },
        7,
      ).valid,
      false,
    );
  }
  assert.equal(
    validateMoneyManagementConfigurationDraft(valid, null).valid,
    false,
  );
  assert.equal(
    validateMoneyManagementConfigurationDraft(valid, 7).valid,
    true,
  );
});

test("update and recovery response contracts distinguish no-op recovery", () => {
  const update = normalizeConfigurationUpdateResponse(
    validUpdateResponse(),
  );
  assert.equal(update.configuration.revision, 8);
  const recovered = normalizeRecoveryResponse(validRecoveryResponse());
  assert.equal(recovered.outcome, "RECOVERED");
  const noOp = normalizeRecoveryResponse(
    validRecoveryResponse({ safeReason: "ALREADY_EVALUATED" }),
  );
  assert.equal(noOp.outcome, "ALREADY_EVALUATED");
});

for (const mode of ["PAPER", "LIVE", undefined, null, "invalid", "paper", " LIVE ", 0, {}]) {
  test(`strict runtime mode normalization: ${JSON.stringify(mode)}`, () => {
    const expected = ["PAPER", "LIVE"].includes(mode) ? mode : null;
    const raw = validStatus(mode === undefined ? {} : { mode });
    const normalized = normalizeMoneyManagementStatus(raw);
    assert.equal(normalized.mode, expected);
    assert.deepEqual(normalized, { ...normalizeMoneyManagementStatus(validStatus()), mode: expected });
    const safe = createSafeMoneyManagementStatus(normalizeMoneyManagementStatus({
      ...raw,
      available: false,
      riskState: "UNKNOWN",
      executionEntryAllowed: false,
      metricsStatus: "UNAVAILABLE",
      metrics: { ...raw.metrics, status: "UNAVAILABLE" },
      blockReasons: ["TRADING_RUNTIME_METRICS_UNAVAILABLE"],
    }), { pollingState: "RUNNING" });
    assert.equal(safe.mode, expected);
    assert.equal(safe.available, false);
    assert.equal(safe.riskState, "UNKNOWN");
    assert.equal(safe.executionEntryAllowed, false);
    assert.equal(safe.metricsStatus, "UNAVAILABLE");
    assert.ok(safe.blockReasons.includes("TRADING_RUNTIME_METRICS_UNAVAILABLE"));
  });
}

test("explicit futures elevated values round trip without clamping", () => {
  for (const [risk, exposure] of [["1", "100"], ["2.1", "180"], ["5", "500"]]) {
    const draft = configurationDraftFromAuthoritative(normalizeMoneyManagementConfiguration(
      validConfiguration({riskPerTradePercent: risk, totalExposurePercent: exposure, singleSymbolExposurePercent: exposure}),
    ));
    assert.equal(validateMoneyManagementConfigurationDraft(draft, 7).valid, true);
    const payload = buildMoneyManagementConfigurationPayload(draft, 7);
    assert.equal(payload.riskPerTradePercent, risk);
    assert.equal(payload.totalExposurePercent, exposure);
    assert.equal(payload.singleSymbolExposurePercent, exposure);
  }
});

test("futures absolute caps and exposure ordering reject invalid drafts", () => {
  const draft = configurationDraftFromAuthoritative(normalizeMoneyManagementConfiguration(validConfiguration()));
  for (const patch of [
    {riskPerTradePercent: "5.0001"}, {totalExposurePercent: "500.0001"},
    {singleSymbolExposurePercent: "500.0001"},
    {singleSymbolExposurePercent: "181", totalExposurePercent: "180"},
    ...["0", "-1", "NaN", "Infinity", "", true, 2.1].flatMap(value =>
      ["riskPerTradePercent", "singleSymbolExposurePercent", "totalExposurePercent"].map(key => ({[key]: value}))),
  ]) assert.equal(validateMoneyManagementConfigurationDraft({...draft, ...patch}, 7).valid, false);
});

test("validation and draft creation do not elevate canonical defaults", () => {
  const config = normalizeMoneyManagementConfiguration(validConfiguration());
  const draft = configurationDraftFromAuthoritative(config);
  const before = JSON.stringify(draft);
  assert.equal(validateMoneyManagementConfigurationDraft(draft, 7).valid, true);
  assert.deepEqual([draft.riskPerTradePercent, draft.singleSymbolExposurePercent, draft.totalExposurePercent],
                   ["0.50", "10.00", "20.00"]);
  assert.equal(JSON.stringify(draft), before);
  assert.equal(config.riskPerTradePercent, "0.50");
});

test("status preserves read-only provenance and small account authority", () => {
  const provenance = {
    savedRevision: 7,
    savedGlobalEnabled: false,
    runtimeAvailable: true,
    runtimeAuthority: "DISABLED",
    effectiveRevision: 7,
    effectiveGlobalEnabled: false,
    effectiveRules: [],
    executionAuthority: "KNOWN",
  };
  const smallAccountAuthority = {
    configured: true,
    state: "CONFIGURED",
    eligible: false,
    effective: false,
    reason: "RUNTIME_UNAVAILABLE",
    lastSizingPolicyMode: "NORMAL_MM",
    lastSizingApplied: false,
    lastSizingReason: "NONE",
  };
  const status = normalizeMoneyManagementStatus(validStatus({
    provenance,
    smallAccountAuthority,
  }));
  assert.deepEqual(status.provenance, provenance);
  assert.deepEqual(status.smallAccountAuthority, smallAccountAuthority);
  assert.equal(status.configurationRevision, 7);
});

test("missing provenance and small account authority normalize to null", () => {
  const status = normalizeMoneyManagementStatus(validStatus());
  assert.equal(status.provenance, null);
  assert.equal(status.smallAccountAuthority, null);
});

test("invalid provenance shape is not treated as authority", () => {
  const status = normalizeMoneyManagementStatus(validStatus({
    provenance: ["not", "an", "object"],
    smallAccountAuthority: "UNKNOWN",
  }));
  assert.equal(status.provenance, null);
  assert.equal(status.smallAccountAuthority, null);
});
