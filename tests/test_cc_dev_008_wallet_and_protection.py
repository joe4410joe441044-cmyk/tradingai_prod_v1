"""Targeted CC-DEV-008 tests: wallet observation + protection request builder.

All tests use synthetic fixtures and Fake transports; no network, no external
credential, no real provider.  Fake-transport success is deliberately kept
separate from real provider success.
"""

from datetime import datetime, timezone
from decimal import Decimal
import json

import pytest

from backend.execution.hyro_mcp_http_transport import (
    HyroMcpDiscoveryResult,
    HyroMcpToolDescriptor,
)
from backend.prop_trading.hyro_trial_read_service import (
    TOKEN_ENV,
    HyroTrialReadConfig,
    HyroTrialReadError,
)
from backend.prop_trading.hyro_wallet_read_service import (
    WALLET_TOOL,
    HyroWalletReadService,
    HyroWalletSnapshot,
    parse_wallet_snapshot,
    wallet_to_official_account_detail,
)


TRIAL = "trial-secret-value"
TOKEN = "token-secret-value"
NOW = datetime(2026, 12, 6, 14, 30, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# set_trading_stop request builder / validator
# ---------------------------------------------------------------------------









# ---------------------------------------------------------------------------
# wallet snapshot parser
# ---------------------------------------------------------------------------

def test_wallet_parser_distinguishes_balance_equity_and_margins():
    payload = {
        "list": [
            {
                "totalWalletBalance": "25000.00",
                "totalEquity": "25125.50",
                "totalAvailableBalance": "24500.00",
                "totalMarginBalance": "24800.00",
                "totalInitialMargin": "200.00",
                "totalPerpUPL": "125.50",
                "coin": [
                    {
                        "coin": "USDT",
                        "equity": "25125.50",
                        "walletBalance": "25000.00",
                        "unrealisedPnl": "125.50",
                    }
                ],
            }
        ],
        "nextPageCursor": "",
    }
    snapshot = parse_wallet_snapshot(payload, observed_at=NOW)
    assert snapshot.balance == Decimal("25000.00")
    assert snapshot.equity == Decimal("25125.50")
    assert snapshot.balance != snapshot.equity
    # available balance and available margin are distinct concepts.  The observed
    # schema has available_balance but no free-margin field, so available_margin
    # stays None and is never equated with available_balance or margin_balance.
    assert snapshot.available_balance == Decimal("24500.00")
    assert snapshot.available_margin is None
    assert snapshot.margin_balance == Decimal("24800.00")
    assert snapshot.available_balance != snapshot.margin_balance
    assert snapshot.used_margin == Decimal("200.00")
    assert snapshot.unrealized_pnl == Decimal("125.50")
    assert snapshot.currency == "USDT"
    assert snapshot.unknown_field_count == 0
    authority = snapshot.authority()
    assert authority["balance"] == "VERIFIED"
    assert authority["availableBalance"] == "VERIFIED"
    assert authority["availableMargin"] == "UNAVAILABLE"


def test_wallet_parser_never_zero_fills_missing_fields():
    snapshot = parse_wallet_snapshot({"totalWalletBalance": "100"}, observed_at=NOW)
    assert snapshot.balance is not None
    assert snapshot.equity is None
    assert snapshot.available_margin is None
    assert snapshot.available_balance is None
    assert snapshot.authority()["equity"] == "UNAVAILABLE"
    assert snapshot.authority()["availableMargin"] == "UNAVAILABLE"
    assert snapshot.unknown_field_count == 0


def test_wallet_parser_counts_unknown_fields_and_rejects_non_object():
    snapshot = parse_wallet_snapshot(
        {"totalWalletBalance": "100", "mysteryKey": "secret", "wallet": {"hidden": 1}},
        observed_at=NOW,
    )
    assert snapshot.unknown_field_count == 2

    with pytest.raises(HyroTrialReadError):
        parse_wallet_snapshot(["not", "an", "object"], observed_at=NOW)


def test_wallet_to_official_account_detail_keeps_margin_and_flags_missing():
    with_margin = HyroWalletSnapshot(
        balance=Decimal("25000"),
        available_margin=Decimal("24800"),
        currency="USDT",
        observed_at=NOW,
    )
    detail = wallet_to_official_account_detail(with_margin)
    assert detail.available_margin == Decimal("24800")
    assert detail.freshness == "FRESH"
    assert detail.reason_codes == ()

    missing = wallet_to_official_account_detail(
        HyroWalletSnapshot(observed_at=NOW),
    )
    assert missing.available_margin is None
    assert missing.freshness == "UNKNOWN"
    assert "AVAILABLE_MARGIN_UNKNOWN" in missing.reason_codes


# ---------------------------------------------------------------------------
# wallet read service (Fake transport)
# ---------------------------------------------------------------------------

def _tool(name, required):
    return HyroMcpToolDescriptor(
        name, "Read-only wallet data.",
        {"type": "object", "required": required}, None,
    )


def _discovery(include_wallet=True):
    tools = [_tool("get_challenge", ["challengePublicId"])]
    if include_wallet:
        tools.append(_tool(WALLET_TOOL, ["challengePublicId"]))
    return HyroMcpDiscoveryResult("2025-11-25", "fixture", "1", tuple(tools))


class WalletFakeTransport:
    def __init__(self, *, mismatch=False, wallet_payload=None):
        self.mismatch = mismatch
        self.wallet_payload = wallet_payload or {
            "list": [
                {
                    "totalWalletBalance": "25000.00",
                    "totalEquity": "25125.50",
                    "totalAvailableBalance": "24500.00",
                    "totalMarginBalance": "24800.00",
                    "totalInitialMargin": "200.00",
                    "coin": [{"coin": "USDT"}],
                }
            ],
            "nextPageCursor": "",
        }
        self.calls = []

    def initialize_and_list_tools(self):
        return _discovery(include_wallet=True)

    def call_tool_object(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        if name == "get_challenge":
            return {
                "publicId": "other" if self.mismatch else TRIAL,
                "status": "active",
                "currentStage": {"publicId": "stage-x", "type": "evaluation"},
            }, "CONTENT_TEXT_JSON_OBJECT"
        if name == WALLET_TOOL:
            return self.wallet_payload, "CONTENT_TEXT_JSON_OBJECT"
        raise AssertionError(f"unexpected tool {name}")


def _config(**changes):
    values = {"enabled": True, "token_reference": TOKEN_ENV, "trial_public_id": TRIAL}
    values.update(changes)
    return HyroTrialReadConfig(**values)


def _service(transport):
    return HyroWalletReadService(
        config=_config(),
        transport_factory=lambda _c: transport,
        clock=lambda: NOW,
    )


def test_wallet_service_reads_and_returns_safe_projection():
    transport = WalletFakeTransport()
    result = _service(transport).refresh()
    assert [name for name, _ in transport.calls] == ["get_challenge", WALLET_TOOL]
    assert transport.calls[1][1] == {"challengePublicId": TRIAL}
    assert result["identityVerified"] is True
    assert result["challengeStatus"] == "ACTIVE"
    assert result["balance"] == "25000.00"
    assert result["equity"] == "25125.50"
    assert result["availableBalance"] == "24500.00"
    assert result["availableMargin"] is None
    assert result["authority"]["balance"] == "VERIFIED"
    assert result["authority"]["availableBalance"] == "VERIFIED"
    assert result["authority"]["availableMargin"] == "UNAVAILABLE"
    assert result["balanceVsEquityDistinct"] is True
    assert result["availableBalanceVsMarginDistinct"] is True
    rendered = json.dumps(result)
    assert TRIAL not in rendered
    assert TOKEN not in rendered
    assert "publicId" not in rendered


def test_wallet_service_fails_closed_on_binding_and_contract():
    with pytest.raises(HyroTrialReadError) as mismatch:
        _service(WalletFakeTransport(mismatch=True)).refresh()
    assert mismatch.value.safe_code == "HYRO_WALLET_CHALLENGE_ID_MISMATCH"


class MissingWalletToolTransport(WalletFakeTransport):
    def initialize_and_list_tools(self):
        return _discovery(include_wallet=False)


class WrongContractTransport(WalletFakeTransport):
    def initialize_and_list_tools(self):
        return HyroMcpDiscoveryResult(
            "2025-11-25", "fixture", "1",
            (
                _tool("get_challenge", ["challengePublicId"]),
                _tool(WALLET_TOOL, ["challengePublicId", "symbol"]),
            ),
        )


def test_wallet_service_tool_not_advertised_and_contract_mismatch():
    with pytest.raises(HyroTrialReadError) as missing:
        _service(MissingWalletToolTransport()).refresh()
    assert missing.value.safe_code == "HYRO_WALLET_TOOL_NOT_ADVERTISED"

    with pytest.raises(HyroTrialReadError) as contract:
        _service(WrongContractTransport()).refresh()
    assert contract.value.safe_code == "HYRO_WALLET_TOOL_CONTRACT_MISMATCH"


def test_wallet_service_disabled_never_constructs_transport():
    constructed = []

    def factory(_config):
        constructed.append(_config)
        return WalletFakeTransport()

    subject = HyroWalletReadService(
        config=_config(enabled=False), transport_factory=factory,
    )
    with pytest.raises(HyroTrialReadError) as err:
        subject.refresh()
    assert err.value.status_code == 404
    assert constructed == []
