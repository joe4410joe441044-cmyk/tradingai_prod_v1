import { useEffect, useState } from "react";

const EXAMPLE_ROW = Object.freeze({
    saved: "1.00",
    editing: "0.50",
    unit: "%",
    difference: "-0.50 %",
});

function numeric(value) {
    if (value === null || value === undefined || value === "") return null;
    const result = Number(value);
    return Number.isFinite(result) ? result : null;
}

export default function MoneyManagementBeforeAfterAnimation({ example = false, model }) {
    const actualRow = model.settings.find((setting) => setting.key === "riskPerTradePercent");
    const row = example ? EXAMPLE_ROW : actualRow;
    const before = numeric(row?.saved);
    const after = numeric(row?.editing);
    const comparable = before !== null && after !== null;
    const maximum = comparable ? Math.max(before, after, 0.01) : 1;
    const [stage, setStage] = useState(0);
    const [running, setRunning] = useState(false);
    const reducedMotion = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

    useEffect(() => {
        if (!running) return undefined;
        const timer = window.setTimeout(() => {
            setStage((current) => {
                if (current >= 2) {
                    setRunning(false);
                    return current;
                }
                return current + 1;
            });
        }, 850);
        return () => window.clearTimeout(timer);
    }, [running, stage]);

    const start = (replay = false) => {
        if (reducedMotion) {
            setStage(2);
            setRunning(false);
            return;
        }
        if (replay || stage >= 2) setStage(0);
        setRunning(true);
    };
    const result = !comparable
        ? "未算出"
        : example
            ? "RISK BUDGET −50%（説明用）"
            : before === after ? "NO CHANGE（変化なし）" : `DIFFERENCE（差分） ${row.difference}`;

    return (
        <div aria-label="Before and after risk comparison" className="mm-before-after-animation" data-stage={stage}>
            <div aria-live="polite" className="mm-visual-animation__status"><span>{running ? "PLAYING（再生中）" : "PAUSED（停止中）"}</span><span>STEP {stage + 1} / 3</span></div>
            <div className="mm-before-after-animation__bars">
                <div className={stage >= 0 ? "is-revealed" : ""}><span>BEFORE · {example ? "EXAMPLE" : "SAVED"}</span><i><b style={{ width: comparable ? `${(before / maximum) * 100}%` : "0%" }} /></i><strong>{comparable ? `${row.saved} ${row.unit}` : "未算出"}</strong></div>
                <div className={stage >= 1 ? "is-revealed" : ""}><span>AFTER · {example ? "EXAMPLE" : "EDITING"}</span><i><b style={{ width: comparable ? `${(after / maximum) * 100}%` : "0%" }} /></i><strong>{comparable ? `${row.editing} ${row.unit}` : "未算出"}</strong></div>
            </div>
            <p className={stage >= 2 ? "is-revealed" : ""}>{result}</p>
            <small>{example ? "EXAMPLE（説明用）— 実口座・保存設定・Runtimeとは無関係です。" : "PROJECTION（試算）— 保存・Runtime適用・注文を行いません。"}</small>
            <div aria-label="Before and after risk controls" className="mm-visual-animation__controls" role="group">
                <button disabled={running} onClick={() => start(false)} type="button">▶ PLAY（再生）</button>
                <button disabled={!running} onClick={() => setRunning(false)} type="button">Ⅱ PAUSE（停止）</button>
                <button onClick={() => start(true)} type="button">↻ REPLAY（最初から）</button>
            </div>
        </div>
    );
}
