# DC-02 — OpenCode Task Controller Implementation

TASK_ID: `TRADINGAI-DC-02-OPENCODE-TASK-CONTROLLER-V1`
WORKSTREAM: DC (TradingAI Development Command)

## Purpose

A safe, bounded task controller that lets Development Command dispatch
READ-ONLY investigation work and collect structured results, without ever
exposing arbitrary command execution, without mutating production/canonical
main, and without leaving orphan processes.

## Architecture

| Module | Responsibility |
| --- | --- |
| `backend/development_command/task_types.py` | Task type allowlist, status/error vocabularies, safe argv builders, target allowlist |
| `backend/development_command/task_store.py` | SQLite-backed Task Registry (persistence + guarded state transitions) |
| `backend/development_command/execution_adapter.py` | OpenCode CLI adapter (DIRECT_READONLY + gated OPENCODE_AGENT) + audit |
| `backend/development_command/results.py` | Result collection, secret redaction, error classification |
| `backend/development_command/executor.py` | TaskController: queue, retry, resource guard, background worker |
| `backend/development_command/task_api.py` | FastAPI routes (operator auth + CSRF on POST) |
| `frontend/src/api/developmentCommandClient.js` | Frontend client (list/get/submit/cancel) |
| `frontend/src/components/development-command/DevelopmentCommandPanel.jsx` | ACTIVE TASKS table + REFRESH / VIEW DETAILS / CANCEL |

## Phase A — Task Registry & Queue

- Task fields: `TASK_ID, WORKSTREAM_ID, TASK_TYPE, TARGET_WORKTREE, AGENT,
  MODEL, STATUS, CREATED_AT, STARTED_AT, FINISHED_AT, EXIT_CODE, RESULT,
  ERROR_CLASS, EVIDENCE, COMMIT_HASH` (+ `attempt`, `duration_ms`, summaries,
  `result_status`, `error_detail`).
- Statuses: `CREATED, QUEUED, RUNNING, COMPLETED, FAILED, BLOCKED, CANCELLED`
  (+ `APPROVAL_REQUIRED`, `RECOVERY_PENDING`).
- Persistence: DC-owned SQLite (`logs/dc/tasks.sqlite3`, gitignored). The
  Knowledge Hub store is never touched.
- Single consumer (`MAX_CONCURRENT_TASKS=1`) enforced both in the worker and in
  `claim_next_queued` (compare-and-set), so a task cannot double-run.
- `AUTO_RETRY_LIMIT=1`, `TASK_TIMEOUT_SECONDS=600` (env-tunable).
- Startup recovery moves stale `RUNNING` rows to `RECOVERY_PENDING`.

## Phase B — OpenCode Execution Adapter

Environment audit (actual, not assumed):

```
OPENCODE_INSTALLED = True
OPENCODE_VERSION  = 1.18.20
OPENCODE_BIN      = /home/joe4410joe/.opencode/bin/opencode
OPENCODE_EXECUTION_MODE = cli_noninteractive_run (opencode run --format json)
OPENCODE_NONINTERACTIVE_SUPPORT = True
```

Allowed task types (fixed server-side specs; no arbitrary command/path/model):

| Type | Mode |
| --- | --- |
| `GIT_STATUS_AUDIT` | DIRECT_READONLY (`git --no-optional-locks status --short --branch`) |
| `WORKTREE_INVENTORY` | DIRECT_READONLY (`git --no-optional-locks worktree list --porcelain`) |
| `TEST_DISCOVERY` | DIRECT_READONLY (in-process tree walk) |
| `SOURCE_CONTRACT_AUDIT` | OPENCODE_AGENT (gated) |
| `RUNTIME_READONLY_AUDIT` | OPENCODE_AGENT (gated) |

Read-only is not guaranteed by prompt alone:

- DIRECT_READONLY tasks run fixed, non-mutating commands (no shell; git uses
  `--no-optional-locks` so it never refreshes the index).
- OPENCODE_AGENT tasks are BLOCKED unless `DC_ALLOW_OPENCODE_EXECUTION=true`
  (default off). When enabled, `opencode run` is invoked without `--auto`, so
  OpenCode's permission layer fails closed in non-interactive mode, inside a
  dedicated `/tmp/opencode/dc/<task_id>` sandbox.
- Arbitrary shell commands and arbitrary targets are rejected; `resolve_target`
  only accepts allowlisted `DC` / `CANONICAL` paths.

Process tracking / orphan prevention: every subprocess runs in its own process
group (`start_new_session=True`); timeout and cancel send SIGTERM then SIGKILL
to the whole group.

## Phase C — Result Collector

Collected: exit code, started/finished, duration, stdout/stderr summaries,
error class, result status, evidence.

- Execution success is separated from acceptance: `EXECUTION_SUCCESS`,
  `TASK_ACCEPTANCE_PASS/FAIL/UNKNOWN`. Raw OpenCode output is never treated as
  acceptance.
- Log size caps: stdout 64 KiB, stderr 64 KiB, result 256 KiB.
- Secret redaction (API keys, Bearer tokens, private keys) before persistence.

## Phase D — Failure Recovery & Resource Safety

Error classes: `INSUFFICIENT_BALANCE, AUTHENTICATION_ERROR, RATE_LIMIT,
TIMEOUT, RESOURCE_LIMIT, AGENT_ERROR, PROCESS_CRASH, UNKNOWN_ERROR`.

- HTTP 402 / "insufficient balance" → `INSUFFICIENT_BALANCE` → **no retry**.
- Authentication errors → **no retry**.
- Other classes retry up to `AUTO_RETRY_LIMIT` (1); rate limit honors a backoff.
- Memory guard: refuse to start a task when available memory is below threshold.
- API usage is recorded as attempt count + model in evidence; paid vs estimated
  is not asserted (no billing endpoint available).

## Phase E — Task API & Authorization

```
GET  /api/development-command/tasks
GET  /api/development-command/tasks/{task_id}
POST /api/development-command/tasks              (operator + CSRF)
POST /api/development-command/tasks/{task_id}/cancel (operator + CSRF)
```

- POST requires `require_operator_session` + `require_csrf` (double-submit).
- POST fails closed (HTTP 401) without a valid operator session.
- Task type and target are validated server-side against allowlists.

## Phase F — Supervisor UI

The existing DEVELOPMENT section now renders the ACTIVE TASKS table with
REFRESH / VIEW DETAILS / CANCEL. The five sections are preserved. AI COMMAND
CHAT is explicitly marked "not implemented" (no fake live chat).
