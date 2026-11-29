# WORK DDA — Dashboard × Money Management Integration Handoff

- Task: `WORK-DDA-01-WORKTREE-BOOTSTRAP-AND-DASHBOARD-MM-INTEGRATION`
- Branch: `feature/dda-dashboard-mm-integration`
- Verified base: `c64b9f5a78e655d99a10ae35e96fa5cb8bc910ce`
- Scope: frontend integration only; no production deploy, backend restart, or order operation

## Architecture audit

| Contract | Authority |
| --- | --- |
| Dashboard MM input source (before DDA) | `useMoneyManagement().configurationDraft` in `BotControl`, passed to `OperationPreparation` |
| Dashboard MM save path (before DDA) | `useMoneyManagement().saveConfiguration()` → `PUT /api/money-management/configuration` |
| Dashboard MM read path | `GET /api/money-management/status` and `GET /api/money-management/configuration` |
| MM tab configuration endpoint | `GET/PUT /api/money-management/configuration` |
| MM tab status endpoint | `GET /api/money-management/status` |
| Dashboard SAVE SETTINGS | `performSaveSettings` → trade settings / `/api/bot/saved-mode`; DDA provides no MM editor callback to this path |
| START | Existing `POST /api/bot/start` contract remains unchanged |
| Shared authority | `createMoneyManagementMasterStatusViewModel` |

Classification:

- MM configuration authority: risk per trade, total exposure, maximum drawdown, compounding, MM master and rule configuration.
- Dashboard trade/execution settings: requested leverage, position size, stop loss, take profit, trailing stop, timeframe, loop/auto-on-start, trading/selection mode.
- Runtime observations: MM lifecycle/readiness, effective/execution authority, block reasons, capital authority, available capital, capital basis, risk budget.

## Implemented contract

- Dashboard TRADE SETTINGS section ③ contains only MM MASTER / CONFIGURATION status and an in-app navigation button to `/money-management#configuration`.
- The MM tab configuration disclosure is addressable as `#configuration` and opens when reached through that hash.
- FINAL PREPARATION section ③ is read-only and uses `MoneyManagementStatusCard`.
- The MM page top surface and Dashboard card both consume `createMoneyManagementMasterStatusViewModel`.
- Shared fields include account context, master/configuration state, SAVED/EFFECTIVE/EXECUTED authority, runtime, configured/effective rules, capital, blockers, explanation, revisions, and freshness.
- Missing runtime evidence remains `UNKNOWN / NOT_CONNECTED`; saved state is never promoted to ACTIVE.
- Dashboard contains no MM mutation API, configuration save/reset callback, or MM numeric input.
- START reconciliation remains in `BotControl` to preserve the established saved MM risk/drawdown and fail-closed startup contract. It is not exposed as a Dashboard MM writer.
- Untagged MM hook data is scoped to `NORMAL_TRADING`. Non-normal contexts require an explicitly matching `moneyManagement.accountContext`; otherwise the shared card fails closed.
- The Hyro free-trial surface remains an isolated in-memory sample simulation and does not render the normal `BotControl` branch while HYRO is selected.

## Required MM API contract

- `GET /api/money-management/status`: runtime/provenance, entry readiness, block reasons, capital authority and freshness.
- `GET /api/money-management/configuration`: saved configuration, explicit master/rule authority, revision.
- `PUT /api/money-management/configuration`: the MM tab remains the only operator-facing writer.
- Runtime provenance must continue to distinguish saved revision, effective revision/rules, execution authority/revision, connectivity, and freshness.

## START readiness dependency

The existing frontend START gate still depends on the saved MM configuration and runtime readiness. Saved `riskPerTradePercent` and `maximumDrawdownPercent` remain fail-closed inputs; requested leverage is checked against the saved MM maximum. PAPER runtime-only waiting behavior and LIVE authorization remain unchanged.

## NORMAL / PROP dependency

Current production Dashboard MM is NORMAL-only. PROP/Hyro is a separate feature-gated sample surface. A future real PROP integration must supply a provider/challenge/phase/account-scoped MM adapter tagged with `accountContext: "PROP"`; NORMAL MM data must not be passed to it. Provider contract rules and optional MM rules remain separate authorities.

## Integration conflicts / reconciliation

- This branch is based on DD V5.5 integration commit `c64b9f5a78e655d99a10ae35e96fa5cb8bc910ce`.
- Reconcile any later DD changes to the master status view model and MM page composition by retaining the required shared field contract and the single-writer boundary.
- No backend execution-policy change was required.
- Full-repository lint has unrelated pre-existing failures; lint of DDA-touched files is clean except the pre-existing `MoneyManagementPage.jsx:27` effect rule.

## Verification

- Backend authority/start tests: 58 passed.
- Targeted frontend tests: 278 passed.
- Playwright (`workers=1`): 24 passed, 1 skipped.
- Vite production build: passed.
- Production MM mutations: zero.
- Backend restarts: zero.
- Real orders: zero.
