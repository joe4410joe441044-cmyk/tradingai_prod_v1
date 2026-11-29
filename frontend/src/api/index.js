// ==========================
// API BASE
// ==========================

const API_ENV = import.meta.env || {};

const API_BASE =
  (
    API_ENV.VITE_API_BASE ||
    "/api"
  ).replace(/\/$/, "");

// --------------------------
// SAFE JOIN
// --------------------------

const join = (path) => {

  const cleanPath =
    path.startsWith("/")
      ? path
      : `/${path}`;

  return `${API_BASE}${cleanPath}`;

};

// ==========================
// API LAYER
// ==========================

export const API = {

  // ==========================
  // MARKET DATA
  // ==========================

  price: () =>
    join("/price"),

  balance: () =>
    join("/balance"),

  positions: () =>
    join("/positions"),

  // ==========================
  // AI
  // ==========================

  scores: (
    symbol = "BTCUSDT"
  ) =>

    join(
      `/ai/scores?symbol=${encodeURIComponent(
        symbol
      )}`
    ),

  aiAdvisorRuntime: () =>
    join("/ai-advisor/conversation/runtime"),

  // ==========================
  // LOGS
  // ==========================

  logs: () =>
    join("/logs"),

  // ==========================
  // BOT CONTROL
  // ==========================

  botStatus: () =>
    join("/bot/status"),

  botSavedMode: () =>
    join("/bot/saved-mode"),

  botStart: () =>
    join("/bot/start"),

  botStop: () =>
    join("/bot/stop"),

  botControl: () =>
    join("/bot/control"),

  botManualTrade: () =>
    join("/bot/manual-trade"),

  botManualTradePreparation: () =>
    join("/bot/manual-trade/preparation"),

  loopStart: () =>
    join("/bot/loop/start"),

  loopStop: () =>
    join("/bot/loop/stop"),

  liveOrderEntryArm: () =>
    join("/bot/live-order-entry/arm"),

  liveOrderEntryDisarm: () =>
    join("/bot/live-order-entry/disarm"),

  paperAccountCapital: () =>
    join("/bot/paper-account/capital"),

  // ==========================
  // AUTO MARKET SELECTION
  // ==========================

  paperAutoObserve: () =>
    join("/runtime/paper-auto/observe"),

  paperAutoReselect: () =>
    join("/runtime/paper-auto/reselect"),

  // ==========================
  // SUMMARY
  // ==========================

  summary: () =>
    join("/bot/summary"),

  // ==========================
  // MONEY MANAGEMENT
  // ==========================

  moneyManagementStatus: () =>
    join("/money-management/status"),

  moneyManagementConfiguration: () =>
    join("/money-management/configuration"),

  moneyManagementRecovery: () =>
    join("/money-management/recovery"),

  moneyManagementPositionSizePreview: () =>
    join("/money-management/position-size/preview"),

  moneyManagementSimulation: () =>
    join("/money-management/simulation"),

  moneyManagementMonitoring: () =>
    join("/money-management/monitoring"),

  moneyManagementHistory: () =>
    join("/money-management/history"),

  // ==========================
  // PROP CHALLENGE CONFIGURATION
  // ==========================

  propConfigurationProviders: () =>
    join("/prop-configuration/providers"),

  propConfigurationChallenges: () =>
    join("/prop-configuration/challenges"),

  propConfigurationPhases: () =>
    join("/prop-configuration/phases"),

  propConfigurationConfiguration: () =>
    join("/prop-configuration/configuration"),

  propConfigurationStatus: () =>
    join("/prop-configuration/status"),

  // ==========================
  // PARAMETER SETTINGS
  // ==========================

  parameterSettingsSchema: () =>
    join("/parameter-settings/schema"),

  parameterSettingsConfiguration: () =>
    join("/parameter-settings/configuration"),

  parameterSettingsEffective: () =>
    join("/parameter-settings/effective"),

  parameterSettingsRuntime: () =>
    join("/parameter-settings/runtime"),

  parameterSettingsStatus: () =>
    join("/parameter-settings/status"),

  parameterSettingsPerformance: () =>
    join("/parameter-settings/performance"),

  parameterSettingsPerformanceCompare: () =>
    join("/parameter-settings/performance/compare"),

  // ==========================
  // TRADE HISTORY
  // ==========================

  tradeHistory: () =>
    join("/trade-history"),

  tradeHistoryDetail: () =>
    join("/trade-history/detail"),

  // ==========================
  // PNL
  // ==========================

  pnl: () =>
    join("/pnl"),

};

// ==========================
// WEBSOCKET BASE
// ==========================

const WS_BASE =

  API_ENV.VITE_WS_BASE ||

  (typeof window !== "undefined"
    ? `${
    window.location.protocol ===
    "https:"
      ? "wss"
      : "ws"
  }://${window.location.host}`
    : "ws://localhost");

// ==========================
// WEBSOCKET LAYER
// ==========================

export const WS = {

  price:
    `${WS_BASE}/ws/price`,

};
