# DC-04 — Final Report

TASK_ID=TRADINGAI-DC-04-SANDBOX-ACTIVATION-AND-RUNTIME-VERIFICATION-V1
FINAL_VERDICT=PASS (foundation complete; OS isolation + real agent execution remain BLOCKED, reported honestly)

DC_WORKTREE=/home/joe4410joe/tradingai_prod_v1.worktrees/development-command
DC_BRANCH=feature/development-command
HEAD_BEFORE=cf0802c
HEAD_AFTER=951be80
COMMIT_HASH=951be80

SANDBOX_BACKEND=auto (resolves to `none`; `readonly_snapshot` available for naive hardening)
SANDBOX_CODE_IMPLEMENTED=YES (sandbox_backend.py / sandbox_policy.py / sandbox_probe.py)
SANDBOX_OS_ISOLATION=BLOCKED (no rootless write-isolation primitive; AppArmor blocks userns root-mapping)
SANDBOX_BLOCKERS=bubblewrap not installed; unprivileged user namespace root-mapping denied

OPENCODE_AGENT_GATE=VERIFIED (default OFF + fail-closed policy + full blocking-condition list)
REAL_OPENCODE_AGENT_EXECUTION=NOT_AUTHORIZED/BLOCKED (no paid API call made)
API_BUDGET_STATUS=APPROVAL_REQUIRED (1 concurrent / 1 run per approval / 600s / no paid auto-retry)

CROSS_TAB_RUNTIME_SWEEP=IMPLEMENTED + LIVE (read-only GET sweep of running runtime)
RUNTIME_PASS_COUNT=6
RUNTIME_PARTIAL_COUNT=2
RUNTIME_UNKNOWN_COUNT=3
(+ 1 NOT_APPLIED = DC-INT-010 known gap)

KNOWLEDGE_HUB_DELIVERY=READY (handoff_delivery.py: DC-owned staging store + dedup + retry)
OUTBOX_STATUS=implemented (PENDING/DELIVERED/BLOCKED + delivery_attempts)
G12_PRODUCTION_STORE=UNCHANGED (3 records, NOT_EXECUTED)

SUPERVISOR_UI=UPDATED (sandbox acceptance, blocking conditions, live runtime evidence, delivery status)
BACKEND_TESTS=PASS (70 DC tests: registry/tasks/api/dc03/dc04)
FRONTEND_BUILD=PASS (vite build exit 0; SupervisorPage.test.js 16/16)
REGRESSION_TESTS=PASS (backend.main imports; DC-01..03 tests still green)

CANONICAL_MAIN_CHANGED=NO
PRODUCTION_CHANGED=NO
OTHER_WORKSTREAM_CHANGED=NO

APPROVAL_REQUIRED_ACTIONS=
  - Install bubblewrap (or provide a dedicated sandbox user) — see
    docs/dc/DC04_SANDBOX_BLOCKER_RESOLUTION.md A4.
  - Operator authorization for the first paid SOURCE_CONTRACT_AUDIT agent run.
  - BC-side ingestion of DC handoff events into the Production Knowledge Store
    (G12 import remains NOT_EXECUTED).

REMAINING_BLOCKERS=
  - OS-level write isolation unavailable without the A4 host change.
  - Live runtime sweep is read-only against an unauthenticated API; endpoints
    requiring operator auth are reported UNKNOWN (auth never bypassed).

NEXT_RECOMMENDED_TASK=
  - DC-05: after bubblewrap/sandbox-user approval, execute one gated
    SOURCE_CONTRACT_AUDIT run and wire authenticated runtime reads.

## Runtime evidence snapshot (live, read-only)

```
runtimeInstanceId = bdc1b79f-447f-48dd-8427-14138ccf9eed
runtime status     = STOPPED, execution_mode=SIMULATION, real_order_allowed=false
auth status        = UNAUTHENTICATED (no credential guessing)
```

| ID | Source → Target | Runtime |
| --- | --- | --- |
| DC-INT-001 | Dashboard → Money Management | PASS |
| DC-INT-002 | Money Management → Account Status | PASS |
| DC-INT-003 | PROP CHALLENGE → Account Status | PASS |
| DC-INT-004 | Market Selection → Market View | UNKNOWN (frontend-only) |
| DC-INT-005 | Market View → DOM | UNKNOWN (frontend-only) |
| DC-INT-006 | Manual Trading → Account Status | PASS |
| DC-INT-007 | Trading Cycle → Dashboard | PASS |
| DC-INT-008 | Parameter Settings → Runtime | PASS |
| DC-INT-009 | Market Recorder → Market Data | PARTIAL (503 upstream unavailable) |
| DC-INT-010 | Trade History → Execution Records | NOT_APPLIED (known gap) |
| DC-INT-011 | Supervisor → Advisor | PARTIAL (provider 200; advisor runtime auth-required) |
| DC-INT-012 | Supervisor → Knowledge Hub | UNKNOWN (auth-required, not bypassed) |

## Registry changes

DC-INT-011 (Supervisor ↔ Advisor) and DC-INT-012 (Supervisor ↔ Knowledge Hub)
were added as independent contracts (with source evidence). The two other
DC-03 priority candidates (Dashboard ↔ Trading Runtime, Manual Trading ↔
Execution State) overlap existing entries and were NOT duplicated.

## Honest status separation

- Implemented: sandbox backend/policy/probe, runtime evidence collector,
  knowledge delivery, UI.
- Tested: 70 backend tests, frontend build, SupervisorPage test.
- Runtime-verified: 6 integrations PASS via live read-only GET.
- Not verified: paid agent run, operator-auth endpoints (UNKNOWN).
- Approval pending: bubblewrap install, paid agent execution, BC production import.
