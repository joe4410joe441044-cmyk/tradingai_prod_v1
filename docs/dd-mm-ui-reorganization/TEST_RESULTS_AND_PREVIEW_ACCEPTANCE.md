# DD Money Management UI Reorganization — Test and Preview Acceptance

Date: 2026-12-05 (Asia/Tokyo)

## Build and static checks

- Vite production build: PASS (`816 modules transformed`).
- Changed-file ESLint: PASS.
- Repository uses JavaScript/JSX and has no separate TypeScript/typecheck script: NOT APPLICABLE.
- `git diff --check`: PASS.
- Non-blocking build advisory: the main bundle is larger than 500 kB.

## Tests

- Targeted Money Management tests: 47/47 PASS.
- Full frontend regression: 1798/1798 PASS with the repository-required `TRADINGAI_FRONTEND_NODE_MODULES` environment variable.
- PROP Account JSX tests that fail without the required environment variable: 12/12 PASS under the correct test environment.
- Isolated Playwright acceptance: 1/1 PASS.

## Ten-screen browser acceptance

| Profile | Screen | Result | Authority handling |
|---|---|---|---|
| NORMAL | MM Overview | PASS | Existing production-integrated view model. |
| NORMAL | Configuration | PASS | Existing MM API contract and draft/save controls retained. |
| NORMAL | Monitoring | PASS | PAPER/LIVE monitoring authority remains explicit. |
| NORMAL | Simulation | PASS | Existing isolated simulation workspace. |
| NORMAL | Analysis & Projection | PASS | Existing statistics/projection/history workspace. |
| PROP | MM Overview | PASS | PROP-only UNKNOWN / NOT CONNECTED facts. |
| PROP | Configuration | PASS | Provider → Challenge → Phase → Account isolated persistence. |
| PROP | Monitoring | PASS | Dedicated read-only availability screen; runtime is not connected. |
| PROP | Simulation | PASS | Dedicated NOT IMPLEMENTED screen; no NORMAL configuration reuse. |
| PROP | Analysis & Projection | PASS | Dedicated NOT IMPLEMENTED screen; no fabricated statistics. |

The browser test clicked both profile controls and all five tabs, asserted the active panel, captured page-level JavaScript errors, and counted mutating API methods. Result: zero page errors and zero POST/PUT/PATCH/DELETE requests during profile/tab navigation.

## Preview

- Config: `frontend/vite.dd-mm-preview.config.js`
- Bind: `127.0.0.1:5176`
- Route: `/money-management`
- HTTP root: 200
- HTTP Money Management route: 200
- Production API proxy: NONE
- Existing 5175 process: not running on the server at discovery; no process was stopped.

## Safety

- Production source mutation: NONE.
- Canonical main mutation: NONE.
- Production service restart: NONE.
- Runtime start/stop: NONE.
- SavedMode mutation: NONE.
- MM configuration mutation in Production: NONE.
- Order/position calls: ZERO.
