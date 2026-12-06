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
