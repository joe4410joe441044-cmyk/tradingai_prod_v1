"""Server-only Hyro wallet balance read boundary (CC-DEV-008 C3/C4).

``get_wallet_balance`` was confirmed by CC-DEV-007 discovery to require only
``challengePublicId``.  CC-DEV-008 value-free structure probing established the
response shape (Bybit-V5-UTA-style, same container contract as the trade reads)::

    {"list": [ { account-level fields, "coin": [ { per-asset fields } ] } ],
     "nextPageCursor": "<string>"}

Financial concepts are parsed strictly from the observed field names and never
equated or invented:

* ``balance`` (``totalWalletBalance``) is not ``equity`` (``totalEquity``),
* ``available_balance`` (``totalAvailableBalance``) is not ``available_margin``
  (no explicit free-margin field exists in the observed schema, so
  ``available_margin`` stays ``None`` and MM entry remains locked),
* ``used_margin`` (``totalInitialMargin``) and ``margin_balance``
  (``totalMarginBalance``) are kept distinct.

Each parsed value carries an authority state (VERIFIED / UNAVAILABLE).  The
projection returned to callers never contains a credential or raw identifier.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import os
from threading import Lock
from typing import Any, Callable, Mapping, Protocol

from backend.execution.hyro_mcp_http_transport import (
    HYRO_OFFICIAL_MCP_ENDPOINT,
    HyroMcpHttpConfig,
    HyroMcpHttpError,
    HyroMcpHttpTransport,
)
from backend.execution.hyro_read_payload import rows as _payload_rows
from backend.prop_trading.hyro_provider_runtime import OfficialAccountDetail
from backend.prop_trading.hyro_trial_read_service import (
    EnvironmentHyroCredentialResolver,
    HyroTrialReadConfig,
    HyroTrialReadError,
)

WALLET_TOOL = "get_wallet_balance"
WALLET_TOOLS = ("get_challenge", WALLET_TOOL)

# Observed account-level field names (CC-DEV-008 structure probe).
_BALANCE_KEYS = ("totalWalletBalance", "total_wallet_balance", "walletBalance", "wallet_balance", "balance")
_EQUITY_KEYS = ("totalEquity", "total_equity", "equity")
_AVAILABLE_BALANCE_KEYS = (
    "totalAvailableBalance", "total_available_balance",
    "availableBalance", "available_balance",
)
_MARGIN_BALANCE_KEYS = ("totalMarginBalance", "total_margin_balance", "marginBalance")
_USED_MARGIN_KEYS = (
    "totalInitialMargin", "total_initial_margin", "totalMaintenanceMargin",
    "total_maintenance_margin", "initialMargin",
)
_UNREALIZED_PNL_KEYS = (
    "totalPerpUPL", "total_perp_upl", "unrealisedPnl", "unrealised_pnl",
    "unrealizedPnl", "unrealized_pnl",
)
_REALIZED_PNL_KEYS = ("realizedPnl", "realized_pnl", "realisedPnl")
_CURRENCY_KEYS = ("coin", "currency", "accountCurrency", "asset")
_CONTRACT_VERSION_KEYS = ("contractVersion", "contract_version", "ruleVersion")

# Container / meta keys that wrap the account row and the per-asset rows.
_ACCOUNT_CONTAINER_KEYS = ("wallet", "account", "margin", "balance")
_COIN_ARRAY_KEYS = ("coin", "coins", "assets")
_META_KEYS = ("list", "data", "rows", "items", "result", "results", "records",
              "entries", "nextPageCursor", "next_page_cursor")
# Observed-but-unmapped fields (rates / funding / per-order IM). Recognised so
# they are not reported as unknown, but deliberately not mapped to a financial
# authority field.
_OBSERVED_OTHER_KEYS = (
    "accountType", "account_type", "accountIMRate", "account_im_rate",
    "accountMMRate", "account_mm_rate", "totalOrderIM", "total_order_im",
    "totalPositionIM", "total_position_im", "totalPositionMM", "total_position_mm",
    "fundingRate", "funding_rate", "nextFundingTime", "next_funding_time",
)

_ALL_FIELD_KEYS = frozenset(
    _BALANCE_KEYS + _EQUITY_KEYS + _AVAILABLE_BALANCE_KEYS + _MARGIN_BALANCE_KEYS
    + _USED_MARGIN_KEYS + _UNREALIZED_PNL_KEYS + _REALIZED_PNL_KEYS
    + _CURRENCY_KEYS + _CONTRACT_VERSION_KEYS
    + _ACCOUNT_CONTAINER_KEYS + _COIN_ARRAY_KEYS + _META_KEYS + _OBSERVED_OTHER_KEYS
)


class ToolTransport(Protocol):
    def initialize_and_list_tools(self): ...
    def call_tool_object(self, name: str, arguments: Mapping[str, Any]): ...


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _text(value: object) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    return None


@dataclass(frozen=True)
class HyroWalletSnapshot:
    """Strictly parsed wallet facts with per-field authority.

    Each financial field is ``Decimal | None``; ``None`` means the field was not
    confirmed by the observed payload (never zero).  ``available_margin`` has no
    confirmed source field in the observed schema and therefore stays ``None``.
    """

    balance: Decimal | None = None
    equity: Decimal | None = None
    available_balance: Decimal | None = None
    available_margin: Decimal | None = None
    margin_balance: Decimal | None = None
    used_margin: Decimal | None = None
    unrealized_pnl: Decimal | None = None
    realized_pnl: Decimal | None = None
    currency: str | None = None
    contract_version: str | None = None
    observed_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    unknown_field_count: int = 0

    def authority(self) -> dict[str, str]:
        def state(value: object) -> str:
            return "VERIFIED" if value is not None else "UNAVAILABLE"
        return {
            "balance": state(self.balance),
            "equity": state(self.equity),
            "availableBalance": state(self.available_balance),
            "availableMargin": state(self.available_margin),
            "marginBalance": state(self.margin_balance),
            "usedMargin": state(self.used_margin),
            "unrealizedPnl": state(self.unrealized_pnl),
            "realizedPnl": state(self.realized_pnl),
            "currency": state(self.currency),
            "contractVersion": state(self.contract_version),
        }

    def to_safe_dict(self) -> dict[str, Any]:
        """Projection with no credential and no raw identifier."""

        def enc(value: object) -> object:
            if isinstance(value, Decimal):
                return format(value, "f")
            if isinstance(value, datetime):
                return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
            return value

        return {
            "source": "HYRO_OFFICIAL_MCP_WALLET_READ_ONLY",
            "observedAt": enc(self.observed_at),
            "currency": self.currency,
            "contractVersion": self.contract_version,
            "balance": enc(self.balance),
            "equity": enc(self.equity),
            "availableBalance": enc(self.available_balance),
            "availableMargin": enc(self.available_margin),
            "marginBalance": enc(self.margin_balance),
            "usedMargin": enc(self.used_margin),
            "unrealizedPnl": enc(self.unrealized_pnl),
            "realizedPnl": enc(self.realized_pnl),
            "authority": self.authority(),
            "unknownFieldCount": self.unknown_field_count,
            "balanceVsEquityDistinct": True,
            "availableBalanceVsMarginDistinct": True,
        }


def _first_in(payload: Mapping[str, Any], keys: tuple[str, ...]) -> Decimal | None:
    for name in keys:
        value = _decimal(payload.get(name))
        if value is not None:
            return value
    return None


def _first_text_in(payload: Mapping[str, Any], keys: tuple[str, ...]) -> str | None:
    for name in keys:
        value = _text(payload.get(name))
        if value is not None:
            return value
    return None


def parse_wallet_snapshot(
    payload: object,
    *,
    observed_at: datetime | None = None,
) -> HyroWalletSnapshot:
    """Strictly parse a ``get_wallet_balance`` result object.

    The account row is read from the observed ``list`` container (first row) and
    one level of nested account containers (with the top-level object as a final
    fallback); the per-asset row is read from the ``coin`` array (first item).
    Only allowlisted field names are adopted; unknown keys are counted, never
    interpreted, and never zero-filled.
    """

    if not isinstance(payload, Mapping):
        raise HyroTrialReadError("HYRO_WALLET_PAYLOAD_NOT_OBJECT")
    at = observed_at.astimezone(timezone.utc) if observed_at is not None else datetime.now(timezone.utc)

    account_rows: list[Mapping[str, Any]] = []
    list_rows = _payload_rows(payload)
    if list_rows is not None:
        account_rows.extend(list_rows)
    else:
        account_rows.append(payload)
    for container_name in _ACCOUNT_CONTAINER_KEYS:
        container = payload.get(container_name)
        if isinstance(container, Mapping):
            account_rows.append(container)

    def account_field(keys: tuple[str, ...]) -> Decimal | None:
        for row in account_rows:
            value = _first_in(row, keys)
            if value is not None:
                return value
        return None

    def account_text(keys: tuple[str, ...]) -> str | None:
        for row in account_rows:
            value = _first_text_in(row, keys)
            if value is not None:
                return value
        return None

    coin_rows: list[Mapping[str, Any]] = []
    for row in account_rows:
        for key in _COIN_ARRAY_KEYS:
            value = row.get(key)
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, Mapping):
                        coin_rows.append(item)
                break
        if coin_rows:
            break

    def coin_field(keys: tuple[str, ...]) -> Decimal | None:
        for row in coin_rows:
            value = _first_in(row, keys)
            if value is not None:
                return value
        return None

    def coin_text(keys: tuple[str, ...]) -> str | None:
        for row in coin_rows:
            value = _first_text_in(row, keys)
            if value is not None:
                return value
        return None

    def _unknown_count() -> int:
        total = 0
        seen: set[int] = set()
        for row in [payload, *account_rows, *coin_rows]:
            if id(row) in seen:
                continue
            seen.add(id(row))
            total += sum(1 for key in row if key not in _ALL_FIELD_KEYS)
        return total

    currency = account_text(_CURRENCY_KEYS) or coin_text(_CURRENCY_KEYS)
    return HyroWalletSnapshot(
        balance=account_field(_BALANCE_KEYS) or coin_field(_BALANCE_KEYS),
        equity=account_field(_EQUITY_KEYS) or coin_field(_EQUITY_KEYS),
        available_balance=account_field(_AVAILABLE_BALANCE_KEYS),
        # No explicit free-margin field is observed; available_margin is NOT
        # equated with available_balance or margin_balance.
        available_margin=None,
        margin_balance=account_field(_MARGIN_BALANCE_KEYS),
        used_margin=account_field(_USED_MARGIN_KEYS),
        unrealized_pnl=account_field(_UNREALIZED_PNL_KEYS) or coin_field(_UNREALIZED_PNL_KEYS),
        realized_pnl=account_field(_REALIZED_PNL_KEYS),
        currency=(currency.upper() if isinstance(currency, str) and currency else None),
        contract_version=account_text(_CONTRACT_VERSION_KEYS),
        observed_at=at,
        unknown_field_count=_unknown_count(),
    )


def wallet_to_official_account_detail(
    snapshot: HyroWalletSnapshot,
) -> OfficialAccountDetail:
    """Map a strictly parsed wallet snapshot to the MM runtime account detail.

    Only ``available_margin`` is fed to the MM contract; since the observed
    wallet schema exposes no explicit free-margin field, it stays ``None`` and
    MM entry remains locked (never zero-filled, never derived from balance or
    equity).
    """

    reason_codes: list[str] = []
    if snapshot.available_margin is None:
        reason_codes.append("AVAILABLE_MARGIN_UNKNOWN")
    if snapshot.equity is None and snapshot.balance is None:
        reason_codes.append("BALANCE_AND_EQUITY_UNKNOWN")
    if snapshot.currency is None:
        reason_codes.append("WALLET_CURRENCY_UNKNOWN")
    return OfficialAccountDetail(
        available_margin=snapshot.available_margin,
        observed_at=snapshot.observed_at,
        freshness="FRESH" if snapshot.available_margin is not None else "UNKNOWN",
        provenance="HYRO_OFFICIAL_WALLET_READ_OBSERVATION",
        reason_codes=tuple(dict.fromkeys(reason_codes)),
    )


class HyroWalletReadService:
    """Server-only wallet read: verifies binding then reads the wallet balance."""

    def __init__(
        self,
        *,
        config: HyroTrialReadConfig | None = None,
        credential_resolver: object | None = None,
        transport_factory: Callable[[HyroTrialReadConfig], ToolTransport] | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._config = config or HyroTrialReadConfig.from_environment()
        self._resolver = credential_resolver or EnvironmentHyroCredentialResolver()
        self._transport_factory = transport_factory or self._official_transport
        self._clock = clock
        self._lock = Lock()

    def _official_transport(self, config: HyroTrialReadConfig) -> HyroMcpHttpTransport:
        return HyroMcpHttpTransport(
            HyroMcpHttpConfig(
                credential_reference=config.token_reference,
                endpoint=HYRO_OFFICIAL_MCP_ENDPOINT,
                allow_network=True,
            ),
            self._resolver,
            allowed_tool_names=WALLET_TOOLS,
        )

    def refresh(self) -> dict[str, Any]:
        if not self._config.enabled:
            raise HyroTrialReadError("HYRO_WALLET_REFRESH_DISABLED", 404)
        if not self._config.ready:
            raise HyroTrialReadError("HYRO_WALLET_CONFIGURATION_INCOMPLETE")
        if not self._lock.acquire(blocking=False):
            raise HyroTrialReadError("HYRO_WALLET_REFRESH_IN_PROGRESS", 409)
        try:
            return self._refresh_locked()
        except HyroTrialReadError:
            raise
        except (HyroMcpHttpError, PermissionError):
            raise HyroTrialReadError("HYRO_WALLET_READ_FAILED") from None
        except Exception:
            raise HyroTrialReadError("HYRO_WALLET_READ_FAILED") from None
        finally:
            self._lock.release()

    def _refresh_locked(self) -> dict[str, Any]:
        challenge_id = self._config.trial_public_id
        if not isinstance(challenge_id, str) or not challenge_id:
            raise HyroTrialReadError("HYRO_WALLET_CONFIGURATION_INCOMPLETE")
        transport = self._transport_factory(self._config)
        discovery = transport.initialize_and_list_tools()
        inventory = {tool.name: tool for tool in discovery.tools}
        if WALLET_TOOL not in inventory:
            raise HyroTrialReadError("HYRO_WALLET_TOOL_NOT_ADVERTISED")
        schema = getattr(inventory[WALLET_TOOL], "input_schema", None)
        if not (
            isinstance(schema, Mapping)
            and schema.get("type") == "object"
            and schema.get("required") == ["challengePublicId"]
        ):
            raise HyroTrialReadError("HYRO_WALLET_TOOL_CONTRACT_MISMATCH")

        challenge, _ = transport.call_tool_object(
            "get_challenge", {"challengePublicId": challenge_id},
        )
        if challenge.get("publicId") != challenge_id:
            raise HyroTrialReadError("HYRO_WALLET_CHALLENGE_ID_MISMATCH", 409)

        wallet_payload, _ = transport.call_tool_object(
            WALLET_TOOL, {"challengePublicId": challenge_id},
        )
        snapshot = parse_wallet_snapshot(
            wallet_payload, observed_at=self._clock().astimezone(timezone.utc),
        )
        return {
            **snapshot.to_safe_dict(),
            "challengeStatus": (
                str(challenge.get("status") or "").strip().upper() or "UNKNOWN"
            ),
            "identityVerified": True,
            "readOnly": True,
        }


__all__ = [
    "WALLET_TOOL",
    "WALLET_TOOLS",
    "HyroWalletSnapshot",
    "parse_wallet_snapshot",
    "wallet_to_official_account_detail",
    "HyroWalletReadService",
]
