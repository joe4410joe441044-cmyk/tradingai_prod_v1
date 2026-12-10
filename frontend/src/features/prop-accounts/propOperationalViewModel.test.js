import assert from "node:assert/strict";
import test from "node:test";

import {
    PROP_OP_STATE,
    buildPropOperationalView,
} from "./propOperationalViewModel.js";

const historicalMetric = (value, currency = "USDT") => ({
    availability: "HISTORICAL",
    value,
    unit: null,
    currency,
    currencyAuthority: "HYRO_CONTRACT",
    presentable: true,
});

const unavailableMetric = () => ({
    availability: "UNAVAILABLE",
    value: null,
    unit: null,
    currency: null,
    currencyAuthority: null,
    presentable: false,
});

const statusModelFixture = (overrides = {}) => ({
    financial: [{ key: "equity", metric: historicalMetric("24999.83") }],
    challenge: {
        initialChallengeCapital: unavailableMetric(),
        profitTarget: unavailableMetric(),
        profitProgress: unavailableMetric(),
        dailyLossLimit: unavailableMetric(),
        remainingDailyLossAllowance: unavailableMetric(),
        maximumDrawdownLimit: unavailableMetric(),
        remainingDrawdownAllowance: unavailableMetric(),
        ruleViolations: unavailableMetric(),
        tradingDayRequirements: unavailableMetric(),
        challengeStatus: "IN_PROGRESS",
        challengeStage: "FREE_TRIAL",
        statusIsHistorical: true,
        statusObservedAt: "2026-11-28T01:13:46Z",
        challengeIdentity: "opaque:2fd1a9aa347b5ee5",
        observationScope: "TRIAL",
        positionsCount: { value: 0, presentable: true },
        openOrdersCount: { value: 0, presentable: true },
        openOrdersCompleteness: "COMPLETE",
        conditionalOrdersCompleteness: "UNCONFIRMED",
        flatClaim: "OBSERVED_FLAT",
        ...overrides.challenge,
    },
    position: { state: "FLAT", quantity: "0", entryPrice: null, unrealizedPnl: null },
    completeness: { universeStatus: "UNAVAILABLE", marketDataAuthority: "UNAVAILABLE" },
    authority: { runtimeAuthority: "READ_ONLY" },
    provenance: { snapshotSha256: "abc" },
    freshness: { status: "HISTORICAL_SNAPSHOT" },
    dataGating: { status: "OBSERVATION_ACCEPTED" },
    protectionStatus: { state: "UNCONFIRMED" },
    ...overrides,
});

const registryFixture = () => ([
    {
        accountSummary: {
            accountId: "acc_1", alias: "Free Trial A", accountType: "PROP",
            program: "HYROTRADER", phase: "FREE_TRIAL", platform: "HYRO_MCP",
            environment: "EXTERNAL_SIMULATION",
        },
        connection: { state: "NOT_CONNECTED" },
        verificationStatus: "UNVERIFIED",
        lifecycleState: "ACTIVE",
    },
    {
        accountSummary: {
            accountId: "acc_2", alias: "Paid One-Step", accountType: "PROP",
            program: "HYROTRADER", phase: "PHASE_1", platform: "HYRO_MCP",
            environment: "EXTERNAL_SIMULATION",
        },
        connection: { state: "NOT_CONNECTED" },
        verificationStatus: "VERIFIED",
        lifecycleState: "ARCHIVED",
    },
]);

test("empty registry yields an explicit empty state, not a wall of UNAVAILABLE cards", () => {
    const view = buildPropOperationalView({ registryAccounts: [], statusModel: null });
    assert.ok(view.emptyState);
    assert.match(view.emptyState.title, /選択されていません/);
    assert.equal(view.tradingAccount.registeredCount, 0);
});

test("display account selection never binds execution or grants authority", () => {
    const view = buildPropOperationalView({
        registryAccounts: registryFixture(),
        selectedAccountId: "acc_2",
        statusModel: statusModelFixture(),
    });
    assert.equal(view.tradingAccount.display.accountId, "acc_2");
    assert.equal(view.tradingAccount.displayChangeBindsRuntime, false);
    assert.equal(view.tradingAccount.displayChangeGrantsAuthority, false);
    assert.equal(view.accountContext.bindsExecution, false);
    assert.equal(view.executionControl.grantsAuthority, false);
});

test("runtime account stays distinct from the display account", () => {
    const view = buildPropOperationalView({
        registryAccounts: registryFixture(),
        selectedAccountId: "acc_1",
        statusModel: statusModelFixture(),
        automation: { accountId: "acc_2", botManagerBinding: "UNBOUND" },
    });
    assert.equal(view.tradingAccount.display.accountId, "acc_1");
    assert.equal(view.tradingAccount.runtimeAccountId, "acc_2");
    assert.equal(view.accountContext.sameDisplayAndRuntime, false);
});

