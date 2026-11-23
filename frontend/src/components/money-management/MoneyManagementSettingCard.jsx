export default function MoneyManagementSettingCard({ icon, id, label, labelJa, provenance, value }) {
    const unavailable = value === null || value === undefined || value === "" || value === "未算出" || value === "UNKNOWN";
    return (
        <article className="mm-setting-card" data-setting-id={id}>
            <header><span aria-hidden="true">{icon}</span><div><h3>{label}</h3><p>{labelJa}</p></div></header>
            <strong className={unavailable ? "mm-value--unavailable" : ""}>{unavailable ? "未算出" : value}</strong>
            <small>{provenance}</small>
        </article>
    );
}
