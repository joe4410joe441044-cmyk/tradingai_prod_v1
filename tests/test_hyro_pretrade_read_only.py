from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from backend.prop_trading.hyro_bounded_trial_runner import BoundedTrialError, InstrumentGate, ReadSnapshot
from scripts import cc_hyro_pretrade_read_only as script
from scripts.cc_hyro_bounded_trial_runner import _parse_expiry
from scripts.cc_hyro_pretrade_read_only import safe_state


NOW = datetime.now(timezone.utc)
FUTURE = NOW + timedelta(days=1)
PAST = NOW - timedelta(days=1)


def snapshot(**overrides):
    data = {
        "challenge": {"status": "active", "stageType": "EVALUATION"},
        "stage": {"type": "EVALUATION"},
        "metrics": {"currentLoss": "0", "currentDrawdown": "0", "violationCount": 0},
        "positions": [],
        "openOrders": [],
        "instrument": {
            "symbol": "BTCUSDT", "qtyStep": "0.001", "minOrderQty": "0.001",
            "maxOrderQty": "2", "minNotional": "5",
        },
        "preview": {
            "referencePrice": "50000", "estimatedNotional": "50",
            "initialMargin": "50", "allInCost": "0.2",
        },
    }
    gate = InstrumentGate(
        Decimal("0.001"), Decimal("50000"), Decimal("50"), Decimal("50"), Decimal("0.2"),
    )
    values = {
        "stage_id": "stage-fixture",
        "loss": Decimal("0"),
        "instrument_gate": gate,
        "official_expiry": None,
        "identity_verified": True,
        "data": data,
        "blockers": {},
        "reasons": (),
    }
    values.update(overrides)
    return ReadSnapshot(**values)


def test_missing_expiry_still_returns_partial_result_and_blocks_orders():
    state = safe_state(snapshot())
    assert state["state"] == "PARTIAL"
    assert state["readStatus"] == "SUCCESS"
    assert state["target"]["expiry"] is None
    assert state["target"]["expiryStatus"] == "UNCONFIRMED"
    assert state["target"]["expirySource"] == "UNKNOWN"
    assert state["orderAuthority"] == "BLOCKED"
    assert "HYRO_TRIAL_EXPIRY_UNCONFIRMED" in state["blockers"]
    assert state["read"]["positions"] == []
    assert state["order"]["quantity"] == "0.001"


def test_operator_input_expiry_is_not_official_confirmation():
    state = safe_state(snapshot(), FUTURE)
    assert state["state"] == "PARTIAL"
    assert state["target"]["expiryStatus"] == "OPERATOR_INPUT"
    assert state["target"]["expirySource"] == "OPERATOR_INPUT"
    assert state["orderAuthority"] == "BLOCKED"
    assert "HYRO_TRIAL_EXPIRY_OPERATOR_INPUT_NOT_OFFICIAL" in state["blockers"]
    assert state["individualBlockers"]["expiry"] == "HYRO_TRIAL_EXPIRY_OPERATOR_INPUT_NOT_OFFICIAL"


def test_official_confirmed_expiry_allows_read_ready_but_orders_stay_blocked():
    state = safe_state(snapshot(official_expiry=FUTURE))
    assert state["state"] == "READY"
    assert state["target"]["expiryStatus"] == "CONFIRMED"
    assert state["target"]["expirySource"] == "OFFICIAL"
    assert state["orderAuthority"] == "BLOCKED"
    assert "HYRO_TRIAL_EXPIRY_UNCONFIRMED" not in state["blockers"]


def test_expired_expiry_is_blocked_even_with_complete_reads():
    state = safe_state(snapshot(official_expiry=PAST))
    assert state["state"] == "BLOCKED"
    assert state["target"]["expiryStatus"] == "EXPIRED"
    assert state["orderAuthority"] == "BLOCKED"
    assert "HYRO_TRIAL_EXPIRED" in state["blockers"]


