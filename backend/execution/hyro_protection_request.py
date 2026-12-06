"""Strict ``set_trading_stop`` request builder and validation (CC-DEV-008 C3).

CC-DEV-007 authenticated discovery confirmed only that the Hyro MCP tool
``set_trading_stop`` requires ``challengePublicId`` and ``symbol``.  TP/SL
trigger price, quantity, side and type are NOT part of the confirmed input
schema, so this module never invents them and never labels an unconfirmed
parameter as a provider contract.

The builder always emits the two confirmed fields.  A caller may additionally
supply protection parameters (take-profit price, stop-loss price, trailing
stop, quantity, side); each is forwarded only under a strict allowlist with an
explicit ``UNCONFIRMED`` state so no downstream gate can treat it as verified
provider capability.  A request that carries an unconfirmed field is never
considered a complete, confirmed protection order.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any, Mapping


SET_TRADING_STOP_TOOL = "set_trading_stop"

# Confirmed by discovery: the two required input fields.
CONFIRMED_REQUIRED_FIELDS: tuple[str, ...] = ("challengePublicId", "symbol")

# Optional protection parameters a caller may choose to attach.  None of these
# are confirmed by the official input schema; they are forwarded best-effort
# and must never be treated as a verified capability.
UNCONFIRMED_PARAMETERS: tuple[str, ...] = (
    "takeProfitPrice",
    "stopLossPrice",
    "trailingStop",
    "quantity",
    "side",
)

_SAFE_SIDE = frozenset({"Buy", "Sell", "BUY", "SELL"})


class ProtectionFieldState(str, Enum):
    CONFIRMED = "CONFIRMED"
    UNCONFIRMED = "UNCONFIRMED"


@dataclass(frozen=True)
class HyroProtectionRequest:
    """One validated ``set_trading_stop`` request intent.

    ``challenge_public_id`` and ``symbol`` are the only confirmed fields.  Any
    additional protection value is recorded with ``UNCONFIRMED`` state so the
    presence of a TP/SL price never promotes a provider capability.
    """

    challenge_public_id: str
    symbol: str
    take_profit_price: Decimal | None = None
    stop_loss_price: Decimal | None = None
    trailing_stop: Decimal | None = None
    quantity: Decimal | None = None
    side: str | None = None

    def __post_init__(self) -> None:
        challenge = self.challenge_public_id.strip() if isinstance(self.challenge_public_id, str) else ""
        symbol = self.symbol.strip().upper() if isinstance(self.symbol, str) else ""
        if not challenge:
            raise ValueError("challenge_public_id must be non-empty")
        if not symbol or not symbol.endswith("USDT"):
            raise ValueError("symbol must be a USDT-settled pair")
        for name in ("take_profit_price", "stop_loss_price", "trailing_stop", "quantity"):
            value = getattr(self, name)
            if value is not None:
                if isinstance(value, bool) or not isinstance(value, Decimal):
                    raise TypeError(f"{name} must be Decimal or None")
                if not value.is_finite() or value <= 0:
                    raise ValueError(f"{name} must be positive")
        if self.side is not None:
            side = self.side.strip()
            if side not in _SAFE_SIDE:
                raise ValueError("side must be Buy/Sell")
            object.__setattr__(self, "side", "Buy" if side.upper() == "BUY" else "Sell")
        object.__setattr__(self, "challenge_public_id", challenge)
        object.__setattr__(self, "symbol", symbol)

    @property
    def confirmed(self) -> bool:
        """True only when no unconfirmed protection parameter is present."""

        return (
            self.take_profit_price is None
            and self.stop_loss_price is None
            and self.trailing_stop is None
            and self.quantity is None
            and self.side is None
        )

    def parameter_states(self) -> dict[str, ProtectionFieldState]:
        """Per-field confirmation state; confirmed fields always CONFIRMED."""

        return {
            "challengePublicId": ProtectionFieldState.CONFIRMED,
            "symbol": ProtectionFieldState.CONFIRMED,
            "takeProfitPrice": (
                ProtectionFieldState.UNCONFIRMED
                if self.take_profit_price is not None else ProtectionFieldState.CONFIRMED
            ),
            "stopLossPrice": (
                ProtectionFieldState.UNCONFIRMED
                if self.stop_loss_price is not None else ProtectionFieldState.CONFIRMED
            ),
            "trailingStop": (
                ProtectionFieldState.UNCONFIRMED
                if self.trailing_stop is not None else ProtectionFieldState.CONFIRMED
            ),
            "quantity": (
                ProtectionFieldState.UNCONFIRMED
                if self.quantity is not None else ProtectionFieldState.CONFIRMED
            ),
            "side": (
                ProtectionFieldState.UNCONFIRMED
                if self.side is not None else ProtectionFieldState.CONFIRMED
            ),
        }


@dataclass(frozen=True)
class HyroProtectionRequestBuild:
    """The wire payload plus an explicit capability claim.

    ``confirmed`` is False whenever any unconfirmed parameter is attached, so a
    caller cannot mistake a forwarded TP/SL value for a verified provider
    contract.  The payload never contains a secret (challenge/symbol only).
    """

    payload: Mapping[str, Any] = field(repr=False)
    confirmed: bool
    parameter_states: Mapping[str, ProtectionFieldState]

    def as_safe_dict(self) -> dict[str, Any]:
        """Value-free summary that never leaks challenge id or values."""

        return {
            "tool": SET_TRADING_STOP_TOOL,
            "confirmed": self.confirmed,
            "parameterStates": {
                name: state.value for name, state in self.parameter_states.items()
            },
        }


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise TypeError(f"{name} must be numeric")
    try:
        parsed = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"{name} must be numeric") from None
    if not parsed.is_finite() or parsed <= 0:
        raise ValueError(f"{name} must be positive")
    return parsed


def build_set_trading_stop_request(
    *,
    challenge_public_id: str,
    symbol: str,
    take_profit_price: object = None,
    stop_loss_price: object = None,
    trailing_stop: object = None,
    quantity: object = None,
    side: str | None = None,
) -> HyroProtectionRequestBuild:
    """Build a ``set_trading_stop`` request from confirmed + optional fields.

    Only ``challengePublicId`` and ``symbol`` are confirmed.  Optional TP/SL
    values are attached best-effort with an explicit UNCONFIRMED state.  An
    optional value that is not a positive finite decimal raises ``TypeError``
    or ``ValueError`` and never reaches the wire.
    """

    def maybe(value: object, name: str) -> Decimal | None:
        if value is None:
            return None
        return _decimal(value, name)

    request = HyroProtectionRequest(
        challenge_public_id=challenge_public_id,
        symbol=symbol,
        take_profit_price=maybe(take_profit_price, "take_profit_price"),
        stop_loss_price=maybe(stop_loss_price, "stop_loss_price"),
        trailing_stop=maybe(trailing_stop, "trailing_stop"),
        quantity=maybe(quantity, "quantity"),
        side=side,
    )
    payload: dict[str, Any] = {
        "challengePublicId": request.challenge_public_id,
        "symbol": request.symbol,
    }
    if request.take_profit_price is not None:
        payload["takeProfitPrice"] = str(request.take_profit_price)
    if request.stop_loss_price is not None:
        payload["stopLossPrice"] = str(request.stop_loss_price)
    if request.trailing_stop is not None:
        payload["trailingStop"] = str(request.trailing_stop)
    if request.quantity is not None:
        payload["quantity"] = str(request.quantity)
    if request.side is not None:
        payload["side"] = request.side
    return HyroProtectionRequestBuild(
        payload=payload,
        confirmed=request.confirmed,
        parameter_states=request.parameter_states(),
    )


def validate_set_trading_stop_request(
    payload: Mapping[str, Any],
    *,
    challenge_public_id: str | None = None,
    symbol: str | None = None,
) -> tuple[bool, str | None]:
    """Validate a wire payload before it reaches the transport.

    Returns ``(ok, safe_code)``.  The payload must contain exactly the two
    confirmed fields and a bounded set of optional unconfirmed fields; unknown
    keys are rejected so an unintended parameter can never cross the boundary.
    """

    if not isinstance(payload, Mapping):
        return False, "HYRO_PROTECTION_PAYLOAD_INVALID"
    allowed = set(CONFIRMED_REQUIRED_FIELDS) | set(UNCONFIRMED_PARAMETERS)
    unknown = [key for key in payload if key not in allowed]
    if unknown:
        return False, "HYRO_PROTECTION_PAYLOAD_UNKNOWN_FIELD"
    for name in CONFIRMED_REQUIRED_FIELDS:
        if not isinstance(payload.get(name), str) or not payload.get(name).strip():
            return False, "HYRO_PROTECTION_REQUIRED_FIELD_MISSING"
    if challenge_public_id is not None and payload["challengePublicId"] != challenge_public_id:
        return False, "HYRO_PROTECTION_CHALLENGE_MISMATCH"
    if symbol is not None and str(payload["symbol"]).strip().upper() != symbol.strip().upper():
        return False, "HYRO_PROTECTION_SYMBOL_MISMATCH"
    for name in ("takeProfitPrice", "stopLossPrice", "trailingStop", "quantity"):
        if name in payload:
            try:
                _decimal(payload[name], name)
            except (TypeError, ValueError):
                return False, "HYRO_PROTECTION_PARAMETER_INVALID"
    if "side" in payload:
        side = str(payload.get("side")).strip()
        if side not in _SAFE_SIDE:
            return False, "HYRO_PROTECTION_SIDE_INVALID"
    return True, None


__all__ = [
    "SET_TRADING_STOP_TOOL",
    "CONFIRMED_REQUIRED_FIELDS",
    "UNCONFIRMED_PARAMETERS",
    "ProtectionFieldState",
    "HyroProtectionRequest",
    "HyroProtectionRequestBuild",
    "build_set_trading_stop_request",
    "validate_set_trading_stop_request",
]
