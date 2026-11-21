"""Shared, fail-closed parser for observed Hyro trade-read payload objects.

The official structure probe observed the same container contract for
``list_positions``, ``list_open_orders`` and ``get_instruments``::

    {"list": [ ... ], "nextPageCursor": "<string>"}

Only the container shape is established.  A value, meaning or unit is never
inferred here; callers must validate every row/field they rely on.  This module
exists so the read/preview runner and the normal trading adapter share one
parser instead of growing divergent guesswork.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

# Ordered by observed/expected specificity. ``list`` is the observed key; the
# rest are retained for previously accepted contracts and older fixtures.
CONTAINER_KEYS: tuple[str, ...] = (
    "list", "data", "rows", "items", "result", "results", "records", "entries",
)
PAGINATION_CURSOR_KEY = "nextPageCursor"


@dataclass(frozen=True)
class HyroInstrumentConstraints:
    """Normalized linear-perpetual constraints from the observed provider shape."""

    qty_step: Decimal | None
    min_order_qty: Decimal | None
    max_order_qty: Decimal | None
    max_market_order_qty: Decimal | None
    min_notional: Decimal | None
    tick_size: Decimal | None

    @property
    def missing_fields(self) -> tuple[str, ...]:
        pairs = (
            ("qtyStep", self.qty_step),
            ("minOrderQty", self.min_order_qty),
            ("maxOrderQty", self.max_order_qty),
            ("maxMarketOrderQty", self.max_market_order_qty),
            ("minNotional", self.min_notional),
            ("tickSize", self.tick_size),
        )
        return tuple(name for name, value in pairs if value is None)


_INSTRUMENT_PATHS: dict[str, tuple[tuple[str, ...], ...]] = {
    "qty_step": (("lotSizeFilter", "qtyStep"), ("qtyStep",)),
    "min_order_qty": (("lotSizeFilter", "minOrderQty"), ("minOrderQty",)),
    "max_order_qty": (("lotSizeFilter", "maxOrderQty"), ("maxOrderQty",)),
    "max_market_order_qty": (
        ("lotSizeFilter", "maxMktOrderQty"),
        ("lotSizeFilter", "maxMarketOrderQty"),
        ("maxMktOrderQty",),
        ("maxMarketOrderQty",),
    ),
    "min_notional": (
        ("lotSizeFilter", "minNotionalValue"),
        ("minNotionalValue",),
        ("minNotional",),
    ),
    "tick_size": (("priceFilter", "tickSize"), ("tickSize",)),
}


def _nested(value: Mapping[str, Any], path: tuple[str, ...]) -> object:
    current: object = value
    for name in path:
        if not isinstance(current, Mapping) or name not in current:
            return None
        current = current[name]
    return current


def _positive_decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() and parsed > 0 else None


def _one_constraint(
    instrument: Mapping[str, Any], paths: tuple[tuple[str, ...], ...],
) -> Decimal | None:
    present = [_nested(instrument, path) for path in paths]
    present = [value for value in present if value is not None]
    if not present:
        return None
    parsed = [_positive_decimal(value) for value in present]
    if any(value is None for value in parsed):
        return None
    unique = {value for value in parsed if value is not None}
    return next(iter(unique)) if len(unique) == 1 else None


def instrument_constraints(instrument: object) -> HyroInstrumentConstraints:
    """Parse only confirmed direct/nested fields; invalid/conflicting values stay unknown."""

    row = instrument if isinstance(instrument, Mapping) else {}
    values = {
        name: _one_constraint(row, paths)
        for name, paths in _INSTRUMENT_PATHS.items()
    }
    return HyroInstrumentConstraints(**values)


def rows(payload: object) -> list[Mapping[str, Any]] | None:
    """Return the row list, or ``None`` when the container is not established.

    ``None`` (missing key, ``null``, non-list, or non-object rows) means
    UNKNOWN.  An empty list is returned as ``[]`` so callers can distinguish
    "confirmed empty page" from "unknown".  Empty still requires pagination
    completeness before it may be treated as FLAT or NONE.
    """

    if not isinstance(payload, Mapping):
        return None
    for key in CONTAINER_KEYS:
        if key not in payload:
            continue
        value = payload[key]
        if isinstance(value, list) and all(
            isinstance(row, Mapping) for row in value
        ):
            return list(value)
        return None
    return None


def next_cursor(payload: object) -> object:
    """Return the raw ``nextPageCursor`` value, or ``None`` when absent."""

    if not isinstance(payload, Mapping):
        return None
    return payload.get(PAGINATION_CURSOR_KEY)
