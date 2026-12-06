"""Server-only Hyro wallet balance read boundary (CC-DEV-008 C3/C4).

``get_wallet_balance`` was confirmed by CC-DEV-007 discovery to require only
``challengePublicId``.  Its *response* schema is unconfirmed, so this module
parses strictly against an explicit candidate-field allowlist and never invents
values, never zero-fills, and never equates distinct financial concepts:

* ``balance`` (wallet/account balance) is not ``equity``,
* ``available_balance`` (withdrawable balance) is not ``available_margin``
  (margin available for new trades).

Each parsed value carries an authority state (VERIFIED / UNAVAILABLE) so a
missing field is reported as absent, not as zero.  The projection returned to
callers never contains a credential or raw identifier.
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
from backend.prop_trading.hyro_provider_runtime import OfficialAccountDetail
from backend.prop_trading.hyro_trial_read_service import (
    EnvironmentHyroCredentialResolver,
    HyroTrialReadConfig,
    HyroTrialReadError,
)

WALLET_TOOL = "get_wallet_balance"
WALLET_TOOLS = ("get_challenge", WALLET_TOOL)

# Strict candidate-field allowlists.  A value is adopted only when its key is
# recognised; anything else is recorded as an unknown field and never inferred.
_BALANCE_KEYS = ("balance", "totalBalance", "walletBalance", "accountBalance")
_EQUITY_KEYS = ("equity", "totalEquity", "accountEquity")
_AVAILABLE_BALANCE_KEYS = (
    "availableBalance", "available_balance", "withdrawableBalance",
)
_AVAILABLE_MARGIN_KEYS = (
    "availableMargin", "available_margin", "freeMargin", "availableToTrade",
)
_USED_MARGIN_KEYS = ("usedMargin", "used_margin", "marginUsed", "totalMarginUsed")
_UNREALIZED_PNL_KEYS = ("unrealizedPnl", "unrealized_pnl", "unrealisedPnl")
_REALIZED_PNL_KEYS = ("realizedPnl", "realized_pnl", "realisedPnl")
_CURRENCY_KEYS = ("currency", "accountCurrency", "asset")
_CONTRACT_VERSION_KEYS = ("contractVersion", "contract_version", "ruleVersion")

_ALL_FIELD_KEYS = frozenset(
    _BALANCE_KEYS + _EQUITY_KEYS + _AVAILABLE_BALANCE_KEYS + _AVAILABLE_MARGIN_KEYS
    + _USED_MARGIN_KEYS + _UNREALIZED_PNL_KEYS + _REALIZED_PNL_KEYS
    + _CURRENCY_KEYS + _CONTRACT_VERSION_KEYS
)
# Structural nested containers are expected and are not unknown fields.
_CONTAINER_KEYS = ("wallet", "account", "margin")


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
    confirmed by the observed payload (never zero).  ``unknown_field_count``
    counts unrecognised keys so an unexpected response shape is visible.
    """

    balance: Decimal | None = None
    equity: Decimal | None = None
    available_balance: Decimal | None = None
    available_margin: Decimal | None = None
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
            "usedMargin": enc(self.used_margin),
            "unrealizedPnl": enc(self.unrealized_pnl),
            "realizedPnl": enc(self.realized_pnl),
            "authority": self.authority(),
            "unknownFieldCount": self.unknown_field_count,
            "balanceVsEquityDistinct": True,
            "availableBalanceVsMarginDistinct": True,
        }


def parse_wallet_snapshot(
    payload: object,
    *,
    observed_at: datetime | None = None,
) -> HyroWalletSnapshot:
    """Strictly parse a ``get_wallet_balance`` result object.

    Values are read from the top-level object and one level of nested
    ``wallet``/``account``/``margin`` objects, but only under the allowlisted
    key names.  Unknown keys are counted, never interpreted.
    """

    if not isinstance(payload, Mapping):
        raise HyroTrialReadError("HYRO_WALLET_PAYLOAD_NOT_OBJECT")
    at = observed_at.astimezone(timezone.utc) if observed_at is not None else datetime.now(timezone.utc)

    def _first(keys: tuple[str, ...]) -> Decimal | None:
        for name in keys:
            value = _decimal(payload.get(name))
            if value is not None:
                return value
        for container_name in ("wallet", "account", "margin", "balance"):
            container = payload.get(container_name)
            if not isinstance(container, Mapping):
                continue
            for name in keys:
                value = _decimal(container.get(name))
                if value is not None:
                    return value
        return None

    def _first_text(keys: tuple[str, ...]) -> str | None:
        for name in keys:
            value = _text(payload.get(name))
            if value is not None:
                return value
        for container_name in ("wallet", "account", "margin", "balance"):
            container = payload.get(container_name)
            if not isinstance(container, Mapping):
                continue
            for name in keys:
                value = _text(container.get(name))
                if value is not None:
                    return value
        return None

    def _unknown_count() -> int:
        total = sum(
            1 for key in payload
            if key not in _ALL_FIELD_KEYS and key not in _CONTAINER_KEYS
        )
        for container_name in ("wallet", "account", "margin", "balance"):
            container = payload.get(container_name)
            if isinstance(container, Mapping):
                total += sum(1 for key in container if key not in _ALL_FIELD_KEYS)
        return total

    return HyroWalletSnapshot(
        balance=_first(_BALANCE_KEYS),
        equity=_first(_EQUITY_KEYS),
        available_balance=_first(_AVAILABLE_BALANCE_KEYS),
        available_margin=_first(_AVAILABLE_MARGIN_KEYS),
        used_margin=_first(_USED_MARGIN_KEYS),
        unrealized_pnl=_first(_UNREALIZED_PNL_KEYS),
        realized_pnl=_first(_REALIZED_PNL_KEYS),
        currency=(_first_text(_CURRENCY_KEYS) or "USDT").upper() or None,
        contract_version=_first_text(_CONTRACT_VERSION_KEYS),
        observed_at=at,
        unknown_field_count=_unknown_count(),
    )


def wallet_to_official_account_detail(
    snapshot: HyroWalletSnapshot,
) -> OfficialAccountDetail:
    """Map a strictly parsed wallet snapshot to the MM runtime account detail.

    Only ``available_margin`` is fed from the wallet; ``balance``/``equity``
    are intentionally NOT collapsed into margin (they are distinct facts and
    the MM contract keeps them separate).  A missing ``available_margin`` stays
    ``None`` so MM entry remains locked, never zero-filled.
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
