/* eslint-disable react-refresh/only-export-components */
import {
    createContext,
    useCallback,
    useContext,
    useEffect,
    useMemo,
    useRef,
    useState,
} from "react";

import {
    EMPTY_HYRO_SETTINGS,
    HYRO_TRIAL_OPERATOR_ENABLED,
    deriveHyroCoreReference,
    deriveHyroSettingsRevision,
    deriveHyroTrialAccountStatus,
    deriveHyroTrialReadiness,
    DEFAULT_HYRO_TRIAL_CLIENT,
    isHyroPretradeReadyState,
    validateHyroTrialSettings,
} from "../../features/prop-accounts/hyroTrialOperatorFeature.js";
import {
    HYRO_PRETRADE_MAX_AGE_MS,
    hyroPretradeFreshness,
} from "../../features/prop-accounts/hyroTrialPretradeApi.js";

const HyroTrialOperatorContext = createContext(null);

const initialSimulation = Object.freeze({
    state: "STOPPED",
    accountId: null,
    accountName: null,
    startedAt: null,
    stoppedAt: null,
});

const staleRefreshState = () => ({
    state: "SNAPSHOT_STALE",
    previousAt: null,
    updatedAt: null,
    error: null,
});

export function HyroTrialOperatorProvider({
    children,
    client = DEFAULT_HYRO_TRIAL_CLIENT,
    enabled = HYRO_TRIAL_OPERATOR_ENABLED,
    now = () => new Date().toISOString(),
}) {
    const [accountMode, setAccountMode] = useState("KUCOIN");
    const [connection, setConnection] = useState({ state: "NOT_CHECKED", error: null });
    const [challengeList, setChallengeList] = useState({ state: "IDLE", quality: "UNKNOWN", items: [], error: null });
    const [selectedChallengeId, setSelectedChallengeId] = useState("");
    const [drafts, setDrafts] = useState({});
    const [savedSettings, setSavedSettings] = useState({});
    const [simulation, setSimulation] = useState(initialSimulation);
    const [actionError, setActionError] = useState(null);
    const [counts, setCounts] = useState({ externalNetworkCalls: 0, orderCalls: 0 });
    const [refreshState, setRefreshState] = useState({ state: "SNAPSHOT_STALE", previousAt: null, updatedAt: null, error: null });
    const [automation, setAutomation] = useState({ state: "NOT_CHECKED", status: null, error: null });
    const [pretrade, setPretrade] = useState({ state: "NOT_CHECKED", result: null, error: null });
    const modeRef = useRef(accountMode);
    const requestGeneration = useRef(0);
    const automationGeneration = useRef(0);
    const lifecycleToken = useRef(null);
    const refreshToken = useRef(null);
    const pretradeToken = useRef(null);

    const selectAccountMode = useCallback((mode) => {
        if (!enabled || !["KUCOIN", "HYRO"].includes(mode)) return;
        requestGeneration.current += 1;
        automationGeneration.current += 1;
        refreshToken.current = null;
        modeRef.current = mode;
        setRefreshState(staleRefreshState());
        setAccountMode(mode);
        setConnection((current) => current.state === "CHECKING"
            ? { state: "NOT_CHECKED", error: null }
            : current);
        setChallengeList((current) => current.state === "LOADING"
            ? { state: "IDLE", quality: "UNKNOWN", items: current.items, error: null }
            : current);
        setAutomation({ state: "NOT_CHECKED", status: null, error: null });
        setPretrade({ state: "NOT_CHECKED", result: null, error: null });
        setActionError(null);
    }, [enabled]);

    const checkConnection = useCallback(async () => {
        if (!enabled || modeRef.current !== "HYRO" || connection.state === "CHECKING") return;
        const generation = ++requestGeneration.current;
        setConnection({ state: "CHECKING", error: null });
        try {
            const result = await client.checkConnection();
            if (generation !== requestGeneration.current || modeRef.current !== "HYRO") return;
            setConnection({ state: result?.state === "CONNECTED_SAMPLE" ? "CONNECTED_SAMPLE" : "FAILED", error: null });
            setCounts((current) => ({
                externalNetworkCalls: current.externalNetworkCalls + Number(result?.externalNetworkCalls || 0),
                orderCalls: current.orderCalls + Number(result?.orderCalls || 0),
            }));
            if (typeof client.getAutomationStatus === "function") {
                const automationToken = automationGeneration.current;
                const automationResult = await client.getAutomationStatus();
                if (automationToken !== automationGeneration.current || modeRef.current !== "HYRO") return;
                setAutomation(automationResult?.ok
                    ? { state: "READY", status: automationResult.automation, error: null }
                    : { state: "FAILED", status: null, error: automationResult?.code || "HYRO_AUTOMATION_STATUS_FAILED" });
            }
        } catch {
            if (generation !== requestGeneration.current || modeRef.current !== "HYRO") return;
            setConnection({ state: "FAILED", error: "隔離サンプル接続を確認できませんでした" });
        }
    }, [client, connection.state, enabled]);

    const loadChallenges = useCallback(async () => {
        if (!enabled || modeRef.current !== "HYRO" || challengeList.state === "LOADING") return;
        const generation = ++requestGeneration.current;
        refreshToken.current = null;
        setRefreshState(staleRefreshState());
        setChallengeList({ state: "LOADING", quality: "UNKNOWN", items: [], error: null });
        try {
            const result = await client.listChallenges();
            if (generation !== requestGeneration.current || modeRef.current !== "HYRO") return;
            const items = Array.isArray(result?.challenges) ? result.challenges : [];
            const quality = result?.quality === "COMPLETE_SAMPLE" ? "COMPLETE_SAMPLE" : "INCOMPLETE";
            setChallengeList({
                state: quality !== "COMPLETE_SAMPLE" ? "INCOMPLETE" : items.length ? "READY" : "EMPTY",
                quality,
                items,
                error: quality === "COMPLETE_SAMPLE" ? null : "一覧の完全性を確認できません",
            });
            setCounts((current) => ({
                externalNetworkCalls: current.externalNetworkCalls + Number(result?.externalNetworkCalls || 0),
                orderCalls: current.orderCalls + Number(result?.orderCalls || 0),
            }));
        } catch {
            if (generation !== requestGeneration.current || modeRef.current !== "HYRO") return;
            setChallengeList({ state: "FAILED", quality: "FAILED", items: [], error: "チャレンジ一覧を取得できませんでした" });
        }
    }, [challengeList.state, client, enabled]);

    const selectedChallenge = challengeList.items.find(({ id }) => id === selectedChallengeId) ?? null;
    const selectedDraft = selectedChallengeId
        ? drafts[selectedChallengeId] ?? EMPTY_HYRO_SETTINGS
        : EMPTY_HYRO_SETTINGS;
    const selectedSavedSettings = selectedChallengeId ? savedSettings[selectedChallengeId] ?? null : null;
    const selectedSettingsRevision = deriveHyroSettingsRevision(selectedSavedSettings);
    const effectivePretrade = useMemo(() => (
        pretrade.settingsRevision
        && pretrade.settingsRevision !== selectedSettingsRevision
    ) ? { state: "NOT_CHECKED", result: null, error: null, settingsRevision: null } : pretrade,
    [pretrade, selectedSettingsRevision]);

    const selectChallenge = useCallback((challengeId) => {
        const exists = challengeList.items.some(({ id }) => id === challengeId);
        requestGeneration.current += 1;
        refreshToken.current = null;
        setRefreshState(staleRefreshState());
        setSelectedChallengeId(exists ? challengeId : "");
        setPretrade({ state: "NOT_CHECKED", result: null, error: null });
        setActionError(null);
    }, [challengeList.items]);

    const updateDraft = useCallback((name, value) => {
        if (!selectedChallengeId || !Object.hasOwn(EMPTY_HYRO_SETTINGS, name)) return;
        setPretrade({ state: "NOT_CHECKED", result: null, error: null });
        setDrafts((current) => ({
            ...current,
            [selectedChallengeId]: {
                ...(current[selectedChallengeId] ?? EMPTY_HYRO_SETTINGS),
                [name]: value,
            },
        }));
        setActionError(null);
    }, [selectedChallengeId]);

    const saveSelectedSettings = useCallback(() => {
        if (!selectedChallengeId) {
            setActionError("チャレンジを選択してください");
            return false;
        }
        const validation = validateHyroTrialSettings(selectedDraft);
        if (!validation.valid) {
            setActionError(validation.errors.join(" / "));
            return false;
        }
        setSavedSettings((current) => ({ ...current, [selectedChallengeId]: { ...selectedDraft } }));
        setPretrade({ state: "NOT_CHECKED", result: null, error: null });
        setActionError(null);
        return true;
    }, [selectedChallengeId, selectedDraft]);

    const readiness = deriveHyroTrialReadiness({
        selectedChallenge,
        savedSettings: selectedSavedSettings,
        simulation,
    });

    const startSimulation = useCallback(async () => {
        if (!selectedChallenge || !selectedSavedSettings || readiness.state !== "READY" || lifecycleToken.current) return false;
        const token = {};
        lifecycleToken.current = token;
        setActionError(null);
        setSimulation((current) => ({ ...current, state: "STARTING" }));
        try {
            const result = await client.startSimulation({
                accountId: selectedChallenge.id,
                settings: selectedSavedSettings,
            });
            if (lifecycleToken.current !== token) return false;
            if (result?.state !== "RUNNING") throw new Error("unexpected state");
            setCounts((current) => ({ ...current, orderCalls: current.orderCalls + Number(result?.orderCalls || 0) }));
            setSimulation({
                state: "RUNNING",
                accountId: selectedChallenge.id,
                accountName: selectedChallenge.accountName,
                startedAt: now(),
                stoppedAt: null,
            });
            return true;
        } catch {
            if (lifecycleToken.current === token) {
                setSimulation(initialSimulation);
                setActionError("シミュレーションSTARTに失敗しました。再操作できます");
            }
            return false;
        } finally {
            if (lifecycleToken.current === token) lifecycleToken.current = null;
        }
    }, [client, now, readiness.state, selectedChallenge, selectedSavedSettings]);

    const stopSimulation = useCallback(async () => {
        if (simulation.state !== "RUNNING" || lifecycleToken.current) return false;
        const token = {};
        const running = simulation;
        lifecycleToken.current = token;
        setActionError(null);
        setSimulation((current) => ({ ...current, state: "STOPPING" }));
        try {
            const result = await client.stopSimulation({ accountId: running.accountId });
            if (lifecycleToken.current !== token) return false;
            if (result?.state !== "STOPPED") throw new Error("unexpected state");
            setCounts((current) => ({ ...current, orderCalls: current.orderCalls + Number(result?.orderCalls || 0) }));
            setSimulation({ ...running, state: "STOPPED", stoppedAt: now() });
            return true;
        } catch {
            if (lifecycleToken.current === token) {
                setSimulation(running);
                setActionError("シミュレーションSTOPに失敗しました。再操作できます");
            }
            return false;
        } finally {
            if (lifecycleToken.current === token) lifecycleToken.current = null;
        }
    }, [client, now, simulation]);

    const runReadOnlyPretrade = useCallback(async () => {
        if (
            selectedChallenge?.readKind !== "ISSUED_READ_ONLY"
            || !selectedSavedSettings
            || pretradeToken.current
            || typeof client.runReadOnlyPretrade !== "function"
        ) return false;
        const token = {};
        pretradeToken.current = token;
        const generation = requestGeneration.current;
        const challengeId = selectedChallenge.id;
        setPretrade({ state: "CHECKING", result: null, error: null });
        try {
            const result = await client.runReadOnlyPretrade();
            if (generation !== requestGeneration.current || selectedChallengeId !== challengeId) return false;
            const blockers = Array.isArray(result?.blockers) ? result.blockers : ["PREFLIGHT_RESULT_INVALID"];
            const readStatus = result?.readStatus
                || (isHyroPretradeReadyState(result?.state) ? "SUCCESS" : result?.state === "PARTIAL" ? "PARTIAL" : "FAILED");
            const expiryStatus = result?.expiryStatus || result?.target?.expiryStatus || "UNCONFIRMED";
            const validityStatus = result?.preOrderValidity?.status
                || (result?.state === "READY" ? "PASS" : "BLOCKED");
            const fresh = hyroPretradeFreshness(result).fresh;
            const expired = !fresh || expiryStatus === "EXPIRED";
            const failed = readStatus === "FAILED" || result?.state === "BLOCKED";
            // Pre-order readiness comes from official-response validity, not
            // from a manually confirmed expiry.  Unknown expiry alone does not
            // invalidate the view.
            const confirmed = readStatus === "SUCCESS" && result?.state === "READY" && validityStatus === "PASS";
            setCounts((current) => ({
                externalNetworkCalls: current.externalNetworkCalls + Number(result?.externalNetworkCalls || 0),
                orderCalls: current.orderCalls + Number(result?.orderCalls || 0),
            }));
            setPretrade({
                state: expired ? "EXPIRED" : failed ? "BLOCKED" : confirmed ? "READY" : "PARTIAL",
                result,
                error: blockers.length
                    ? blockers.join(" / ")
                    : expired ? "PRETRADE_STATE_EXPIRED" : null,
                settingsRevision: deriveHyroSettingsRevision(selectedSavedSettings),
            });
            return confirmed && !expired;
        } catch {
            if (generation === requestGeneration.current && selectedChallengeId === challengeId) {
                setPretrade({ state: "FAILED", result: null, error: "READ_ONLY_PREFLIGHT_FAILED" });
            }
            return false;
        } finally {
            if (pretradeToken.current === token) pretradeToken.current = null;
        }
    }, [client, selectedChallenge, selectedChallengeId, selectedSavedSettings]);

    useEffect(() => {
        if (!["READY", "PARTIAL"].includes(pretrade.state) || !pretrade.result) return undefined;
        const observedAt = Date.parse(pretrade.result.observedAt);
        if (!Number.isFinite(observedAt)) {
            setPretrade((current) => ["READY", "PARTIAL"].includes(current.state)
                ? { ...current, state: "EXPIRED", error: "PRETRADE_STATE_EXPIRED" }
                : current);
            return undefined;
        }
        const remaining = observedAt + HYRO_PRETRADE_MAX_AGE_MS - Date.now();
        const timer = globalThis.setTimeout(() => {
            setPretrade((current) => ["READY", "PARTIAL"].includes(current.state)
                ? { ...current, state: "EXPIRED", error: "PRETRADE_STATE_EXPIRED" }
                : current);
        }, Math.max(0, remaining) + 1);
        return () => globalThis.clearTimeout(timer);
    }, [pretrade]);

    const startAutomation = useCallback(async () => {
        if (automation.state !== "READY" || automation.status?.runtimeState !== "STOPPED" || typeof client.startAutomation !== "function") return false;
        setAutomation((current) => ({ ...current, state: "STARTING", error: null }));
        const result = await client.startAutomation();
        setAutomation(result?.ok
            ? { state: "READY", status: result.automation, error: null }
            : { state: "FAILED", status: automation.status, error: result?.code || "HYRO_AUTOMATION_START_FAILED" });
        return result?.ok === true;
    }, [automation, client]);

    const stopAutomation = useCallback(async () => {
        if (!automation.status || typeof client.stopAutomation !== "function") return false;
        setAutomation((current) => ({ ...current, state: "STOPPING", error: null }));
        const result = await client.stopAutomation();
        setAutomation(result?.ok
            ? { state: "READY", status: result.automation, error: null }
            : { state: "FAILED", status: automation.status, error: result?.code || "HYRO_AUTOMATION_STOP_FAILED" });
        return result?.ok === true;
    }, [automation, client]);

    const refreshIssuedProgress = useCallback(async () => {
        if (
            selectedChallenge?.readKind !== "ISSUED_READ_ONLY"
            || refreshToken.current
            || typeof client.refreshIssuedProgress !== "function"
        ) return false;
        const token = {};
        const generation = requestGeneration.current;
        const challengeId = selectedChallenge.id;
        const previousAt = selectedChallenge.updatedAt;
        let settled = false;
        refreshToken.current = token;
        setRefreshState({ state: "REFRESHING", previousAt, updatedAt: null, error: null });
        try {
            const result = await client.refreshIssuedProgress();
            if (
                refreshToken.current !== token
                || generation !== requestGeneration.current
                || modeRef.current !== "HYRO"
                || selectedChallengeId !== challengeId
            ) return false;
            if (!result?.ok || result.challenge?.id !== challengeId) {
                settled = true;
                setRefreshState({
                    state: "FAILED_STALE",
                    previousAt,
                    updatedAt: null,
                    error: result?.code || "HYRO_TRIAL_REFRESH_FAILED",
                });
                return false;
            }
            settled = true;
            setChallengeList((current) => ({
                ...current,
                quality: result.challenge.dataQuality,
                items: current.items.map((item) => item.id === challengeId ? result.challenge : item),
            }));
            setRefreshState({
                state: result.challenge.dataQuality === "PARTIAL" ? "PARTIAL" : "SUCCESS",
                previousAt,
                updatedAt: result.challenge.updatedAt,
                error: null,
            });
            return true;
        } catch {
            if (refreshToken.current === token) {
                settled = true;
                setRefreshState({
                    state: "FAILED_STALE",
                    previousAt,
                    updatedAt: null,
                    error: "HYRO_TRIAL_REFRESH_FAILED",
                });
            }
            return false;
        } finally {
            if (refreshToken.current === token) {
                refreshToken.current = null;
                if (!settled) setRefreshState(staleRefreshState());
            }
        }
    }, [client, selectedChallenge, selectedChallengeId]);

    const value = useMemo(() => ({
        enabled,
        accountMode,
        selectAccountMode,
        connection,
        checkConnection,
        challengeList,
        loadChallenges,
        selectedChallengeId,
        selectedChallenge,
        selectChallenge,
        selectedDraft,
        selectedSavedSettings,
        updateDraft,
        saveSelectedSettings,
        readiness,
        refreshState,
        refreshIssuedProgress,
        simulation,
        startSimulation,
        stopSimulation,
        automation,
        pretrade: effectivePretrade,
        settingsRevision: selectedSettingsRevision,
        runReadOnlyPretrade,
        startAutomation,
        stopAutomation,
        actionError,
        counts,
        accountStatus: deriveHyroTrialAccountStatus(selectedChallenge),
        coreReference: deriveHyroCoreReference(selectedChallenge),
        realHyroExecutionEnabled: false,
    }), [
        accountMode, actionError, challengeList, checkConnection, connection, counts,
        refreshIssuedProgress, refreshState,
        enabled, loadChallenges, readiness, saveSelectedSettings, selectAccountMode,
        selectChallenge, selectedChallenge, selectedChallengeId, selectedDraft,
        selectedSavedSettings, effectivePretrade, selectedSettingsRevision, simulation, startSimulation, stopSimulation, automation, runReadOnlyPretrade, startAutomation, stopAutomation, updateDraft,
    ]);

    return <HyroTrialOperatorContext.Provider value={value}>{children}</HyroTrialOperatorContext.Provider>;
}

export function useOptionalHyroTrialOperator() {
    return useContext(HyroTrialOperatorContext);
}

export function useHyroTrialOperator() {
    const context = useContext(HyroTrialOperatorContext);
    if (!context) throw new Error("HyroTrialOperatorProvider is required");
    return context;
}
