# DC-08 Final Report — Real OpenCode Agent Runtime × API Budget Control × Autonomous Development Acceptance

**TASK_ID:** `TRADINGAI-DC-08-REAL-AGENT-RUNTIME-AND-BUDGET-CONTROL-V1`
**WORKSTREAM:** DC (Development Command)
**BRANCH:** `feature/development-command`
**WORKTREE:** `/home/joe4410joe/tradingai_prod_v1.worktrees/development-command`

---

## 1. Verdict

DC-08 completes the **dedicated runtime** and **independent budget-control
infrastructure** for real OpenCode agent execution. OpenCode 1.18.20 now runs
inside the DC-07 bubblewrap sandbox with host write access and host credential
access denied. The multi-condition real-agent gate is implemented and fails
closed.

Real **paid** agent execution remains **BLOCKED** — as the instruction requires —
because (a) no operator spending cap was specified in this conversation, (b) no
hard budget enforcement tier (provider-side limit or trusted gateway) exists,
and (c) no scoped agent credential has been provisioned. All non-cost work
(development, tests, mock/E2E verification, commit) is complete.

```
DC08_OPENCODE_RUNTIME=PASS
DC08_CREDENTIAL_ISOLATION=PASS

DC08_BUDGET_CONTROLLER=IMPLEMENTED
DC08_BUDGET_ENFORCEMENT=BLOCKED_WITH_EVIDENCE

DC08_REAL_AGENT_GATE=BLOCKED_WITH_EVIDENCE
DC08_REAL_AGENT_AUDIT=BLOCKED_WITH_EVIDENCE

DC08_SUPERVISOR_UI=PASS
DC08_KNOWLEDGE_HANDOFF=PASS

DC08_BACKEND_TESTS=PASS
DC08_FRONTEND_BUILD=PASS

CANONICAL_MAIN_CHANGED=NO
PRODUCTION_CHANGED=NO
OTHER_WORKSTREAM_CHANGED=NO
```

---

## 2. Baseline Reconciliation (Phase A)

| Item | Expected | Observed | Verdict |
|---|---|---|---|
| Base commit | `cddf13a` | `cddf13a` | MATCH |
| Working tree | clean | clean | MATCH |
| Canonical main HEAD | `3e66363` | `3e66363` | UNCHANGED |
| Bubblewrap | 0.9.0 | 0.9.0 | MATCH |
| AppArmor (`bwrap`/`unshare`) | loaded | loaded | MATCH |
| `kernel.apparmor_restrict_unprivileged_userns` | 1 | 1 | MATCH |
| OpenCode | 1.18.20 | 1.18.20 | MATCH |
| `tradingbot.service` | active | active | MATCH |
| DC-07 backend tests | 100 pass / 2 skip | 100 pass / 2 skip | MATCH |

---

## 3. Dedicated OpenCode Runtime (Phase B)

New modules:

- `backend/development_command/agent_runtime.py` — `AgentRuntime` builds the
  minimal bwrap argv and runs the OpenCode CLI. Layout: opencode binary,
  runtime libraries (`/lib`, `/lib64`, `/usr/lib`, …), read-only `/bin` +
  `/usr/bin`, CA cert store (`/etc/ssl/certs`), resolver files
  (`/etc/resolv.conf`, `/etc/hosts`, `/etc/nsswitch.conf`), a writable scratch +
  `/tmp`. **No host home, no host `~/.config/opencode`, no host `auth.json`.**
- `backend/development_command/agent_runtime_probe.py` — live acceptance probes.
- `backend/development_command/agent_runtime_policy.py` — runtime + credential
  scope verdict.

Live acceptance (empirical, no paid API call):

```
SANDBOX_OPENCODE_VERSION=PASS   (opencode 1.18.20 inside bwrap)
SANDBOX_OPENCODE_HELP=PASS      (help output returned)
SANDBOX_PROCESS_EXIT=PASS       (exit 0)
HOST_WRITE_ACCESS=DENIED        (read-only source bind)
CANONICAL_MAIN_WRITE=DENIED
OTHER_WORKTREE_WRITE=DENIED
HOST_CREDENTIAL_ACCESS=DENIED   (auth.json not readable)
```

A direct write-escape test confirmed actual writes to a read-only-bound source
and to canonical main are denied by the sandbox (read-only file system / path
absent), and credentials are unreadable.

---

## 4. Credential-Scoped Runtime (Phase C)

