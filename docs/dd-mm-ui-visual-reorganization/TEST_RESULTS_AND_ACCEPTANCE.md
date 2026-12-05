# Test Results and Preview Acceptance

## Automated verification

| Check | Result |
| --- | --- |
| Full frontend regression | PASS — 1809/1809 |
| Final focused MM regression | PASS — 33/33 |
| Changed-scope ESLint | PASS — 0 errors, 0 warnings |
| Production frontend build | PASS — 817 modules |
| Backend MM/API contract regression | PASS — 108 tests, 46 subtests |
| Git whitespace/error check | PASS |
| Visual Playwright acceptance | PASS — 1/1 |
| Production read-only Playwright acceptance | PASS — 1/1 |
| HYRO/App/Account targeted regression | PASS — 68/68 |
| Corrected production bundle smoke | PASS — 1/1 |
| Corrected production HYRO + MM ten-screen acceptance | PASS — 1/1 |
| Browser page errors | 0 |
| Browser non-GET API requests | 0 |

The repository-wide ESLint command still reports 50 pre-existing errors and 6 warnings outside this task's changed scope. No unrelated lint debt was modified or hidden.

## Preview acceptance

- Preview URL: `http://127.0.0.1:5177/money-management`
- Desktop, laptop, tablet, and mobile layouts passed without document-level horizontal overflow.
- Four historical charts and four priority gauges were verified.
- Numeric-to-slider and slider-to-numeric synchronization passed.
- NORMAL and PROP five-tab screens remained isolated.
- Missing authoritative history renders explicit `NO DATA AVAILABLE`/UNKNOWN states; no fake runtime series is synthesized.
- Slider edits remain local drafts until the explicit Save action.

## Evidence

- `evidence/desktop-normal-overview.png`
- `evidence/laptop-normal-overview.png`
- `evidence/tablet-normal-overview.png`
- `evidence/mobile-normal-overview.png`
- `evidence/desktop-prop-analysis.png`
- `evidence/production-desktop-normal-overview.png`
- `evidence/production-desktop-prop-analysis.png`
- `evidence/production-mobile-normal-overview.png`
- `evidence/production-hyro-account-switch-restored.png`

## Backend regression scope

The selected regression covers the UI-facing API, monitoring authority, simulation, entry preview, loss configuration integration, and PROP configuration isolation. Backend source is unchanged relative to the deployed frontend base.

## Production safety verification

- Production URL: `https://tradingai-joe.mooo.com/money-management`
- Corrected HTML/release SHA-256: `2f27c70e567c68cfb7a8bd00b66639775d0d2885200d707b7edb8f3ee1311ad2`
- MM configuration SHA-256 before/after: `1544624935eed0f33f1f647a6bbfcedd94ca74641507367b0fc0b1563f37aea5`
- Saved mode: PAPER revision 22 before/after.
- Runtime: STOPPED / NONE / SIMULATION before/after.
- Position: FLAT; pending order false; real-order authority false before/after.
- Backend service: active with unchanged PID `121338` and unchanged start timestamp.
- Production read-only browser acceptance recorded no page error, console error, unexpected write, or horizontal overflow.

## HYRO build-gate reconciliation

The initial MM artifact used the generic build and omitted the HYRO build-time
keys. It was rolled back before correction. The corrected artifact uses
`npm run build:production`; bundle inspection confirms HYRO enabled, isolated
preview disabled, and API base `/api`. The built artifact displays the
AccountSwitch and preserves the MM UI with zero non-GET requests.
The deployed production asset was downloaded again after the symlink switch and
contains the same enabled=true, preview=false, API=/api compile-time object.
