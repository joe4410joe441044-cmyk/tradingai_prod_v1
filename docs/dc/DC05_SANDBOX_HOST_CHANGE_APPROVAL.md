# DC-05 — Sandbox Host Change Approval Request

`APPROVAL_REQUEST_ID=DC05-SANDBOX-HOST-CHANGE`

This document is a **formal approval request** for host-level changes required to
achieve real OS-level write isolation. No sudo / apt / AppArmor / systemd system
service operation has been (or will be) executed without explicit approval.

## 1. Root Cause (re-confirmed read-only, not re-investigated)

```text
BUBBLEWRAP=NOT_INSTALLED
PODMAN=NOT_INSTALLED
DOCKER=NOT_INSTALLED
UNPRIVILEGED_USER_NAMESPACE=BLOCKED
APPARMOR_RESTRICTION=ACTIVE (apparmor_restrict_unprivileged_userns=1)
unshare --user --map-root-user  ->  EPERM (write failed /proc/self/uid_map)

SANDBOX_BACKEND=none
FULL_WRITE_ISOLATION=false
```

## 2. Architecture Comparison (A2)

| Method | Write isolation | Host security | Needs root | OpenCode compat | Verdict |
|---|---|---|---|---|---|
| bubblewrap | Strong (namespaces) | High | install (apt) | Good | **RECOMMENDED** (if AppArmor allowed) |
| systemd system sandbox | Strong | High | root system unit | Partial | Rejected: DC must not own a system service |
| dedicated sandbox user | Medium (UID/GID) | Medium | useradd | Good | Fallback (still no namespace isolation) |
| Podman rootless | Strong (userns) | High | install (apt) | Good | Recommended alt; blocked by same AppArmor |
| isolated worker (readonly_snapshot) | None (naive) | Low | no | Good | Implemented, **NOT a security boundary** |

Priority order used: PRODUCTION_SAFETY > WRITE_ISOLATION > HOST_SECURITY >
LOW_RESOURCE_COST > OPENCODE_COMPATIBILITY > MAINTAINABILITY.

## 3. Recommended Method

```text
RECOMMENDED_METHOD=bubblewrap (bwrap), else rootless Podman
REQUIRED_PACKAGES=bubblewrap (or podman)
REQUIRED_PRIVILEGES=root (sudo apt install); optionally AppArmor profile for
                    unprivileged userns for the opencode/opencode user
HOST_FILES_TO_CHANGE=
    - install: bubblewrap (apt)
    - AppArmor: create profile that allows unprivileged userns for a
      dedicated sandbox user (do NOT set apparmor_restrict_unprivileged_userns=0 globally)
PRODUCTION_IMPACT=NONE (read-only; no trading runtime change)
SECURITY_IMPACT=Introduces user namespaces for a limited user; AppArmor scoped
                to that user only, not global relaxation.
ROLLBACK=
    - apt remove bubblewrap
    - remove AppArmor profile; re-enable apparmor_restrict_unprivileged_userns=1
ACCEPTANCE_TEST=
    - sandbox_probe.run_acceptance() -> SOURCE_WRITE=DENIED, FULL_WRITE_ISOLATION=true
    - SYMLINK_ESCAPE=DENIED, PATH_TRAVERSAL=DENIED, CHILD_PROCESS_ESCAPE=DENIED
```

## 4. Current Status (approved-free work completed)

All safe, non-host code is implemented and tested. OS isolation remains honestly
reported as BLOCKED, so the agent gate stays closed:

```text
FULL_WRITE_ISOLATION=false
DC_ALLOW_OPENCODE_EXECUTION=false
OPENCODE_AGENT_GATE=BLOCKED (fail-closed)
```