```
CREDENTIAL_SCOPE=DC_AGENT_ONLY
HOST_AUTH_JSON_DIRECT_MOUNT=DENIED
HOST_HOME_DIRECT_MOUNT=DENIED
UNRELATED_PROVIDER_CREDENTIALS=DENIED
TRADING_EXCHANGE_CREDENTIALS=DENIED
CREDENTIAL_LOGGING=DENIED
```

The runtime never binds the host home or `auth.json`. A scoped `credential_ref`
is the only way to inject credentials, and it is mounted to a sandbox-local
path (not the host location). If no scoped credential is provisioned (current
state), the sandbox has **no** credentials — fail-closed.

**Note:** no dedicated agent credential has been provisioned. Provisioning one
requires either copying the existing key (discouraged, needs approval) or
creating a new provider key (`PROVIDER_ACCOUNT_MUTATION=DENIED`). This is not
the immediate blocker for DC-08 (budget is), but must be resolved before any
real paid audit.

---

## 5. API Budget Enforcement (Phase D) — highest priority

New modules:

- `backend/development_command/budget_store.py` — SQLite persistence of budget
  allocations (survives restart; `restore_active()` releases orphaned
  reservations on boot).
- `backend/development_command/budget_policy.py` — policy + enforcement-tier
  classifier with **verification** (a self-declared tier is downgraded unless
  backed by evidence).
- `backend/development_command/budget_controller.py` — pre-check, reserve,
  record, finalize, exhaust, release.

Enforcement priority (fixed):

1. `PROVIDER_SIDE_HARD_LIMIT` — requires `provider_side_hard_limit_verified`.
2. `TRUSTED_GATEWAY_HARD_LIMIT` — requires a **reachable** `gateway_url`.
3. `VERIFIED_REQUEST_LEVEL_ENFORCEMENT` — requires a reachable gateway.
4. `ESTIMATION_ONLY` — **never** treated as enforcement.

`ESTIMATION_ONLY` and post-hoc aggregation alone are rejected as enforcement.
Unknown-priced models are refused when a cost cap is required.

**Current state (honest, with evidence):**

```
BUDGET_MAX_COST_UNSET              → blocking
BUDGET_ENFORCEMENT_TIER_NOT_HARD   → blocking (no provider limit, no gateway)
BUDGET_ENFORCEMENT_ACCEPTANCE      = BLOCKED
BUDGET_HARD_LIMIT                  = NONE_CONFIGURED
```

Hard-enforceable dimensions that DC controls regardless of cost cap:
concurrency (=1, store-level), request count (=1 run), runtime (subprocess
timeout kills the process tree). Token/cost caps are **not** hard-enforceable
without a gateway/provider limit and are therefore correctly treated as
BLOCKED, not approximated.

---

## 6. DeepSeek Connection (Phase E) — read-only investigation

```
PROVIDER=DEEPSEEK
```

- opencode provider config (`~/.config/opencode/opencode.jsonc`) default model:
  `deepseek/deepseek-flash`; a local Ollama provider (qwen3 models) is also
  configured.
- `opencode providers list` reports 3 credential slots: **DeepSeek (api)**,
  OpenCode (api), Nvidia (api). Credential contents were **not** read or logged.
- Available models include `opencode/deepseek-v4.1-flash-free`,
  `opencode/deepseek-v4.1-flash`, `opencode/deepseek-v4-pro`, and
  `deepseek/deepseek-flash`.
- No existing config was modified. No paid request was made (held behind budget
  + approval). Token/cost reporting is only available post-hoc via
  `opencode stats`; there is no built-in spend cap.

---

## 7. Real Agent Execution Gate (Phase F)

New module: `backend/development_command/agent_gate.py` —

```
OS_SANDBOX_ACCEPTANCE         = PASS
RUNTIME_ACCEPTANCE            = PASS
CREDENTIAL_SCOPE_ACCEPTANCE   = PASS (isolation; no cred provisioned)
BUDGET_ENFORCEMENT_ACCEPTANCE = BLOCKED
OPERATOR_AUTHORIZATION        = APPROVAL_REQUIRED
TASK_ALLOWLIST                = PASS
─────────────────────────────────────
REAL_AGENT_GATE               = BLOCKED
```

The legacy `DC_ALLOW_OPENCODE_EXECUTION` flag is **not** a standalone safety
decision — an env-var flip alone can never open the gate. OS sandbox, runtime,
credential scope, and budget are evaluated from real host state / policy.

