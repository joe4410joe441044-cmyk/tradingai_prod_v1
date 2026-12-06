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
