import { useState } from "react";
import {
    MM_PROFILE,
    MM_PROFILE_LABEL,
} from "../../features/money-management/view/moneyManagementAuthorityViewModel.js";

const PROFILES = Object.freeze([
    MM_PROFILE.NORMAL_TRADING,
    MM_PROFILE.PROP_CHALLENGE,
]);

export default function MoneyManagementProfileSelector({ profile, onChange, effectiveProfile = "UNKNOWN", mode = "UNKNOWN", freshness = "UNKNOWN" }) {
    const [detailsOpen, setDetailsOpen] = useState(false);
    return (
        <section
            aria-label="Money Management profile"
            className="mm-profile-selector"
        >
            <div className="mm-profile-selector__heading">
                <h2>MONEY MANAGEMENT（資金管理）</h2>
                <p>
                    表示プロファイルを選択します。切替はRuntime・SavedMode・注文権限を
                    変更しません。
                </p>
            </div>
            <div
                aria-label="Profile selector"
                className="mm-profile-selector__buttons"
                role="group"
            >
                {PROFILES.map((value) => (
                    <button
                        aria-pressed={profile === value}
                        className={
                            profile === value
                                ? "mm-profile-selector__button is-selected"
                                : "mm-profile-selector__button"
                        }
                        key={value}
                        onClick={() => onChange(value)}
                        type="button"
                    >
                        <strong>{MM_PROFILE_LABEL[value]}</strong>
                        <span>
                            {value === MM_PROFILE.NORMAL_TRADING
                                ? "通常取引のMM設定・監視・試算"
                                : "PROP契約ルール（READ-ONLY / 未接続）"}
                        </span>
                    </button>
                ))}
            </div>
            <details className="mm-profile-details" onToggle={(event) => setDetailsOpen(event.currentTarget.open)} open={detailsOpen}>
                <summary aria-expanded={detailsOpen}>
                    <span>PROFILE &amp; RUNTIME DETAILS（プロファイル・実行情報）</span>
                    <small>{detailsOpen ? "HIDE DETAILS（閉じる）" : "VIEW DETAILS（詳細を表示）"}</small>
                </summary>
                <div className="mm-profile-details__body">
                    <div className="mm-profile-context" aria-label="Profile authority context">
                        <div><span>VIEWING PROFILE（選択プロファイル）</span><strong>{MM_PROFILE_LABEL[profile]}</strong></div>
                        <div><span>EFFECTIVE RUNTIME PROFILE（実行時プロファイル）</span><strong>{effectiveProfile}</strong></div>
                        <div><span>MODE（モード）</span><strong>{mode}</strong></div>
                        <div><span>DATA FRESHNESS（データ鮮度）</span><strong>{freshness}</strong></div>
                    </div>
                    <p className="mm-profile-selector__note">
                        VIEWING_PROFILE / EDITING_PROFILE / SAVED_PROFILE /
                        EFFECTIVE_PROFILE は別物です。PROPはNORMAL MM設定を流用しません。
                    </p>
                </div>
            </details>
        </section>
    );
}
