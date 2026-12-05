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

