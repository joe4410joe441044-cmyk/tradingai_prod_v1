# Knowledge Hub Handoff — DD MM UI Reorganization

Status: prepared locally; not registered in a Production Knowledge Store.

## Decision summary

Money Management is one page with a display-only profile selector and five shared navigation tabs. NORMAL uses the production-integrated Overview, Configuration, Monitoring, Simulation, and Analysis workspaces. PROP uses an isolated Overview and Configuration, plus dedicated honest availability screens for runtime Monitoring, Simulation, and Analysis features that do not yet have authoritative Backend support.

## Safety-critical decisions

- Viewing-profile changes never change trading mode, SavedMode, MM runtime authority, execution authority, orders, or positions.
- NORMAL configuration is never treated as PROP configuration or contract truth.
- PROP unknown values stay UNKNOWN; missing functionality stays NOT IMPLEMENTED.
- The preview configuration has no API proxy and binds only to loopback.
- Mutating API calls during all profile/tab transitions were verified as zero.

## Evidence

- `SOURCE_COMPARISON_AND_UI_ARCHITECTURE.md`
- `TEST_RESULTS_AND_PREVIEW_ACCEPTANCE.md`
- `frontend/e2e/dd-mm-ui-reorganization.spec.js`

## PROP CHALLENGE UI refinement / Task 1 of 6

`TASK_ID=TRADINGAI-DD-PROP-UI-REFINEMENT-1`
`SPEC_ID=TRADINGAI-PROP-CHALLENGE-AUTO-CONFIG-PRE-BREACH-PROTECTION-V1`

- CONFIGURATION shows a five-item MM summary, with persistence, revision, contract verification and support details in disclosures. The contract metadata and rule-explanation disclosures provide integration points for verified provider data. Contract inputs and TradingAI's personal protection settings have separate sections and retain their existing controls.
- CONFIGURATION keeps the compact risk delta. SIMULATION uses the same scoped PROP saved/draft comparison, including the existing budget, protection buffer, curve and scenario details. Simulation placeholders remain marked NOT IMPLEMENTED.
- The shared PROP status identifies Runtime as NOT CONNECTED. MONITORING shows loss, limit, remaining buffer, Personal MM protection and stop/restart fields with unavailable values preserved. ANALYSIS retains the history-dependent placeholders and groups Kelly and Balsara under a disclosure.
- NORMAL and PROP retain their existing configuration and authority paths. Viewing and editing a preview leaves live trading authority with the existing system. Verified contract limits, recommended protection, custom protection and effective Runtime values require distinct sources.
- Vite build with a temporary output directory and all 1,826 frontend tests passed. The isolated Chromium profile and tab regression passed, including draft continuity, matching preview comparison, responsive monitoring and zero mutating API requests. The legacy visual acceptance spec fails at its NORMAL Overview visibility assertion at line 185 on both the original baseline `beb13a14236dcec8d51741942d892a61d5cd7188` and this change.

Next tasks:

- `TASK_2=OFFICIAL_RULES_AND_PRICING`
- `TASK_3=AUTO_CONFIG_AND_CUSTOM_OVERRIDE`
- `TASK_4=RULE_CONSISTENCY_AND_SAFETY_EXPLANATION`
- `TASK_5=PRE_BREACH_PROTECTION`
- `TASK_6=MONITORING_SIMULATION_ANALYSIS_INTEGRATION`

## HyroTrader public rules and pricing / Task 2 of 6

`TASK_ID=TRADINGAI-DD-PROP-HYRO-RULES-PRICING-2`

`SPEC_ID=TRADINGAI-PROP-CHALLENGE-AUTO-CONFIG-PRE-BREACH-PROTECTION-V1`

Snapshot checked 2026-12-06 18:05 JST. Task 2 started on `11fff22cca71be3ed15db18ae9546d1d72be42dc` with a pre-existing `frontend/dist/index.html` modification.

### Official evidence

