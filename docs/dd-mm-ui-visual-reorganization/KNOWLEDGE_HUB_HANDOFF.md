# Knowledge Hub Handoff

## Authority model preserved

- Saved, effective, and executed state remain distinct.
- UNKNOWN is never displayed as zero.
- Charts use authoritative history only and show explicit no-data states.
- NORMAL MM and PROP configuration remain isolated.
- Simulation and projection remain read-only.
- MM OFF is not presented as a trading-runtime blocker by itself.

## Explicit-save-only contract

The Money Management page disables draft auto-persistence with:

```jsx
useMoneyManagement({ allowDraftPersistence: false })
```

Configuration controls update local draft state. Persistence occurs only through the existing explicit Save action. Browser acceptance must continue to assert zero non-GET requests during ordinary slider and numeric-input interaction.

## Release constraints

- Frontend-only deployment is authorized.
- Backend restart, MM configuration mutation, saved-mode mutation, and real-order execution are not authorized.
- Preserve the active frontend symlink target as the exact rollback reference before switching releases.
- Stop if the active release changes unexpectedly during reconciliation or if rollback cannot be guaranteed.

## Deployed release

- Production source commit: `20cbdde7123ebd14e22ad4d3f2d367489c96c47b`
- Artifact: `/home/joe4410joe/tradingai_prod_v1.releases/20cbdde-dd-mm-ui-hyro-gate/frontend-dist`
- URL: `https://tradingai-joe.mooo.com/money-management`
- Rollback: `/home/joe4410joe/tradingai_prod_v1.releases/af3904b-l3yjeXsD-hyro-prop-ui-latest-recon/frontend-dist`
- Deployment changed only the frontend symlink. Backend restart count for this task is zero.
- The earlier default-off MM artifact was rolled back and is not active.

## Production build gate

Do not use the generic default-off build for production. Use
`npm run build:production`, which preserves the authoritative HYRO production
gate (`enabled=true`, `preview=false`) and `VITE_API_BASE=/api`.
See `PRODUCTION_BUILD_CONTRACT.md`.

## MM header cleanup 2026-12-11

`TASK_ID=TRADINGAI-DD-PAPER-PROP-UI-PRODUCTION-COMPLETION-1`

Safe late binding from `94031b8` / `3e7a394` stays in place. No new paper account and no production protection bind.

The Money Management opening summary is now a grid: 現在のモード, 取引状態, MM適用, 資金, 有効ルール. Technical codes, including `PROP_CONTRACT_AUTHORITY_NOT_CONNECTED` and root blocker codes, stay inside PROFILE & RUNTIME DETAILS and ROOT BLOCKER DETAILS. The repeated explanation that MM OFF is not TRADING READY stays in that details region.

PROP protection, Hyro, and PROP LIVE are separate cells. Japanese labels are 未適用, 未確認, or 未接続. Raw status values remain in the collapsed reading note. Production runtime stays NOT_APPLIED until an explicit PROP_PAPER authority exists.

`REAL_ORDER_EXECUTED=NO`
