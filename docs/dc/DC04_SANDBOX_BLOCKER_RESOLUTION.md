# DC-04 — Sandbox Blocker Resolution & Approval-Gated Host Change

TASK_ID: `TRADINGAI-DC-04-SANDBOX-ACTIVATION-AND-RUNTIME-VERIFICATION-V1`

## A1. Starting evidence (unchanged from DC-03)

```
BUBBLEWRAP=NOT_INSTALLED
PODMAN=NOT_INSTALLED
DOCKER=NOT_INSTALLED
UNPRIVILEGED_USER_NAMESPACE=BLOCKED (apparmor_restrict_unprivileged_userns=1)
SYSTEMD_USER_READONLY_PATHS=INEFFECTIVE (silently ignored)
FULL_WRITE_ISOLATION=FALSE
OPENCODE_AGENT_EXECUTION=BLOCKED
```

## A2. Isolation strategy comparison

| Strategy | Write isolation | Root | Host mutation | Cost | OpenCode compat | Production impact | Complexity |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1. bubblewrap | strong | no* | install package | low | high | none | low |
| 2. Podman rootless | strong | no* | install + config | medium | medium | none | medium |
| 3. systemd system sandbox | strong | **yes** | unit/service files | low | high | none | medium |
| 4. dedicated sandbox user | strong | **yes** | adduser + perms | low | high | none | medium |
| 5. read-only snapshot | naive only | no | none | low | high | none | low |
| 6. temp isolated env | none | no | none | low | high | none | low |

\* "no root" requires a root-mappable user namespace, which is currently
blocked by the AppArmor restriction. See A4.

**Selected strategy (for future activation): bubblewrap (1).** It is the
lightest rootless option, gives real read-only bind mounts, and needs no
Production service restart. It is not available on this host today.

## A3. Non-privileged implementation (completed, no approval needed)

- `sandbox_backend.py` — pluggable backends: `bwrap`, `podman`,
  `readonly_snapshot`, `none`. `readonly_snapshot` copies source and strips
  write bits (naive-write hardening only, NOT a security boundary).
- `sandbox_policy.py` — backend selection (`SANDBOX_BACKEND=auto`,
  `SANDBOX_REQUIRED=true`) + fail-closed verdict.
- `sandbox_probe.py` — real OS acceptance probes (no mock PASS).
- Config: `SANDBOX_BACKEND=auto`, `SANDBOX_REQUIRED=true` (defaults).

Result (honest): `SANDBOX_CODE_IMPLEMENTED=YES`,
`SANDBOX_UNIT_TESTS=PASS`, `SANDBOX_OS_ISOLATION=BLOCKED`.

## A4. Approval-gated host change (REPORT — not executed)

To enable real OS write isolation, the following operator-approved change is
required. **It has NOT been performed.**

```text
REQUIRED_PACKAGE     = bubblewrap (bwrap)
REQUIRED_PRIVILEGE   = root (sudo apt-get install -y bubblewrap)
HOST_CHANGE_SCOPE    = single package install; no config change; no service restart
SECURITY_IMPACT      = LOW. Adds a SUID-less sandbox tool; does NOT weaken
                       AppArmor, does NOT relax unprivileged_userns.
PRODUCTION_IMPACT    = NONE. No TradingAI service restart; no runtime change.
ROLLBACK_PROCEDURE   = sudo apt-get remove -y bubblewrap
ACCEPTANCE_TEST      = unshare --user --map-root-user true succeeds, then
                       SANDBOX_BACKEND=bwrap sandbox_probe reports
                       SANDBOX_OS_ISOLATION=PASS for source-write/canonical-write
                       probes and SANDBOX_ESCAPE=PASS.
```

Explicitly NOT requested: relaxing `apparmor_restrict_unprivileged_userns`,
disabling any AppArmor profile, adding a sandbox user, or restarting
Production. Note: bubblewrap itself still needs a working unprivileged user
namespace; if the kernel/AppArmor policy continues to deny root mapping, the
remaining option is a dedicated sandbox user (root-created) — also
approval-gated.
