# DC-01 · PHASE D — ChatGPT Cross-Account Bridge Feasibility

## Scope

Share information from ChatGPT Account A / Account B into the Knowledge Hub.

## Verified facts (evidence-based)

1. **No automatic ChatGPT → Knowledge Hub push is implemented or verified.** Full auto-send is **NOT PASS**.
2. `backend/knowledge_hub/chatgpt_sync/feasibility.py` already reports:
   - real-time sync: `UNKNOWN` / `REQUIRES_FUTURE_VERIFICATION` (official docs blocked)
   - `MANUAL_REFRESH`: `SUPPORTED_WITH_USER_ACTION`
3. `chatgpt_sync/export_diff.py` handles `MISSING_FROM_EXPORT` non-destructively (no deletes on missing items).
4. The standard ChatGPT chat history is **not** assumed to be freely retrievable via an external API.

## Capability assessment

| Capability | Status |
|---|---|
| ChatGPT integration feature (official) | UNKNOWN (not verified; no API key/credential registered) |
| Authenticated Handoff API | NOT_IMPLEMENTED (Contabo side has no authenticated inbound handoff endpoint beyond G12 import authorization) |
| Structured Handoff | PARTIAL (import schema exists; not for ChatGPT-origin live push) |
| Send history / dedup / retry | NOT_IMPLEMENTED for live auto-push |
| Per-account access control | NOT_IMPLEMENTED |

## Recommended path (safe, honest)

- **Contabo-side receive base:** reuse G12 authorized import (`production_ingest.py` `run_authorized_import`) as the receiving gate — HMAC or `EXISTING_OPERATOR_LOGIN` + CSRF + single-use ledger.
- **Manual / semi-auto alternative:** ChatGPT Account A/B export → `chatgpt_import` / `chatgpt_sync` `MANUAL_REFRESH` → operator-approved import. This is the only currently-supported route.
- **Do not** register external credentials or send secrets to external destinations (approval-required, blocked by autonomy policy).

## Report

- `CHATGPT_BRIDGE_FEASIBILITY_REPORTED = YES`.
- Automatic send: **NOT VERIFIED / NOT PASS**.
- Supported today: manual/semi-auto via existing ChatGPT import + G12 authorized intake.
- Next step (requires Operator approval): evaluate an official ChatGPT integration / authenticated handoff API and register credentials.
