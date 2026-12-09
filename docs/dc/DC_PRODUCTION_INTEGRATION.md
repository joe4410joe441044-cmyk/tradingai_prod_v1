# Development Command production integration

Canonical main was verified at `3e66363ef43f1926a633e971be24d1d5414e82f5`.
Both active production pointers resolve to the CC release based on `0724721`.
Production HTTPS returned 200 for the frontend and 404 for the DC overview.
The runtime service was active. Production UI acceptance remains pending.

Replay the DC-only delta from `1447170` through this candidate. The DC branch
contains unrelated inherited commits, so a full branch merge would carry
out-of-scope changes. The reviewed patch set is retained in the DC worktree
under `logs/dc/integration-candidate/` with SHA-256 checksums.

- `dc.patch` contains the DC package, DC documentation and tests, and the
  Supervisor page, component, client, and styles.
- `main-main.patch` and `active-main.patch` integrate the same router,
  task worker lifecycle, and CSRF paths into their respective backend baselines.
- `main-auth.patch` brings only the existing route-level CSRF function from
  the active release to Canonical main, where the function was missing.

Each candidate passed 166 DC tests with two host-dependent skips, 74 Supervisor
tests, and a production-mode frontend build. An isolated FastAPI app using the
real DC routers returned 200 for overview, coordination, tasks, approval and
handoff reads and rejected unauthenticated task creation with 401.

After explicit approval, recheck both base revisions, release pointers and
dirty paths. Commit only the reviewed DC paths on Canonical main. Build the
production overlay from the active release revision to retain deployed
non-DC work. Stage versioned backend and frontend artifacts. Verify the
service's actual configuration, capture both current pointer targets, switch
the pointers, and restart the backend for the new routes. Check health and
perform authenticated browser acceptance on Production.

If deployment fails, restore both saved release pointers and restart the
backend against the previous release. If the DC commit must be removed from
Canonical history, revert that commit while preserving local changes.

FF02 remains pending in the DC Outbox. The Production store contained no
matching exact reference in its report title or content. Production Knowledge
Hub import requires its separate approved ingestion contract.
