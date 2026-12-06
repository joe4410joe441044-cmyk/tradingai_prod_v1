import "../../styles/money-management-overview.css";
import { MoneyManagementOverviewCard, MoneyManagementOverviewSection } from "./MoneyManagementOverviewPrimitives";

export default function MoneyManagementOverviewEffectSummary({ model }) {
    const projected = model.projection.capital === "UNKNOWN" ? "INSUFFICIENT DATA" : `${model.projection.rows.length} VALUES`;
    const cards = [
        { label: "Saved Configuration", labelJa: "保存済み設定", value: model.application.saved, tone: model.application.saved === "UNKNOWN" ? "unknown" : "profile" },
        { label: "Runtime Applied", labelJa: "実行時適用", value: `${model.application.effectiveProfile} / ${model.application.effectiveStatus}`, tone: model.application.effectiveProfile === "NOT_CONNECTED" || model.application.effectiveProfile === "UNKNOWN" ? "unknown" : "safe" },
        { label: "Unsaved Changes", labelJa: "未保存の変更", value: model.application.pendingChanges, tone: model.preview.active ? "caution" : "muted" },
        { label: "Projected Effect", labelJa: "予測効果", value: projected, tone: projected === "INSUFFICIENT DATA" ? "unknown" : "profile", note: "Mathematical preview only / Runtime is unchanged." },
    ];
    return (
        <MoneyManagementOverviewSection title="MM CONFIGURATION EFFECT" titleJa="MM設定効果">
            <div aria-label="MM configuration effect cards" className="mm-overview-card-grid mm-overview-card-grid--effect">
                {cards.map((card) => <MoneyManagementOverviewCard key={card.label} {...card} />)}
            </div>
        </MoneyManagementOverviewSection>
    );
}
