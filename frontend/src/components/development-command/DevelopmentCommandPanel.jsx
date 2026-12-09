import { useEffect, useRef, useState } from "react";

import {
    cancelTask,
    describeDevelopmentCommandFailure,
    getAgentRuntimeStatus,
    getAgentStatus,
    getBcIngestionStatus,
    getBudgetStatus,
    getDevelopmentCommandOverview,
    getDevelopmentTasks,
    getHandoff,
    getRuntimeEvidence,
    getRuntimeReconciliation,
    getRuntimeSweep,
    getSandboxAcceptance,
    getTask,
    getTasks,
    submitTask,
    rejectOperatorApproval,
    getWorkstreamCoordination,
    getRealAgentAcceptance,
    getOperatorApprovalStatus,
} from "../../api/developmentCommandClient";
import { readCsrfToken } from "../../features/auth/operatorAuth.js";

const STATUS_LABEL = {
    READ_ONLY: "READ ONLY",
};

const TASK_STATUS_BADGE = {
    COMPLETED: "dc-badge dc-badge--ok",
    RUNNING: "dc-badge dc-badge--warning",
    QUEUED: "dc-badge dc-badge--warning",
    CREATED: "dc-badge dc-badge--neutral",
    FAILED: "dc-badge dc-badge--error",
    BLOCKED: "dc-badge dc-badge--muted",
    CANCELLED: "dc-badge dc-badge--muted",
    APPROVAL_REQUIRED: "dc-badge dc-badge--warning",
    RECOVERY_PENDING: "dc-badge dc-badge--warning",
};

function taskStatusBadgeClass(status) {
    return TASK_STATUS_BADGE[status] || "dc-badge dc-badge--neutral";
}

function statusBadgeClass(value) {
    if (value === "READ_ONLY") return "dc-badge dc-badge--neutral";
    if (value === "UNKNOWN") return "dc-badge dc-badge--unknown";
    if (value === "NOT_DEPLOYED" || value === "NOT_APPLIED") return "dc-badge dc-badge--muted";
    if (value === "PARTIAL" || value === "IN_PROGRESS") return "dc-badge dc-badge--warning";
    if (value === "IMPLEMENTED" || value === true) return "dc-badge dc-badge--ok";
    if (value === "PASS" || value === "DENIED") return "dc-badge dc-badge--ok";
    if (value === "FAIL") return "dc-badge dc-badge--error";
    if (value === "BLOCKED") return "dc-badge dc-badge--muted";
    return "dc-badge dc-badge--neutral";
}

function formatDuration(ms) {
    if (ms === null || ms === undefined) return "—";
    if (ms < 1000) return `${ms}ms`;
    return `${(ms / 1000).toFixed(1)}s`;
}

export function Section({ title, children, defaultOpen = false }) {
    const [open, setOpen] = useState(defaultOpen);
    // DC-13B: <details> renders its children even while collapsed, so every
    // section mounted and fetched at once (~16 concurrent API calls on load).
    // Mount the body only when the operator first opens the section, then keep
    // it mounted so re-opening does not refetch.
    const [mounted, setMounted] = useState(defaultOpen);
    const handleToggle = (event) => {
        const next = event.target.open;
        setOpen(next);
        if (next) setMounted(true);
    };
    return (
        <details className="dc-section" open={open} onToggle={handleToggle}>
            <summary className="dc-section__summary">{title}</summary>
            <div className="dc-section__body">{mounted ? children : null}</div>
        </details>
    );
}

/**
 * Show how old a cached-but-real probe observation is, so a replayed result is
 * never mistaken for a live one.
 */
function ProbeFreshness({ ageSeconds, stale }) {
    if (typeof ageSeconds !== "number") return null;
    return (
        <span className={stale ? "dc-badge dc-badge--warning" : "dc-badge dc-badge--neutral"}>
            OBSERVED {ageSeconds.toFixed(1)}s AGO{stale ? " (STALE)" : ""}
        </span>
    );
}

function Overview({ data }) {
    const git = data?.git || {};
    const taskCounts = data?.taskCounts;
    const runtime = data?.agentRuntimeStatus ?? "UNKNOWN";
    const observation = data?.productionObservation;
    const dc = observation?.workstreams?.find((item) => item.workstream_id === "DC");
    const verification = dc?.verification_evidence;
    return (
        <div className="dc-overview">
            <div className="dc-overview__chips">
                <span className={statusBadgeClass(data?.mode)}>
                    {STATUS_LABEL[data?.mode] ?? data?.mode ?? "UNKNOWN"}
                </span>
                <span className="dc-badge dc-badge--neutral">
                    Workstreams: {data?.counts?.workstreams ?? 0}
                </span>
                <span className="dc-badge dc-badge--neutral">
                    Integrations: {data?.counts?.integrations ?? 0}
                </span>
                {git.worktreeHead && git.worktreeHead !== "UNKNOWN" && (
                    <span className="dc-badge dc-badge--neutral">
                        Local Git: {git.branch ?? "UNKNOWN"} @ {git.worktreeHead}
                    </span>
                )}
            </div>
            <dl className="dc-kv">
                <div className="dc-kv__row"><dt>Active tasks</dt><dd>{taskCounts?.active ?? "UNKNOWN"}</dd></div>
                <div className="dc-kv__row"><dt>Pending tasks</dt><dd>{taskCounts?.pending ?? "UNKNOWN"}</dd></div>
                <div className="dc-kv__row"><dt>Completed tasks</dt><dd>{taskCounts?.completed ?? "UNKNOWN"}</dd></div>
                <div className="dc-kv__row"><dt>Blocked tasks</dt><dd>{taskCounts?.blocked ?? "UNKNOWN"}</dd></div>
                <div className="dc-kv__row"><dt>Agent runtime</dt><dd><span className={statusBadgeClass(runtime)}>{runtime}</span></dd></div>
            </dl>
            <dl className="dc-kv">
                <div className="dc-kv__row"><dt>DC deployment</dt><dd>{dc?.deployment_observation?.status ?? "UNKNOWN"}</dd></div>
                <div className="dc-kv__row"><dt>Backend deployment</dt><dd>{dc?.deployment_observation?.backend ?? "UNKNOWN"}</dd></div>
                <div className="dc-kv__row"><dt>Frontend deployment</dt><dd>{dc?.deployment_observation?.frontend ?? "UNKNOWN"}</dd></div>
                <div className="dc-kv__row"><dt>Backend runtime</dt><dd>{dc?.runtime_observation?.status ?? "UNKNOWN"}</dd></div>
                <div className="dc-kv__row"><dt>API verification</dt><dd>{verification?.status ?? "UNKNOWN"}{verification?.freshness === "STALE" && " (STALE)"}</dd></div>
                <div className="dc-kv__row"><dt>Operator UI acceptance</dt><dd>{dc?.operator_acceptance?.status ?? "NOT_PERFORMED"}</dd></div>
                <div className="dc-kv__row"><dt>Backend release</dt><dd>{observation?.active_backend_release ?? "UNKNOWN"}</dd></div>
                <div className="dc-kv__row"><dt>Backend integration commit</dt><dd>{observation?.backend_release_commit ?? "UNKNOWN"}</dd></div>
                <div className="dc-kv__row"><dt>Frontend release</dt><dd>{observation?.active_frontend_release ?? "UNKNOWN"}</dd></div>
                <div className="dc-kv__row"><dt>Frontend build</dt><dd>{observation?.frontend_build_id ?? "UNKNOWN"}</dd></div>
                <div className="dc-kv__row"><dt>Service state</dt><dd>{observation?.service_state ?? "UNKNOWN"}</dd></div>
                <div className="dc-kv__row"><dt>Evidence</dt><dd>{dc?.evidence_source ?? "UNKNOWN"}</dd></div>
                <div className="dc-kv__row"><dt>Observed at</dt><dd>{observation?.last_observed_at ?? "—"}</dd></div>
                <div className="dc-kv__row"><dt>Last API verification</dt><dd>{verification?.last_verified_at ?? "—"}</dd></div>
            </dl>
        </div>
    );
}

