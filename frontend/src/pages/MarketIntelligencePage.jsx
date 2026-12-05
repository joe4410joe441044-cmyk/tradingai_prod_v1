import AIIntelligenceWorkspace from "../components/market-intelligence/AIIntelligenceWorkspace";
import AutoMarketSelectionPanel from "../components/market-intelligence/AutoMarketSelectionPanel";
import DecisionRailway, { DecisionRailwaySummary } from "../components/market-intelligence/DecisionRailway";
import MarketIntelligenceErrorBoundary from "../components/market-intelligence/MarketIntelligenceErrorBoundary";
import MarketIntelligenceToolbar from "../components/market-intelligence/MarketIntelligenceToolbar";
import MarketIntelligenceWorkspace from "../components/market-intelligence/MarketIntelligenceWorkspace";
import PositionTimeline from "../components/market-intelligence/PositionTimeline";
import PropMarketAnalysisUnavailable from "../components/market-intelligence/PropMarketAnalysisUnavailable";
import ReplayController from "../components/market-intelligence/ReplayController";
import ReplayInspector from "../components/market-intelligence/ReplayInspector";
import ReplayInvestigationPanel from "../components/market-intelligence/ReplayInvestigationPanel";
import ReplayMarketView from "../components/market-intelligence/ReplayMarketView";
import ReplayTimeline from "../components/market-intelligence/ReplayTimeline";
import ProviderScopeNotice from "../components/market-intelligence/ProviderScopeNotice";
import AccountSwitch from "../components/prop-accounts/AccountSwitch";
import { MarketIntelligenceProvider } from "../state/market-intelligence/MarketIntelligenceProvider";
import { useOptionalHyroTrialOperator } from "../state/hyro-trial/HyroTrialOperatorContext.jsx";

export default function MarketIntelligencePage() {
    const operator = useOptionalHyroTrialOperator();
    const isProp = operator?.enabled === true && operator?.accountMode === "HYRO";
    return (
        <MarketIntelligenceErrorBoundary>
            <MarketIntelligenceProvider>
                <main className="mi-page">
                    <h1 className="mi-visually-hidden">MARKET INTELLIGENCE（市場インテリジェンス）</h1>
                    <AccountSwitch />
                    <ProviderScopeNotice />
                    <MarketIntelligenceToolbar />
                    {isProp ? (
                        <section
                            aria-label="PROP market intelligence workspace"
                            className="mi-workspace mi-workspace--prop"
                            data-testid="prop-market-workspace"
                        >
                            <div className="mi-workspace__prop-primary">
                                <AutoMarketSelectionPanel />
                            </div>
                            <PropMarketAnalysisUnavailable />
                        </section>
                    ) : (
                        <MarketIntelligenceWorkspace
                            primaryLeft={<ReplayMarketView />}
                            primaryRight={<AutoMarketSelectionPanel />}
                            secondary={<AIIntelligenceWorkspace finalDecision={<DecisionRailwaySummary />} />}
                            investigation={
                                <ReplayInvestigationPanel>
                                    <ReplayController />
                                    <div className="mi-replay-workspace__analysis">
                                        <DecisionRailway showSummary={false} />
                                        <ReplayInspector />
                                    </div>
                                    <PositionTimeline />
                                    <ReplayTimeline />
                                </ReplayInvestigationPanel>
                            }
                        />
                    )}
                </main>
            </MarketIntelligenceProvider>
        </MarketIntelligenceErrorBoundary>
    );
}
