import assert from "node:assert/strict";
import test from "node:test";

import {
  getPropChallenges,
  getPropConfiguration,
  getPropConfigurationStatus,
  getPropPhases,
  getPropProviders,
  PropConfigurationDataError,
  updatePropConfiguration,
} from "./propConfigurationApi.js";
import { PROP_SURVIVAL_GROUPS } from "../view/propConfigurationModel.js";

function defaultUserPreferences() {
  return Object.fromEntries(
    PROP_SURVIVAL_GROUPS.flatMap((group) => group.fields).map((field) => [
      field.key,
      field.defaultValue,
    ]),
  );
}

function response(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => (typeof body === "string" ? body : JSON.stringify(body)),
  };
}

test("PROP API client targets the isolated configuration endpoints", async () => {
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push({ url, options });
    if (url.includes("/providers")) return response({ ok: true, catalog: { providers: [] } });
    if (url.includes("/challenges")) return response({ ok: true, challenges: ["CORE"] });
    if (url.includes("/phases")) return response({ ok: true, phases: ["PHASE_1"] });
    if (url.includes("/status")) return response({ ok: true, runtimeConnection: "NOT_CONNECTED" });
    if (options.method === "PUT") return response({ ok: true, configuration: { configurationRevision: 2 } });
    return response({ ok: true, configuration: { configurationRevision: 1 } });
  };

  await getPropProviders({ fetchImpl, timeoutMs: null });
  await getPropChallenges("HYROTRADER", { fetchImpl, timeoutMs: null });
  await getPropPhases("HYROTRADER", "CORE", { fetchImpl, timeoutMs: null });
  await getPropConfiguration(
    { providerId: "HYROTRADER", challengeId: "CORE", phaseId: "PHASE_1" },
    { fetchImpl, timeoutMs: null },
  );
  await updatePropConfiguration(
    {
      providerId: "HYROTRADER",
      challengeId: "CORE",
      phaseId: "PHASE_1",
      accountId: "UNLINKED",
      expectedRevision: 1,
      contractRules: { profitTarget: "10" },
      userPreferences: defaultUserPreferences(),
    },
    { fetchImpl, timeoutMs: null },
  );
  await getPropConfigurationStatus({ fetchImpl, timeoutMs: null });

  assert.deepEqual(
    calls.map(({ url, options }) => [url, options.method]),
    [
      ["/api/prop-configuration/providers", "GET"],
      ["/api/prop-configuration/challenges?providerId=HYROTRADER", "GET"],
      ["/api/prop-configuration/phases?providerId=HYROTRADER&challengeId=CORE", "GET"],
      ["/api/prop-configuration/configuration?providerId=HYROTRADER&challengeId=CORE&phaseId=PHASE_1&accountId=UNLINKED", "GET"],
      ["/api/prop-configuration/configuration", "PUT"],
      ["/api/prop-configuration/status", "GET"],
    ],
  );
});

test("PROP API maps revision conflicts and validation failures to safe errors", async () => {
  const conflictFetch = async () =>
    response({ code: "PROP_CONFIGURATION_REVISION_CONFLICT", fields: { currentRevision: "3" } }, 409);
  await assert.rejects(
    () => updatePropConfiguration({}, { fetchImpl: conflictFetch, timeoutMs: null }),
    (error) => error instanceof PropConfigurationDataError
      && error.code === "REVISION_CONFLICT"
      && error.httpStatus === 409,
  );

  const invalidFetch = async () =>
    response({ error: { code: "PROP_CONTRACT_INVALID", fields: { profitTarget: "bad" } } }, 400);
  await assert.rejects(
    () => updatePropConfiguration({}, { fetchImpl: invalidFetch, timeoutMs: null }),
    (error) => error.code === "VALIDATION_ERROR"
      && error.backendCode === "PROP_CONTRACT_INVALID"
      && error.fields.profitTarget === "bad",
  );
});

test("PROP API surfaces corrupt persisted data without exposing content", async () => {
  const fetchImpl = async () =>
    response({ code: "PROP_CONFIGURATION_CORRUPT", message: "unreadable" }, 503);
  await assert.rejects(
    () => getPropConfiguration(
      { providerId: "HYROTRADER", challengeId: "CORE", phaseId: "PHASE_1" },
      { fetchImpl, timeoutMs: null },
    ),
    (error) => error.code === "CORRUPT"
      && error.backendCode === "PROP_CONFIGURATION_CORRUPT",
  );
});