function Workstreams({ workstreams }) {
    if (!Array.isArray(workstreams) || workstreams.length === 0) {
        return <p className="dc-empty">No workstreams registered.</p>;
    }
    return (
        <table className="dc-table">
            <thead>
                <tr>
                    <th>ID</th>
                    <th>Responsibility</th>
                    <th>Branch</th>
                    <th>Impl</th>
                    <th>Registry declaration</th>
                </tr>
            </thead>
            <tbody>
                {workstreams.map((w) => (
                    <tr key={w.workstreamId}>
                        <td className="dc-monospace">{w.workstreamId}</td>
                        <td>{w.responsibility}</td>
                        <td className="dc-monospace">{w.branch}</td>
                        <td>
                            <span className={statusBadgeClass(w.implementationStatus)}>
                                {w.implementationStatus}
                            </span>
                        </td>
                        <td>
                            <span className={statusBadgeClass(w.productionStatus)}>
                                {w.productionStatus}
                            </span>
                        </td>
                    </tr>
                ))}
            </tbody>
        </table>
    );
}

function Integrations({ integrations }) {
    if (!Array.isArray(integrations) || integrations.length === 0) {
        return <p className="dc-empty">No integrations mapped.</p>;
    }
    return (
        <table className="dc-table">
            <thead>
                <tr>
                    <th>ID</th>
                    <th>Source → Target</th>
                    <th>Runtime</th>
                    <th>Owner</th>
                </tr>
            </thead>
            <tbody>
                {integrations.map((i) => (
                    <tr key={i.integrationId}>
                        <td className="dc-monospace">{i.integrationId}</td>
                        <td>{i.source} → {i.target}</td>
                        <td>
                            <span className={statusBadgeClass(i.runtimeStatus)}>{i.runtimeStatus}</span>
                        </td>
                        <td>{i.ownerWorkstream ?? "UNKNOWN"}</td>
                    </tr>
                ))}
            </tbody>
        </table>
    );
}

function Knowledge({ knowledgeHub }) {
    const kh = knowledgeHub || {};
    const entries = Object.entries(kh).filter(([k]) => k !== "store");
    return (
        <div>
            <p className="dc-overview__meta">
                Store: <span className="dc-monospace">{kh.store ?? "UNKNOWN"}</span>
            </p>
            <dl className="dc-kv">
                {entries.map(([k, v]) => (
                    <div className="dc-kv__row" key={k}>
                        <dt>{k}</dt>
                        <dd><span className={statusBadgeClass(v)}>{String(v)}</span></dd>
                    </div>
                ))}
            </dl>
        </div>
    );
}

function ChatgptBridge({ chatgptBridge }) {
    const cb = chatgptBridge || {};
    const entries = Object.entries(cb);
    return (
        <div>
            <dl className="dc-kv">
                {entries.map(([k, v]) => (
                    <div className="dc-kv__row" key={k}>
                        <dt>{k}</dt>
                        <dd><span className={statusBadgeClass(v)}>{String(v)}</span></dd>
                    </div>
                ))}
            </dl>
            <p className="dc-overview__meta">
                AI COMMAND CHAT (conversation) is not implemented yet. This section
                reports the ChatGPT bridge feasibility only; it does not provide a live
                chat.
            </p>
        </div>
    );
}

