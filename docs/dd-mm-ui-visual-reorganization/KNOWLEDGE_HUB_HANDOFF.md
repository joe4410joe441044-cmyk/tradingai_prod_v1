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

- Production source commit: `159f501162efd5d869367b08f488ff45a7a89f0e`
- Artifact: `/home/joe4410joe/tradingai_prod_v1.releases/159f501-dd-mm-ui-visual-20261205-1835/frontend-dist`
- URL: `https://tradingai-joe.mooo.com/money-management`
- Rollback: `/home/joe4410joe/tradingai_prod_v1.releases/af3904b-l3yjeXsD-hyro-prop-ui-latest-recon/frontend-dist`
- Deployment changed only the frontend symlink. Backend restart count for this task is zero.

## Production build gate

Do not use the generic default-off build for production. Use
`npm run build:production`, which preserves the authoritative HYRO production
gate (`enabled=true`, `preview=false`) and `VITE_API_BASE=/api`.
See `PRODUCTION_BUILD_CONTRACT.md`.
