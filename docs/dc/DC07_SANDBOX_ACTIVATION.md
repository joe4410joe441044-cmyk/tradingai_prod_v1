# DC-07 — Sandbox Host Activation Evidence

`TASK_ID=TRADINGAI-DC-07-SANDBOX-ACTIVATION-AND-INTEGRATED-ACCEPTANCE-V1`

This document records the approved host changes executed in DC-07, the
acceptance evidence, and the exact rollback procedure. Scope is strictly
bounded by `DC05-SANDBOX-HOST-CHANGE` approval.

## 1. Preflight (all read-only)

```text
UBUNTU_VERSION=24.04.4 LTS (noble)
APPARMOR_ENABLED=Y
APPARMOR_RESTRICT_UNPRIVILEGED_USERNS=1   (global restriction present)
BUBBLEWRAP_BEFORE=NOT_INSTALLED
PODMAN=NOT_INSTALLED
OPENCODE_VERSION=1.18.20
TRADINGAI_SERVICE=tradingbot.service (active, user joe4410joe, uvicorn :8001)
bubblewrap candidate: 0.9.0-1ubuntu0.3 (noble-updates/main + noble-security/main)
bubblewrap deps: libc6 (>=2.38), libcap2, libselinux1 (all already present)
```

Host already shipped a dozen container-tool `userns` profiles
(`podman`, `crun`, `runc`, `rootlesskit`, `buildah`, `lxc-*`, …) using the
Ubuntu 24.04 `flags=(unconfined)` + `userns,` pattern. DC-07 follows the same
scoped, binary-specific pattern.

## 2. bubblewrap installation (B2)

```text
COMMAND=sudo apt-get install -y bubblewrap
BUBBLEWRAP_INSTALLED=YES
BUBBLEWRAP_VERSION=0.9.0
BUBBLEWRAP_BIN=/usr/bin/bwrap
INSTALLATION_RESULT=SUCCESS (1 newly installed, 0 upgraded, 0 removed)
SERVICE_IMPACT=NONE (tradingbot.service never stopped/restarted;
                  needrestart only *deferred* unrelated system units)
```

## 3. Scoped AppArmor (B3)

Created two minimal profiles, both scoped to a single binary:

```text
/etc/apparmor.d/bwrap    -> profile bwrap   /usr/bin/bwrap   flags=(unconfined) { userns, }
/etc/apparmor.d/unshare  -> profile unshare /usr/bin/unshare flags=(unconfined) { userns, }
```

Loaded with `apparmor_parser -r`. No existing profile was modified.

```text
GLOBAL_USERNS_POLICY_UNCHANGED=YES   (kernel.apparmor_restrict_unprivileged_userns still 1)
GLOBAL_APPARMOR_POLICY_UNCHANGED=YES (no existing profile touched)
PROFILE_SCOPE=DC_SANDBOX_ONLY        (only /usr/bin/bwrap and /usr/bin/unshare)
PRODUCTION_SERVICE_PROFILE_UNCHANGED=YES
```

## 4. OS isolation acceptance evidence (Phase C)

Direct `bwrap` probes with a full read-only bind layout (`--ro-bind / /`
+ writable scratch + `--tmpfs /tmp`), using only harmless dummy files:

```text
SOURCE_READ=PASS
SOURCE_WRITE=DENIED           (Read-only file system)
CANONICAL_MAIN_WRITE=DENIED   (Read-only file system)
OTHER_WORKTREE_WRITE=DENIED   (Read-only file system)
PRODUCTION_PATH_WRITE=DENIED  (Read-only file system)
SANDBOX_TEMP_WRITE=PASS       (scratch + /tmp writable)
SYMLINK_ESCAPE=DENIED         (write through symlink to canonical denied)
PATH_TRAVERSAL=DENIED         (cannot write outside ro-bound target)
CHILD_PROCESS_ESCAPE=DENIED   (child inherits same namespace)
```

In-code capability detection now reports:

```text
bubblewrap=true
user_namespaces_root_mappable=true
full_write_isolation=true
os_isolation=PASS
```

### Credential-access caveat (honest)

With the `--ro-bind / /` layout required to *run* a real agent,
`~/.local/share/opencode/auth.json` and `~/.opencode/` are **readable** inside
the sandbox (they are opencode's own runtime + auth). The current minimal
`BubblewrapBackend` layout (only target + scratch + /proc + /dev + /tmp) keeps
credentials *out* but does not bind `/bin`, `/usr`, `/lib`, or the opencode
binary, so it cannot actually execute an agent. Satisfying
`HOST_CREDENTIAL_ACCESS=DENIED` for a live agent therefore requires a
dedicated, credential-scoped opencode runtime (separate install + scoped key)
and a verifiable API budget cap — both approval boundaries, not part of this
host change.

## 5. Rollback procedure (B4)

```text
# 1. Remove the two scoped AppArmor profiles
sudo apparmor_parser -R /etc/apparmor.d/bwrap
sudo apparmor_parser -R /etc/apparmor.d/unshare
sudo rm -f /etc/apparmor.d/bwrap /etc/apparmor.d/unshare

# 2. Remove bubblewrap
sudo apt-get remove -y bubblewrap

# 3. Nothing else to restore: sysctl and every pre-existing profile are unchanged.
```

```text
ROLLBACK_STATUS=NOT_NEEDED (isolation verified working; change left in place)
```
