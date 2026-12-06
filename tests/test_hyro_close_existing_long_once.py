from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from scripts import cc_hyro_close_existing_long_once as script


NOW = datetime(2026, 11, 23, 9, 0, tzinfo=timezone.utc)
TRIAL = "trial-fixture"
STAGE = "stage-fixture"


def _previous(*, quantity="0.001", order_link_id=None, trusted=True):
    return {
        "path": "fixture-journal.json",
        "sha256": "fixture",
        "sha256Expected": "fixture",
        "sha256MatchesExpected": trusted,
        "trusted": trusted,
        "phase": "SEND_STARTED",
        "recordedAt": NOW - timedelta(minutes=10),
        "quantity": Decimal(quantity),
        "referencePrice": "61509.20",
        "targetKey": script.target_binding_key(TRIAL),
        "orderLinkId": order_link_id,
    }


def _long(size="0.001", *, side="Buy", symbol="BTCUSDT", position_idx=0):
    return {
        "symbol": symbol,
        "size": size,
        "side": side,
        "positionIdx": position_idx,
    }


class _FakeTransport:
    def __init__(
        self,
        *,
        positions=None,
        open_orders=None,
        close_effect="flat",
        close_required=None,
        positions_incomplete=False,
        orders_incomplete=False,
        advertise_write_tools=True,
    ):
        self.positions = list(positions or [])
        self.open_orders = list(open_orders or [])
        self.close_effect = close_effect
        self.close_required = close_required
        self.positions_incomplete = positions_incomplete
        self.orders_incomplete = orders_incomplete
        self.advertise_write_tools = advertise_write_tools
        self.calls = []
        self.close_calls = 0

    def initialize_and_list_tools(self):
        close_required = (
            self.close_required
            if self.close_required is not None
            else ["challengePublicId", "symbol"]
        )
        tools = [
            ("get_challenge", ["challengePublicId"]),
            ("get_stage_trades", ["stagePublicId"]),
            ("list_positions", ["challengePublicId"]),
            ("list_open_orders", ["challengePublicId"]),
            ("close_position", close_required),
        ]
        if self.advertise_write_tools:
            tools.extend([
                ("place_order", ["challengePublicId", "symbol", "side", "orderType", "qty"]),
                ("cancel_order", ["challengePublicId", "symbol"]),
                ("preview_order", ["challengePublicId", "symbol"]),
                ("set_leverage", ["challengePublicId", "symbol"]),
            ])
        return SimpleNamespace(tools=[
            SimpleNamespace(
                name=name,
                description="read only",
                input_schema={"type": "object", "required": required},
            )
            for name, required in tools
        ])

    def call_tool_object(self, name, arguments):
        if name not in script.ALLOWED_TOOLS:
            raise PermissionError("MCP_TOOL_NOT_IN_ALLOWLIST")
        self.calls.append((name, dict(arguments)))
        if name == "get_challenge":
            return {
                "publicId": TRIAL,
                "status": "active",
                "currentStage": {"publicId": STAGE, "type": "evaluation"},
            }, "X"
        if name == "get_stage_trades":
            return {
                "data": [], "page": 1, "pageSize": 100,
                "total": 0, "totalPages": 1,
            }, "X"
        if name == "list_positions":
            if self.positions_incomplete:
                raise RuntimeError("read failed")
            return {"list": list(self.positions), "nextPageCursor": ""}, "X"
        if name == "list_open_orders":
            if self.orders_incomplete:
                raise RuntimeError("read failed")
            return {"list": list(self.open_orders), "nextPageCursor": ""}, "X"
        if name == "close_position":
            self.close_calls += 1
            if self.close_effect == "timeout":
                raise TimeoutError("provider timeout")
            if self.close_effect == "timeout_flat":
                self.positions = []
                raise TimeoutError("provider timeout")
            if self.close_effect == "error":
                raise RuntimeError("provider error")
            if self.close_effect == "flat":
                self.positions = []
            elif self.close_effect == "partial":
                self.positions = [dict(self.positions[0], size="0.0005")]
            return {}, "X"
        raise AssertionError(f"unexpected tool {name}")


def _execute(transport, previous=None, journal_path=None, **kwargs):
    journal = script.CloseAttemptJournal(journal_path)
    return script.execute(
        transport,
        TRIAL,
        previous if previous is not None else _previous(),
        NOW,
        journal,
        confirmation_attempts=1,
        confirmation_sleeper=lambda _seconds: None,
        **kwargs,
    )


@pytest.fixture(autouse=True)
def _fixture_binding(monkeypatch):
    monkeypatch.setattr(script, "EXPECTED_TARGET_KEY", script.target_binding_key(TRIAL))


