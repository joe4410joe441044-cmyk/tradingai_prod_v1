import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  getPropConfiguration,
  getPropProviders,
  updatePropConfiguration,
} from "../api/propConfigurationApi.js";
import {
  PROP_ACCOUNT_UNLINKED,
  PROP_PROFILE_OPTIONS,
  applyBackendConfiguration,
  createBackendWritePayload,
  isBackendConfigurationPersisted,
} from "../view/propConfigurationModel.js";

const DEFAULT_API = Object.freeze({
  getPropProviders,
  getPropConfiguration,
  updatePropConfiguration,
});

function fallbackChallenges() {
  return PROP_PROFILE_OPTIONS.challenges;
}

function fallbackPhases() {
  return PROP_PROFILE_OPTIONS.phases;
}

function challengeMapFromCatalog(catalog) {
  const map = new Map();
  for (const provider of catalog?.providers ?? []) {
    map.set(
      provider.providerId,
      (provider.challenges ?? []).map((challenge) => challenge.challengeId),
    );
  }
  return map;
}

function phaseMapFromCatalog(catalog) {
  const map = new Map();
  for (const provider of catalog?.providers ?? []) {
    for (const challenge of provider.challenges ?? []) {
      map.set(
        `${provider.providerId}::${challenge.challengeId}`,
        [...(challenge.phases ?? [])],
      );
    }
  }
  return map;
}

export function usePropConfiguration({
  initialProvider,
  initialChallenge,
  initialPhase,
  initialAccount = PROP_ACCOUNT_UNLINKED,
  api = DEFAULT_API,
} = {}) {
  const [catalog, setCatalog] = useState(null);
  const [backendAvailable, setBackendAvailable] = useState(false);
  const [provider, setProviderState] = useState(
    initialProvider ?? PROP_PROFILE_OPTIONS.providers[0],
  );
  const [challenge, setChallengeState] = useState(
    initialChallenge ?? PROP_PROFILE_OPTIONS.challenges[0],
  );
  const [phase, setPhaseState] = useState(
    initialPhase ?? PROP_PROFILE_OPTIONS.phases[0],
  );
  const [accountId, setAccountId] = useState(initialAccount || PROP_ACCOUNT_UNLINKED);
  const [configuration, setConfiguration] = useState(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [conflict, setConflict] = useState(null);
  const requestId = useRef(0);

  const challengesByProvider = useMemo(() => challengeMapFromCatalog(catalog), [catalog]);
  const phasesByChallenge = useMemo(() => phaseMapFromCatalog(catalog), [catalog]);

  const providers = useMemo(
    () => catalog?.providers?.map((entry) => entry.providerId) ?? [...PROP_PROFILE_OPTIONS.providers],
    [catalog],
  );
  const challenges = useMemo(
    () => challengesByProvider.get(provider) ?? [...fallbackChallenges()],
    [challengesByProvider, provider],
  );
  const phases = useMemo(
    () => phasesByChallenge.get(`${provider}::${challenge}`) ?? [...fallbackPhases()],
    [phasesByChallenge, provider, challenge],
  );

  useEffect(() => {
    let cancelled = false;
    async function loadCatalog() {
      try {
        const response = await api.getPropProviders({ timeoutMs: null });
        if (cancelled) return;
        if (response?.catalog) {
          setCatalog(response.catalog);
          setBackendAvailable(true);
        }
      } catch {
        if (!cancelled) setBackendAvailable(false);
      }
    }
    loadCatalog();
    return () => {
      cancelled = true;
    };
  }, [api]);

  useEffect(() => {
    if (providers.length > 0 && !providers.includes(provider)) {
      setProviderState(providers[0]);
    }
  }, [providers, provider]);

  useEffect(() => {
    if (challenges.length > 0 && !challenges.includes(challenge)) {
      setChallengeState(challenges[0]);
    }
  }, [challenges, challenge]);

  useEffect(() => {
    if (phases.length > 0 && !phases.includes(phase)) {
      setPhaseState(phases[0]);
    }
  }, [phases, phase]);

  const profile = useMemo(
    () => ({ provider, challenge, phase }),
    [provider, challenge, phase],
  );

  const reload = useCallback(async () => {
    if (!backendAvailable) return null;
    const id = requestId.current + 1;
    requestId.current = id;
    setLoading(true);
    setError(null);
    try {
      const response = await api.getPropConfiguration(
        { providerId: provider, challengeId: challenge, phaseId: phase, accountId },
        { timeoutMs: null },
      );
      if (requestId.current !== id) return null;
      const next = response?.configuration ?? null;
      setConfiguration(next);
      setConflict(null);
      return next;
    } catch (caught) {
      if (requestId.current === id) setError(caught);
      return null;
    } finally {
      if (requestId.current === id) setLoading(false);
    }
  }, [api, backendAvailable, provider, challenge, phase, accountId]);

  useEffect(() => {
    if (backendAvailable) reload();
  }, [backendAvailable, reload]);

  const setProvider = useCallback(
    (value) => {
      setProviderState(value);
      const nextChallenges = challengesByProvider.get(value) ?? [...fallbackChallenges()];
      const nextChallenge = nextChallenges.includes(challenge)
        ? challenge
        : nextChallenges[0];
      setChallengeState(nextChallenge);
      const nextPhases = phasesByChallenge.get(`${value}::${nextChallenge}`) ?? [...fallbackPhases()];
      setPhaseState(nextPhases.includes(phase) ? phase : nextPhases[0]);
    },
    [challenge, phase, challengesByProvider, phasesByChallenge],
  );

  const setChallenge = useCallback(
    (value) => {
      setChallengeState(value);
      const nextPhases = phasesByChallenge.get(`${provider}::${value}`) ?? [...fallbackPhases()];
      setPhaseState(nextPhases.includes(phase) ? phase : nextPhases[0]);
    },
    [provider, phase, phasesByChallenge],
  );

  const setPhase = useCallback((value) => setPhaseState(value), []);

  const save = useCallback(
    async (draft) => {
      setSaving(true);
      setError(null);
      try {
        const expectedRevision = configuration?.configurationRevision ?? 0;
        const payload = createBackendWritePayload(draft, expectedRevision, accountId);
        const response = await api.updatePropConfiguration(payload, { timeoutMs: null });
        const next = response?.configuration ?? null;
        setConfiguration(next);
        setConflict(null);
        return next;
      } catch (caught) {
        if (caught?.code === "REVISION_CONFLICT") {
          setConflict(caught);
          await reload();
        }
        setError(caught);
        throw caught;
      } finally {
        setSaving(false);
      }
    },
    [api, configuration, accountId, reload],
  );

  const savedConfiguration = useMemo(
    () => applyBackendConfiguration(profile, configuration),
    [profile, configuration],
  );

  return {
    api,
    backendAvailable,
    catalog,
    provider,
    challenge,
    phase,
    accountId,
    providers,
    challenges,
    phases,
    profile,
    profileKey: `${provider}::${challenge}::${phase}`,
    configuration,
    savedConfiguration,
    persisted: isBackendConfigurationPersisted(configuration),
    configurationStatus: configuration?.configurationStatus ?? "NOT_CONFIGURED",
    contractVerificationStatus:
      configuration?.contract?.verificationStatus ?? "UNKNOWN",
    runtimeConnection:
      configuration?.configurationAuthority?.runtimeConnection ?? "NOT_CONNECTED",
    loading,
    saving,
    error,
    conflict,
    setProvider,
    setChallenge,
    setPhase,
    setAccountId,
    reload,
    save,
  };
}

export default usePropConfiguration;