---

## 8. First Real Agent Audit (Phase G)

**Not executed.** Required preconditions fail:

```
OPERATOR_BUDGET_APPROVAL=PASS   → NOT GRANTED (no cap specified this conversation)
BUDGET_ENFORCEMENT=PASS         → FAIL (no hard limit)
```

Per instruction, a paid audit is **not** started when the cap is unset, even
though enforcement code + verification is complete. Operator budget approval is
required to proceed.

---

## 9. Supervisor UI (Phase H)

Extended the Development Command panel:

- `AGENT_RUNTIME_STATUS`, `SANDBOX_STATUS`, `CREDENTIAL_SCOPE_STATUS`,
  `BUDGET_ENFORCEMENT_STATUS`
- `API_PROVIDER`, `API_MODEL`
- `TASK_BUDGET`, `ESTIMATED_COST`, `ACTUAL_COST`, `REMAINING_BUDGET`
- `REAL_AGENT_GATE`, `BLOCKING_REASON`

No API keys / credentials are displayed. Estimates and actuals are shown
separately. Top-level tab structure unchanged. New read-only endpoints:
`/api/development-command/agent-runtime/status` and
`/api/development-command/budget/status`.

---

## 10. Knowledge Hub Integration (Phase I)

New handoff events (DC outbox → BC test store only; Production store never
written):

```
AGENT_RUNTIME_READY / AGENT_RUNTIME_BLOCKED
API_BUDGET_APPROVED / API_BUDGET_EXCEEDED
REAL_AGENT_AUDIT_COMPLETED / REAL_AGENT_AUDIT_BLOCKED
```

Recorded fields: `TASK_ID`, `WORKSTREAM_ID`, `EXECUTION_MODE`, `MODEL`,
`TOKEN_USAGE`, `COST`, `SANDBOX_ACCEPTANCE`, `BUDGET_ACCEPTANCE`,
`RESULT_ACCEPTANCE`. No secret material is recorded (summaries bounded and
redacted in the results layer).

---

## 11. Testing (Phase J)

```
Runtime        SANDBOX_RUNTIME_START=PASS, OPENCODE_CLI_START=PASS,
               PROCESS_TERMINATION=PASS, HOST_WRITE_ESCAPE=DENIED,
               HOST_CREDENTIAL_ACCESS=DENIED
Budget         BUDGET_PRECHECK=PASS, RESERVATION=PASS, EXHAUSTION_BLOCK=PASS,
               PERSISTENCE=PASS, REQUEST_LIMIT=PASS, TOKEN_LIMIT=PASS,
               TIME_LIMIT=PASS, DIRECT_PROVIDER_BYPASS=DENIED,
               UNAPPROVED_MODEL=DENIED
Controller     GATE=PASS, RESULT_COLLECTION=PASS, RESTART_RECOVERY=PASS
UI/Knowledge   SUPERVISOR_UI=PASS, KNOWLEDGE_HANDOFF=PASS, FRONTEND_BUILD=PASS
```

- DC backend tests: **124 passed, 2 skipped** (24 new DC-08 tests).
- Operator auth/CSRF tests: **66 passed**.
- Supervisor UI node tests: **16/16 passed**.
- Frontend build: **exit 0**.

---

## 12. Commit & Boundaries

- Committed to `feature/development-command` only.
- Canonical main: **unchanged** (`3e66363`).
- Production application: **unchanged**.
- Other workstreams: **unchanged**.
- No host package installed; no global security policy changed; no provider
  account mutated; no real trading order placed.

---

## 13. Remaining Blockers & Next Task

Remaining blockers (all require operator action):

1. Operator budget cap (`DC_BUDGET_MAX_COST_USD` + verified enforcement tier).
2. A trusted budget gateway (or provider-side hard limit) so token/cost caps are
   actually hard-enforced, with opencode routed through it (no bypass path).
3. A scoped agent credential (`credential_ref`) provisioned without copying host
   secrets wholesale.

Recommended next task: **DC-09 — Budget Gateway Provisioning + Operator Budget
Approval + First Real (Capped) Agent Audit** — stand up the gateway, obtain the
spending cap and scoped credential, then run a single `SOURCE_CONTRACT_AUDIT`
under `MAX_AGENT_RUNS=1`, `MAX_EXECUTION_SECONDS=600`, read-only source access.