def test_allowlist_contains_only_close_as_mutation():
    assert script.CLOSE_TOOL in script.ALLOWED_TOOLS
    assert set(script.ALLOWED_TOOLS) & set(script.MUTATION_TOOLS) == {script.CLOSE_TOOL}
    assert "place_order" not in script.ALLOWED_TOOLS
    assert "cancel_order" not in script.ALLOWED_TOOLS
    assert "preview_order" not in script.ALLOWED_TOOLS
    assert "set_leverage" not in script.ALLOWED_TOOLS


def test_already_flat_does_not_close():
    transport = _FakeTransport()
    state = _execute(transport, journal_path=None)
    assert state["result"]["status"] == "ALREADY_FLAT_NO_CLOSE"
    assert state["result"]["flat"] is True
    assert state["closeCalls"] == 0
    assert transport.close_calls == 0
    assert state["mutationCalls"] == 0


def test_single_confirmed_long_closes_once_and_confirms_flat(tmp_path):
    journal_path = tmp_path / "close.json"
    transport = _FakeTransport(positions=[_long()], close_effect="flat")
    state = _execute(transport, journal_path=journal_path)
    assert state["result"]["status"] == "FLAT_CONFIRMED_AFTER_CLOSE"
    assert state["result"]["flat"] is True
    assert state["result"]["openOrderCount"] == 0
    assert state["closeCalls"] == 1
    assert state["mutationCalls"] == 1
    assert transport.close_calls == 1
    assert journal_path.exists()


def test_flat_with_residual_order_is_reported_after_close(tmp_path):
    residual = [{"symbol": "BTCUSDT", "side": "Sell", "qty": "0.001"}]
    journal_path = tmp_path / "close.json"
    transport = _FakeTransport(
        positions=[_long()], open_orders=residual, close_effect="flat",
    )
    state = _execute(transport, journal_path=journal_path)
    assert state["result"]["status"] == "FLAT_CONFIRMED_WITH_RESIDUAL_ORDERS"
    assert state["result"]["openOrderCount"] == 1
    assert state["postClose"]["openOrders"]
    assert transport.close_calls == 1


def test_quantity_mismatch_blocks_close(tmp_path):
    transport = _FakeTransport(positions=[_long("0.002")])
    with pytest.raises(script._CloseFailure) as error:
        _execute(transport, journal_path=tmp_path / "close.json")
    assert error.value.safe_code == "HYRO_CLOSE_QUANTITY_MISMATCH"
    assert transport.close_calls == 0


def test_multiple_exposures_block_close(tmp_path):
    positions = [_long(), _long(symbol="ETHUSDT", side="Sell")]
    transport = _FakeTransport(positions=positions)
    with pytest.raises(script._CloseFailure) as error:
        _execute(transport, journal_path=tmp_path / "close.json")
    assert error.value.safe_code == "HYRO_CLOSE_MULTIPLE_EXPOSURES"
    assert transport.close_calls == 0


def test_wrong_side_blocks_close(tmp_path):
    transport = _FakeTransport(positions=[_long(side="Sell")])
    with pytest.raises(script._CloseFailure) as error:
        _execute(transport, journal_path=tmp_path / "close.json")
    assert error.value.safe_code == "HYRO_CLOSE_SIDE_NOT_LONG"
    assert transport.close_calls == 0


def test_unconfirmed_position_idx_blocks_close(tmp_path):
    transport = _FakeTransport(positions=[_long(position_idx=None)])
    with pytest.raises(script._CloseFailure) as error:
        _execute(transport, journal_path=tmp_path / "close.json")
    assert error.value.safe_code == "HYRO_CLOSE_POSITION_IDX_UNCONFIRMED"
    assert transport.close_calls == 0


def test_existing_reduce_only_order_blocks_second_close(tmp_path):
    transport = _FakeTransport(
        positions=[_long()],
        open_orders=[{
            "symbol": "BTCUSDT", "side": "Sell", "qty": "0.001",
            "reduceOnly": True,
        }],
    )
    with pytest.raises(script._CloseFailure) as error:
        _execute(transport, journal_path=tmp_path / "close.json")
    assert error.value.safe_code == "HYRO_CLOSE_ALREADY_WORKING"
    assert transport.close_calls == 0


def test_timeout_does_not_resend_across_runs(tmp_path):
    journal_path = tmp_path / "close.json"
    transport = _FakeTransport(positions=[_long()], close_effect="timeout")
    first = _execute(transport, journal_path=journal_path)
    assert first["result"]["status"] == "CLOSE_RESULT_NOT_FLAT_NO_RETRY"
    assert first["result"]["flat"] is False
    assert transport.close_calls == 1
    assert journal_path.exists()

    second = _execute(transport, journal_path=journal_path)
    assert second["result"]["status"] == "NO_RETRY_PREVIOUS_CLOSE_RECORDED_POSITION_OPEN"
    assert second["result"]["noResend"] is True
    assert second["closeCalls"] == 0
    assert transport.close_calls == 1


