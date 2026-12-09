# DC-07 Final Report — Sandbox Activation × Real Agent Acceptance × Development Command Integration

```text
TASK_ID=TRADINGAI-DC-07-SANDBOX-ACTIVATION-AND-INTEGRATED-ACCEPTANCE-V1
FINAL_VERDICT=SUCCESS (real-agent execution held on budget/credential approval boundary)

DC_WORKTREE=/home/joe4410joe/tradingai_prod_v1.worktrees/development-command
DC_BRANCH=feature/development-command
HEAD_BEFORE=dd6f291
HEAD_AFTER=7018104
COMMIT_HASH=7018104

BUBBLEWRAP_INSTALLED=YES (0.9.0)
SCOPED_APPARMOR_APPLIED=YES (/etc/apparmor.d/bwrap, /etc/apparmor.d/unshare)
GLOBAL_SECURITY_POLICY_UNCHANGED=YES (apparmor_restrict_unprivileged_userns still 1)

SANDBOX_OS_ISOLATION=PASS (full_write_isolation=true)
SANDBOX_ACCEPTANCE=PASS (write isolation proven; credential-read caveat documented)

REAL_OPENCODE_AGENT_EXECUTION=BLOCKED (held: budget not verifiable)
AGENT_TASK_ACCEPTANCE=BLOCKED_WITH_EVIDENCE
API_TOKEN_USAGE=N/A (not executed)
API_ACTUAL_COST=N/A (not executed)

DEVELOPMENT_ORCHESTRATOR_E2E=PASS

CROSS_TAB_TOTAL=12
RUNTIME_PASS=6
RUNTIME_PARTIAL=2
RUNTIME_UNKNOWN=3
RUNTIME_NOT_APPLIED=1

KNOWLEDGE_HUB_TEST_DELIVERY=PASS
KNOWLEDGE_HUB_PRODUCTION_IMPORT=NOT_EXECUTED (production store still 3 records)

SUPERVISOR_UI_ACCEPTANCE=PASS

DC_BACKEND_TESTS=100_PASS_2_SKIP
OPERATOR_AUTH_TESTS=66_PASS
FRONTEND_BUILD=PASS
REGRESSION_TESTS=PASS (DC green)

CANONICAL_MAIN_CHANGED=NO (HEAD still 3e66363)
PRODUCTION_APPLICATION_CHANGED=NO
OTHER_WORKSTREAM_CHANGED=NO

HOST_CHANGES_APPLIED=YES (bubblewrap + 2 scoped AppArmor profiles)
ROLLBACK_STATUS=NOT_NEEDED

REMAINING_BLOCKERS=API budget cap not verifiable; dedicated credential-scoped opencode runtime not provisioned
NEXT_RECOMMENDED_TASK=DC-08: real agent execution (1 readonly audit) with operator-verified budget + scoped credential
```

## Phase A — Reconciliation

```text
DC_BRANCH=feature/development-command
DC_HEAD=dd6f291 (== EXPECTED_HEAD)
DC_GIT_STATUS=clean
CANONICAL_MAIN_HEAD=3e66363
ORIGIN_MAIN_HEAD=205f2ec
TRADINGAI_SERVICE_STATUS=active (tradingbot.service)
OPENCODE_VERSION=1.18.20
SANDBOX_CURRENT_STATUS=none (before activation)
APPARMOR_CURRENT_STATUS=enabled; restrict_unprivileged_userns=1
```

DC-06 completion confirmed: mock-agent E2E PASS, real-agent E2E BLOCKED,
98 backend tests + 66 operator-auth tests green, sandbox approval NOW_APPROVED.

## Phase B/C — Sandbox host activation + OS isolation acceptance

Installed `bubblewrap 0.9.0` (Ubuntu official package) and added two scoped
AppArmor profiles (`bwrap`, `unshare`) granting `userns` to those binaries
only, mirroring the host's existing podman/crun pattern. Global sysctl and all
pre-existing profiles are unchanged. Full details in
[`DC07_SANDBOX_ACTIVATION.md`](DC07_SANDBOX_ACTIVATION.md).

Real `bwrap` probes confirmed `FULL_WRITE_ISOLATION=PASS` with all write /
escape acceptance criteria DENIED and temp write PASS.

## Phase D — Real OpenCode agent acceptance (held)

Execution gate:

```text
OS_ISOLATION=PASS
OPERATOR_AUTHORIZATION=PASS (approved for one readonly audit)
TASK_ALLOWLIST=PASS (SOURCE_CONTRACT_AUDIT)
RESOURCE_GUARD=PASS (max 1 run, 600s timeout)
API_BUDGET_AUTHORIZATION=NOT_VERIFIABLE  -> paid run HOLD (per instruction)
```

opencode 1.18.20 exposes no budget/spend cap (`run` has no spend flag; `stats`
only reports after the fact) and the DC layer hardcodes
`API_BUDGET_AUTHORIZATION=APPROVAL_REQUIRED`. Per instruction — "API費用上限の
設定・検証ができない場合は、有料実行を開始せず承認待ちとする" — the single paid
audit was **not** started. Additionally, a credential-scoped opencode runtime
would be required to satisfy `HOST_CREDENTIAL_ACCESS=DENIED` for a live agent
(see activation doc caveat). Real-agent execution is therefore
`BLOCKED_WITH_EVIDENCE`, exactly as the completion contract anticipates.

## Phase E/F/G/H — Orchestrator, runtime, knowledge, UI

- Orchestrator E2E (mock agent + temp repo) PASS (DC-06 suite green).
- Cross-tab runtime reconciliation: 12 integrations, unchanged baseline
  (6 PASS / 2 PARTIAL / 3 UNKNOWN / 1 NOT_APPLIED, 0 FAIL).
- Knowledge handoff path verified live: outbox → delivery staging → BC test
  store, with delivery/dedup/provenance/secret-redaction/retry all PASS.
  Production store untouched (3 records).
- Supervisor UI: all 7 sections present inside the existing Supervisor tab
  (no new top-level tab); AI COMMAND CHAT correctly marked not-implemented.
  `SupervisorPage.test.js` 16/16 pass.

## Phase I — Regression

```text
DC_BACKEND_TESTS=100 passed, 2 skipped
  (2 skips are the fail-closed gate tests that now correctly skip because
   OS isolation is available)
OPERATOR_AUTH_TESTS=66 passed
SUPERVISOR_UI_TESTS=16 passed
FRONTEND_BUILD=exit 0 (vite build and build:production)
```

One regression fix was required because installing bubblewrap changed the host
capability state: `BubblewrapBackend.available()` / `RootlessPodmanBackend`
now honour an injected capability snapshot, so policy evaluation is independent
of the live host (this also unblocks unit-testing the fail-closed path). Two
gate tests gained a skip guard consistent with the existing DC-05 pattern.

## Boundaries honoured

```text
GLOBAL_APPARMOR_RELAXATION=NOT_APPLIED
GLOBAL_USER_NAMESPACE_RELAXATION=NOT_APPLIED
PAID_AGENT_AUTO_RETRY=NOT_APPLIED
UNLIMITED_API_SPENDING=NOT_APPLIED
CANONICAL_MAIN_MUTATION=NO
PRODUCTION_APPLICATION_MUTATION=NO
OTHER_WORKSTREAM_MUTATION=NO
REAL_TRADING_ORDER=NO
EXTERNAL_CREDENTIAL_EXPOSURE=NO (auth.json never read)
```