- [HyroTrader Terms and Conditions](https://www.hyrotrader.com/terms-and-conditions/) v1.17 states an effective date of 2026-11-04 and was last updated 2026-12-04. Sections 6.1, 6.3, 6.4 and 8 distinguish entry, historical applicability, funded agreements and refund conditions. Zero-Step closed to new entry on November 4 and existing participants keep their applicable rules.
- The [official trading rules](https://www.hyrotrader.com/trading-rules/), [program selection page](https://www.hyrotrader.com/start-trading/), [Hyro Core FAQ](https://www.hyrotrader.com/faq/getting-started/what-is-hyro-core/) and [Hyro Instant FAQ](https://www.hyrotrader.com/faq/getting-started/what-is-hyro-instant/) support the current program figures below. The [daily drawdown FAQ](https://www.hyrotrader.com/faq/rules/how-is-the-5-daily-drawdown-calculated/) describes the 00:00 UTC equity reset and the treatment of floating PnL and fees. [Funded account rules](https://www.hyrotrader.com/faq/rules/are-there-any-other-rules-for-a-funded-account/) describe funded exposure restrictions. The [Instant per-trade rule](https://www.hyrotrader.com/faq/rules/what-is-the-max-loss-per-trade-on-hyro-instant/) documents the warning and second-breach rule.
- [Official November 2026 USD list prices](https://www.hyrotrader.com/blog/funded-trader-programs/) provide the public price matrix. The [October price publication](https://www.hyrotrader.com/blog/how-much-does-a-funded-account-cost/) supports historical reference prices. The [official US-facing article](https://www.hyrotrader.com/blog/best-crypto-prop-firm-us/) advertises a 10% code, with actual eligibility and amount unconfirmed in the product. The [purchase UI](https://my.hyrotrader.com/checkout) did not expose a total for an identified selection in the public document. The [older public checkout page](https://www.hyrotrader.com/checkout/) lists the discontinued Zero-Step and earlier One-Step conditions. It is marked OUTDATED for the current catalog.
- The [official minimum-days FAQ](https://www.hyrotrader.com/faq/evaluation-process/minimum-trading-days/) preserves an overlap in the legacy One-Step wording. Before November 4, the five-day statement overlaps the four-day statement for purchases before November 5. The October reference shows CONFLICT and keeps its numeric minimum unset. The November 4 reference shows the stated 6% maximum and four-day requirement with account applicability unverified. The October Two-Step reference shows five days per phase. The [official October relaunch with November addendum](https://www.hyrotrader.com/blog/hyrotrader-relaunch/) documents historical static limits and the Zero-Step transition.

| Program | Status | Evaluation targets | Daily loss | Maximum loss | Qualifying days |
| --- | --- | --- | --- | --- | --- |
| Hyro Core | Current | 10% | 3% | 5% | 4 |
| One-Step | Current | 10% | 4% | 8% | 3 |
| Two-Step | Current | 10% / 5% | 5% | 10% | 4 per phase |
| Hyro Instant | Current | N/A | 3% | 5% | 3 before first payout |
| Zero-Step | Discontinued, October reference | 10% | 3% | 5% | 1 |

### Integration boundary for Task 3

- `hyroContractCatalog.js` records public snapshots and provenance. `propContractSelection.js` resolves the provider, challenge, rule version, account size and phase. Contract verification remains UNVERIFIED until the particular purchased contract is supported by evidence. Reference amounts use percentage points and decimal half-up rounding to cents. The nominal account-size currency label is separate from the USD entry price and from actual contract settlement.
- The active reference lives in Money Management page state. It appears in all five PROP tabs. Catalog selections and prices do not write to the existing manual draft, browser-local MM storage, backend MM configuration or Runtime. The prior manual preview remains usable under its original profile scope.
- Unconfirmed values include selected checkout total, promotion eligibility and amount, actual amount paid, account-specific GTC and Funded Trader Agreement, settlement denomination, and maximum-drawdown fees/floating-PnL details where a scoped source is missing. Runtime thresholds, observed losses and remaining buffer stay UNKNOWN.
- Task 3 can consume the selected catalog scope and per-rule evidence to layer a recommendation and optional custom override. Keep official rules, recommended protection, custom protection and Runtime-effective protection distinct. Keep the entry price outside all risk budget calculations.

### Verification

- Isolated Vite build and all 1,830 frontend tests passed. Chromium verified the ten profile/tab combinations, official price and phase mapping, unknown-version handling, manual draft continuity, responsive layout, and zero mutation requests.
- `dd-mm-ui-visual-acceptance.spec.js:185` failed before and after Task 2 at the NORMAL Overview visibility assertion for `.mm-before-after-primary`. The isolated Task 2 baseline was built from the unchanged Task 1 checkpoint.

## PROP protection preview, override and persistence / Task 3 of 6

`TASK_ID=TRADINGAI-DD-PROP-AUTO-PROTECTION-CUSTOM-SAVE-3`

`SPEC_ID=TRADINGAI-PROP-CHALLENGE-AUTO-CONFIG-PRE-BREACH-PROTECTION-V1`

Task 3 began at `429957e360d1bf5e11fece080e522f6040ae7b70`. The existing unstaged change to `frontend/dist/index.html` was preserved.

- `protection-preview-v1` uses integer hundredths of a percentage point. The initial buffer is 10% of the published limit, rounded up to 0.01 percentage points. The policy uses a proportional margin to scale across contract limits and rounds toward more room. AUTO STOP subtracts the selected buffer from the limit. AUTO warning subtracts 10% of the selected STOP, rounded up at the same precision. The published calculation basis is preserved for supported daily, maximum and applicable per-closed-trade rules. These are TradingAI reference candidates. Optional protection and warning default to OFF.
- CONFIGURATION edits STOP, warning and buffer independently via AUTO/CUSTOM, decimal input and synchronized sliders. The editor enforces a positive buffer, a STOP below the contract limit with at least the chosen buffer, and a positive warning below STOP. SIMULATION reads the same draft. A buffer below the policy reference shows the limit, selected STOP and remaining configured gap.
- Missing limits, unsupported calculation methods, purchase-date scope mismatches and conflicting published rules withhold recommendations for the affected calculation. Public rule evidence and the purchased contract's status stay separate. Runtime authority stays disconnected.
- `tradingai.moneyManagement.propProtection.v1` stores the active saved selection and profiles scoped by provider, program, contract version, nominal currency/size and phase. Each profile stores user preferences, revision, timestamp, policy version and a deterministic rule fingerprint. The existing backend PROP key is provider/challenge/phase/account ID and cannot isolate the new version/size scopes. This feature therefore uses browser local storage and leaves existing backend configuration and Personal MM authorities intact.
- Saving writes the record and active selection together, uses Web Locks when available, and compares the stored profile revision before writing. Scope changes with a dirty draft offer save, discard or cancel. RESET TO SAVED rereads local storage. DISCARD UNSAVED CHANGES returns to the loaded saved or default draft. RESET TO AUTO resets a row's modes and inputs and retains its ON/OFF switches.
- On a rule or policy fingerprint change the editor keeps custom values, recomputes current reference candidates and requires explicit review and resave. Task 4 can extend the per-rule explanations and validation states. Runtime application and trade controls remain outside this task.

### Verification

- Vite built to a temporary output directory and all 1,834 frontend tests passed. Both isolated Chromium PROP regressions passed with zero mutating API requests, including decimal/slider synchronization, invalid STOP rejection, five-tab isolation, scope switching, draft decisions, reload, simulation and changed-rule review.
- The pre-existing NORMAL Overview check at `dd-mm-ui-visual-acceptance.spec.js:185` failed on the same hidden element before and after Task 3. The Task 2 commit was the independent baseline.

## Contract validation and safety guide / Task 4 of 6

`TASK_ID=TRADINGAI-DD-PROP-CONTRACT-VALIDATION-EXPLANATION-4`

`SPEC_ID=TRADINGAI-PROP-CHALLENGE-AUTO-CONFIG-PRE-BREACH-PROTECTION-V1`

Task 4 began at `7ffe86f996eee7a5c127dad26c602c6ab14cb183`. The pre-existing unstaged `frontend/dist/index.html` change was preserved.

- The adjacent guide uses the current catalog record for each loss rule and reacts to active AUTO/CUSTOM values and ON/OFF state. The desktop layout uses two columns, and the guide follows the inputs on smaller screens. Official rule status and purchased-contract applicability are independent. Sourced methods, reset, basis, source revision, fees, and evidence time are available beside the controls. Where the catalog has no verified details the guide uses UNKNOWN.
- VALID and WARNING permit a local validated save against the supported public rule. INVALID rejects saving. UNVERIFIABLE can be saved as a local draft. An eligible STOP is positive and strictly below the verified public limit, leaves at least the configured buffer, and has a warning from zero up to but below the STOP. Remaining configured gap equals limit minus STOP. The Task 3 10%-of-limit policy and supported calculation methods are retained. A configured gap below the default buffer or a warning gap below the AUTO warning margin raises WARNING. Invalid inputs and source conflict show a persistent CRITICAL summary. OFF and draft-only status are contextual information.
- The version-1 browser storage envelope reads Task 3 records as validated saves and adds a separate scoped DRAFT collection. Validated and draft saves have distinct revisions and active pointers. Saving a draft preserves the previous validated CUSTOM values. RESET TO SAVED restores the validated record when available. Updated rule fingerprints still preserve CUSTOM values and display REVIEW REQUIRED.
- WARNING shows notification conditions as an unimplemented Runtime action. ENTRY BLOCK describes the candidate conditions for restricting new entries. POSITION PROTECTION explains why continued open-position exposure needs its own logic, with automated closing marked NOT IMPLEMENTED. Daily release references the verified reset and requires re-evaluation. Maximum loss release requires a rule and account re-evaluation independent of any daily reset. Actual STOP/release/restart authority is disconnected.
- OVERVIEW and MONITORING separate the selected contract, saved protection, and unknown Runtime-effective settings. SIMULATION uses current draft values and their validation state. Actual loss headroom and breach thresholds remain UNKNOWN. ANALYSIS retains its existing availability states. No Runtime, order, or backend configuration mutation was introduced.

### Verification

- The isolated Vite build and all 1,836 frontend tests passed. The three isolated Chromium PROP regressions passed. They verified live explanations, official source and reset details, desktop and mobile layout, visible critical errors with collapsed controls, warning-allowed validated save, separate draft save and restore, Task 3 custom value preservation, the five tabs and zero mutating API requests.
- The NORMAL Overview assertion for `.mm-before-after-primary` at `dd-mm-ui-visual-acceptance.spec.js:185` failed identically on the independent Task 3 baseline and after the change. Production and Canonical main were untouched.

## Pre-breach protection for isolated PAPER / Task 5 of 6

`TASK_ID=TRADINGAI-DD-PROP-PRE-BREACH-RUNTIME-5`

`SPEC_ID=TRADINGAI-PROP-CHALLENGE-AUTO-CONFIG-PRE-BREACH-PROTECTION-V1`

The Task 5 baseline is `07749c21fd5f3252c67d0a0ed10c1bd816179208`. The pre-existing `frontend/dist/index.html` modification was preserved.

### Existing authority and integration

- Market selection and decisions are upstream of `ExecutionRuntime`. Its governance and execution permission stages dispatch through the existing engine. BotManager installs the execution-authority callback for BOT/MANUAL and the existing MM entry callback. The final PROP check is inside the PAPER order branch of `ExecutionEngine._try_entry_candidate`, after the existing gates and immediately before the simulated order call. It can deny only. Emergency stop is checked at that final boundary for the bound engine. No PROP check is used by the LIVE order branch.
- Existing SL, TP and strategy exits retain priority. The additional opt-in PAPER exit uses the engine's existing close lock, position identity and paper portfolio close. It checks matching account tag, ledger side and quantity. A failed or partial result requires reconciliation. There is one automatic attempt per position identity and no blind repeat. Emergency stop defers to existing emergency paths. Unbound NORMAL and general PAPER engines retain their existing behavior.
- The existing PAPER account record has scope, balance/equity and aggregate PnL, but lacks an attested PROP account-to-contract binding, a confirmed 00:00 UTC equity observation, fee-treatment evidence and a verified maximum-loss measurement basis. The existing generic drawdown uses peak equity and is a separate authority. No existing account or generic history is promoted into PROP, and no production composition binds the new runtime automatically.

### Config and loss authority

- The server composition can attach `PaperPropProtection` only to a new, flat, exchange-free PAPER engine in dry-run mode. It supplies an explicit account and verified contract, the two compatible loss formulas and a local reader for the authoritative PAPER PROP snapshot. The runtime supports daily UTC static loss and initial-balance static maximum loss measured on equity. Trailing, unsupported measurement, and contracts with other loss restrictions are unavailable for activation.
- The browser settings are outside this authority. `POST /api/prop/paper-protection/apply` requires operator session, matching CSRF cookie/header, target account and contract version, expected runtime revision and explicit VALIDATED input. The server checks both bands against trusted limits, including the requested minimum buffer, and requires a fresh, coherent ledger before enabling protection or warnings. Apply is explicit and in memory. There is no automatic activation on process restart.
- The snapshot contract checks mode, account identity, fee inclusion, timestamps, 00:00 UTC baseline and exact accounting coherence: initial balance plus net realized PnL equals balance, and balance plus net unrealized PnL equals equity. Daily loss is day-opening equity minus current equity divided by initial balance. Maximum loss is initial balance minus current equity divided by initial balance. Wrong, stale, conflicting or missing data are UNKNOWN and deny entries if protection is enabled. The optional warning does not deny entries.
- At a STOP threshold, the applicable condition latches. Daily STOP releases only after a later verified UTC baseline and a fresh evaluation below STOP. A new STOP after the reset belongs to that new period. Maximum STOP needs fresh recovered loss evidence and authenticated explicit restart while flat with no pending order. Verified contract breach evidence remains latched. Configuration changes and operator restart do not clear breach evidence. Durable latch and apply persistence are outside this isolated composition.

### Account Status contract

- `GET /api/prop/paper-protection/status` is an authenticated, read-only projection of the last evaluation. It does not invoke the ledger reader or release a latch. The unbound service returns NOT_APPLIED / NOT_CONFIGURED. An expired snapshot returns UNKNOWN in place of cached loss and exposure.
- The bound status includes account identity, provider, challenge, contract version, size and phase, contract verification, protection ID/revision, applied timestamp and bands, runtime application/evaluation, warning and entry states, open/flat exposure, protective-exit state, stop reason/time, release condition, restart eligibility, freshness and evaluation/change timestamps. Source is the server-bound PAPER PROP snapshot. The Account Status UI was not changed.
- `POST /api/prop/paper-protection/restart` shares the operator and CSRF requirements. It cannot apply to LIVE accounts. Task 6 may use the read-only contract. Enablement on an actual PAPER PROP account remains gated on the missing identity and loss evidence.

### Verification

- 204 backend tests and 43 subtests passed. The PAPER acceptance used the existing execution engine and portfolio with a server-injected fixture ledger. It covered warning thresholds, final entry denial, a reconciled protective close, duplicate and failed/partial close handling, recovered-but-latched entry, data freshness, fee and account separation, UTC reset and explicit maximum restart, live isolation and operator/CSRF checks. The selected existing manual, emergency, normal MM and PAPER regressions also passed.
- The frontend build, 1,836 tests, and three PROP Chromium regressions passed. The known NORMAL overview visibility assertion at `dd-mm-ui-visual-acceptance.spec.js:185` failed identically at the independent Task 4 baseline and after this change.

## HyroTrader connection and account authority / Task 5A

`TASK_ID=TRADINGAI-DD-PROP-HYRO-CONNECTION-ACCOUNT-AUTHORITY-5A`

Audit date 2026-12-06 JST. Baseline `f9f8c7c44c1ab87692ecc87d82d4f20d8f9dbff5`. Verdict PARTIAL. NORMAL PAPER uses TradingAI's internal simulation and NORMAL LIVE uses the KuCoin scope. HyroTrader Free Trial and Paid Challenge are distinct PROP accounts. There is no HyroTrader NORMAL PAPER account.

### Connection and evidence

- The existing Free Trial server read service uses the checked-in official MCP endpoint and a server-held Agent Token intended for read-only use. Its allowlist is `get_challenge`, `get_stage_metrics`, and `get_stage_trades`. It compares the returned challenge public ID with the configured target, takes the stage public ID from that challenge, and uses it for stage calls. These capability, scope and schema checks are distinct from account-level contract authority. Agent Token authentication does not require user entry of exchange API keys.
- The 2026-11-28 archived Free Trial acceptance record was identical across three release copies and passed the existing saved-snapshot projection. It records verified historical target identity, observed Equity and currentLoss, false order authority, and zero order, cancel, close, preview and mutation calls. The separate state observation from 2026-11-28 10:13 JST projects successfully as a STALE SAVED_SNAPSHOT. These are historical observations. The isolated SSH environment did not expose a ready Free Trial refresh configuration, so a new authenticated MCP response was not obtained. No production refresh was invoked.
- [HyroTrader's official MCP FAQ](https://www.hyrotrader.com/faq/hyro-platform/how-can-i-connect-my-hyrotrader-challenge-to-claude/) documents read Agent Tokens for challenges on Hyro Terminal. This establishes the common authentication mechanism for the platform, but the selected paid account's token authorization, tool schemas and returned fields are untested. The existing trial refresh labels plan/size as trial display text and is not a generic paid adapter. Do not put a paid ID through it and adopt its labels. [HyroTrader Terms](https://www.hyrotrader.com/terms-and-conditions/) distinguish point-of-entry terms and later funded agreements.

### Account field and loss authority

| Field | Evidence and integration decision |
| --- | --- |
| Account identity | Trial challenge/stage binding historically verified. Paid account ID, immutable link between challenge and stage, purchased rule fingerprint/version, phase number, currency and nominal size remain unverified. Stage type such as evaluation is not a phase number. The size label is fixed in the Trial UI. The stage initialBalance mapping is a candidate, not observed size authority in the audited archives. |
| Balance | Current balance not present in the observed artifacts or emitted by the Trial refresh. The generic MCP adapter's balance field is tagged HYRO_MCP_MOCK_NOT_OFFICIAL. Initial balance and equity cannot fill this gap. |
| Equity and currentLoss | Present in archived provider observations. The Trial refresh maps stage metrics equity/currentEquity fields, but its receipt time is not a provider ledger timestamp. The units and calculation basis of archived currentLoss were insufficient for a Runtime floor or remaining buffer. |
| Realized PnL | Candidate is `get_stage_trades` closed trade `netPnl` and `closedAt`. The trial implementation aggregates at most five pages by UTC dates. The audited records do not establish a current complete account ledger, trade-time contract version, funding/fee completeness, or reconciliation to balance. |
| Unrealized PnL | No observed authoritative value in the audited projection. Generic adapter position decoding is a fixture boundary. Archived position counts establish no PnL field semantics and do not establish a current flat account. |
| Fees | [Daily drawdown FAQ](https://www.hyrotrader.com/faq/rules/how-is-the-5-daily-drawdown-calculated/) states that the public daily equity calculation includes fees and open PnL. No observed account-level fees/funding ledger, sign convention or net/gross reconciliation. Configured instrument fee rates and entry fees are separate from booked trading fees. |
| Daily Loss reset | Public fixed daily floor uses the 00:00 UTC (09:00 JST) opening equity minus the contract percentage of initial balance. No observed start-of-day Equity, provider reset event, exact contract applicability or complete intraday series. Do not use the first received tick as the opening observation. |
| Maximum Loss | [Official static drawdown explanation](https://www.hyrotrader.com/blog/what-is-trailing-drawdown/) describes a fixed floor from starting balance for current programs. The paid account's measurement field (Equity or balance), fee handling and version applicability remain unverified. Do not transplant public current conditions into historical or trial contracts. |

### Task 5 / Account Status readiness

- The isolated PAPER runtime in Task 5 is a separate, exchange-free test composition. Its applicability depends on a verified account-to-contract binding, supported formula and measurement basis, a coherent fresh fee-net ledger and an attested daily baseline. Do not bind the HyroTrader Trial/Paid accounts to this internal PAPER authority. The archived read model is historical and carries no order or Runtime authority.
- Existing `/api/bot/status` supplies the NORMAL account view. A distinct PROP panel can consume operator-authenticated `/api/prop-accounts/hyro-trial/saved-snapshot`, its existing read-only refresh, and `/api/prop-accounts/hyro-trial/observation/read-model` when scoped. Keep provider, redacted target, source, timestamp, freshness and unavailable fields visible. Do not overwrite the NORMAL balance or mode and do not treat Task 5's PAPER protection status as the Hyro account status.
- Validation: 117 isolated backend tests and 11 subtests passed for MCP connection/allowlisting, trial/observation API, Account Status and the Task 5 runtime. Both historical projections were checked from saved evidence. Runtime activation, paid account fetch and fresh trial fetch remain unverified. No executable changes were needed.
- Remaining input: authorized use of a scoped read-only Agent Token and target binding via the existing secure configuration, plus redacted paid Hyro Terminal contract evidence showing version, exact phase, size/currency, and loss/funding/fee terms. Credentials and raw IDs do not belong in logs or Knowledge Hub. If the MCP read inventory does not expose the opening baseline and reconciled ledger, obtain provider-confirmed fields before Runtime activation.

## Final PROP UI integration and account readiness / Task 6 of 6

`TASK_ID=TRADINGAI-DD-PROP-FINAL-INTEGRATION-6`

`SPEC_ID=TRADINGAI-PROP-CHALLENGE-AUTO-CONFIG-PRE-BREACH-PROTECTION-V1`

The Task 6 baseline includes Task 5A at `e241e6f367cc7b92793b418977dac61f340fdfcc`. The existing `frontend/dist/index.html` change was preserved.

- Money Management owns the selected Trial/Paid view for all five PROP tabs. The paid public catalog and the existing scoped protection editor supply paid contract version, nominal size/currency, phase, local draft and saved status. Switching to Trial holds the paid editor state without copying its protected settings. The Trial view represents unknown contract rules as UNVERIFIABLE and has no runtime protection controls. No HyroTrader account inherits TradingAI internal PAPER or KuCoin data.
- `createPropIntegration` projects the versioned `tradingai-prop-ui-context/v1` read model. Consumers should use `selection` for catalog choices, `verifiedAccountContext` for historical Trial evidence only, and `runtimeEffectiveContext` for an independently verified runtime binding. Current monetary fields and the selected external account ID remain null. The context exposes contract, account-data, connection and runtime application states, warning/block/position states, last evaluation, last successful observation and provenance. Account Status UI and backend routes were left unchanged.
- The observation GET is scoped to Trial and uses the existing authenticated read-model validator and `/api/prop-accounts/hyro-trial/observation/read-model`. The stored read dated 2026-11-28 was revalidated as STALE. It can show historical equity and the reported currentLoss without assigning it a unit or using it to calculate protection. The date is the underlying observation time. The worktree environment still had no ready configuration for a new authenticated Hyro read.
- The Task 5 `GET /api/prop/paper-protection/status` is used read-only. A response of NOT_APPLIED is displayed. Applied/active isolated PAPER states cannot be projected onto an unbound Hyro context. Monitoring leaves actual balances, PnL, fees, floors and buffers UNKNOWN and presents the published paid-program formulas as references separate from Trial. ANALYSIS reads the shared contract, draft margins, selected scenario and data quality, with personal performance metrics gated on actual PROP data.
- SIMULATION keeps the existing personal MM risk graphs and adds deterministic local warning, entry STOP, open-position action-required, post-daily-reset, maximum-loss and missing-data scenarios. Scenario results follow the selected rule, nominal size, current AUTO/CUSTOM draft and ON/OFF settings. Scenario labels, reference amounts and chart values stay separate from any observed values. No Runtime or account write was added; no ACTIVATE/RESTART controls are exposed.
- Outstanding items are a fresh account-scoped Trial read, a paid Hyro Terminal read, purchased-contract identity/version/phase/currency, reconciliation of balance/equity and fee/funding-aware PnL, and attested daily/maximum-loss inputs. The current UI can be reviewed and handed off to Account Status with read-only scope. Runtime authorization and real-account readiness need independently verified evidence.
## Cursor resume verification / Task 6

`TASK_ID=TRADINGAI-DD-PROP-CURSOR-RESUME-20261206`

Resume checked the existing worktree `/home/joe4410joe/tradingai_prod_v1.worktrees/dd-mm-ui-restructuring` on `feature/dd-mm-ui-restructuring` at `e241e6f367cc7b92793b418977dac61f340fdfcc` (Task 5A). Tasks 1 through 5A are in that history. Task 6 was already implemented as uncommitted files on that baseline. This resume verified that work and did not reimplement it. `frontend/dist/index.html` stays unstaged; it only retargets built asset names and was already dirty before Task 6.

### Resume record

- `TASK_6_RESUME_STATE=VERIFIED_UNCOMMITTED_IMPLEMENTATION`
- `CURRENT_WORKTREE_HEAD` before this commit: `e241e6f367cc7b92793b418977dac61f340fdfcc`
- `IMPLEMENTED_FEATURES`: five PROP tabs; Free Trial and Paid Challenge selection with paid draft retention; `tradingai-prop-ui-context/v1`; overview protection summary; Trial configuration held as UNVERIFIABLE; monitoring shows read-only `NOT_APPLIED` and unknown current balances; local scenarios update from the selected draft; analysis keeps contract, draft margins, scenario, and data quality separate from observed values.
- `TEST_RESULTS`: 27 related PROP view unit tests passed. Vite production build passed with output directory `/tmp/tradingai-dd-prop-task6-build-20261206` so `frontend/dist` was not rewritten. Playwright `dd-mm-ui-reorganization.spec.js` passed 4 tests, including Trial/Paid scope separation and zero non-GET calls. `dd-mm-ui-visual-acceptance.spec.js:185` still fails because `.mm-before-after-primary` is hidden. That assertion is unchanged and was already recorded as a pre-Task-6 NORMAL failure.
- `UNRESOLVED_ITEMS`: no fresh Free Trial MCP read in this environment; paid Hyro Terminal read unverified; purchased contract identity unverified; Account Status screens still use their existing routes; isolated PAPER runtime remains not applied to HyroTrader.
- `ACCOUNT_STATUS_HANDOFF_STATUS`: the versioned read model is available from `createPropIntegration`. Account Status UI and backend routes were not changed. Historical Trial equity and currentLoss are not current account values and are not protection inputs.

`PROP_RUNTIME_APPLICATION=NOT_APPLIED`

`PRODUCTION_CHANGED=NO`

`CANONICAL_MAIN_CHANGED=NO`

`REAL_ORDER_EXECUTED=NO`

## Task 6 full revalidation / R2

`TASK_ID=TRADINGAI-DD-PROP-TASK6-FULL-COMPLETION-R2`

`TASK6_FULL_REVALIDATION=PASS` for the Money Management PROP UI contract. Live HyroTrader reads remain unverified, so account connection is not PASS.

Baseline `746159d01c0701278cb126ab0ef5ec5e9c55eb82`. The pre-existing `frontend/dist/index.html` asset-pointer diff stayed unstaged. The production build used `/tmp/tradingai-dd-prop-task6-r2-build`.

### Requirement matrix

- Five tabs stay on one PROP context. Paid overview now carries `data-prop-screen="OVERVIEW"`.
- Free Trial and Paid Challenge do not share protection drafts. Trial configuration stays UNVERIFIABLE and draft-only, with optional protection OFF. Returning to the paid editor restores the in-progress CUSTOM STOP.
- `createPropIntegration` exposes `selectedContractContext`, `verifiedAccountContext`, `runtimeEffectiveContext`, contract rule status, data quality, configuration status, validation, saved-locally, validated, and `runtimeApplied=false`.
- Historical Trial equity stays in the historical section. Current balance, equity, PnL, fees, floors, and buffers stay UNKNOWN. `currentLoss` is not a remaining buffer.
- Paid loss limits shown beside those unknowns are `PUBLIC REFERENCE` and `appliedToAccount=false`.
- Simulation keeps the local scenario controls and the existing paid risk graphs, and is labeled SIMULATION ONLY / NOT RUNTIME APPLIED. Reference cash is USD NOMINAL, not an observed account currency.
- Account Status screens and backend routes were not changed. Work C can read `tradingai-prop-ui-context/v1` from `createPropIntegration`. No new backend route was added.

### Tests

- 27 related PROP view unit tests passed.
- Playwright `dd-mm-ui-reorganization.spec.js` passed 4 tests, including the Trial/Paid round trip.
- `dd-mm-ui-visual-acceptance.spec.js:185` still fails because `.mm-before-after-primary` is hidden. The same assertion failed before this revalidation. This change does not edit that NORMAL overview block.

### Known limitations

- Free Trial current MCP connection: UNVERIFIED. The 2026-11-28 read remains STALE historical evidence.
- Paid Challenge current connection: UNVERIFIED.
- `PROP_RUNTIME_APPLICATION=NOT_APPLIED`.
- Production and canonical main were not changed. No order was sent.


## Task 7 canonical integration readiness

`TASK_ID=TRADINGAI-DD-PROP-TASK7-CANONICAL-INTEGRATION-READINESS`

`TASK7_RECONCILIATION_RESULT=PARTIAL`

`CANONICAL_HEAD=3e66363ef43f1926a633e971be24d1d5414e82f5` on local `main`. That checkout is 77 commits behind `origin/main` `1447170e2a3ac0a89922276af111387acdde1feb` and has uncommitted Work AA / live-trading edits. Those edits were not staged, reset, or copied.

`SOURCE_HEAD=9934ff6ec9c340eec4a8cc5645f66d21b6ad4ce5`. `origin/main` is an ancestor. The branch is a fast-forward of 10 commits from `origin/main`, and those 10 commits contain the Money Management / PROP work through Task 6 R2. Local canonical `3e66363` is an ancestor of the source, so the source also contains the 77 commits that are not checked out on the dirty main tree.

### Integration candidate

- `INTEGRATION_BASE=1447170e2a3ac0a89922276af111387acdde1feb`
- `INTEGRATION_SOURCE_HEAD=9934ff6ec9c340eec4a8cc5645f66d21b6ad4ce5`
- Do not fast-forward the dirty canonical checkout. Preserve its uncommitted files first.
- Approved integration, in a clean worktree only: fast-forward `origin/main` to `9934ff6`. No merge or rebase is required.
- Exclude the unstaged `frontend/dist/index.html` asset-pointer diff in the DD worktree.
- `SHARED_PATH_REVIEW_REQUIRED=Bot/engine/execution_engine.py`. Task 5 adds a paper-only `paper_prop_protection` gate on top of `origin/main`. The canonical checkout has a separate uncommitted +104 line edit on the older base. Those two edits were not combined.

### Conflicts

Canonical uncommitted tracked files that `origin/main` also changes: `Bot/engine/execution_engine.py`, `backend/api/bot_api.py`, `backend/auto_market_selection/live_status_consistency.py`, `backend/bot_manager/bot_manager.py`, `backend/execution/kucoin_trade.py`, `backend/money_management/loss_runtime_hook.py`, `frontend/dist/index.html`, `tests/conftest.py`, `tests/test_money_management_loss_runtime_hook.py`. Ownership of those uncommitted edits is Work AA / the canonical checkout, not this DD branch. Account Status screens are not in the 10-commit file list. `createPropIntegration` remains the `tradingai-prop-ui-context/v1` handoff.

### Tests at 9934ff6

- Temporary Vite build: `/tmp/tradingai-dd-prop-task7-build`.
- PROP view unit tests passed.
- Playwright `dd-mm-ui-reorganization.spec.js`: 4 passed.
- `dd-mm-ui-visual-acceptance.spec.js` is absent at canonical `3e66363` and present at `origin/main`. On the DD branch the line 185 failure remains `.mm-before-after-primary` hidden. It was recorded before Task 7 and Task 7 did not change that NORMAL block. The CSS rule sets `display: grid`; the element is present and not `display: none`.

`PROP_RUNTIME_APPLICATION=NOT_APPLIED`

`CANONICAL_MAIN_CHANGED=NO`

`PRODUCTION_CHANGED=NO`

`REAL_ORDER_EXECUTED=NO`


## Task 7 continuation / clean integration path

`TASK_ID=TRADINGAI-DD-PROP-TASK7-CONTINUATION-1`

Remote `origin/main` is still `1447170e2a3ac0a89922276af111387acdde1feb`. Local canonical `main` remains `3e66363ef43f1926a633e971be24d1d5414e82f5` with its uncommitted Work AA checkout untouched.

A detached verification worktree `/home/joe4410joe/tradingai_prod_v1.worktrees/dd-prop-task7-clean-ff` fast-forwarded from `origin/main` to the DD head. Recommended path is that clean worktree. Do not update the dirty canonical checkout.

Work AA ownership stays on the canonical checkout. No stash, reset, commit, or move was applied there. Some untracked files match `origin/main` blobs. `live_order_intent.py`, `runtime_state_contract.py`, and three `test_work_aa_*` files differ and stay in place. `Bot/engine/execution_engine.py` in that checkout is an older body than `origin/main`; the DD branch only adds the paper-only `close_prop_paper_position` path and does not remove origin's exchange protective-stop confirmation.

`tests/test_prop_paper_protection.py`: 14 passed. No live order and no runtime activation.


## Task 8 canonical main integration

`TASK_ID=TRADINGAI-DD-PROP-TASK8-CANONICAL-INTEGRATION`

`TASK8_INTEGRATION_RESULT=PASS`

`INTEGRATION_SOURCE=205f2ec355e6c4da40ca0583a3558841afbdb85f`

`REMOTE_MAIN_BEFORE=1447170e2a3ac0a89922276af111387acdde1feb`

`REMOTE_MAIN_AFTER=205f2ec355e6c4da40ca0583a3558841afbdb85f`

Fast-forward push to `git@github.com:joe4410joe441044-cmyk/tradingai_prod_v1.git` `refs/heads/main`. No force. The dirty canonical checkout stayed at `3e66363ef43f1926a633e971be24d1d5414e82f5`. Work AA uncommitted files were not staged, stashed, reset, or deleted.

Tests reused because the integrated code is unchanged from the prior acceptance: 27 PROP view unit tests, 4 Playwright PROP tests, and 14 paper-protection backend tests. `dd-mm-ui-visual-acceptance.spec.js:185` remains the pre-existing hidden `.mm-before-after-primary` failure.

`PRODUCTION_STATUS=NOT_CHANGED`

`PROP_RUNTIME_APPLICATION=NOT_APPLIED`

`NEXT_ACTION=Do not reset or checkout the dirty canonical working tree. This handoff note is on the feature branch and was not pushed.`


## Task 9 production readiness

`TASK_ID=TRADINGAI-DD-PROP-TASK9-PRODUCTION-READINESS`

`TASK9_PRE_DEPLOY_VERDICT=PASS`

`REMOTE_MAIN_HEAD=205f2ec355e6c4da40ca0583a3558841afbdb85f`

Production backend is the release symlink `/home/joe4410joe/tradingai_prod_v1.backend-current`, currently the 2026-11-29 tree `dd-dda-ff02-full-ui-802790a-20261129`. It is not `origin/main`. nginx serves `/home/joe4410joe/tradingai_prod_v1/frontend/dist` from the dirty canonical checkout. `tradingbot.service` was active and was not restarted.

The isolated frontend build of the origin/main source passed at `/tmp/tradingai-dd-prop-task9-build`. `f1f4539` changes only this handoff. This readiness note is also docs-only and is not pushed. The production Knowledge Store was not written.

Deploy must use a new release directory and switch the backend symlink and nginx root. Do not reset the canonical checkout and do not copy its uncommitted Work AA files into the release. Rollback is the previous symlink target plus the previous nginx root. Runtime activation remains not applied.


## Task 10 production deployment

`TASK_ID=TRADINGAI-DD-PROP-TASK10-PRODUCTION-DEPLOYMENT`

`SOURCE_COMMIT=205f2ec355e6c4da40ca0583a3558841afbdb85f`

Isolated release `/home/joe4410joe/tradingai_prod_v1.releases/dd-prop-205f2ec-20261207` is now the backend and frontend symlink target. The previous backend release `dd-dda-ff02-full-ui-802790a-20261129` and previous frontend release `73b35fb-ff02-final-production` remain on disk for rollback. The canonical checkout and Work AA uncommitted files were not modified. This note was not pushed. The production Knowledge Store was not written.

`PROP_RUNTIME_APPLICATION=NOT_APPLIED`

`REAL_ORDER_EXECUTED=NO`

## Autonomous final completion

`TASK_ID=TRADINGAI-DD-MM-PROP-AUTONOMOUS-FINAL-COMPLETION`

`PROTOCOL_ID=TRADINGAI-KNOWLEDGE-HUB-HANDOFF-NOTIFICATION-V1`

The NORMAL overview comparison was hidden because `.mm-before-after-primary` sat inside the closed `details.mm-overview-secondary`. It is now in the primary overview. The Basic MM card was also inside the closed survival group; that group is open so the card summary is visible. `dd-mm-ui-visual-acceptance.spec.js` priority overview passed after the change.

PAPER protection, Hyro connection, and PROP live protection are separate fields. Paper status is ACTIVE, INACTIVE, BLOCKED, NOT_APPLIED, or UNKNOWN, and only a PAPER PROP payload can make it ACTIVE or BLOCKED. A saved Trial snapshot is HISTORICAL_ONLY. Paid Hyro connection stays UNVERIFIED. The sample dashboard and Account Status surfaces say Hyro connection UNAVAILABLE. PROP live protection stays NOT_APPLIED. No field implies another. No new external authorization was requested or performed.

`RESUME_ID=TRADINGAI-DD-MM-PROP-FINAL-RESUME-1`

`CURRENT_PHASE=LOCAL_ACCEPTANCE_CONTINUED`

The paid PROP overview now shows Paper Protection, Hyro Connection, and PROP Live Protection from the same projection as the status banner. Release and restart text follow the PAPER payload and still say live protection is not applied. Max Loss per Trade remains NOT_APPLIED because the PAPER apply contract only binds daily and maximum bands.
`CURRENT_PHASE=LOCAL_ACCEPTANCE`

`PRODUCTION_RELEASE=dd-prop-205f2ec-20261207`

`PRODUCTION_CHANGED=NO`

Account Status keeps the Hyro sample on a separate read-only surface, and the isolated PROP demo is not part of the normal account switch. Dashboard trade settings were not changed.

Production release remains `dd-prop-205f2ec-20261207`. This commit is local to `feature/dd-mm-ui-restructuring` and is not pushed. The production Knowledge Store was not written.

`PROP_LIVE_RUNTIME=NOT_AUTHORIZED`

`REAL_ORDER_EXECUTED=NO`

`NEXT_ACTION=Approve a push, a production release, or a Hyro read-only authorization only as separate decisions.`

`PER_TRADE_PAPER=IMPLEMENTED`

Max Loss per Trade uses a confirmed PAPER close: positive net loss, fees included, closed at or after the protection was applied. The same trade id is judged once. A zero band or OFF does not block. A stop uses PROP_PROTECTION_STOP and releases only through operator review. Restart does not judge that same close again. Hyro paid connection remains UNVERIFIED. Live protection remains NOT_APPLIED.

## Final integration release candidate

`TASK_ID=TRADINGAI-DD-MM-PROP-FINAL-INTEGRATION-RC-1`

`RC_NAME=DD-MM-PROP-FINAL-RC`

`RC_SCOPE=NORMAL_MM_AND_PROP_PAPER`

`CANONICAL_BASE=205f2ec355e6c4da40ca0583a3558841afbdb85f`

`ORIGIN_MAIN_RELATION=FAST_FORWARD`

`PRODUCTION_BASELINE=dd-prop-205f2ec-20261207`

`PRODUCTION_HEALTH=ok`

`BOT_STATE=STOPPED`

The DD branch contains origin/main and does not rewrite other worktrees. Canonical checkout `3e66363` and Work AA remain untouched. Production was read only.

Judged PAPER close ids can be stored in an explicit dedup file supplied to `PaperPropProtection`. A new process with that file does not stop again on the same close. Profit and an open position inside the contract limits do not create a per-trade stop. Hyro paid connection stays UNVERIFIED. PROP live protection stays NOT_APPLIED.

Rollback of this candidate is reverting the DD branch to `205f2ec`. The running production symlinks stay on `dd-prop-205f2ec-20261207` until a separate deploy approval.

`READY_FOR_INTEGRATION=YES`

`READY_FOR_PRODUCTION=NO`

`PRODUCTION_KNOWLEDGE_STORE_WRITE=NO`

## Production integration binding

`TASK_ID=TRADINGAI-DD-FINAL-PRODUCTION-INTEGRATION-1`

Startup records the PAPER dedup path and does not create a Hyro account. A protection service is bound only when one already exists. Live mode stays unbound.

`DEDUP_PATH=/home/joe4410joe/tradingai_prod_v1.runtime/prop-paper/judged-closes.json`


## Production acceptance 2026-12-09

`TASK_ID=TRADINGAI-DD-FINAL-PRODUCTION-INTEGRATION-1`

`RC_COMMIT=193acb5` is contained in deployed `7658a23f13bcce9b8bca46bab81829ef30a26ff0`.

`ORIGIN_MAIN_BEFORE=205f2ec355e6c4da40ca0583a3558841afbdb85f`

`ORIGIN_MAIN_AFTER=7658a23f13bcce9b8bca46bab81829ef30a26ff0`

`PRODUCTION_RELEASE_BEFORE=dd-prop-205f2ec-20261207`

`PRODUCTION_RELEASE_AFTER=dd-prop-7658a23-20261209`

Fast-forward push only. Canonical checkout remains `3e66363` with Work AA dirty. Rollback paths point at the previous release.

Health returned ok after restart. Public index serves `index-Be6XRnLU.js`. Bot stayed STOPPED. Prop paper status without a session is 401. No real order was sent.

Production UI: NORMAL overview, configuration, and monitoring rendered. PROP five tabs rendered. Paper protection UNKNOWN, Hyro connection UNVERIFIED, live protection NOT_APPLIED. Account Status shows PAPER mode and LIVE inactive. Dashboard shows STOPPED and PAPER, and asks for operator login before operation control. The Hyro sample authority rows are in the release bundle and were not mounted on Dashboard or Account Status.

Dedup file was not created. The running process has no bound paper protection service, so restart persistence of judged closes was not measured. Unit tests of the engine remain the code evidence. Do not treat this as a running dedup connection.

`PRODUCTION_KNOWLEDGE_STORE_WRITE=NO`


## Internal PAPER prop runtime 2026-12-09

`TASK_ID=TRADINGAI-DD-INTERNAL-PAPER-PROP-RUNTIME-COMPLETION-1`

TradingAI PAPER is the in-process simulator: simulated orders, fills, positions, and closes. It is not a Hyro account and not an external paper account. No new paper account was created.

The shared close boundary is `ExecutionEngine.close_position`. When a position was opened under an explicitly bound PROP PAPER service, that settled close is queued for protection. Fee on this simulator is an explicit zero included in the booked price PnL. NORMAL PAPER has no protection service and is unchanged.

Startup still only records the dedup path and returns `INTERNAL_PAPER_NOT_PROP`. A service is created only by `bind_internal_paper_prop_runtime` with authority `PROP_PAPER`. Production was not restarted and was not bound.

Isolated tests: per-trade stop on a 45 USDT settled close, operator restart clears the latch and keeps the judged id, a new process restores the id and rejects the duplicate, a new id can stop again, profit and an open position do not create a per-trade stop, OFF and zero do not consume ids, daily and maximum still follow equity loss. Dedup file is created only in the test temporary directory.

Dashboard and Account Status render trading mode, MM status, paper protection, Hyro `UNVERIFIED`, and PROP live `NOT_APPLIED` without replacing the pages by the Hyro sample preview. Scratch frontend build passed. It was not installed over the production release.

`PRODUCTION_RELEASE_STILL=dd-prop-7658a23-20261209`

`ORIGIN_MAIN_PUSH=NOT_DONE`

`PRODUCTION_KNOWLEDGE_STORE_WRITE=NO`

## Safe late binding 2026-12-09

`TASK_ID=TRADINGAI-DD-PROP-PAPER-SAFE-LATE-BINDING-1`

`APPROVED_DESIGN=SAFE_LATE_BINDING`

The dedicated flat-engine refusal stays. An occupied internal paper engine binds only when late binding is explicit. `bind_internal_paper_prop_runtime` sets that path when the engine already has history, orders, fills, or a position. A pending order still refuses with `LATE_BIND_PENDING_ORDER`.

On first attach, existing trade, fill, and order ids are excluded. Open position ids are pre-existing. They are not judged as new per-trade subjects. Their normal close and emergency close stay available. Entries after the bind are stamped with the protection generation and account id, and only a matching close is judged.

Daily and maximum loss keep the equity baseline. Late binding does not zero past PnL. Per-trade judges only confirmed closes of post-activation entries. OFF and 0 stay disabled.

Persistence schema `prop-paper-late-binding-v1` stores the bind time, generation, excluded ids, pre-existing ids, subject ids, judged ids, stop state, and operator resume revision. A new process restores the stop until operator restart. Corrupt JSON stays corrupt and the service reports `UNVERIFIED`. An account mismatch does not overwrite the file. NORMAL authority detaches the service and keeps the file. Rebind restores the same generation and history.

Display states are `NOT_APPLIED`, `READY`, `ACTIVE`, `STOPPED`, and `UNVERIFIED`, taken from `protectionDisplayStatus`. A saved setting alone is not ACTIVE. Hyro stays `UNVERIFIED`. PROP live stays `NOT_APPLIED`.

Isolated tests passed: late binding, internal runtime, paper protection, runtime binding, and the paper pipeline (37). Frontend source tests passed (55). Scratch build `/tmp/dd-late-bind-ui-20261209` (`index-DNHNkFSf.js`) was not installed.

Production was not restarted, not bound, and not deployed. Observed symlinks at this note: backend `dc-runtime-timeout-7ccd265-20261209`, frontend `dc-production-ui-ff1fb3a-20261209`. Those belong to other workstreams. Canonical checkout HEAD was `9f6ba7c` and its dirty Work AA files were left as they were.

`ORIGIN_MAIN_PUSH=NOT_DONE`

`PRODUCTION_KNOWLEDGE_STORE_WRITE=NO`

`REAL_ORDER_EXECUTED=NO`

## Final reconciliation 2026-12-09

`TASK_ID=TRADINGAI-DD-FINAL-RECONCILIATION-RELEASE-1`

`94031b8` is the Work DD late-binding commit. Its parent is `fb8d05d`. It exists only on local `feature/dd-mm-ui-restructuring`. `origin/main` remains `7658a23`, which is an ancestor, so the branch is three commits ahead and can fast-forward. The commit is not on the remote. Canonical `main` `f3c6e37` does not contain it.

This documentation commit names that implementation as the release candidate and does not change the engine or UI.

Measured production symlinks are backend and frontend `dc13a-dddb8f9-20261209`. Local `/health` returned ok. This candidate was not deployed, the service was not restarted, and paper protection was not bound. The production dedup file was absent. The checked runtime knowledge-store path was absent and was not written.

`ORIGIN_MAIN_PUSH=NOT_DONE`

`PRODUCTION_KNOWLEDGE_STORE_WRITE=NO`

`REAL_ORDER_EXECUTED=NO`

## MM header cleanup 2026-12-11

`TASK_ID=TRADINGAI-DD-PAPER-PROP-UI-PRODUCTION-COMPLETION-1`

Safe late binding from `94031b8` / `3e7a394` stays in place. No new paper account and no production protection bind.

The Money Management opening summary is now a grid: 現在のモード, 取引状態, MM適用, 資金, 有効ルール. Technical codes, including `PROP_CONTRACT_AUTHORITY_NOT_CONNECTED` and root blocker codes, stay inside PROFILE & RUNTIME DETAILS and ROOT BLOCKER DETAILS. The repeated explanation that MM OFF is not TRADING READY stays in that details region.

PROP protection, Hyro, and PROP LIVE are separate cells. Japanese labels are 未適用, 未確認, or 未接続. Raw status values remain in the collapsed reading note. Production runtime stays NOT_APPLIED until an explicit PROP_PAPER authority exists.

`REAL_ORDER_EXECUTED=NO`