def test_partial_read_keeps_acquired_items_and_does_not_fill_missing_values():
    data = {
        "challenge": {"status": "active", "stageType": "EVALUATION"},
        "stage": {"type": "EVALUATION"},
        "metrics": None,
        "positions": None,
        "openOrders": None,
        "instrument": None,
        "preview": None,
    }
    state = safe_state(snapshot(
        data=data,
        instrument_gate=None,
        identity_verified=True,
        blockers={"metrics": "HYRO_READ_METRICS_FAILED"},
        reasons=("HYRO_READ_METRICS_FAILED",),
    ))
    assert state["state"] == "PARTIAL"
    assert state["readStatus"] == "PARTIAL"
    assert state["read"]["metrics"] is None
    assert state["read"]["positions"] is None
    assert state["read"]["instrument"] is None
    assert state["order"]["quantity"] is None
    assert state["order"]["estimatedNotional"] is None


def test_read_diagnostics_keep_safe_code_stage_and_obtained_items():
    data = dict.fromkeys(
        ("challenge", "stage", "metrics", "positions", "openOrders", "instrument", "preview"),
    )
    data["challenge"] = {"status": "active", "stageType": "EVALUATION"}
    state = safe_state(snapshot(
        data=data,
        identity_verified=False,
        instrument_gate=None,
        blockers={"challenge": "HYRO_MCP_AUTH_REJECTED"},
        reasons=("HYRO_MCP_AUTH_REJECTED",),
    ))
    assert state["readDiagnostics"] == {
        "failureStage": "challenge",
        "failureCodes": {"challenge": "HYRO_MCP_AUTH_REJECTED"},
        "itemsObtained": ["challenge"],
        "inventoryVerified": True,
    }
    assert state["readDiagnostics"]["failureCodes"]["challenge"].startswith("HYRO_")


def test_read_diagnostics_flag_inventory_failure_first():
    data = dict.fromkeys(
        ("challenge", "stage", "metrics", "positions", "openOrders", "instrument", "preview"),
    )
    state = safe_state(snapshot(
        data=data,
        identity_verified=False,
        instrument_gate=None,
        blockers={"inventory": "HYRO_READ_INVENTORY_FAILED"},
        reasons=("HYRO_READ_INVENTORY_FAILED",),
    ))
    assert state["readDiagnostics"]["failureStage"] == "inventory"
    assert state["readDiagnostics"]["inventoryVerified"] is False
    assert state["readDiagnostics"]["itemsObtained"] == []


def test_failed_read_is_blocked_and_never_claims_ready():
    data = dict.fromkeys(
        ("challenge", "stage", "metrics", "positions", "openOrders", "instrument", "preview"),
    )
    state = safe_state(snapshot(
        data=data,
        identity_verified=False,
        instrument_gate=None,
        blockers={"challenge": "HYRO_READ_CHALLENGE_FAILED"},
        reasons=("HYRO_READ_CHALLENGE_FAILED",),
    ))
    assert state["state"] == "BLOCKED"
    assert state["readStatus"] == "FAILED"
    assert state["target"]["accountVerified"] is False
    assert state["target"]["stage"] == "UNKNOWN"
    assert state["orderAuthority"] == "BLOCKED"


def test_interrupt_handler_raises_keyboard_interrupt():
    with pytest.raises(KeyboardInterrupt):
        script._interrupted(2, None)