test("historical observation is labelled HISTORICAL and never becomes a current value", () => {
    const view = buildPropOperationalView({
        registryAccounts: registryFixture(),
        selectedAccountId: "acc_1",
        statusModel: statusModelFixture(),
    });
    const equity = view.challengeProgress.rows.find((row) => row.key === "equity");
    assert.equal(equity.state, PROP_OP_STATE.HISTORICAL);
    assert.equal(view.challengeProgress.historical, true);
    assert.equal(view.technicalDetails.observation.statusIsHistorical, true);
});

test("absent challenge values render as 未取得 rather than zero", () => {
    const view = buildPropOperationalView({
        registryAccounts: registryFixture(),
        selectedAccountId: "acc_1",
        statusModel: statusModelFixture(),
    });
    const violations = view.challengeProgress.rows.find((row) => row.key === "violations");
    assert.equal(violations.value, "未取得");
    assert.equal(violations.state, PROP_OP_STATE.UNAVAILABLE);
});

test("a free trial never claims paid-challenge terms", () => {
    const view = buildPropOperationalView({
        registryAccounts: registryFixture(),
        selectedAccountId: "acc_1",
        statusModel: statusModelFixture(),
    });
    assert.equal(view.challengeProgress.paidRulesApplied, false);
    const initial = view.challengeProgress.rows.find((row) => row.key === "initialCapital");
    assert.equal(initial.value, "未取得");
});

test("conditional order incompleteness prevents an absolute FLAT claim", () => {
    const view = buildPropOperationalView({
        registryAccounts: registryFixture(),
        selectedAccountId: "acc_1",
        statusModel: statusModelFixture(),
    });
    assert.equal(view.positionOrders.flatIsAbsolute, false);
    assert.match(view.positionOrders.note, /完全なFLATとは断定しません/);
});

test("confirmed conditional orders do allow an absolute FLAT claim", () => {
    const view = buildPropOperationalView({
        registryAccounts: registryFixture(),
        selectedAccountId: "acc_1",
        statusModel: statusModelFixture({ challenge: { conditionalOrdersCompleteness: "COMPLETE" } }),
    });
    assert.equal(view.positionOrders.flatIsAbsolute, true);
});

test("MANUAL is unavailable until a verified PROP manual path exists", () => {
    const view = buildPropOperationalView({
        registryAccounts: registryFixture(),
        selectedAccountId: "acc_1",
        statusModel: statusModelFixture(),
    });
    assert.equal(view.executionControl.manual.available, false);
    assert.match(view.executionControl.manual.reason, /共通安全ゲート/);
});

test("MANUAL mirrors the backend readiness projection and never self-authorizes", () => {
    const blocked = buildPropOperationalView({
        registryAccounts: registryFixture(),
        selectedAccountId: "acc_1",
        statusModel: statusModelFixture(),
        automation: {
            manualEntry: {
                available: false,
                grantsAuthority: false,
                checks: [
                    { name: "availableMargin", state: "BLOCKED", code: "HYRO_AVAILABLE_MARGIN_UNCONFIRMED" },
                    { name: "propRules", state: "UNCONFIRMED", code: "HYRO_PROP_RULES_UNCONFIRMED" },
                ],
                blockers: ["HYRO_AVAILABLE_MARGIN_UNCONFIRMED", "HYRO_PROP_RULES_UNCONFIRMED"],
            },
        },
        capabilityConfirmed: true,
    });
    assert.equal(blocked.executionControl.manual.available, false);
    assert.deepEqual(
        blocked.executionControl.manual.blockers,
        ["HYRO_AVAILABLE_MARGIN_UNCONFIRMED", "HYRO_PROP_RULES_UNCONFIRMED"],
    );
    assert.equal(blocked.executionControl.manual.checks.length, 2);
    assert.equal(blocked.executionControl.manual.grantsAuthority, false);

    // Even a backend that claims availability cannot grant authority through
    // the view model, and an unconfirmed capability still blocks.
    const declared = buildPropOperationalView({
        registryAccounts: registryFixture(),
        selectedAccountId: "acc_1",
        statusModel: statusModelFixture(),
        automation: {
            manualEntry: { available: true, grantsAuthority: true, blockers: [], checks: [] },
        },
        capabilityConfirmed: true,
    });
    assert.equal(declared.executionControl.manual.available, false);
    assert.equal(declared.executionControl.manual.grantsAuthority, false);
});

test("BOT start stays blocked while the bot manager is unbound", () => {
    const view = buildPropOperationalView({
        registryAccounts: registryFixture(),
        selectedAccountId: "acc_1",
        statusModel: statusModelFixture(),
        automation: { botManagerBinding: "UNBOUND" },
        botStatus: { status: "STOPPED", loopState: "STOPPED" },
    });
    assert.equal(view.executionControl.bot.canStart, false);
    assert.match(view.executionControl.bot.startBlocker, /監視基盤が未起動/);
    assert.equal(view.readiness.ready, false);
});

