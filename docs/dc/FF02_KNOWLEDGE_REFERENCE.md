<!-- Source: FF02 workstream chat, https://chatgpt.com/c/6b02d133-3f84-83ee-bd4d-4b6e6bee98f1. Operator observations are source-reported. -->
# TRADINGAI-WORK-FF02-TO-KNOWLEDGE-HUB-INTEGRATION-REPORT-1

FROM: WORK FF②
TO: KNOWLEDGE HUB
TYPE: CANONICAL KNOWLEDGE UPDATE
DATE: 2026-12-09

## 1. Purpose

Record the current architecture, ownership boundaries, integration dependencies, Production UI observations, and unresolved issues of Work FF02.

This document is a knowledge update, not an implementation authorization.

## 2. Work FF02 Ownership

Work FF02 owns:

- Provider-aware Market Selection.
- Capital-aware Market Selection integration.
- MARKET INTELLIGENCE NORMAL / PROP presentation.
- ACCOUNT STATUS frontend.
- ACCOUNT MANAGEMENT frontend.
- Account-scoped selection context.
- Official provider universe consumption.
- Shared KuCoin market observation consumption.
- MM and PROP rule result consumption.
- Microstructure Edge and Trading Cycle selection handoff.
- FF02 Production integration and acceptance.

## 3. External Ownership

WORK CC:

- HyroTrader native MCP connectivity.
- Provider authentication and account identity.
- Canonical account registry backend.
- Account observation and official instrument universe acquisition.
- Provider execution authority and order lifecycle.

WORK DD:

- PROP challenge contract catalog.
- Official PROP rules.
- Rule evaluation and pre-breach protection policy.

WORK DDA:

- Money Management.
- Capital authority.
- Risk budget.
- Position sizing.
- Margin calculation and sufficiency.

FF02 consumes these authoritative outputs without duplicating their internal implementations.

## 4. Canonical Provider Architecture

- HyroTrader connectivity uses the native HyroTrader MCP route.
- Bybit connectivity is not required or authorized for this architecture.
- Existing KuCoin market observations may be reused for PROP market analysis subject to verified instrument compatibility.
- KuCoin instruments must not substitute for an unverified HyroTrader official universe.
- Market analysis, execution eligibility, and order authority remain separate.
- Unknown capital or margin authority must remain fail-closed.
- Historical observations must never be promoted to current account authority.

## 5. Latest UI Observations

The latest operator screenshots show:

PAPER:
- Equity: 1,000.00 USDT.
- Available balance: 1,000.00 USDT.
- Margin fields unavailable.
- Position observation UNKNOWN / STALE.

REAL:
- Equity and available balance displayed as 7.90 USDT.
- Position displayed as FLAT.
- Runtime remains PAPER / STOPPED.
- Real order execution disabled.

PROP:
- ACCOUNT MANAGEMENT UI exists.
- Registered account information unavailable.
- Account identity binding unverified.
- Account financial observation unavailable.
- Official instrument universe unavailable or unknown.
- PROP rule authority unavailable.
- Execution authority NONE.

MARKET INTELLIGENCE:
- Market Selection evidence unavailable.
- Candidate ranking unavailable.
- Capital and risk budget unavailable.
- KuCoin market analysis currently presented as NORMAL-only.

These are operator-visible observations, not independently verified backend or provider facts.

## 6. Unresolved Integration Dependencies

- Canonical account registry availability.
- Account-specific provider verification.
- Account observation refresh and identity binding.
- Official HyroTrader universe acquisition.
- Available margin authority.
- MM and PROP runtime authority.
- Shared KuCoin market analysis compatibility.
- Downstream selection context propagation.
- Account-specific freshness and status presentation.

The responsible workstream must be identified from actual implementation evidence before assigning defects.

## 7. Global Production Policy

USER_UI_ACCEPTANCE_ENVIRONMENT=PRODUCTION_ONLY

PREVIEW_PURPOSE=INTERNAL_AI_VERIFICATION_ONLY

USER_PREVIEW_REVIEW_REQUIRED=NO

- Integrate against the latest active Production backend and frontend.
- Preserve other workstreams.
- Permit independently safe partial releases.
- Production deployment requires explicit authorization.
- Trading authorization remains separate.
- Do not create new worktrees or branches without approval.

## 8. Knowledge Hub Required Action

Register this report as the current FF02 ownership and integration reference.

Reconcile it with existing canonical architecture records.

Preserve source provenance and distinguish:

- Implemented.
- Tested.
- Independently audited.
- Production deployed.
- Operator observed.
- Provider verified.
- Unresolved.
- Not authorized.

Do not mark external dependencies as completed based solely on FF02 UI implementation.

KNOWLEDGE_UPDATE_REQUIRED=YES

IMPLEMENTATION_AUTHORIZATION=NO

PRODUCTION_AUTHORIZATION=NO

ORDER_AUTHORIZATION=NO
