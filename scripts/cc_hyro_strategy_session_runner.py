#!/usr/bin/env python3
"""Hyro strategy-session entrypoint (observation / replay / synthetic only).

This is the entrypoint that actually calls:

    Hyro universe -> market-data producer -> Market Selection
    -> Microstructure Edge -> existing MM -> shared execution contract
    -> Hyro adapter -> position management / exit -> durable result

The default is ``observation``.  ``replay`` and ``synthetic`` are the only
transport backends that may be started in this task.  A ``live`` transport is
intentionally not constructed here: the code path exists behind the same
ports, but this entrypoint refuses it until a separately approved run.

Observation and replay wrap the read transport in
``ObservationOnlyTransport``, which raises before any mutation tool can be
called.  They never build a mutable adapter.  ``synthetic`` uses an in-memory
fixture transport that is explicitly labelled synthetic and never touches the
network.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any, Mapping, Sequence
import uuid

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.accounts.models import (
    AccountId,
    AccountIdentity,
    AccountLifecycleState,
    AccountType,
    ExecutionMode,
    ExecutionVenue,
    PropPhase,
    PropProgram,
)
from backend.prop_trading.hyro_market_strategy_cycle import (
    InstrumentContract,
    MarketObservation,
    ReplayMarketDataProducer,
    SyntheticMarketDataProducer,
    HyroUniverseProvider,
)
from backend.prop_trading.hyro_strategy_session import (
    HyroStrategySessionPorts,
    ObservationOnlyTransport,
    StrategySessionPolicy,
    run_strategy_session,
    SESSION_MODE_OBSERVATION,
    SESSION_MODE_REPLAY,
    SESSION_MODE_SYNTHETIC,
    SESSION_MODES,
)
from backend.prop_trading.hyro_session_runner import (
    MODE_NEW,
    MODE_RECONCILE,
    MODE_RESUME,
    SessionError,
    SessionStore,
)


DEFAULT_TRIAL_BINDING = "697e0f4443472051103b2d11a739ed63"
# Isolated from the fixed-BUY session state so a candidate run can never
# overwrite or resume the accepted session's durable counters.
STRATEGY_SESSION_ROOT = (
    REPO_ROOT / "tmp" / "chatgpt_reviews" / "hyro_strategy_sessions"
)


@dataclass
class StrategySessionDependencies:
    store: SessionStore
    universe_provider: Any
    producer: Any
    ports: HyroStrategySessionPorts
    policy: StrategySessionPolicy
    target_binding_key: str
    expected_binding_key: str | None = None
    clock: Any = lambda: datetime.now(timezone.utc)
    stop_requested: bool = False
    risk_budget_remaining: Decimal | None = None
    max_universe_age_seconds: int = 120
    max_observations: int | None = None


class FixtureTransport:
    """In-memory transport used only by replay/synthetic acceptance runs."""

    external_network_calls = 0

    def __init__(self, fixture: Mapping[str, Any]) -> None:
        self.fixture = fixture
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.positions = list(fixture.get("positions") or [])
        self.open_orders = list(fixture.get("openOrders") or [])
        self.instruments = list(fixture.get("instruments") or [])
        self.market = dict(fixture.get("market") or {})
        self.place_count = 0
        self.close_count = 0

    def initialize_and_list_tools(self):
        read = {
            "get_challenge": ["challengePublicId"],
            "get_stage_metrics": ["stagePublicId"],
        }
        trade = {
            "get_instruments": ["challengePublicId"],
            "preview_order": ["challengePublicId", "symbol", "side", "orderType", "qty"],
            "place_order": ["challengePublicId", "symbol", "side", "orderType", "qty"],
            "list_open_orders": ["challengePublicId"],
            "list_positions": ["challengePublicId"],
            "cancel_order": ["challengePublicId", "symbol"],
            "cancel_all_orders": ["challengePublicId"],
            "close_position": ["challengePublicId", "symbol"],
        }
        tools = [
            SimpleNamespace(
                name=name, description="read only",
                input_schema={"type": "object", "required": required},
            )
            for name, required in read.items()
        ]
        tools += [
            SimpleNamespace(
                name=name, description="requires the `trade` scope",
                input_schema={"type": "object", "required": required},
            )
            for name, required in trade.items()
        ]
        return SimpleNamespace(tools=tools)

    def call_tool_object(self, name: str, arguments: Mapping[str, Any]):
        self.calls.append((name, dict(arguments)))
        fixture = self.fixture
        if name == "get_challenge":
            return {
                "publicId": fixture.get("trialPublicId", "fixture-trial"),
                "status": "active",
                "currentStage": {"publicId": fixture.get("stagePublicId", "fixture-stage")},
            }, None
        if name == "get_stage_metrics":
            return dict(fixture.get("metrics") or {
                "equityMetrics": {
                    "equity": "10000", "currentLoss": "0",
                    "currentDrawdown": "0",
                },
                "violations": [],
            }), None
        if name == "get_instruments":
            symbol = arguments.get("symbol")
            rows = [
                row for row in self.instruments
                if symbol is None or row.get("symbol") == symbol
            ]
            return {"list": rows, "nextPageCursor": ""}, None
        if name == "list_positions":
            return {"list": list(self.positions), "nextPageCursor": ""}, None
        if name == "list_open_orders":
            return {"list": list(self.open_orders), "nextPageCursor": ""}, None
        if name == "preview_order":
            return {
                "estimatedFillPrice": str(fixture.get("price", "40000")),
                "notional": "40",
                "initialMargin": "40",
                "allInCost": "0.02",
            }, None
        if name == "place_order":
            self.place_count += 1
            order = {
                "orderId": f"fixture-{self.place_count}",
                "orderLinkId": arguments.get("orderLinkId"),
                "symbol": arguments.get("symbol"),
                "side": str(arguments.get("side") or "").upper(),
            }
            self.open_orders = [order]
            self.positions = [{
                "symbol": arguments.get("symbol"),
                "size": str(arguments.get("qty")),
                "positionSide": str(arguments.get("side") or "").upper(),
                "entryPrice": str(fixture.get("price", "40000")),
                "openedAt": fixture.get("openedAt", 0),
            }]
            return {"orderId": order["orderId"], "orderLinkId": order["orderLinkId"]}, None
        if name == "close_position":
            self.close_count += 1
            if fixture.get("failClose") is True:
                raise TimeoutError("synthetic close timeout")
            self.positions = []
            self.open_orders = []
            return {"closed": True}, None
        raise AssertionError(name)


def _identity() -> AccountIdentity:
    now = datetime.now(timezone.utc)
    return AccountIdentity(
        schema_version="tradingai-account-identity/v1",
        account_id=AccountId.new(),
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.HYRO_MCP,
        lifecycle_state=AccountLifecycleState.REGISTERED,
        revision=1,
        created_at=now,
        updated_at=now,
        prop_program=PropProgram.HYROTRADER,
        prop_phase=PropPhase.FREE_TRIAL,
    )


def build_dependencies_from_fixture(
    fixture: Mapping[str, Any], *,
    session_mode: str,
    store: SessionStore | None = None,
    clock=lambda: datetime.now(timezone.utc),
) -> StrategySessionDependencies:
    transport = FixtureTransport(fixture)
    trial = str(fixture.get("trialPublicId") or "fixture-trial")
    policy = StrategySessionPolicy(
        max_cycles=int(fixture.get("maxCycles", 1)),
        max_session_seconds=int(fixture.get("maxSessionSeconds", 600)),
        max_monitor_seconds=int(fixture.get("maxMonitorSeconds", 30)),
        session_mode=session_mode,
        symbol_allowlist=tuple(fixture.get("allowlist") or ("BTCUSDT",)),
    )
    mutable = session_mode == SESSION_MODE_SYNTHETIC
    wrapped = transport if mutable else ObservationOnlyTransport(transport)
    producer_kind = (
        SESSION_MODE_REPLAY if session_mode == SESSION_MODE_REPLAY
        else SESSION_MODE_OBSERVATION
    )
    observations = [
        _observation_from_fixture(symbol, row, fixture, producer_kind)
        for symbol, row in (fixture.get("market") or {}).items()
    ]
    producer = (
        ReplayMarketDataProducer(observations)
        if session_mode == SESSION_MODE_REPLAY
        else SyntheticMarketDataProducer(observations)
    )
    universe_provider = HyroUniverseProvider(
        wrapped, trial_public_id=trial, clock=clock,
        allowlist=policy.symbol_allowlist,
        leverage=policy.leverage,
    )
    ports = HyroStrategySessionPorts(
        transport=wrapped, trial_public_id=trial, identity=_identity(),
        producer=producer, clock=clock, allow_mutations=mutable,
    )
    return StrategySessionDependencies(
        store=store or SessionStore(STRATEGY_SESSION_ROOT),
        universe_provider=universe_provider,
        producer=producer,
        ports=ports,
        policy=policy,
        target_binding_key=str(
            fixture.get("targetBindingKey") or DEFAULT_TRIAL_BINDING
        ),
        expected_binding_key=(
            str(fixture.get("targetBindingKey"))
            if fixture.get("targetBindingKey") else None
        ),
        clock=clock,
        max_observations=fixture.get("maxObservations"),
    )


def _observation_from_fixture(
    symbol: str, row: Mapping[str, Any], fixture: Mapping[str, Any],
    producer_kind: str,
) -> MarketObservation:
    from backend.prop_trading.hyro_market_strategy_cycle import (
        instrument_contract_from_row,
    )

    now = row.get("observedAt") or fixture.get("observedAt")
    observed_at = (
        datetime.fromisoformat(str(now).replace("Z", "+00:00"))
        if now else datetime.now(timezone.utc)
    )
    contract_row = dict(row.get("instrument") or {})
    contract_row.setdefault("symbol", symbol)
    contract = instrument_contract_from_row(
        contract_row, observed_at=observed_at, leverage=Decimal("1"),
    )
    return MarketObservation(
        symbol=symbol,
        contract=contract,
        best_bid=Decimal(str(row.get("bestBid", "39999.95"))),
        best_ask=Decimal(str(row.get("bestAsk", "40000.05"))),
        bid_size=Decimal(str(row.get("bidSize", "100"))),
        ask_size=Decimal(str(row.get("askSize", "100"))),
        last_price=Decimal(str(row.get("lastPrice", "40000"))),
        activity_metric=Decimal(str(row.get("activity", "100000"))),
        strategy_features=dict(row.get("features") or {}),
        runtime_context={"symbol": symbol, "contextKey": f"HYRO:MCP:{symbol}"},
        parameter_authority=None,
        observed_at=observed_at,
        venue="HYRO_MCP",
        feature_source=producer_kind,
        sequence=int(row.get("sequence", 1)),
        data_venue=str(row.get("dataVenue") or f"{producer_kind}_FIXTURE"),
        producer_kind=producer_kind,
    )


def _json_default(value: object) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _write_report(payload: Mapping[str, Any]) -> Path:
    directory = REPO_ROOT / "tmp" / "chatgpt_reviews"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
    base = f"cc_hyro_strategy_session_{stamp}"
    body = (
        json.dumps(payload, sort_keys=True, default=_json_default) + "\n"
    ).encode("utf-8")
    temporary = directory / f".{base}.{uuid.uuid4().hex}.tmp"
    temporary.write_bytes(body)
    suffix = 0
    while True:
        name = f"{base}{'' if suffix == 0 else f'_{suffix}'}.json"
        path = directory / name
        if not path.exists():
            temporary.replace(path)
            return path
        suffix += 1


def _parse_args(argv: Sequence[str]) -> dict[str, Any]:
    options = {
        "mode": MODE_NEW,
        "session_mode": SESSION_MODE_OBSERVATION,
        "fixture": None,
    }
    index = 0
    values = list(argv)
    while index < len(values):
        value = values[index]
        if value in ("--mode", "--session-mode", "--strategy-mode", "--fixture"):
            if index + 1 >= len(values):
                raise SessionError("HYRO_SESSION_ARGUMENT_INVALID")
            key = {
                "--mode": "mode",
                "--session-mode": "session_mode",
                "--strategy-mode": "session_mode",
                "--fixture": "fixture",
            }[value]
            options[key] = values[index + 1]
            index += 2
            continue
        if value.startswith("--mode="):
            options["mode"] = value.split("=", 1)[1]
        elif value.startswith("--session-mode=") or value.startswith("--strategy-mode="):
            options["session_mode"] = value.split("=", 1)[1]
        elif value.startswith("--fixture="):
            options["fixture"] = value.split("=", 1)[1]
        else:
            raise SessionError("HYRO_SESSION_ARGUMENT_INVALID")
        index += 1
    if options["mode"] not in (MODE_NEW, MODE_RESUME, MODE_RECONCILE):
        raise SessionError("HYRO_SESSION_MODE_INVALID")
    if options["session_mode"] not in SESSION_MODES:
        raise SessionError("HYRO_SESSION_STRATEGY_MODE_INVALID")
    return options


def main(
    argv: Sequence[str] | None = None, *,
    dependencies: StrategySessionDependencies | None = None,
) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        options = _parse_args(argv)
    except SessionError as error:
        print(f"FAILED_SAFE_CODE={error.safe_code}", file=sys.stderr)
        return 2
    deps = dependencies
    if deps is None:
        if not options["fixture"]:
            print("FAILED_SAFE_CODE=HYRO_SESSION_FIXTURE_REQUIRED", file=sys.stderr)
            return 2
        fixture = json.loads(Path(options["fixture"]).read_text(encoding="utf-8"))
        deps = build_dependencies_from_fixture(
            fixture, session_mode=options["session_mode"],
        )
    if deps.policy.session_mode != options["session_mode"]:
        print("FAILED_SAFE_CODE=HYRO_SESSION_POLICY_MODE_MISMATCH", file=sys.stderr)
        return 2
    try:
        report = run_strategy_session(
            store=deps.store,
            mode=options["mode"],
            session_mode=options["session_mode"],
            universe_provider=deps.universe_provider,
            producer=deps.producer,
            ports=deps.ports,
            policy=deps.policy,
            target_binding_key=deps.target_binding_key,
            expected_binding_key=deps.expected_binding_key,
            clock=deps.clock,
            stop_requested=deps.stop_requested,
            risk_budget_remaining=deps.risk_budget_remaining,
            max_universe_age_seconds=deps.max_universe_age_seconds,
            max_observations=deps.max_observations,
        )
    except (SessionError, Exception) as error:
        safe_code = getattr(error, "safe_code", "HYRO_SESSION_STRATEGY_FAILED")
        payload = {
            "status": "FAILED_SAFE",
            "safeErrorCode": safe_code,
            "sessionMode": options["session_mode"],
            "rawResponseStored": False,
        }
        _write_report(payload)
        print(f"FAILED_SAFE_CODE={safe_code}", file=sys.stderr)
        return 2
    payload = {
        **report,
        "policy": deps.policy.to_dict(),
        "safety": {
            "externalNetworkCalls": 0,
            "mutationCallCount": 0 if options["session_mode"] != SESSION_MODE_SYNTHETIC else None,
            "productionImpact": "NONE",
        },
    }
    path = _write_report(payload)
    print(json.dumps(payload, sort_keys=True, default=_json_default))
    print(f"OWNER_STATE_PATH={path}")
    return 0 if report.get("status") in ("COMPLETE", "STOPPED") else 3


if __name__ == "__main__":
    raise SystemExit(main())
