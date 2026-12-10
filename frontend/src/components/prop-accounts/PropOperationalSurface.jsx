/**
 * PROP operational surface (container).
 *
 * Owns data acquisition for the PROP dashboard and hands a pure view to
 * PropOperationalDashboard. Reads only; the single mutation is the explicit
 * PROP BOT start/stop, which the backend alone adjudicates.
 */

import { useCallback, useEffect, useMemo, useState } from "react";

import { buildPropAccountStatus } from "../../features/prop-accounts/propAccountStatusModel.js";
import { fetchHyroSavedSnapshot } from "../../features/prop-accounts/hyroSavedSnapshotApi.js";
import { readHyroObservationReadModel } from "../../features/prop-accounts/hyroObservationReadApi.js";
import { buildPropOperationalView } from "../../features/prop-accounts/propOperationalViewModel.js";
import {
    automationErrorCode,
    fetchAutomationStatus,
    fetchPropConfiguration,
    fetchPropConfigurationStatus,
    fetchRegistryAccounts,
    fetchRegistryContext,
    startPropAutomation,
    stopPropAutomation,
} from "../../features/prop-accounts/propOperationalApi.js";
import { validateManualEntryReadiness } from "../../features/prop-accounts/hyroAutomationApi.js";
import PropOperationalDashboard from "./operational/PropOperationalDashboard.jsx";

const EMPTY = Object.freeze({
    accounts: [],
    accountsStatus: "LOADING",
    context: null,
    propStatus: null,
    propConfiguration: null,
    automation: null,
    savedSnapshotModel: null,
    observationReadModel: null,
    botStatus: null,
});

async function readBotStatus(signal) {
    try {
        const response = await fetch("/api/bot/status", { credentials: "same-origin", signal });
        if (!response.ok) return null;
        return await response.json();
    } catch {
        return null;
    }
}

export default function PropOperationalSurface({ onOpenAccountStatus = () => {} }) {
    const [data, setData] = useState(EMPTY);
    const [selectedAccountId, setSelectedAccountId] = useState(null);
    const [botPending, setBotPending] = useState(false);
    const [botError, setBotError] = useState(null);

    const load = useCallback(async (signal) => {
        const [registry, propStatus, automation, snapshot, observation, bot] = await Promise.all([
            fetchRegistryAccounts({ signal }),
            fetchPropConfigurationStatus({ signal }),
            fetchAutomationStatus({ signal }),
            fetchHyroSavedSnapshot(),
            readHyroObservationReadModel({ signal }),
            readBotStatus(signal),
        ]);
        if (signal?.aborted) return;

        const accounts = registry.ok && Array.isArray(registry.data?.accounts) ? registry.data.accounts : [];
        const accountsStatus = registry.ok
            ? (registry.data?.status ?? "AVAILABLE")
            : (registry.status === 401 ? "UNAUTHENTICATED" : "UNAVAILABLE");

        // Configured contract coordinates come from the persisted store when a
        // configuration exists; otherwise they stay explicitly unset.
        const stored = propStatus.ok ? propStatus.data : null;
        const configuredCoordinates = stored?.accounts?.length
            ? { providerId: "HYROTRADER", challengeId: "CORE", phaseId: "PHASE_1", accountId: stored.accounts[0] }
            : null;

        const configurationResult = configuredCoordinates
            ? await fetchPropConfiguration(configuredCoordinates, { signal })
            : { ok: false, data: null };

        if (signal?.aborted) return;

        setData({
            accounts,
            accountsStatus,
            context: null,
            propStatus: stored,
            propConfiguration: configurationResult.ok ? configurationResult.data?.configuration ?? null : null,
            automation: automation.ok
                ? {
                    ...(automation.data?.automation ?? {}),
                    manualEntry: validateManualEntryReadiness(automation.data?.manualEntry),
                }
                : null,
            savedSnapshotModel: snapshot?.ok ? snapshot.snapshot : null,
            observationReadModel: observation?.ok ? observation.readModel : null,
            botStatus: bot,
        });
        setSelectedAccountId((current) => {
            if (current) return current;
            const first = accounts.find((entry) => (entry?.accountSummary?.accountId ?? entry?.accountId));
            return first ? (first.accountSummary?.accountId ?? first.accountId) : null;
        });
    }, []);

    useEffect(() => {
        const controller = new AbortController();
        load(controller.signal);
        const id = setInterval(() => load(controller.signal), 15000);
        return () => { controller.abort(); clearInterval(id); };
    }, [load]);

    // Registry context for the DISPLAY account only. It never rebinds runtime.
    useEffect(() => {
        if (!selectedAccountId) return undefined;
        const controller = new AbortController();
        fetchRegistryContext(selectedAccountId, { signal: controller.signal }).then((result) => {
            if (controller.signal.aborted) return;
            setData((current) => ({ ...current, context: result.ok ? result.data : null }));
        });
        return () => controller.abort();
    }, [selectedAccountId]);

    const statusModel = useMemo(() => {
        try {
            return buildPropAccountStatus({
                providerId: "HYROTRADER",
                savedSnapshotModel: data.savedSnapshotModel,
                observationReadModel: data.observationReadModel,
                challengeSelection: null,
                registeredAccounts: data.accounts,
                protectionReadModel: null,
            });
        } catch {
            return null;
        }
    }, [data.savedSnapshotModel, data.observationReadModel, data.accounts]);

    const view = useMemo(() => buildPropOperationalView({
        providerId: "HYROTRADER",
        registryAccounts: data.accounts,
        registryContext: data.context,
        selectedAccountId,
        statusModel,
        propStatus: data.propStatus,
        propConfiguration: data.propConfiguration,
        automation: data.automation,
        botStatus: data.botStatus,
        capabilityConfirmed: false,
    }), [data, selectedAccountId, statusModel]);

    const runBotAction = useCallback(async (action) => {
        setBotPending(true);
        setBotError(null);
        try {
            const result = await (action === "START" ? startPropAutomation() : stopPropAutomation());
            if (!result.ok) {
                setBotError(`${action} は実行されませんでした（${automationErrorCode(result) ?? `HTTP ${result.status}`}）`);
            }
            const refreshed = await fetchAutomationStatus();
            if (refreshed.ok) {
                setData((current) => ({
                    ...current,
                    automation: refreshed.data?.automation
                        ? {
                            ...(refreshed.data.automation),
                            manualEntry: validateManualEntryReadiness(refreshed.data?.manualEntry),
                        }
                        : current.automation,
                }));
            }
        } finally {
            setBotPending(false);
        }
    }, []);

    return (
        <PropOperationalDashboard
            view={view}
            onSelectAccount={setSelectedAccountId}
            onOpenAccountStatus={onOpenAccountStatus}
            onStartBot={() => runBotAction("START")}
            onStopBot={() => runBotAction("STOP")}
            botPending={botPending}
            botError={botError}
        />
    );
}
