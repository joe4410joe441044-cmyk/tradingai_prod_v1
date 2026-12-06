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
