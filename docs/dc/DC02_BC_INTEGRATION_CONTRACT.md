# DC-02 — Source Registry & BC Integration Contract (Phase H)

## Roles

| Concern | Owner |
| --- | --- |
| Knowledge Ingestion | BC |
| Source Registry | BC |
| Incremental Sync | BC |
| Provenance | BC |
| Version History | BC |
| Workstream Registry | DC |
| Integration Registry | DC |
| Task Controller | DC |
| Agent Execution | DC |
| Result Collection | DC |
| Development Command UI | DC |

## Boundary

DC does **not** re-implement BC's Knowledge Store. DC's Task Registry is a
separate, DC-owned SQLite store (`logs/dc/tasks.sqlite3`) used only for task
lifecycle. DC reads the Knowledge Store read-only (G12 reconciliation) and
never writes to it.

## Shared contract

- DC reads the Knowledge Store read-only via `file:<path>?mode=ro`.
- DC does not call `run_g12_production_import` or `run_authorized_import`.
- BC owns `G12_PRODUCTION_IMPORT` authorization/execution; DC treats any
  production import as out of scope and reports state only.
- Any change DC needs from BC is recorded as a handoff proposal, not applied.

## Handoff proposals for BC (G13)

1. If BC wants the G12 discrepancy formally closed in the registry, BC should
   produce operator approval evidence (or a no-op confirmation) for the
   `G12_PRODUCTION_IMPORT=NOT_EXECUTED` state.
2. If a real Production G12 import is intended, it must be performed by BC with
   the operator-held HMAC key and the documented backup/audit path — never by
   DC.
