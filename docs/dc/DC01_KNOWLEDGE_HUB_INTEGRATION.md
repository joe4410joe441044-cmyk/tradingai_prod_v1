# DC-01 · PHASE C — Knowledge Hub Integration

## BC existing implementation (investigated, read-only)

- `backend/knowledge_hub/` — fully implemented offline: `knowledge_store.py` (SQLite), `source_collector.py`, `provenance.py`, `continuous_sync/` (sync_engine, checkpoint, git_change_detector, worktree_tracker), `chatgpt_import/`, `chatgpt_sync/`, `cursor_report_import.py`, `advisor_supervisor_connection.py`, `operator_authorization.py`, `operator_ops.py`, `partial_import.py`, `record_approval.py`, `report_collector.py`.
- Store: `/home/joe4410joe/tradingai_prod_v1/logs/runtime/knowledge_hub/knowledge_store.sqlite3` (schema `tradingai-knowledge-store/v1`). **Not deleted, not re-initialized.**

## G12 Production Knowledge Store

- Implemented but **never executed with `apply=True`** (comments confirm the task never calls it).
- `run_g12_production_import` / `run_authorized_import` in `production_ingest.py`; authorization = HMAC-SHA256 (`TRADINGAI_G12_APPROVAL_HMAC_KEY`) **or** `EXISTING_OPERATOR_LOGIN` (session+CSRF+single-use `ApprovalLedger`).
- `TargetGuard` rejects non-canonical targets + symlink bypass; `create_pre_import_backup` snapshots before import.

## G13

- **Absent** (0 matches). No spec, no code → `NOT_IMPLEMENTED`. DC does not invent G13.

## Feature reuse mapping (DC required → existing)

| DC required | Existing | Reuse |
|---|---|---|
| Source Registry | none named (`source_collector.py`, `source_truth.py` are closest) | NEW |
| Workstream Registry | `docs/ai/PROJECT_STATE.yaml` (loaded by `project_truth.py`) | REUSE (extend) |
| Project State Index | none named (functional equivalent = `PROJECT_STATE.yaml`) | NEW (alias/index) |
| Incremental Sync | `continuous_sync/sync_engine.py`, `sync_checkpoint.py` | REUSE |
| Version History | `knowledge_store.py` `version_id`/`superseded_by`/`HISTORICAL` | PARTIAL reuse |
| Provenance | `provenance.py` | REUSE |
| Handoff Intake | `integration/handoff.py`, `cursor_report_import.py` | PARTIAL reuse |
| Sync Status | `SyncReport`/`SyncPreview`, `sync_checkpoints.last_import_status` | REUSE |
| Failure Recovery | atomic transactions + `PARTIAL_IMPORT_ROLLED_BACK` + G12 backup | PARTIAL reuse |

## Conflict avoidance with BC

- DC does **not** modify `backend/knowledge_hub/` or any BC-owned file.
- Any BC-owned change would be designed as an **independent integration contract**, not performed in this DC worktree.
- DC only reads the Knowledge Hub status and reflects it in the read-only API (`/api/development-command/knowledge`).

## Reuse confirmation

- `KNOWLEDGE_HUB_REUSE_CONFIRMED = YES` (store + collectors + provenance + incremental sync + sync status are reusable without modification).
- New work needed only for the missing named components (Source Registry, Project State Index) — deferred to a BC-owned integration contract, not implemented here.
