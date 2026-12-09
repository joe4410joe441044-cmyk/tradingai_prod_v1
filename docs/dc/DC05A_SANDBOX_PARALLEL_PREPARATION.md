# DC-05A — Parallel Sandbox Preparation (DC-06 Phase H)

`TASK_ID=TRADINGAI-DC-06-AUTONOMOUS-DEVELOPMENT-CONTROLLER-V1` (Phase H)

This record reuses the DC-05 approval request — the sandbox blocker investigation
was completed in DC-03/DC-04 and is not repeated here. It only re-states the
checklist required to activate the sandbox once host approval is granted.

## Approval Request (reused, not re-opened)

```text
APPROVAL_REQUEST_ID=DC05-SANDBOX-HOST-CHANGE
```

Full rationale, architecture comparison, and rollback are in
[`DC05_SANDBOX_HOST_CHANGE_APPROVAL.md`](DC05_SANDBOX_HOST_CHANGE_APPROVAL.md).

## Parallel Preparation Checklist

```text
BUBBLEWRAP_INSTALLATION_PLAN=READY
    - apt install bubblewrap (root), scoped to the DC sandbox user only

SCOPED_APPARMOR_PROFILE=READY
    - profile permitting unprivileged userns for a dedicated sandbox user;
      apparmor_restrict_unprivileged_userns stays 1 globally (no global relax)

HOST_CHANGE_SCOPE=READY
    - bubblewrap package + one AppArmor profile + one sandbox user

ROLLBACK_PROCEDURE=READY
    - apt remove bubblewrap; delete AppArmor profile; re-enable restriction

PRODUCTION_IMPACT=NONE
    - no trading runtime, Knowledge Store, or order path is touched

OS_ISOLATION_ACCEPTANCE=READY
    - re-run sandbox_probe.run_acceptance(): SOURCE_WRITE=DENIED,
      FULL_WRITE_ISOLATION=true, SYMLINK_ESCAPE/PATH_TRAVERSAL/CHILD_PROCESS_ESCAPE=DENIED
```

## Status

```text
HOST_CHANGE_APPROVAL=APPROVAL_REQUIRED (not self-approved)
CURRENT_SANDBOX_BACKEND=none
CURRENT_FULL_WRITE_ISOLATION=false
CURRENT_OPENCODE_AGENT_GATE=BLOCKED
```

**This instruction sheet is not authorization.** bubblewrap installation and
AppArmor changes remain blocked until the operator approves
`DC05-SANDBOX-HOST-CHANGE`.
