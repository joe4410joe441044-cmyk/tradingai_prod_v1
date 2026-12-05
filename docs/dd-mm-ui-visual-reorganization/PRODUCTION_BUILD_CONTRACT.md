# Production Frontend Build Contract

## Required command

Production frontend artifacts must be created with:

```bash
npm run build:production
```

The script intentionally compiles these build-time values without using an
`.env` file:

```text
VITE_API_BASE=/api
VITE_HYRO_TRIAL_OPERATOR_ENABLED=true
VITE_HYRO_TRIAL_OPERATOR_PREVIEW_ENABLED=false
```

The generic `npm run build` command remains available for default-off local
builds, but it is not the production deployment command.

## Why this is required

Vite replaces `import.meta.env` during the build. A production artifact built
without the HYRO values compiles the environment object without those keys, so
`HYRO_TRIAL_OPERATOR_ENABLED` evaluates to false and the Dashboard
`AccountSwitch` disappears.

The previously deployed `af3904b` artifact was inspected and is authoritative
for this contract: HYRO operator enabled, isolated preview disabled, API base
`/api`.

## 2026-12-05 recovery

- The first MM release artifact was found to omit the HYRO build-time keys.
- Production was immediately rolled back to the preserved `af3904b` artifact.
- A corrected artifact was built with `npm run build:production`.
- Bundle inspection confirmed the exact expected values.
- HYRO/App/Account targeted regression passed 68/68.
- Full frontend regression passed 1809/1809.
- Isolated built-artifact browser smoke passed 1/1 and confirmed:
  - `PROP口座 — HyroTrader` AccountSwitch visible.
  - HYRO panel visible after the local display switch.
  - Money Management priority UI remains visible.
  - Non-GET API requests: zero.
- Corrected active release:
  `/home/joe4410joe/tradingai_prod_v1.releases/20cbdde-dd-mm-ui-hyro-gate/frontend-dist`
- Production source commit: `20cbdde7123ebd14e22ad4d3f2d367489c96c47b`.
