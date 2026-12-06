/**
 * ISOLATED PREVIEW HARNESS — dev-only, never shipped in the production bundle.
 *
 * Renders PropAccountStatusView against sanitized fixture data so the new
 * PROP CHALLENGE selection / identity / protection UI can be visually
 * verified without any live provider connection, credential, or backend.
 *
 * Query params:
 *   ?accounts=all    -> inject the sanitized registered-accounts fixture list
 *   ?protection=KEY  -> inject a sanitized protection read-model fixture
 *                       (notApplied | appliedSafe | appliedWarning |
 *                        appliedEntryBlock | appliedPosition | stopped)
 *
 * Every value is SIMULATED. It is NOT a purchased account.
 */

import { createRoot } from "react-dom/client";

import PropAccountStatusView from "../components/prop-accounts/PropAccountStatusView.jsx";
import { REGISTERED_ACCOUNTS, PROTECTION_FIXTURES } from "../features/prop-accounts/propChallengeFixtures.js";
import { ACCOUNT_MANAGEMENT_FIXTURES } from "../features/prop-accounts/accountManagementFixtures.js";

import "../App.css";
import "../index.css";
import "../styles/dashboard.css";
import "../styles/market-intelligence.css";
import "../styles/market-recorder.css";
import "../styles/ai-advisor.css";
import "../styles/money-management.css";
import "../styles/operation-preparation.css";
import "../styles/help.css";
import "../styles/parameter-settings.css";
import "../styles/trade-history.css";

const params = new URLSearchParams(window.location.search);
const accountsMode = params.get("accounts");
const protectionKey = params.get("protection");

// `accounts=all` -> legacy registered fixtures; `accounts=managed` -> the
// account-management fixtures (old expired trial + new active trial + paid
// challenges + archived account). Everything is SIMULATED fixture data.
const registeredAccounts = accountsMode === "all"
    ? REGISTERED_ACCOUNTS
    : (accountsMode === "managed" ? ACCOUNT_MANAGEMENT_FIXTURES.list : []);
const protectionReadModel = PROTECTION_FIXTURES[protectionKey] ?? null;

const rootElement = document.getElementById("root");

if (!rootElement) {
    console.error("Root element (#root) not found in preview-prop-challenge.html");
} else {
    createRoot(rootElement).render(
        <PropAccountStatusView
            providerId="HYROTRADER"
            registeredAccounts={registeredAccounts}
            protectionReadModel={protectionReadModel}
            accountManagement={{ isolatedPreview: true }}
        />,
    );
}