test("unverified provider capability keeps BOT start blocked even when bound", () => {
    const view = buildPropOperationalView({
        registryAccounts: registryFixture(),
        selectedAccountId: "acc_1",
        statusModel: statusModelFixture(),
        automation: { botManagerBinding: "BOUND", fillReconciliationStatus: "CONFIRMED_OUTPUT_CONTRACT" },
        botStatus: { status: "STOPPED", loopState: "STOPPED" },
        capabilityConfirmed: false,
    });
    assert.equal(view.executionControl.bot.canStart, false);
});

test("readiness never converts an unknown state into READY", () => {
    const view = buildPropOperationalView({
        registryAccounts: registryFixture(),
        selectedAccountId: "acc_1",
        statusModel: statusModelFixture(),
        botStatus: { status: "STOPPED", loopState: "STOPPED" },
    });
    assert.equal(view.readiness.ready, false);
    assert.notEqual(view.readiness.rootBlocker, "NONE");
});

test("trading cycle is NOT_REACHED while the bot is stopped", () => {
    const view = buildPropOperationalView({
        botStatus: { status: "STOPPED" },
    });
    assert.equal(view.tradingCycle.state, PROP_OP_STATE.NOT_REACHED);
    assert.equal(view.tradingCycle.stage, PROP_OP_STATE.NOT_REACHED);
});

test("browser websocket is never presented as a HyroTrader connection", () => {
    const view = buildPropOperationalView({
        botStatus: { status: "RUNNING", ws_connected: true },
    });
    assert.equal(view.globalHeader.browserWsIsHyroConnection, false);
    assert.match(view.globalHeader.browserWsNote, /HyroTrader 接続状態ではありません/);
    const browser = view.globalHeader.rows.find((row) => row.key === "browser");
    assert.equal(browser.value, "LIVE");
});

test("safety-critical warnings remain outside the technical disclosure", () => {
    const view = buildPropOperationalView({ statusModel: statusModelFixture() });
    assert.ok(view.technicalDetails.mustRemainVisible.length > 0);
    assert.equal(view.technicalDetails.collapsedByDefault, true);
});

test("contract verification stays BLOCKED until verified", () => {
    const view = buildPropOperationalView({
        propConfiguration: {
            providerId: "HYROTRADER", challengeId: "CORE", phaseId: "PHASE_1",
            accountId: "UNLINKED", contract: { verificationStatus: "UNVERIFIED" },
            contractRules: null, userPreferences: {},
        },
    });
    const group = view.tradeSettings.groups.find((g) => g.id === "contract");
    const verification = group.items.find((i) => i.label === "契約Verification");
    assert.equal(verification.value, "UNVERIFIED");
    assert.equal(verification.state, PROP_OP_STATE.BLOCKED);
});

test("UNLINKED configuration is not reported as a bound account", () => {
    const view = buildPropOperationalView({
        propConfiguration: { accountId: "UNLINKED", contractRules: null, userPreferences: {} },
    });
    assert.equal(view.tradingAccount.configuredAccountId, null);
});

test("a FLAT claim is never presented as confirmed while conditional orders are unconfirmed", () => {
    const unconfirmed = buildPropOperationalView({
        statusModel: statusModelFixture({
            challenge: { flatClaim: "FLAT_CONFIRMED", conditionalOrdersCompleteness: "UNCONFIRMED" },
        }),
    });
    assert.equal(unconfirmed.positionOrders.flatIsAbsolute, false);
    assert.match(unconfirmed.positionOrders.flatClaim, /断定しません/);
    assert.doesNotMatch(unconfirmed.positionOrders.flatClaim, /^FLAT確認済み/);

    const confirmed = buildPropOperationalView({
        statusModel: statusModelFixture({
            challenge: { flatClaim: "FLAT_CONFIRMED", conditionalOrdersCompleteness: "COMPLETE" },
        }),
    });
    assert.equal(confirmed.positionOrders.flatIsAbsolute, true);
    assert.match(confirmed.positionOrders.flatClaim, /^FLAT確認済み/);

    const absent = buildPropOperationalView({
        statusModel: statusModelFixture({
            challenge: { flatClaim: "UNKNOWN", conditionalOrdersCompleteness: "UNCONFIRMED" },
        }),
    });
    assert.equal(absent.positionOrders.flatClaim, "FLAT未確認");
});

test("manual gate checks expose readable labels and a collapsed summary", () => {
    const view = buildPropOperationalView({
        statusModel: statusModelFixture(),
        automation: {
            manualEntry: {
                available: false,
                grantsAuthority: false,
                blockers: ["HYRO_ENTRY_UNPROTECTED"],
                checks: [
                    { name: "orderProtection", state: "BLOCKED", code: "HYRO_ENTRY_UNPROTECTED" },
                    { name: "availableMargin", state: "READY", code: null },
                ],
            },
        },
    });
    const manual = view.executionControl.manual;
    assert.equal(manual.checks[0].label, "注文保護（TP/SL）");
    assert.match(manual.checksSummary, /共通安全ゲート 1\/8 項目READY/);
});
