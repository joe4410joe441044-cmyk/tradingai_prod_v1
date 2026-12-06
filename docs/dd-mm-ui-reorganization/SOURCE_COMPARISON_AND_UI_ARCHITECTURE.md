# DD Money Management UI Reorganization — Source Comparison and Architecture

Task: `TRADINGAI-DD-MM-UI-REORGANIZATION-AUTONOMOUS-1`

## Sources observed

- Canonical repository: `/home/joe4410joe/tradingai_prod_v1`
  - Branch: `main`
  - Git HEAD at discovery: `3e66363ef43f1926a633e971be24d1d5414e82f5`
  - The canonical worktree was already dirty; no canonical file was edited.
- Completed integration reference: `/home/joe4410joe/tradingai_prod_v1.worktrees/dd-dda-ff02-full-ui-integration`
  - Branch: `integration/dd-dda-ff02-full-ui-production`
  - HEAD: `6f72ae5fce72f07792cd5643f95137f1b738fcfb`
- Five-tab preview source candidate: `/home/joe4410joe/tradingai_prod_v1.worktrees/money-management-authority`
  - Branch: `feature/money-management-authority`
  - HEAD: `830fbaa39e226829986c4dfea9f0467c74a4a642`
  - Exact five-tab labels and the established Overview, Configuration, Monitoring, Simulation, and Analysis workspaces are present.
  - Vite config defaults to port 5173 and proxies `/api` to a remote Backend.
- Port 5175 discovery: no server-side listener or Vite process was running at discovery time. A Windows-side SSH forward therefore could not be tied to a live PID. The candidate above is an implementation match, not a claimed process identity.

## Feature reconciliation

| Area | Decision | Result |
|---|---|---|
| Master control / Saved / Effective / Executed | KEEP_PRODUCTION | Existing authoritative panel and UNKNOWN handling retained. |
| Five-tab layout | ADOPT_PREVIEW | Overview, Configuration, Monitoring, Simulation, Analysis & Projection. |
| Profile selector | MERGE_BOTH | Display-only NORMAL / PROP selector; never changes runtime mode or authority. |
| NORMAL configuration | KEEP_PRODUCTION | Existing API contract, validation, save/reset/discard and rule controls retained. |
| NORMAL monitoring | KEEP_PRODUCTION | PAPER/LIVE selection and provenance stay isolated. |
| NORMAL simulation | ADOPT_PREVIEW | Existing isolated simulation, scenario comparison and sizing retained. |
| NORMAL analysis | ADOPT_PREVIEW | Existing statistics, projection, history and analytics retained. |
| PROP configuration | KEEP_PRODUCTION | Provider → Challenge → Phase hierarchy and separate persistence retained. |
| PROP overview | REORGANIZE | PROP-only UNKNOWN / NOT CONNECTED facts; no NORMAL gauges. |
| PROP monitoring | PRESERVE_AS_READ_ONLY | Dedicated screen; unavailable runtime facts remain UNKNOWN. |
| PROP simulation | NOT_IMPLEMENTED | Dedicated safe screen; no NORMAL config or runtime mutation. |
| PROP analysis | NOT_IMPLEMENTED | Dedicated safe screen; no fabricated statistics. |
| Duplicate or misleading data | REMOVE_DUPLICATE | NORMAL workspaces are never rendered under PROP tabs. |
| Backend additions | NOT_REQUIRED | Current UI can honestly represent unavailable PROP runtime functions. |

## Authority architecture

1. `profile` is a display/editing context only.
2. NORMAL configuration continues through the existing Money Management API and authority model.
3. PROP configuration remains keyed by Provider, Challenge, Phase, and Account and never imports NORMAL values.
4. PROP runtime monitoring, simulation and analysis do not exist as authoritative Backend functions; the UI presents explicit `NOT CONNECTED`, `UNKNOWN`, or `NOT IMPLEMENTED` states.
5. Switching profile or tabs performs no Runtime START/STOP, SavedMode mutation, MM save, execution-authority mutation, order action, or position action.
6. Simulation remains isolated from saved configuration and runtime authority.

## Ten-screen map

- NORMAL: Overview, Configuration, Monitoring, Simulation, Analysis & Projection — implemented with existing production-integrated workspaces.
- PROP: Overview and Configuration — implemented; Monitoring, Simulation, Analysis & Projection — dedicated honest availability screens with no fabricated data or cross-profile authority.
