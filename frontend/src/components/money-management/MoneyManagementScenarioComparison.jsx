import { useState } from "react";

import { simulateMoneyManagement } from "../../features/money-management";
import MoneyManagementCardShell from "./MoneyManagementCardShell";

const SCENARIOS = Object.freeze([
    "EXPECTED_SEQUENCE",
    "WORST_LOSS_STREAK",
    "ALL_WINS",
    "ALL_LOSSES",
    "ALTERNATING",
]);

const INITIAL_INPUT = Object.freeze({
    initialCapital: "1000",
    numberOfTrades: "100",
    winRatePercent: "55",
    averageWinPercent: "1.50",
    averageLossPercent: "1.00",
    feesPercent: "0.06",
    slippagePercent: "0.02",
});

export default function MoneyManagementScenarioComparison({ configuration }) {
    const [input, setInput] = useState(INITIAL_INPUT);
    const [results, setResults] = useState(null);
    const [error, setError] = useState(null);
    const [loading, setLoading] = useState(false);

    const riskPerTradePercent = configuration?.riskPerTradePercent ?? "";
    const maximumDrawdownPercent = configuration?.maximumDrawdownPercent ?? "";

    const run = async () => {
        if (!riskPerTradePercent || !maximumDrawdownPercent) {
            setError("CONFIGURATION_UNAVAILABLE");
            return;
        }
        setLoading(true);
        setError(null);
        setResults(null);
        const tradeCount = Number.parseInt(input.numberOfTrades, 10);
        if (!Number.isSafeInteger(tradeCount)) {
            setError("SIMULATION_INPUT_INVALID");
            setLoading(false);
            return;
        }
        try {
            const next = [];
            for (const scenario of SCENARIOS) {
                const response = await simulateMoneyManagement({
                    ...input,
                    numberOfTrades: tradeCount,
                    riskPerTradePercent,
                    maximumDrawdownPercent,
                    compoundingEnabled: false,
                    scenario,
                });
                next.push({
                    scenario,
                    summary: response?.summary ?? null,
                    sideEffects: response?.sideEffects ?? null,
                });
            }
            setResults(next);
        } catch (failure) {
            setError(failure?.code ?? "SIMULATION_FAILED");
        } finally {
            setLoading(false);
        }
    };

    return (
        <MoneyManagementCardShell
            className="mm-card--scenario-comparison"
            title="Scenario Comparison"
        >
            <p className="mm-current-field__note">
                同じ入力・同じMM上限で既存Simulation APIをシナリオ別に実行します。
                生存確率や目標達成確率は算出しません。
            </p>
            <div className="mm-configuration-fields">
                {Object.entries(INITIAL_INPUT).map(([key, fallback]) => (
                    <label className="mm-configuration-field" key={key}>
                        <span>{key}</span>
                        <input
                            autoComplete="off"
                            inputMode={key === "numberOfTrades" ? "numeric" : "decimal"}
                            onChange={(event) => setInput({
                                ...input,
                                [key]: event.target.value,
                            })}
                            type="text"
                            value={input[key] ?? fallback}
                        />
                    </label>
                ))}
                <div className="mm-configuration-field">
                    <span>Risk per Trade（Active Config）</span>
                    <strong>{riskPerTradePercent || "UNKNOWN"}</strong>
                </div>
                <div className="mm-configuration-field">
                    <span>Maximum Drawdown（Active Config）</span>
                    <strong>{maximumDrawdownPercent || "UNKNOWN"}</strong>
                </div>
            </div>
            <div className="mm-action-row">
                <button disabled={loading} onClick={run} type="button">
                    {loading ? "Comparing" : "Compare Scenarios"}
                </button>
            </div>
            {error && (
                <p className="mm-operation-notice mm-operation-notice--danger" role="alert">
                    {error}
                </p>
            )}
            {results && (
                <div className="mm-table-wrap">
                    <table className="mm-scenario-table">
                        <thead>
                            <tr>
                                <th scope="col">Scenario</th>
                                <th scope="col">Final Capital</th>
                                <th scope="col">Return</th>
                                <th scope="col">Max Drawdown</th>
                                <th scope="col">Ruin</th>
                                <th scope="col">Lock</th>
                            </tr>
                        </thead>
                        <tbody>
                            {results.map(({ scenario, summary }) => (
                                <tr key={scenario}>
                                    <th scope="row">{scenario}</th>
                                    <td>{summary?.finalCapital ?? "UNKNOWN"}</td>
                                    <td>{summary?.returnPercent ?? "UNKNOWN"}%</td>
                                    <td>{summary?.maximumDrawdownPercent ?? "UNKNOWN"}%</td>
                                    <td>{summary?.ruinReached ? "REACHED" : "NOT_REACHED"}</td>
                                    <td>{summary?.lockReached ? "REACHED" : "NOT_REACHED"}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
        </MoneyManagementCardShell>
    );
}
