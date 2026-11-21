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

from typing import Any, Mapping

# Ordered by observed/expected specificity. ``list`` is the observed key; the
# rest are retained for previously accepted contracts and older fixtures.
CONTAINER_KEYS: tuple[str, ...] = (
    "list", "data", "rows", "items", "result", "results", "records", "entries",
)
PAGINATION_CURSOR_KEY = "nextPageCursor"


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
