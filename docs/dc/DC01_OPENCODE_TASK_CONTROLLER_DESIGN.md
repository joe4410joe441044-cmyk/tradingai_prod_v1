# DC-01 · PHASE G — OpenCode Task Controller (Design)

> Design only in this pass. No OpenCode process is started, no external API is called, no credential is registered.

## Required capabilities → design

| Capability | Design |
|---|---|
| TASK_REGISTRY | Immutable task records (id, type, worktree, branch, status, checkpoint, result ref). Persist to a DC-owned JSON/SQLite under the DC worktree, not Production. |
| TASK_QUEUE | FIFO queue; single consumer; max `MAX_CONCURRENT=1` by default. |
| WORKTREE_ISOLATION | Each mutating task runs in a fresh worktree under `/tmp/opencode/` (as the existing prunable worktrees already do); read-only tasks may run against a specified baseline worktree. No task touches canonical `main` or sibling workstreams. |
| AGENT_EXECUTION | Invoke OpenCode CLI (`opencode`) only for read-only inspection tasks first; mutate tasks require `APPROVAL_GATE` + isolated worktree. |
| PROGRESS_MONITOR | Poll task state; capture stdout/stderr to a log file; heartbeat timeout kills the task. |
| RESULT_COLLECTOR | Collect final Markdown report + diff into the task record; `report_collector.py`-compatible schema. |
| CHECKPOINT | Store `CHECKPOINT` field per task so a failed run resumes instead of restarting from zero. |
| RETRY | `MAX_RETRIES` (default 2), exponential backoff, global `RETRY_BUDGET` cap. |
| RESOURCE_LIMITS | Per-task memory/time limits (`timeout`, `ulimit`), single worker, API-cost cap (no unbounded LLM calls). |
| APPROVAL_GATE | Mutation tasks, Production changes, canonical main integration, and external sends all require Operator approval — enforced in code, not bypassable. |

## Initial implementation priority

1. **READ-ONLY inspection tasks** (safe, default) — e.g. "audit <path> and report".
2. Later: limited mutate+test within an isolated `/tmp/opencode/<task-id>` worktree, after approval.

## Safety guards (anti-runaway)

- No same-worktree concurrent mutation (per-worktree lock).
- `MAX_RETRIES` + `RETRY_BUDGET` prevent infinite retry loops.
- Memory/time limits prevent resource exhaustion.
- No Production mutation, no LIVE orders, no `git push`, no canonical main integration from the controller.

## Status

- `DC-OPENCODE-TASK-CONTROLLER = DESIGNED` (not implemented). Implementation is the next autonomous phase; first implementation is read-only inspection tasks only.
