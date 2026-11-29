import { useEffect, useRef, useState } from "react";

export default function MoneyManagementStepAnimation({
    ariaLabel,
    steps,
    tone = "cyan",
}) {
    const [activeStep, setActiveStep] = useState(0);
    const [running, setRunning] = useState(false);
    const timerRef = useRef(null);
    const reducedMotion = typeof window !== "undefined"
        && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

    useEffect(() => {
        if (!running) return undefined;
        timerRef.current = window.setTimeout(() => {
            setActiveStep((current) => {
                if (current >= steps.length - 1) {
                    setRunning(false);
                    return current;
                }
                return current + 1;
            });
        }, 850);
        return () => window.clearTimeout(timerRef.current);
    }, [activeStep, reducedMotion, running, steps.length]);

    const play = () => {
        if (reducedMotion) {
            setActiveStep(steps.length - 1);
            setRunning(false);
            return;
        }
        if (activeStep >= steps.length - 1) setActiveStep(0);
        setRunning(true);
    };
    const pause = () => setRunning(false);
    const replay = () => {
        if (reducedMotion) {
            setActiveStep(steps.length - 1);
            setRunning(false);
            return;
        }
        setActiveStep(0);
        setRunning(true);
    };

    return (
        <div aria-label={ariaLabel} className="mm-visual-animation" data-running={running} data-tone={tone}>
            <div aria-live="polite" className="mm-visual-animation__status">
                <span>{running ? "PLAYING（再生中）" : "PAUSED（停止中）"}</span>
                <span>STEP {activeStep + 1} / {steps.length}</span>
            </div>
            <ol className="mm-visual-animation__steps">
                {steps.map((step, index) => (
                    <li
                        aria-current={index === activeStep ? "step" : undefined}
                        className={index <= activeStep ? "is-revealed" : ""}
                        key={step.id}
                    >
                        <span className="mm-visual-animation__icon" aria-hidden="true">{step.icon}</span>
                        <span className="mm-visual-animation__number">{String(index + 1).padStart(2, "0")}</span>
                        <strong>{step.label}</strong>
                        <small>{step.labelJa}</small>
                        <b className={step.unavailable ? "mm-value--unavailable" : ""}>{step.value}</b>
                        <em>{step.provenance}</em>
                    </li>
                ))}
            </ol>
            <div aria-label={`${ariaLabel} controls`} className="mm-visual-animation__controls" role="group">
                <button disabled={running} onClick={play} type="button">▶ PLAY（再生）</button>
                <button disabled={!running} onClick={pause} type="button">Ⅱ PAUSE（停止）</button>
                <button onClick={replay} type="button">↻ REPLAY（最初から）</button>
            </div>
        </div>
    );
}