def test_timeout_with_flat_result_confirms_flat(tmp_path):
    transport = _FakeTransport(positions=[_long()], close_effect="timeout_flat")
    state = _execute(transport, journal_path=tmp_path / "close.json")
    assert state["result"]["status"] == "FLAT_CONFIRMED_AFTER_CLOSE_UNKNOWN_RESPONSE"
    assert state["result"]["flat"] is True
    assert transport.close_calls == 1


def test_partial_close_is_not_resent(tmp_path):
    journal_path = tmp_path / "close.json"
    transport = _FakeTransport(positions=[_long()], close_effect="partial")
    first = _execute(transport, journal_path=journal_path)
    assert first["result"]["status"] == "CLOSE_RESULT_NOT_FLAT_NO_RETRY"
    assert transport.close_calls == 1
    second = _execute(transport, journal_path=journal_path)
    assert second["result"]["status"] == "NO_RETRY_PREVIOUS_CLOSE_RECORDED_POSITION_OPEN"
    assert transport.close_calls == 1


def test_incomplete_positions_block_close(tmp_path):
    transport = _FakeTransport(positions=[_long()], positions_incomplete=True)
    with pytest.raises(script._CloseFailure) as error:
        _execute(transport, journal_path=tmp_path / "close.json")
    assert error.value.safe_code == "HYRO_CLOSE_POSITIONS_INCOMPLETE"
    assert transport.close_calls == 0


def test_incomplete_open_orders_block_close(tmp_path):
    transport = _FakeTransport(positions=[_long()], orders_incomplete=True)
    with pytest.raises(script._CloseFailure) as error:
        _execute(transport, journal_path=tmp_path / "close.json")
    assert error.value.safe_code == "HYRO_CLOSE_OPEN_ORDERS_INCOMPLETE"
    assert transport.close_calls == 0


def test_close_contract_mismatch_blocks_close(tmp_path):
    transport = _FakeTransport(
        positions=[_long()],
        close_required=["challengePublicId", "symbol", "qty"],
    )
    with pytest.raises(script._CloseFailure) as error:
        _execute(transport, journal_path=tmp_path / "close.json")
    assert error.value.safe_code == "HYRO_CLOSE_CONTRACT_MISMATCH"
    assert transport.close_calls == 0


def test_advertised_forbidden_tools_are_never_called(tmp_path):
    transport = _FakeTransport(positions=[_long()], close_effect="flat")
    _execute(transport, journal_path=tmp_path / "close.json")
    called = {name for name, _arguments in transport.calls}
    assert "place_order" not in called
    assert "cancel_order" not in called
    assert "preview_order" not in called
    assert "set_leverage" not in called
    assert called <= set(script.ALLOWED_TOOLS)


def test_preexisting_journal_blocks_resend_even_when_flat(tmp_path):
    journal_path = tmp_path / "close.json"
    journal_path.write_text('{"phase": "CLOSE_STARTED"}\n', encoding="utf-8")
    transport = _FakeTransport(positions=[])
    state = _execute(transport, journal_path=journal_path)
    assert state["result"]["status"] == "NO_RETRY_PREVIOUS_CLOSE_RECORDED_FLAT"
    assert state["closeCalls"] == 0
    assert transport.close_calls == 0


def test_untrusted_previous_journal_does_not_authorize_quantity(tmp_path):
    transport = _FakeTransport(positions=[_long("0.002")], close_effect="flat")
    state = _execute(
        transport,
        previous=_previous(quantity="0.001", trusted=False),
        journal_path=tmp_path / "close.json",
    )
    assert state["result"]["status"] == "FLAT_CONFIRMED_AFTER_CLOSE"
    assert state["preClose"]["quantity"] == "0.002"
    assert transport.close_calls == 1


def test_recorded_previous_order_link_id_open_blocks_close(tmp_path):
    transport = _FakeTransport(
        positions=[_long()],
        open_orders=[{
            "symbol": "BTCUSDT", "side": "Buy", "qty": "0.001",
            "orderLinkId": "recorded-client-id",
        }],
    )
    with pytest.raises(script._CloseFailure) as error:
        _execute(
            transport,
            previous=_previous(order_link_id="recorded-client-id"),
            journal_path=tmp_path / "close.json",
        )
    assert error.value.safe_code == "HYRO_CLOSE_PREVIOUS_ORDER_STILL_OPEN"
    assert transport.close_calls == 0


def test_string_reduce_only_flag_blocks_close(tmp_path):
    transport = _FakeTransport(
        positions=[_long()],
        open_orders=[{
            "symbol": "BTCUSDT", "side": "Sell", "qty": "0.001",
            "reduceOnly": "true",
        }],
    )
    with pytest.raises(script._CloseFailure) as error:
        _execute(transport, journal_path=tmp_path / "close.json")
    assert error.value.safe_code == "HYRO_CLOSE_ALREADY_WORKING"
    assert transport.close_calls == 0