function AgentExecutionStatus() {
    const [status, setStatus] = useState(null);
    const [error, setError] = useState(null);

    useEffect(() => {
        let active = true;
        getAgentStatus()
            .then((body) => { if (active) setStatus(body); })
            .catch((err) => { if (active) setError(describeDevelopmentCommandFailure(err)); });
        return () => { active = false; };
    }, []);

    if (error) return <p className="dc-error" role="alert">{error}</p>;
    if (!status) return <p className="dc-empty">Loading…</p>;

    const sandbox = status.SANDBOX || {};
    const gate = status.AGENT_EXECUTION_GATE || {};
    const policy = status.SANDBOX_POLICY || {};
    const realGate = status.REAL_AGENT_GATE || {};
    const isolated = sandbox.full_write_isolation === true;
    const allowed = gate.AGENT_EXECUTION_ALLOWED === true;
    const realEnabled = realGate.REAL_AGENT_GATE === "ENABLED";
    const blocking = realGate.BLOCKING_CONDITIONS || gate.BLOCKING_CONDITIONS || policy.blocking_conditions || [];

    return (
        <div>
            <p className="dc-overview__meta">
                <ProbeFreshness ageSeconds={status.probeAgeSeconds} stale={status.probeStale} />
            </p>
            <dl className="dc-kv">
                <div className="dc-kv__row">
                    <dt>AGENT EXECUTION STATUS</dt>
                    <dd>
                        <span className={allowed ? "dc-badge dc-badge--ok" : "dc-badge dc-badge--muted"}>
                            {allowed ? "ALLOWED" : "BLOCKED"}
                        </span>
                    </dd>
                </div>
                <div className="dc-kv__row">
                    <dt>REAL AGENT GATE</dt>
                    <dd>
                        <span className={realEnabled ? "dc-badge dc-badge--ok" : "dc-badge dc-badge--muted"}>
                            {realGate.REAL_AGENT_GATE || "BLOCKED"}
                        </span>
                    </dd>
                </div>
                <div className="dc-kv__row">
                    <dt>SANDBOX STATUS</dt>
                    <dd>
                        <span className={isolated ? "dc-badge dc-badge--ok" : "dc-badge dc-badge--warning"}>
                            {isolated ? "OS-ISOLATED" : "NOT OS-ISOLATED"}
                        </span>
                    </dd>
                </div>
                <div className="dc-kv__row">
                    <dt>Sandbox backend</dt>
                    <dd className="dc-monospace">{policy.backend || gate.SANDBOX_BACKEND || "none"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>OpenCode</dt>
                    <dd className="dc-monospace">{status.OPENCODE_INSTALLED ? `installed ${status.OPENCODE_VERSION}` : "absent"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>Full write isolation</dt>
                    <dd><span className={statusBadgeClass(isolated)}>{String(isolated)}</span></dd>
                </div>
                <div className="dc-kv__row">
                    <dt>Paid execution</dt>
                    <dd><span className="dc-badge dc-badge--warning">APPROVAL_REQUIRED</span></dd>
                </div>
            </dl>
            {blocking.length > 0 && (
                <div>
                    <p className="dc-overview__meta">BLOCKING CONDITIONS:</p>
                    <ul className="dc-empty">
                        {blocking.map((b, idx) => (
                            <li key={idx}><span className="dc-badge dc-badge--warning">{b}</span></li>
                        ))}
                    </ul>
                </div>
            )}
            {(sandbox.notes || []).map((n, idx) => (
                <p className="dc-overview__meta" key={idx}>{n}</p>
            ))}
        </div>
    );
}

function AgentRuntimeStatus() {
    const [runtime, setRuntime] = useState(null);
    const [budget, setBudget] = useState(null);
    const [error, setError] = useState(null);

    useEffect(() => {
        let active = true;
        Promise.all([getAgentRuntimeStatus(), getBudgetStatus()])
            .then(([r, b]) => {
                if (!active) return;
                setRuntime(r);
                setBudget(b);
                setError(null);
            })
            .catch((err) => {
                if (active) setError(describeDevelopmentCommandFailure(err));
            });
        return () => { active = false; };
    }, []);

    if (error) return <p className="dc-error" role="alert">{error}</p>;
    if (!runtime || !budget) return <p className="dc-empty">Loading…</p>;

    const runtimeAcc = runtime.runtime_acceptance || {};
    const probes = runtime.probes || [];
    const policy = budget.policy || {};
    const verdict = budget.verdict || {};
    const summary = budget.summary || {};

    const totalActual = typeof summary.total_actual_cost_usd === "number"
        ? `$${summary.total_actual_cost_usd.toFixed(4)}`
        : "—";

    return (
        <div>
            <p className="dc-overview__meta">
                <ProbeFreshness ageSeconds={runtime.probeAgeSeconds} stale={runtime.probeStale} />
            </p>
            <dl className="dc-kv">
                <div className="dc-kv__row">
                    <dt>AGENT RUNTIME STATUS</dt>
                    <dd><span className={statusBadgeClass(runtimeAcc.runtime_acceptance)}>{runtimeAcc.runtime_acceptance || "UNKNOWN"}</span></dd>
                </div>
                <div className="dc-kv__row">
                    <dt>CREDENTIAL SCOPE STATUS</dt>
                    <dd><span className={statusBadgeClass(runtimeAcc.credential_scope_acceptance)}>{runtimeAcc.credential_scope_acceptance || "UNKNOWN"}</span></dd>
                </div>
                <div className="dc-kv__row">
                    <dt>BUDGET ENFORCEMENT STATUS</dt>
                    <dd><span className={statusBadgeClass(verdict.budget_enforcement_acceptance)}>{verdict.budget_enforcement_acceptance || "UNKNOWN"}</span></dd>
                </div>
                <div className="dc-kv__row">
                    <dt>API PROVIDER</dt>
                    <dd className="dc-monospace">{policy.provider || "—"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>API MODEL</dt>
                    <dd className="dc-monospace">{policy.model || "—"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>TASK BUDGET (cap)</dt>
                    <dd className="dc-monospace">{policy.max_cost_usd != null ? `$${policy.max_cost_usd}` : "UNSET"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>ESTIMATED COST</dt>
                    <dd className="dc-monospace">— (no run yet)</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>ACTUAL COST</dt>
                    <dd className="dc-monospace">{totalActual}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>REMAINING BUDGET</dt>
                    <dd className="dc-monospace">{policy.max_cost_usd != null ? `$${policy.max_cost_usd}` : "UNSET"}</dd>
                </div>
            </dl>
            <p className="dc-overview__meta">
                Enforcement tier: <span className="dc-monospace">{verdict.tier || "NONE"}</span>{" "}
                (hard-enforced cost: {verdict.cost_hard_enforced ? "YES" : "NO"})
            </p>
            <table className="dc-table">
                <thead>
                    <tr><th>Runtime probe</th><th>Verdict</th></tr>
                </thead>
                <tbody>
                    {probes.map((p) => (
                        <tr key={p.name}>
                            <td className="dc-monospace">{p.name}</td>
                            <td><span className={statusBadgeClass(p.verdict)}>{p.verdict}</span></td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
}

function WorkstreamCoordination() {
    const [coord, setCoord] = useState(null);
    const [error, setError] = useState(null);

    useEffect(() => {
        let active = true;
        getWorkstreamCoordination()
            .then((body) => { if (active) setCoord(body); })
            .catch((err) => { if (active) setError(describeDevelopmentCommandFailure(err)); });
        return () => { active = false; };
    }, []);

    if (error) return <p className="dc-error" role="alert">{error}</p>;
    if (!coord) return <p className="dc-empty">Loading…</p>;

    const roles = coord.workstream_roles || [];
    const handoffs = coord.cc_ff02_handoffs || [];
    const knowledge = coord.ff02_knowledge;
    const ff02 = coord.ff02_integration_completion || "UNKNOWN";

    return (
        <div>
            <p className="dc-overview__meta">
                Cross-workstream mutation:{" "}
                <span className="dc-badge dc-badge--muted">{coord.cross_workstream_mutation_policy || "DENIED_WITHOUT_HANDOFF"}</span>
                {" "}· FF② integration:{" "}
                <span className={statusBadgeClass(ff02)}>{ff02}</span>
            </p>
            <table className="dc-table">
                <thead>
                    <tr><th>Workstream</th><th>Role</th></tr>
                </thead>
                <tbody>
                    {roles.map((r) => (
                        <tr key={r.workstream_id}>
                            <td className="dc-monospace">{r.workstream_id}</td>
                            <td className="dc-monospace">{r.role}</td>
                        </tr>
                    ))}
                </tbody>
            </table>
            {knowledge && (
                <>
                    <p className="dc-overview__meta">{knowledge.reference_id}</p>
                    <dl className="dc-kv">
                        {Object.entries(knowledge.evidence_status).map(([label, value]) => (
                            <div className="dc-kv__row" key={label}>
                                <dt>{label}</dt>
                                <dd><span className={statusBadgeClass(value)}>{value}</span></dd>
                            </div>
                        ))}
                    </dl>
                    <h4 className="dc-subheading">FF② dependencies</h4>
                    <ul>
                        {knowledge.dependencies.map(({ owner, scope }) => (
                            <li key={owner}><strong>{owner}</strong> {scope}</li>
                        ))}
                    </ul>
                    <h4 className="dc-subheading">Unresolved authority and integration</h4>
                    <ul>
                        {knowledge.unresolved.map((item) => <li key={item}>{item}</li>)}
                    </ul>
                    <h4 className="dc-subheading">Production UI policy</h4>
                    <dl className="dc-kv">
                        {Object.entries(knowledge.production_ui_policy).map(([label, value]) => (
                            <div className="dc-kv__row" key={label}>
                                <dt>{label}</dt><dd className="dc-monospace">{value}</dd>
                            </div>
                        ))}
                    </dl>
                </>
            )}
            <p className="dc-overview__meta">CC → FF② HANDOFFS:</p>
            <table className="dc-table">
                <thead>
                    <tr><th>Source</th><th>Target</th><th>State</th><th>Note</th></tr>
                </thead>
                <tbody>
                    {handoffs.map((h, idx) => (
                        <tr key={idx}>
                            <td className="dc-monospace">{h.source_workstream}</td>
                            <td className="dc-monospace">{h.target_workstream}</td>
                            <td><span className={statusBadgeClass(h.state)}>{h.state}</span></td>
                            <td>{h.note}</td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
}

function RealAgentAcceptance() {
    const [status, setStatus] = useState(null);
    const [error, setError] = useState(null);

    useEffect(() => {
        let active = true;
        getRealAgentAcceptance()
            .then((body) => { if (active) setStatus(body); })
            .catch((err) => { if (active) setError(describeDevelopmentCommandFailure(err)); });
        return () => { active = false; };
    }, []);

    if (error) return <p className="dc-error" role="alert">{error}</p>;
    if (!status) return <p className="dc-empty">Loading…</p>;

    const readiness = status.readiness || {};
    const budget = status.budget || {};
    const blocking = status.blocking || [];
    const realStatus = status.REAL_AGENT_STATUS || "UNKNOWN";

    return (
        <div>
            <p className="dc-overview__meta">
                <ProbeFreshness ageSeconds={status.probeAgeSeconds} stale={status.probeStale} />
            </p>
            <dl className="dc-kv">
                <div className="dc-kv__row">
                    <dt>AGENT EXECUTION READINESS</dt>
                    <dd>
                        <span className={realStatus === "ENABLED" ? "dc-badge dc-badge--ok" : "dc-badge dc-badge--warning"}>
                            {realStatus}
                        </span>
                    </dd>
                </div>
                <div className="dc-kv__row">
                    <dt>REAL AGENT GATE</dt>
                    <dd className="dc-monospace">{status.REAL_AGENT_GATE || "BLOCKED"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>API PROVIDER</dt>
                    <dd className="dc-monospace">{budget.provider || "—"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>API MODEL</dt>
                    <dd className="dc-monospace">{budget.model || "—"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>BUDGET EXECUTION PATH</dt>
                    <dd className="dc-monospace">{budget.execution_path || "UNVERIFIED"}</dd>
                </div>
            </dl>
            <p className="dc-overview__meta">READINESS:</p>
            <table className="dc-table">
                <thead>
                    <tr><th>Condition</th><th>State</th></tr>
                </thead>
                <tbody>
                    {Object.entries(readiness).map(([k, v]) => (
                        <tr key={k}>
                            <td className="dc-monospace">{k}</td>
                            <td><span className={statusBadgeClass(v)}>{v}</span></td>
                        </tr>
                    ))}
                </tbody>
            </table>
            {blocking.length > 0 && (
                <div>
                    <p className="dc-overview__meta">BLOCKING CONDITIONS:</p>
                    <ul className="dc-empty">
                        {blocking.map((b, idx) => (
                            <li key={idx}><span className="dc-badge dc-badge--warning">{b}</span></li>
                        ))}
                    </ul>
                </div>
            )}
        </div>
    );
}

function OperatorApproval() {
    const [status, setStatus] = useState(null);
    const [error, setError] = useState(null);
    const [actionError, setActionError] = useState(null);
    const [taskInput, setTaskInput] = useState("");
    const [taskId, setTaskId] = useState("");
    const [revision, setRevision] = useState(0);
    const [rejecting, setRejecting] = useState(false);

    useEffect(() => {
        let active = true;
        const request = new AbortController();
        setStatus(null);
        setError(null);
        getOperatorApprovalStatus({ taskId, signal: request.signal })
            .then((body) => { if (active) setStatus(body); })
            .catch((err) => { if (active) setError(describeDevelopmentCommandFailure(err)); });
        return () => { active = false; request.abort(); };
    }, [taskId, revision]);

    const approval = status?.APPROVAL || {};
    const approvalStatus = status?.OPERATOR_APPROVAL_STATUS || "NONE";
    const realStatus = status?.REAL_AGENT_STATUS || "UNKNOWN";
    const scope = Array.isArray(approval.APPROVED_EXECUTION_SCOPE)
        ? approval.APPROVED_EXECUTION_SCOPE.join(", ") : approval.APPROVED_EXECUTION_SCOPE;
    const canReject = approvalStatus === "APPROVAL_REQUESTED" && approval.WORKSTREAM_ID === "DC"
        && approval.TASK_ID === status?.TASK_ID && Boolean(readCsrfToken());
    const reject = async () => {
        if (!canReject || rejecting ||
            !window.confirm(`承認依頼を却下しますか？ Task ID: ${approval.TASK_ID} / 範囲: ${scope || approval.APPROVED_TASK_TYPE || "未設定"}`)) return;
        setRejecting(true);
        setActionError(null);
        try {
            await rejectOperatorApproval(approval.TASK_ID);
            setRevision((value) => value + 1);
        } catch (failure) {
            setActionError(failure?.status === 401 ? "Operator として再ログインしてください。" : describeDevelopmentCommandFailure(failure));
        } finally {
            setRejecting(false);
        }
    };

    const approvalBadge =
        approvalStatus === "APPROVAL_GRANTED"
            ? "dc-badge dc-badge--ok"
            : approvalStatus === "APPROVAL_CONSUMED"
                ? "dc-badge dc-badge--muted"
                : approvalStatus === "APPROVAL_REJECTED"
                    ? "dc-badge dc-badge--error"
                    : "dc-badge dc-badge--warning";

    return (
        <div>
            <form className="dc-task-filters" onSubmit={(event) => {
                event.preventDefault();
                setActionError(null);
                setTaskId(taskInput.trim());
                setRevision((value) => value + 1);
            }}>
                <label>Task ID<input value={taskInput} maxLength={120} onChange={(event) => setTaskInput(event.target.value)} /></label>
                <button type="submit" className="dc-btn" disabled={rejecting}>LOOK UP APPROVAL</button>
            </form>
            {error && <p className="dc-error" role="alert">{error}</p>}
            {!status && !error && <p className="dc-empty">Loading…</p>}
            {actionError && <p className="dc-error" role="alert">{actionError}</p>}
            {status && <>
            <dl className="dc-kv">
                <div className="dc-kv__row">
                    <dt>REAL AGENT STATUS</dt>
                    <dd>
                        <span className={realStatus === "ENABLED" ? "dc-badge dc-badge--ok" : "dc-badge dc-badge--warning"}>
                            {realStatus}
                        </span>
                    </dd>
                </div>
                <div className="dc-kv__row">
                    <dt>TASK ID</dt>
                    <dd className="dc-monospace">{status.TASK_ID || "—"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>OPERATOR APPROVAL</dt>
                    <dd><span className={approvalBadge}>{approvalStatus}</span></dd>
                </div>
                <div className="dc-kv__row">
                    <dt>APPROVAL SCOPE</dt>
                    <dd>{scope || "未設定"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>REQUESTED ACTION</dt><dd>{approval.APPROVED_TASK_TYPE || "—"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>REQUESTED AT</dt><dd>{approval.REQUESTED_AT || "—"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>RISK LEVEL</dt><dd>{approval.RISK_LEVEL || "NOT_AVAILABLE"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>BUDGET ENFORCEMENT</dt>
                    <dd className="dc-monospace">{status.BUDGET_ENFORCEMENT_STATUS || "BLOCKED"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>CREDENTIAL SCOPE</dt>
                    <dd className="dc-monospace">{status.CREDENTIAL_SCOPE_STATUS || "BLOCKED"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>AGENT PROVIDER</dt>
                    <dd className="dc-monospace">{status.AGENT_PROVIDER || "—"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>AGENT MODEL</dt>
                    <dd className="dc-monospace">{status.AGENT_MODEL || "—"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>EXECUTION STATUS</dt>
                    <dd className="dc-monospace">{status.EXECUTION_STATUS || "NOT_RUN"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>AUDIT RESULT</dt>
                    <dd className="dc-monospace">{status.AUDIT_RESULT || "—"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>COST STATUS</dt>
                    <dd className="dc-monospace">{status.COST_STATUS || "ESTIMATE_UNAVAILABLE"}</dd>
                </div>
                {approval.APPROVED_AT && (
                    <div className="dc-kv__row">
                        <dt>APPROVED AT</dt>
                        <dd className="dc-monospace">{approval.APPROVED_AT}</dd>
                    </div>
                )}
                {approval.EXPIRES_AT && (
                    <div className="dc-kv__row">
                        <dt>EXPIRES AT</dt>
                        <dd className="dc-monospace">{approval.EXPIRES_AT}</dd>
                    </div>
                )}
            </dl>
            {status.BLOCKING_CONDITIONS?.includes("OPERATOR_AUTHORIZATION") && (
                <p className="dc-overview__meta">
                    An operator must grant a one-time approval for this task and its execution scope.
                </p>
            )}
            {status.BLOCKING_CONDITIONS?.includes("BUDGET_ENFORCEMENT_ACCEPTANCE") && (
                <p className="dc-overview__meta">
                    Configure and verify an enforced request and spending limit before authorizing a paid run.
                </p>
            )}
            {status.BLOCKING_CONDITIONS?.includes("CREDENTIAL_SCOPE_ACCEPTANCE") && (
                <p className="dc-overview__meta">
                    Configure a dedicated DC agent credential reference with access limited to the approved provider.
                </p>
            )}
            {status.BLOCKING_REASON && (
                <p className="dc-overview__meta">
                    BLOCKING: <span className="dc-badge dc-badge--warning">{status.BLOCKING_REASON}</span>
                </p>
            )}
            {approvalStatus === "APPROVAL_REQUESTED" && (
                <div className="dc-actions dc-actions--row">
                    <button type="button" className="dc-btn" disabled>APPROVE</button>
                    <button type="button" className="dc-btn" onClick={reject} disabled={!canReject || rejecting}>REJECT</button>
                    <span className="dc-overview__meta">承認には、タスク単位の実行範囲と強制予算の検証が必要です。</span>
                </div>
            )}
            </>}
        </div>
    );
}

function SandboxAcceptance() {
    const [acc, setAcc] = useState(null);
    const [error, setError] = useState(null);

    useEffect(() => {
        let active = true;
        getSandboxAcceptance()
            .then((body) => { if (active) setAcc(body); })
            .catch((err) => { if (active) setError(describeDevelopmentCommandFailure(err)); });
        return () => { active = false; };
    }, []);

    if (error) return <p className="dc-error" role="alert">{error}</p>;
    if (!acc) return <p className="dc-empty">Loading…</p>;

    const probes = acc.probes || [];
    return (
        <div>
            <p className="dc-overview__meta">
                <ProbeFreshness ageSeconds={acc.probeAgeSeconds} stale={acc.probeStale} />
                {" "}OS isolation:{" "}
                <span className={statusBadgeClass(acc.os_isolation)}>{acc.os_isolation}</span>
            </p>
            <table className="dc-table">
                <thead>
                    <tr><th>Probe</th><th>Verdict</th><th>Security boundary</th></tr>
                </thead>
                <tbody>
                    {probes.map((p) => (
                        <tr key={p.name}>
                            <td className="dc-monospace">{p.name}</td>
                            <td><span className={statusBadgeClass(p.verdict)}>{p.verdict}</span></td>
                            <td>{p.security_boundary ? "OS-enforced" : "not enforced"}</td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
}

function RuntimeEvidence() {
    const [ev, setEv] = useState(null);
    const [error, setError] = useState(null);

    useEffect(() => {
        let active = true;
        getRuntimeEvidence()
            .then((body) => { if (active) setEv(body); })
            .catch((err) => { if (active) setError(describeDevelopmentCommandFailure(err)); });
        return () => { active = false; };
    }, []);

    if (error) return <p className="dc-error" role="alert">{error}</p>;
    if (!ev) return <p className="dc-empty">Loading…</p>;

    const items = ev.integrations || [];
    const inst = ev.runtimeInstance || {};

    return (
        <div>
            <p className="dc-overview__meta">
                <ProbeFreshness ageSeconds={ev.probeAgeSeconds} stale={ev.probeStale} />
                {" "}Runtime: {inst.runtimeInstanceId ? `${inst.runtimeInstanceId} (${inst.status}, ${inst.execution_mode})` : "UNKNOWN"}
                {" "}· Auth: {ev.authStatus ?? "UNKNOWN"} · LAST VERIFIED: {ev.generatedAt ?? "UNKNOWN"}
            </p>
            <table className="dc-table">
                <thead>
                    <tr><th>ID</th><th>Source → Target</th><th>Runtime</th><th>Note</th></tr>
                </thead>
                <tbody>
                    {items.map((i) => (
                        <tr key={i.INTEGRATION_ID}>
                            <td className="dc-monospace">{i.INTEGRATION_ID}</td>
                            <td>{i.SOURCE_TAB} → {i.TARGET_TAB}</td>
                            <td><span className={statusBadgeClass(i.RUNTIME_STATUS)}>{i.RUNTIME_STATUS}</span></td>
                            <td>{i.RUNTIME_NOTE}</td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
}

function RuntimeSweep() {
    const [sweep, setSweep] = useState(null);
    const [error, setError] = useState(null);

    useEffect(() => {
        let active = true;
        getRuntimeSweep()
            .then((body) => { if (active) setSweep(body); })
            .catch((err) => { if (active) setError(describeDevelopmentCommandFailure(err)); });
        return () => { active = false; };
    }, []);

    if (error) return <p className="dc-error" role="alert">{error}</p>;
    if (!sweep) return <p className="dc-empty">Loading…</p>;

    const items = sweep.integrations || [];
    const unregistered = sweep.unregisteredPriorityPairings || [];
    const unknown = items.filter((i) => i.RUNTIME_STATUS === "UNKNOWN");

    return (
        <div>
            <p className="dc-overview__meta">
                LAST VERIFIED: {sweep.verifiedAt ?? "UNKNOWN"} · Runtime UNKNOWN items: {unknown.length}
            </p>
            <table className="dc-table">
                <thead>
                    <tr>
                        <th>ID</th>
                        <th>Source → Target</th>
                        <th>Contract</th>
                        <th>Runtime</th>
                        <th>Production</th>
                    </tr>
                </thead>
                <tbody>
                    {items.map((i) => (
                        <tr key={i.INTEGRATION_ID}>
                            <td className="dc-monospace">{i.INTEGRATION_ID}</td>
                            <td>{i.SOURCE} → {i.TARGET}</td>
                            <td><span className={statusBadgeClass(i.SOURCE_CONTRACT_STATUS)}>{i.SOURCE_CONTRACT_STATUS}</span></td>
                            <td><span className={statusBadgeClass(i.RUNTIME_STATUS)}>{i.RUNTIME_STATUS}</span></td>
                            <td><span className={statusBadgeClass(i.PRODUCTION_STATUS)}>{i.PRODUCTION_STATUS}</span></td>
                        </tr>
                    ))}
                </tbody>
            </table>
            {unregistered.length > 0 && (
                <div>
                    <p className="dc-overview__meta">Unregistered priority pairings (not in DC-01 registry):</p>
                    <ul className="dc-empty">
                        {unregistered.map((u, idx) => (
                            <li key={idx}>{u.source} ↔ {u.target}</li>
                        ))}
                    </ul>
                </div>
            )}
        </div>
    );
}

function RuntimeReconciliation() {
    const [rec, setRec] = useState(null);
    const [error, setError] = useState(null);

    useEffect(() => {
        let active = true;
        getRuntimeReconciliation()
            .then((body) => { if (active) setRec(body); })
            .catch((err) => { if (active) setError(describeDevelopmentCommandFailure(err)); });
        return () => { active = false; };
    }, []);

    if (error) return <p className="dc-error" role="alert">{error}</p>;
    if (!rec) return <p className="dc-empty">Loading…</p>;

    const rows = rec.reconciled || [];
    const handoffs = rec.handoffCandidates || [];
    const counts = rec.counts || {};

    return (
        <div>
            <p className="dc-overview__meta">
                <ProbeFreshness ageSeconds={rec.probeAgeSeconds} stale={rec.probeStale} />
                {" "}PASS {counts.PASS ?? 0} · PARTIAL {counts.PARTIAL ?? 0} · UNKNOWN {counts.UNKNOWN ?? 0} · NOT_APPLIED {counts.NOT_APPLIED ?? 0}
            </p>
            <table className="dc-table">
                <thead>
                    <tr>
                        <th>ID</th>
                        <th>Source → Target</th>
                        <th>Runtime</th>
                        <th>Cause</th>
                        <th>Owner</th>
                        <th>Evidence</th>
                    </tr>
                </thead>
                <tbody>
                    {rows.map((r) => (
                        <tr key={r.INTEGRATION_ID}>
                            <td className="dc-monospace">{r.INTEGRATION_ID}</td>
                            <td>{r.SOURCE_COMPONENT} → {r.TARGET_COMPONENT}</td>
                            <td><span className={statusBadgeClass(r.RUNTIME_STATUS)}>{r.RUNTIME_STATUS}</span></td>
                            <td><span className="dc-badge dc-badge--warning">{r.CAUSE}</span></td>
                            <td>{r.OWNER_WORKSTREAM}</td>
                            <td>{r.DETAIL}</td>
                        </tr>
                    ))}
                </tbody>
            </table>
            {handoffs.length > 0 && (
                <div>
                    <h4 className="dc-subheading">HANDOFF CANDIDATES (OWNER WORKSTREAM)</h4>
                    <table className="dc-table">
                        <thead>
                            <tr><th>ID</th><th>Owner</th><th>Priority</th><th>Problem</th><th>Recommended fix</th></tr>
                        </thead>
                        <tbody>
                            {handoffs.map((h) => (
                                <tr key={h.INTEGRATION_ID}>
                                    <td className="dc-monospace">{h.INTEGRATION_ID}</td>
                                    <td>{h.OWNER_WORKSTREAM}</td>
                                    <td><span className={statusBadgeClass(h.PRIORITY)}>{h.PRIORITY}</span></td>
                                    <td>{h.PROBLEM}</td>
                                    <td>{h.RECOMMENDED_FIX}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
        </div>
    );
}

function BcIngestionStatus() {
    const [data, setData] = useState(null);
    const [error, setError] = useState(null);

    useEffect(() => {
        let active = true;
        getBcIngestionStatus()
            .then((body) => { if (active) setData(body); })
            .catch((err) => { if (active) setError(describeDevelopmentCommandFailure(err)); });
        return () => { active = false; };
    }, []);

    if (error) return <p className="dc-error" role="alert">{error}</p>;
    if (!data) return <p className="dc-empty">Loading…</p>;

    return (
        <div>
            <dl className="dc-kv">
                <div className="dc-kv__row">
                    <dt>BC TEST INGESTION</dt>
                    <dd>
                        <span className={data.exists ? "dc-badge dc-badge--ok" : "dc-badge dc-badge--muted"}>
                            {data.exists ? `${data.recordCount} record(s) ingested` : "NOT YET RUN"}
                        </span>
                    </dd>
                </div>
                <div className="dc-kv__row">
                    <dt>Test store</dt>
                    <dd className="dc-monospace">{data.testStorePath ?? "UNKNOWN"}</dd>
                </div>
                <div className="dc-kv__row">
                    <dt>PRODUCTION IMPORT</dt>
                    <dd><span className="dc-badge dc-badge--muted">NOT_EXECUTED</span></dd>
                </div>
            </dl>
            <p className="dc-overview__meta">
                The DC→BC adapter ingests DELIVERED handoff events into this isolated
                test store only. The Production Knowledge Store is never written.
            </p>
        </div>
    );
}

function HandoffStatus() {
    const [data, setData] = useState(null);
    const [error, setError] = useState(null);

    useEffect(() => {
        let active = true;
        getHandoff()
            .then((body) => { if (active) setData(body); })
            .catch((err) => { if (active) setError(describeDevelopmentCommandFailure(err)); });
        return () => { active = false; };
    }, []);

    if (error) return <p className="dc-error" role="alert">{error}</p>;
    if (!data) return <p className="dc-empty">Loading…</p>;

    const counts = data.counts || {};
    const events = data.events || [];
    const delivery = data.delivery || {};
    const failed = (events || []).filter((e) => e.status === "BLOCKED");

    return (
        <div>
            <dl className="dc-kv">
                <div className="dc-kv__row"><dt>KNOWLEDGE HANDOFF STATUS</dt>
                    <dd>
                        <span className="dc-badge dc-badge--neutral">
                            {counts.TOTAL ?? 0} events
                        </span>
                    </dd>
                </div>
                <div className="dc-kv__row"><dt>PENDING EVENTS</dt><dd>{counts.PENDING ?? 0}</dd></div>
                <div className="dc-kv__row"><dt>DELIVERED EVENTS</dt><dd>{counts.DELIVERED ?? 0}</dd></div>
                <div className="dc-kv__row"><dt>BLOCKED EVENTS</dt><dd>{counts.BLOCKED ?? 0}</dd></div>
                <div className="dc-kv__row">
                    <dt>DELIVERY STATUS</dt>
                    <dd>
                        <span className="dc-badge dc-badge--neutral">
                            {delivery.deliveredCount ?? 0} delivered to DC staging store
                        </span>
                    </dd>
                </div>
            </dl>
            {failed.length > 0 && (
                <p className="dc-error" role="alert">
                    FAILED DELIVERY: {failed.length} event(s) BLOCKED (operator retry required).
                </p>
            )}
            {events.length > 0 && (
                <table className="dc-table">
                    <thead>
                        <tr><th>Type</th><th>Task</th><th>Status</th><th>Attempts</th><th>Time</th></tr>
                    </thead>
                    <tbody>
                        {events.map((e) => (
                            <tr key={e.event_id}>
                                <td className="dc-monospace">{e.event_type}</td>
                                <td className="dc-monospace">{e.task_id ? e.task_id.slice(0, 8) : "—"}</td>
                                <td><span className={statusBadgeClass(e.status)}>{e.status}</span></td>
                                <td>{e.delivery_attempts ?? 0}</td>
                                <td>{(e.timestamp || "").slice(11, 19)}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            )}
        </div>
    );
}

const CANCELABLE = new Set(["QUEUED", "RUNNING", "CREATED"]);

function phaseBadgeClass(phase) {
    switch (phase) {
        case "COMPLETED":
        case "COMMITTED":
        case "COMMIT_READY":
            return "dc-badge dc-badge--ok";
        case "FAILED":
        case "BLOCKED":
            return "dc-badge dc-badge--error";
        case "APPROVAL_REQUIRED":
            return "dc-badge dc-badge--warning";
        case "RUNNING":
        case "TESTING":
        case "REPAIRING":
            return "dc-badge dc-badge--warning";
        case "CANCELLED":
            return "dc-badge dc-badge--muted";
        default:
            return "dc-badge dc-badge--neutral";
    }
}

function DevelopmentTasks() {
    const [data, setData] = useState(null);
    const [error, setError] = useState(null);

    useEffect(() => {
        let active = true;
        getDevelopmentTasks()
            .then((body) => { if (active) setData(body); })
            .catch((err) => { if (active) setError(describeDevelopmentCommandFailure(err)); });
        return () => { active = false; };
    }, []);

    if (error) return <p className="dc-error" role="alert">{error}</p>;
    if (!data) return <p className="dc-empty">Loading…</p>;

    const tasks = data.tasks || [];
    const counts = data.counts || {};

    if (tasks.length === 0) {
        return (
            <div>
                <p className="dc-empty">No development tasks. (Operator may create them via the authenticated API.)</p>
            </div>
        );
    }

    return (
        <div>
            <p className="dc-overview__meta">
                {Object.entries(counts).map(([phase, n]) => `${phase}: ${n}`).join(" · ")}
            </p>
            <table className="dc-table">
                <thead>
                    <tr>
                        <th>Task ID</th>
                        <th>Phase</th>
                        <th>Workstream</th>
                        <th>Mode</th>
                        <th>Repairs</th>
                        <th>Test</th>
                        <th>Result</th>
                        <th>Commit</th>
                        <th>Goal</th>
                    </tr>
                </thead>
                <tbody>
                    {tasks.map((t) => {
                        const testResults = t.test_results_json || [];
                        const lastTest = testResults[testResults.length - 1];
                        return (
                            <tr key={t.task_id}>
                                <td className="dc-monospace">{t.task_id ? t.task_id.slice(0, 8) : "—"}</td>
                                <td><span className={phaseBadgeClass(t.current_phase)}>{t.current_phase}</span></td>
                                <td>{t.workstream_id ?? "—"}</td>
                                <td className="dc-monospace">{t.execution_mode ?? "—"}</td>
                                <td>{t.repair_attempts ?? 0}</td>
                                <td><span className={statusBadgeClass(lastTest?.VERDICT)}>{lastTest?.VERDICT ?? "—"}</span></td>
                                <td><span className={statusBadgeClass(t.result_status)}>{t.result_status ?? "—"}</span></td>
                                <td className="dc-monospace" title={t.commit_hash ?? undefined}>{t.commit_hash?.slice(0, 8) ?? "—"}</td>
                                <td>{(t.goal || "").slice(0, 60)}</td>
                            </tr>
                        );
                    })}
                </tbody>
            </table>
            <p className="dc-overview__meta">
                Automatic commit is gated (WORKTREE_AUTHORIZED, BASE_COMMIT_MATCH,
                DIFF_SCOPE, TEST_ACCEPTANCE, OPERATOR_POLICY). Real OPENCODE_AGENT
                execution stays BLOCKED until the OS sandbox gate is open.
            </p>
        </div>
    );
}

function TaskTable({ tasks, onCancel, detail, onToggleDetail, expandedId }) {
    if (!Array.isArray(tasks) || tasks.length === 0) {
        return <p className="dc-empty">該当するタスクはありません。</p>;
    }
    return (
        <table className="dc-table">
            <thead>
                <tr>
                    <th>Task ID</th>
                    <th>Workstream / Type</th>
                    <th>Instruction</th>
                    <th>Mode / Status</th>
                    <th>Created</th>
                    <th>Updated</th>
                    <th>Result / Error</th>
                    <th>Actions</th>
                </tr>
            </thead>
            <tbody>
                {tasks.map((t) => (
                    <FragmentRow
                        key={t.task_id}
                        task={t}
                        onCancel={onCancel}
                        detail={detail}
                        onToggleDetail={onToggleDetail}
                        expanded={expandedId === t.task_id}
                    />
                ))}
            </tbody>
        </table>
    );
}

function FragmentRow({ task, onCancel, detail, onToggleDetail, expanded }) {
    const shortId = task.task_id ? task.task_id.slice(0, 8) : "—";
    const resultOrError = task.error_class || task.result_status || "—";
    return (
        <>
            <tr>
                <td className="dc-monospace" title={task.task_id}>{shortId}</td>
                <td>{task.workstream_id} · {task.task_type}</td>
                <td>{task.instruction_summary || "—"}</td>
                <td>{task.execution_mode || "—"} <span className={taskStatusBadgeClass(task.status)}>{task.status}</span></td>
                <td>{task.created_at || "—"}</td>
                <td>{task.updated_at || task.finished_at || task.started_at || task.created_at || "—"}</td>
                <td>{resultOrError}</td>
                <td>
                    <div className="dc-actions">
                        <button type="button" className="dc-btn" onClick={() => onToggleDetail(task.task_id)}>
                            {expanded ? "HIDE" : "VIEW"}
                        </button>
                        {CANCELABLE.has(task.status) && (
                            <button type="button" className="dc-btn dc-btn--danger" onClick={() => onCancel(task.task_id)}>
                                CANCEL
                            </button>
                        )}
                    </div>
                </td>
            </tr>
            {expanded && (
                <tr>
                    <td colSpan={8}>
                        <TaskDetail detail={detail} />
                    </td>
                </tr>
            )}
        </>
    );
}

function TaskDetail({ detail }) {
    if (detail === "loading") {
        return <p className="dc-empty">Loading task detail…</p>;
    }
    if (detail === "error") {
        return <p className="dc-error" role="alert">タスク詳細を取得できません。セッションを確認して更新してください。</p>;
    }
    if (!detail) {
        return <p className="dc-empty">No detail available.</p>;
    }
    const d = detail;
    return (
        <dl className="dc-kv">
            <div className="dc-kv__row"><dt>Task ID</dt><dd className="dc-monospace">{d.task_id}</dd></div>
            <div className="dc-kv__row"><dt>Workstream</dt><dd>{d.workstream_id}</dd></div>
            <div className="dc-kv__row"><dt>Type</dt><dd>{d.task_type}</dd></div>
            <div className="dc-kv__row"><dt>Target</dt><dd className="dc-monospace">{d.target_worktree}</dd></div>
            <div className="dc-kv__row"><dt>Agent</dt><dd>{d.agent ?? "—"}</dd></div>
            <div className="dc-kv__row"><dt>Model</dt><dd>{d.model ?? "—"}</dd></div>
            <div className="dc-kv__row"><dt>Execution mode</dt><dd>{d.execution_mode ?? "—"}</dd></div>
            <div className="dc-kv__row"><dt>Created at</dt><dd>{d.created_at ?? "—"}</dd></div>
            <div className="dc-kv__row"><dt>Started at</dt><dd>{d.started_at ?? "—"}</dd></div>
            <div className="dc-kv__row"><dt>Finished at</dt><dd>{d.finished_at ?? "—"}</dd></div>
            <div className="dc-kv__row"><dt>Commit</dt><dd className="dc-monospace">{d.commit_hash ?? "—"}</dd></div>
            <div className="dc-kv__row"><dt>Status</dt><dd>{d.status}</dd></div>
            <div className="dc-kv__row"><dt>Exit code</dt><dd>{d.exit_code ?? "—"}</dd></div>
            <div className="dc-kv__row"><dt>Error class</dt><dd>{d.error_class ?? "—"}</dd></div>
            <div className="dc-kv__row"><dt>Result status</dt><dd>{d.result_status ?? "NOT_AVAILABLE"}</dd></div>
            <div className="dc-kv__row"><dt>Acceptance</dt><dd>{d.acceptance_status ?? "NOT_AVAILABLE"}</dd></div>
            <div className="dc-kv__row"><dt>Knowledge Outbox</dt><dd>{d.knowledge_outbox_status ?? "NOT_AVAILABLE"}</dd></div>
            <div className="dc-kv__row"><dt>Duration</dt><dd>{formatDuration(d.duration_ms)}</dd></div>
            {d.instruction && <div className="dc-kv__row"><dt>開発指示 原文</dt><dd><pre className="dc-pre">{d.instruction}</pre></dd></div>}
            {typeof d.result === "string" && d.result && !d.stdout_summary && <div className="dc-kv__row"><dt>Summary</dt><dd><pre className="dc-pre">{d.result}</pre></dd></div>}
            <div className="dc-kv__row"><dt>Attempt</dt><dd>{d.attempt ?? "—"}</dd></div>
            {d.error_detail && <div className="dc-kv__row"><dt>{d.status === "BLOCKED" ? "Blocking reason" : "Error detail"}</dt><dd>{d.error_detail}</dd></div>}
            {d.stdout_summary && <div className="dc-kv__row"><dt>Stdout</dt><dd><pre className="dc-pre">{d.stdout_summary}</pre></dd></div>}
            {d.stderr_summary && <div className="dc-kv__row"><dt>Stderr</dt><dd><pre className="dc-pre">{d.stderr_summary}</pre></dd></div>}
        </dl>
    );
}

const TASK_PAGE_SIZE = 20;

function TaskController({ workstreams }) {
    const [tasks, setTasks] = useState([]);
    const [submission, setSubmission] = useState(null);
    const [workstream, setWorkstream] = useState("");
    const [instruction, setInstruction] = useState("");
    const [status, setStatus] = useState("");
    const [historyWorkstream, setHistoryWorkstream] = useState("");
    const [createdFrom, setCreatedFrom] = useState("");
    const [createdThrough, setCreatedThrough] = useState("");
    const [offset, setOffset] = useState(0);
    const [hasMore, setHasMore] = useState(false);
    const [revision, setRevision] = useState(0);
    const [loading, setLoading] = useState(true);
    const [submitting, setSubmitting] = useState(false);
    const [error, setError] = useState(null);
    const [actionError, setActionError] = useState(null);
    const [notice, setNotice] = useState(null);
    const [expandedId, setExpandedId] = useState(null);
    const [detail, setDetail] = useState(null);
    const pending = useRef(false);
    const submissionKey = useRef(null);

    useEffect(() => {
        let active = true;
        const request = new AbortController();
        setLoading(true);
        setError(null);
        getTasks({
            operatorView: true, status, offset, limit: TASK_PAGE_SIZE, workstreamId: historyWorkstream,
            createdFrom, createdThrough, signal: request.signal,
        }).then((body) => {
            if (!active) return;
            setTasks(body.tasks ?? []);
            setHasMore(body.has_more === true);
            setSubmission(body.submission ?? null);
            setWorkstream((previous) => body.submission?.workstream_ids.includes(previous)
                ? previous : body.submission?.workstream_ids[0] ?? "");
        }).catch((failure) => {
            if (!active) return;
            setTasks([]);
            setHasMore(false);
            setSubmission(null);
            setDetail(null);
            setExpandedId(null);
            setError(failure?.status === 401 ? "Operator としてログインしてください。" : describeDevelopmentCommandFailure(failure));
        }).finally(() => { if (active) setLoading(false); });
        return () => { active = false; request.abort(); };
    }, [status, historyWorkstream, createdFrom, createdThrough, offset, revision]);

    useEffect(() => {
        if (!expandedId) return undefined;
        let active = true;
        const request = new AbortController();
        setDetail("loading");
        getTask(expandedId, { operatorView: true, signal: request.signal })
            .then((body) => { if (active) setDetail(body); })
            .catch(() => { if (active) setDetail("error"); });
        return () => { active = false; request.abort(); };
    }, [expandedId, revision]);

    const refresh = () => setRevision((value) => value + 1);
    const handleSubmit = async (event) => {
        event.preventDefault();
        if (!submission || !workstream || !instruction.trim() || pending.current) return;
        pending.current = true;
        setSubmitting(true);
        setActionError(null);
        setNotice(null);
        try {
            submissionKey.current ??= globalThis.crypto.randomUUID();
            const task = await submitTask({
                taskType: submission.task_type, workstreamId: workstream,
                executionMode: submission.execution_mode, instruction, submissionKey: submissionKey.current,
            });
            setNotice(`登録済み ${task.task_id}`);
            setInstruction("");
            submissionKey.current = null;
            setStatus("");
            setHistoryWorkstream("");
            setCreatedFrom("");
            setCreatedThrough("");
            setOffset(0);
            setExpandedId(task.task_id);
            refresh();
        } catch (failure) {
            setActionError(failure?.status === 401
                ? "セッションが失効しました。再ログインしてから、同じ入力で登録を再試行してください。"
                : `登録結果を確認できません。再試行時は同じ登録 ID を使用します。 ${describeDevelopmentCommandFailure(failure)}`);
        } finally {
            pending.current = false;
            setSubmitting(false);
        }
    };
    const handleCancel = async (taskId) => {
        if (!window.confirm(`タスク ${taskId} をキャンセルしますか？`)) return;
        setActionError(null);
        try {
            await cancelTask(taskId);
            refresh();
        } catch (failure) {
            setActionError(describeDevelopmentCommandFailure(failure));
        }
    };
    const changeFilter = (setter) => (event) => {
        setter(event.target.value);
        setExpandedId(null);
        setOffset(0);
    };
    const allowed = (submission?.workstream_ids ?? []).map((id) => {
        const entry = workstreams.find((item) => item.workstreamId === id);
        return { id, label: entry?.responsibility ?? id };
    });

    return (
        <div>
            {submission && (
                <form className="dc-task-form" onSubmit={handleSubmit}>
                    <label>Workstream
                        <select value={workstream} disabled={submitting} onChange={(event) => {
                            submissionKey.current = null;
                            setWorkstream(event.target.value);
                        }}>
                            {allowed.map(({ id, label }) => <option key={id} value={id}>{id} — {label}</option>)}
                        </select>
                    </label>
                    <label>開発指示
                        <textarea rows={5} required maxLength={submission.instruction_limit}
                            value={instruction} disabled={submitting} onChange={(event) => {
                                submissionKey.current = null;
                                setInstruction(event.target.value);
                            }} />
                    </label>
                    <label>Execution mode
                        <select value={submission.execution_mode} disabled>
                            <option value={submission.execution_mode}>READ ONLY</option>
                        </select>
                    </label>
                    <p className="dc-overview__meta">指示文を原文で記録し、DC の Git 状態監査を実行します。Sandbox と Real Agent は利用できません。</p>
                    <div><button className="dc-btn" type="submit" disabled={submitting || !workstream || !instruction.trim()}>
                        {submitting ? "登録中…" : "START TASK"}
                    </button></div>
                </form>
            )}
            {notice && <p role="status">{notice}</p>}
            {actionError && <p className="dc-error" role="alert">{actionError}</p>}
            <h4 className="dc-subheading">TASK QUEUE / HISTORY</h4>
            <div className="dc-task-filters">
                <label>Workstream
                    <select value={historyWorkstream} onChange={changeFilter(setHistoryWorkstream)}>
                        <option value="">All</option>
                        {workstreams.map((item) => <option key={item.workstreamId} value={item.workstreamId}>{item.workstreamId}</option>)}
                    </select>
                </label>
                <label>Status
                    <select value={status} onChange={changeFilter(setStatus)}>
                        <option value="">All</option>
                        {Object.keys(TASK_STATUS_BADGE).map((value) => <option key={value}>{value}</option>)}
                    </select>
                </label>
                <label>作成日 From (UTC)<input type="date" value={createdFrom} onChange={changeFilter(setCreatedFrom)} /></label>
                <label>作成日 To (UTC)<input type="date" value={createdThrough} onChange={changeFilter(setCreatedThrough)} /></label>
                <button type="button" className="dc-btn" onClick={refresh} disabled={loading}>REFRESH</button>
            </div>
            {loading && <p role="status">Loading…</p>}
            {error && <p className="dc-error" role="alert">{error}</p>}
            {!error && !loading && (
                <TaskTable tasks={tasks} onCancel={handleCancel} detail={detail}
                    onToggleDetail={(taskId) => setExpandedId(expandedId === taskId ? null : taskId)}
                    expandedId={expandedId} />
            )}
            {(offset > 0 || hasMore) && (
                <div className="dc-actions dc-actions--row">
                    <button type="button" className="dc-btn" disabled={loading || offset === 0}
                        onClick={() => { setExpandedId(null); setOffset(offset - TASK_PAGE_SIZE); }}>PREVIOUS</button>
                    <button type="button" className="dc-btn" disabled={loading || !hasMore}
                        onClick={() => { setExpandedId(null); setOffset(offset + TASK_PAGE_SIZE); }}>NEXT</button>
                </div>
            )}
        </div>
    );
}

export default function DevelopmentCommandPanel() {
    const [data, setData] = useState(null);
    const [error, setError] = useState(null);

    useEffect(() => {
        let active = true;
        const controller = new AbortController();
        getDevelopmentCommandOverview({ signal: controller.signal })
            .then((body) => {
                if (active) {
                    setData(body);
                    setError(null);
                }
            })
            .catch((err) => {
                if (active && err?.name !== "AbortError") {
                    setError(describeDevelopmentCommandFailure(err));
                }
            });
        return () => {
            active = false;
            controller.abort();
        };
    }, []);

    return (
        <section className="dc-panel" aria-label="Development Command">
            <div className="supervisor-page__section-heading">
                <div className="supervisor-page__section-heading-text">
                    <h2 id="development-command-heading" tabIndex={-1}>DEVELOPMENT COMMAND</h2>
                </div>
                <span className="supervisor-page__connection-state">OPERATOR TASKS</span>
            </div>

            {error && <p className="dc-error" role="alert">{error}</p>}

            {!error && !data && <p className="dc-empty">Loading…</p>}

            {data && (
                <>
                    <Overview data={data} />
                    <Section title="TASK CONTROL" defaultOpen>
                        <TaskController workstreams={data.workstreams ?? []} />
                    </Section>
                    <Section title="OVERVIEW">
                        <Workstreams workstreams={data.workstreams} />
                    </Section>
                    <Section title="INTEGRATION">
                        <Integrations integrations={data.integrations} />
                        <h4 className="dc-subheading">WORKSTREAM COORDINATION (CC → FF②)</h4>
                        <WorkstreamCoordination />
                        <h4 className="dc-subheading">CROSS-TAB RUNTIME STATUS</h4>
                        <RuntimeSweep />
                        <h4 className="dc-subheading">LIVE RUNTIME EVIDENCE</h4>
                        <RuntimeEvidence />
                        <h4 className="dc-subheading">RUNTIME RECONCILIATION + HANDOFF</h4>
                        <RuntimeReconciliation />
                    </Section>
                    <Section title="OPERATOR APPROVAL" defaultOpen>
                        <OperatorApproval />
                    </Section>
                    <Section title="DEVELOPMENT">
                        <h4 className="dc-subheading">REAL AGENT ACCEPTANCE</h4>
                        <RealAgentAcceptance />
                        <h4 className="dc-subheading">AGENT EXECUTION / SANDBOX</h4>
                        <AgentExecutionStatus />
                        <h4 className="dc-subheading">AGENT RUNTIME / BUDGET</h4>
                        <AgentRuntimeStatus />
                        <h4 className="dc-subheading">SANDBOX ACCEPTANCE</h4>
                        <SandboxAcceptance />
                        <h4 className="dc-subheading">DEVELOPMENT TASK QUEUE</h4>
                        <DevelopmentTasks />
                    </Section>
                    <Section title="KNOWLEDGE">
                        <Knowledge knowledgeHub={data.knowledgeHub} />
                        <h4 className="dc-subheading">KNOWLEDGE HANDOFF STATUS</h4>
                        <HandoffStatus />
                        <h4 className="dc-subheading">BC TEST INGESTION (DC → BC)</h4>
                        <BcIngestionStatus />
                    </Section>
                    <Section title="AI COMMAND CHAT">
                        <ChatgptBridge chatgptBridge={data.chatgptBridge} />
                    </Section>
                </>
            )}
        </section>
    );
}
