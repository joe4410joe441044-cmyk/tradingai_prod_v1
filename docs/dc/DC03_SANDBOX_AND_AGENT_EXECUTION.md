# DC-03 — Sandbox Isolation & Gated Agent Execution

TASK_ID: `TRADINGAI-DC-03-AGENT-RUNTIME-KNOWLEDGE-INTEGRATION-V1`

## A1. Environment re-audit

- OpenCode CLI: `~/.opencode/bin/opencode`, version **1.18.20** (re-confirmed).
- Existing `DIRECT_READONLY` path preserved unchanged.

## A2. Isolation primitive survey (real, not assumed)

| Primitive | Present | Usable without root | Notes |
| --- | --- | --- | --- |
| `bubblewrap` / `bwrap` | **absent** | n/a | not installed |
| `podman` / `docker` | **absent** | n/a | not installed |
| `systemd-run --user` | present | **no-op for sandboxing** | accepts `ReadOnlyPaths`/`ProtectSystem` but silently ignores them (user instance lacks mount privileges) |
| `unshare --user` | present | partial | works, but root mapping is denied |
| user-namespace root mapping | **denied** | n/a | `apparmor_restrict_unprivileged_userns=1` (Ubuntu default) |
| `setpriv` | present | yes | `--no-new-privs --reset-env` works |

Empirical proof: `systemd-run --user -p ReadOnlyPaths=<dir>` still allowed a
write to `<dir>` (`WRITE_SUCCEEDED`), and no read-only bind mount appeared in
mountinfo. Root-mapping `unshare --user --map-root-user` returned
`Operation not permitted`.

## A2/A3 conclusion — OS-level write isolation is NOT achievable

Without a root-mapped user namespace (or root), we cannot create mount
namespaces / read-only bind mounts, so:

```
READ_SOURCE            = ALLOWED
WRITE_SOURCE           = NOT OS-ENFORCED
WRITE_CANONICAL_MAIN   = NOT OS-ENFORCED
WRITE_OTHER_WORKTREE   = NOT OS-ENFORCED
WRITE_PRODUCTION       = NOT OS-ENFORCED
WRITE_SANDBOX_TEMP     = ALLOWED (dedicated 0700 dir)
```

Prompt-level READ-ONLY is not treated as isolation. Therefore:

```
OPENCODE_AGENT_EXECUTION = BLOCKED
```

The sandbox module (`backend/development_command/sandbox.py`) detects this
honestly (`full_write_isolation=false`) and `assert_agent_write_isolation()`
fails closed. It still provides defense-in-depth (`HardenedRunner`: `setpriv
--no-new-privs --reset-env --inh-caps=-all`, minimal secret-free env, dedicated
0700 temp dir, process-group kill) for any future gated run.

## B. Execution gate & budget guard

- `DC_ALLOW_OPENCODE_EXECUTION` remains `false` (agent execution forbidden).
- Even if that flag were set, agent execution stays BLOCKED because OS-level
  write isolation is unavailable — the adapter calls
  `assert_agent_write_isolation()` before any run.
- Budget guard (config, env-tunable):
  - `MAX_CONCURRENT_AGENT_TASKS=1`
  - `MAX_AGENT_RUNS_PER_APPROVAL=1`
  - `AGENT_TIMEOUT_SECONDS=600`
  - `AUTO_RETRY_PAID_AGENT=NO` (agent tasks never auto-retry)
- Paid agent execution requires explicit Operator approval
  (`PAID_AGENT_EXECUTION=APPROVAL_REQUIRED`). The existing DeepSeek API key is
  never read, copied, or logged.

## C. Agent result collection

`CollectedResult` now carries: `execution_mode`, `token_usage` (parsed from
`opencode run --format json` when emitted), `cost_estimate` (CLI-reported only;
never fabricated), and an `acceptance_status` verdict
(`PASS/PARTIAL/FAIL/BLOCKED/UNKNOWN`). An agent's self-reported PASS is never
promoted to a system PASS: for `OPENCODE_AGENT`, a clean exit yields
`UNKNOWN` unless independent verification (or an expected artifact) confirms it.

## Real paid agent execution

```
DC03_REAL_PAID_AGENT_EXECUTION = NOT_AUTHORIZED / BLOCKED
```

No paid API call was made. Safe implementation and verification are complete,
so this is reported as a Foundation PASS — but **not** as a successful real
agent run.
