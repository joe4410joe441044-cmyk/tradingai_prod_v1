# DC-01 · PHASE E — Cross-Tab Integration Registry

Machine-readable registry: `backend/development_command/data/registry.json` (`integrations[]`).
Read-only API: `GET /api/development-command/integrations`.

## Mapping

| INTEGRATION_ID | SOURCE → TARGET | SHARED_CONTRACT | RUNTIME_STATUS | OWNER | EVIDENCE |
|---|---|---|---|---|---|
| DC-INT-001 | Dashboard → Money Management | `localStorage tradingai.dashboard.savedTradeSettings.v1` | UNKNOWN | DD | `state/dashboard-market/DashboardMarketContext.jsx`, `pages/MoneyManagementPage.jsx` |
| DC-INT-002 | Money Management → Account Status | shared `mode`/`accountContext` | UNKNOWN | DD | `components/runtime/accountRuntimeModel.js`, `features/money-management/contracts/*` |
| DC-INT-003 | PROP CHALLENGE → Account Status | `HyroTrialOperatorContext` | UNKNOWN | DD | `state/hyro-trial/HyroTrialOperatorContext.jsx`, `pages/AccountStatusPage.jsx` |
| DC-INT-004 | Market Selection → Market View | `MarketIntelligenceProvider` | UNKNOWN | FF | `state/market-intelligence/MarketIntelligenceProvider.jsx` |
| DC-INT-005 | Market View → DOM | `replayMarketViewModel` (same component) | UNKNOWN | FF | `components/market-intelligence/ReplayMarketView.jsx` |
| DC-INT-006 | Manual Trading → Account Status | `/api/bot/status` (`controlAuthority`) | UNKNOWN | AA | `components/BotControl.jsx`, `accountRuntimeModel.js` |
| DC-INT-007 | Trading Cycle → Dashboard | `tradingDecision`+`tradingCycleDiagnostics` | UNKNOWN | DD | `pages/Dashboard.jsx`, `components/runtime/TradingDecisionCard.jsx` |
| DC-INT-008 | Parameter Settings → Runtime | `/api/parameter-settings/runtime` + `/api/bot/status` | UNKNOWN | DD | `pages/ParameterSettingsPage.jsx`, `features/parameter-settings/*` |
| DC-INT-009 | Market Recorder → Market Data | none shared (independent pipelines) | UNKNOWN | UNKNOWN | `features/market-recorder/services/recorderClient.js`, `store/telemetryStore.js` |
| DC-INT-010 | Trade History → Execution Records | none established (no Execution Records view) | UNKNOWN / NOT_APPLIED | UNKNOWN | `features/trade-history/tradeHistoryApi.js` |

## State semantics

- `RUNTIME_STATUS` and `TEST_STATUS` are `UNKNOWN` until runtime/automated verification is run. **Nothing is marked PASS or FAIL without evidence.**
- Code-level shared contracts are evidenced (file paths). Runtime behavior is not yet observed.

## Reuse

- Shared contracts and tests already in the codebase are reused as the evidence base; no new shared contracts are invented.
