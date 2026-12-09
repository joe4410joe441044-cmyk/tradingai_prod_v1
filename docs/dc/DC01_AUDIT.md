# DC-01 · PHASE A — Current Architecture Audit

- TASK_ID: `TRADINGAI-DC-01-INTEGRATED-FOUNDATION-V1`
- WORKSTREAM: `DC`
- Audited worktree: `/home/joe4410joe/tradingai_prod_v1.worktrees/development-command` (`feature/development-command` @ `1447170`)
- Method: read-only file/git inspection. No files modified during audit.
- Classification: `IMPLEMENTED` / `PARTIAL` / `NOT_IMPLEMENTED` / `UNKNOWN` / `SUPERSEDED`

## Classification table (with evidence)

| Component | Status | Evidence |
|---|---|---|
| AI Supervisor | IMPLEMENTED | `backend/supervisor/*` (snapshot_builder, master_shadow_runtime, mm_shadow_runtime, conversation_service, operator_constitution, security_boundary, agent_registry, held_evaluation_cache, supervisor_control_plane). Core read-only path wired in `backend/main.py` via `app.include_router(supervisor_router)`. |
| Supervisor monitoring pipeline | PARTIAL (not production-wired) | `backend/supervisor/monitoring_scheduler.py`, `monitoring_trigger_coordinator.py`, `supervisor_trigger_service.py`, `monitoring_alert_service.py`, `monitoring_state_service.py`, `manual_monitoring_runner.py`, `drift_evaluator.py`. Instantiated only under `tests/`; control plane starts with no services injected → `GET /api/supervisor/monitoring/*` reports `NOT_CONFIGURED`/`UNAVAILABLE`; `PRODUCTION_ACTIVATION_ELIGIBILITY="BLOCKED"`. |
| AI Advisor | IMPLEMENTED | `backend/ai_advisor/*` (provider_registry OpenAI+Mock, context_builder, response_parser/validation, request_safety, runtime_reader, browser_gateway, api_rate_limit). Wired via `create_advice_router`/`create_runtime_router`/`create_browser_gateway_router`. |
| Advisor Ollama provider | NOT_IMPLEMENTED | `ProviderName` enum = `OPENAI`/`MOCK`/`DISABLED` only; no Ollama adapter in `ai_advisor/`. |
| Knowledge Hub | IMPLEMENTED (offline) | `backend/knowledge_hub/*` (knowledge_store, source_collector, provenance, production_ingest, continuous_sync, chatgpt_import/sync, cursor_report_import, advisor_supervisor_connection). |
| G12 Production Knowledge Store | PARTIAL (implemented, never executed) | `backend/knowledge_hub/production_ingest.py` (`run_g12_production_import`, `run_authorized_import`); `TargetGuard`; `create_pre_import_backup`. Store file exists but authorized import with `apply=True` not observed. |
| G13 | NOT_IMPLEMENTED | 0 matches for "G13" in `backend/` and `docs/`. |
| AI Context Sharing | IMPLEMENTED (read-only) | `backend/context/*` (runtime_composer, project_truth, source_truth, runtime_truth, injection_boundary, owner_context_bridge, decision_evidence, api_router `GET /api/ai-context/operator`). Production flags pinned false (`CONTEXT_PACK_SPEC.md`). |
| Git / Worktree management | PARTIAL | `backend/knowledge_hub/git_collector.py` (`git worktree list --porcelain`, allowlisted args), `continuous_sync/worktree_tracker.py` (read-only observation). No code creates worktrees/branches. |
| Development Reports | IMPLEMENTED | `docs/reports/*`, `docs/opencode/reports/*`; collector `backend/knowledge_hub/report_collector.py` (record_type `DEVELOPMENT_REPORT`). |
| Runtime Status API | IMPLEMENTED | `GET /api/bot/status`, `/api/bot/summary`, `/api/governance/status`, `/api/runtime/*`, `/api/parameter-settings/*`, `/api/money-management/*`, trading-trace GETs, `WS /ws`. Projection in `backend/runtime/runtime_health_snapshot.py`, `runtime_state_contract.py`. |
| Operator authentication | IMPLEMENTED | `backend/auth/*` (operator_auth PBKDF2, operator_session cookie+HMAC, session_middleware, csrf double-submit, api login/logout/status). Mounted only when `credential_hash` + `session_secret` configured. |
| OIDC (observation-only) | PARTIAL (disabled) | `backend/observation_auth/*` (oidc_*). `observation_session_authorizes_trading()` always `False`; disabled unless `TRADINGAI_OBSERVATION_OIDC_ENABLED=true`. |
| OpenCode execution environment | NOT_IMPLEMENTED | No controller/registry/queue in repo; only manual CLI docs (`docs/OpenCode_User_Quick_Guide.md`, `docs/opencode/*`). |
| Frontend UI structure | IMPLEMENTED | 9 canonical tabs + conditional prop demo. Hand-rolled history router (`frontend/src/appRouteModel.js`, `App.jsx`, `components/appNavigationRoutes.js`). |
| "Development Command" named feature | NOT_IMPLEMENTED | No code reference (this is the gap DC addresses). |

## Notable gaps for DC to fill

1. **Development Command** — no named feature exists (OVERVIEW/INTEGRATION/DEVELOPMENT/KNOWLEDGE/AI COMMAND CHAT).
2. **OpenCode task controller** — no TASK_REGISTRY/QUEUE/AGENT_EXECUTION/RESULT_COLLECTOR.
3. **Source Registry / Project State Index** — no named component; Workstream Registry exists only as `docs/ai/PROJECT_STATE.yaml`.
4. **Supervisor monitoring pipeline** is implemented but not production-wired (intentional default-OFF, production activation BLOCKED).

## Reuse verdict

- Reuse (as-is): AI Supervisor, AI Advisor, Knowledge Hub store/collectors, AI Context Sharing, Runtime Status API, Operator auth, Development Reports collector, Git/worktree read-only observation.
- Reuse (extend): `docs/ai/PROJECT_STATE.yaml` (Workstream Registry base), `report_collector.py` (Development Report schema).
- New (DC scope): Development Command UI + registry, OpenCode Task Controller.