def test_main_interruption_does_not_write_owner_state(monkeypatch):
    monkeypatch.setattr(script.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(script.sys, "stderr", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(
        script.getpass, "getpass",
        lambda prompt="": "" if "expiry" in prompt else "fixture",
    )
    monkeypatch.setattr(script, "HyroMcpHttpTransport", lambda *args, **kwargs: object())

    class InterruptedCoordinator:
        def __init__(self, **_kwargs):
            pass

        def collect_read_only(self, **_kwargs):
            raise KeyboardInterrupt

    monkeypatch.setattr(script, "BoundedTrialCoordinator", InterruptedCoordinator)
    written = []
    monkeypatch.setattr(script, "write_state", lambda payload: written.append(payload))
    with pytest.raises(KeyboardInterrupt):
        script.main()
    assert written == []


def test_invalid_or_timezone_less_operator_expiry_is_rejected():
    with pytest.raises(BoundedTrialError, match="HYRO_TRIAL_EXPIRY_INPUT_INVALID"):
        _parse_expiry("not-a-timestamp")
    with pytest.raises(BoundedTrialError, match="HYRO_TRIAL_EXPIRY_TIMEZONE_REQUIRED"):
        _parse_expiry("2026-11-19T00:00:00")


def test_read_diagnostics_surface_safe_error_classification():
    data = dict.fromkeys(
        ("challenge", "stage", "metrics", "positions", "openOrders", "instrument", "preview"),
    )
    data["challenge"] = {"status": "active", "stageType": "EVALUATION"}
    data["stage"] = {"type": "EVALUATION"}
    data["metrics"] = {"currentLoss": "0", "currentDrawdown": "0", "violationCount": 0}
    state = safe_state(snapshot(
        data=data,
        instrument_gate=None,
        blockers={"positions": "HYRO_MCP_TOOL_REPORTED_ERROR"},
        reasons=("HYRO_MCP_TOOL_REPORTED_ERROR",),
        error_classifications={
            "positions": {
                "category": "AUTH_SCOPE",
                "confidence": "LOW",
                "evidence": ("MCP_TOOL_IS_ERROR", "MESSAGE_HINT"),
            },
        },
    ))
    assert state["readDiagnostics"]["errorClassifications"] == {
        "positions": {
            "category": "AUTH_SCOPE",
            "confidence": "LOW",
            "evidence": ("MCP_TOOL_IS_ERROR", "MESSAGE_HINT"),
        },
    }
    assert state["orderAuthority"] == "BLOCKED"


def test_order_projection_makes_quantity_basis_and_price_source_explicit():
    data = snapshot().data
    data["orderPlan"] = {
        "quantity": "0.001", "quantityBasis": "MIN_ORDER_QTY_STEP_ALIGNED",
        "quantityUnit": "BASE_ASSET", "referencePrice": "50000",
        "priceUnit": "QUOTE_PER_BASE_ASSET", "priceSource": "PREVIEW_ESTIMATED_FILL",
        "estimatedNotional": "50", "notionalUnit": "QUOTE_ASSET", "notionalCap": "100",
        "marketPriceMovementLimit": "CAP_NOT_GUARANTEED_MARKET_ORDER",
    }
    state = safe_state(snapshot(data=data))
    assert state["order"]["quantityBasis"] == "MIN_ORDER_QTY_STEP_ALIGNED"
    assert state["order"]["priceSource"] == "PREVIEW_ESTIMATED_FILL"
    assert "MARKET price movement not guaranteed" in state["order"]["notionalCap"]
    assert state["order"]["priceObservedAt"]
    assert state["read"]["orderPlan"]["quantityUnit"] == "BASE_ASSET"
    assert state["orderAuthority"] == "BLOCKED"


class _InnerTransport:
    def __init__(self):
        self.calls = []

    def initialize_and_list_tools(self):
        return None

    def call_tool_object(self, name, arguments):
        self.calls.append(name)
        return {"ok": True}, "X"


def test_read_only_transport_rejects_mutations_and_second_preview():
    transport = script._ReadOnlyTransport(_InnerTransport())
    transport.call_tool_object("get_instruments", {})
    transport.call_tool_object("preview_order", {"qty": "0.001"})
    with pytest.raises(BoundedTrialError, match="HYRO_PRETRADE_PREVIEW_LIMIT"):
        transport.call_tool_object("preview_order", {"qty": "0.001"})
    for forbidden in ("place_order", "cancel_order", "close_position", "set_trading_stop"):
        with pytest.raises(BoundedTrialError, match="HYRO_PRETRADE_MUTATION_BLOCKED"):
            transport.call_tool_object(forbidden, {})
