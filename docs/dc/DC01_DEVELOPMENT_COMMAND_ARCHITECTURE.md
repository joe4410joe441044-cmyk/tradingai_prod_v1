# DC-01 · PHASE F — Development Command Foundation

## Placement decision

Development Command is placed **inside the existing Supervisor** (`SupervisorPage.jsx`) as a new read-only panel (`DevelopmentCommandPanel`), matching "既存Supervisor内に設置". No new top-level tab is created, avoiding duplication with existing Supervisor/Advisor surfaces.

## UI structure (5 sections)

| Section | Content | Default |
|---|---|---|
| OVERVIEW | mode badge, workstream/integration counts, git branch@head, generated timestamp | visible |
| INTEGRATION | cross-tab integration registry table | collapsed |
| DEVELOPMENT | OpenCode task controller status | collapsed |
| KNOWLEDGE | Knowledge Hub status key/values | collapsed |
| AI COMMAND CHAT | ChatGPT bridge feasibility/status | collapsed |

- Every status display carries **evidence + timestamp** (registry JSON `lastVerified`, API `generatedAt`, git metadata).
- Normal state: glanceable (chips + counts). Details expand on demand.

## Backend ↔ Frontend consistency

- Single source of truth: `backend/development_command/data/registry.json`.
- Backend exposes read-only `GET /api/development-command/*` (overview, workstreams, integrations, knowledge, chatgpt-bridge).
- Frontend `api/developmentCommandClient.js` fetches `overview` and renders from the same payload → backend and frontend cannot diverge.

## Implementation (files added, DC worktree only)

- `backend/development_command/__init__.py`, `registry.py`, `api.py`, `data/registry.json`
- `backend/main.py` — mount `development_command_router` (import + `app.include_router`)
- `frontend/src/api/developmentCommandClient.js`
- `frontend/src/components/development-command/DevelopmentCommandPanel.jsx`
- `frontend/src/pages/SupervisorPage.jsx` — render `<DevelopmentCommandPanel />`
- `frontend/src/styles/supervisor.css` — `.dc-*` styles

## Safety

- Read-only (`GET` only). No mutation of runtime, Knowledge Hub, or Git.
- `PRODUCTION_MUTATION=APPROVAL_REQUIRED`, `CANONICAL_MAIN_INTEGRATION=APPROVAL_REQUIRED` honored — no production/main integration performed.
