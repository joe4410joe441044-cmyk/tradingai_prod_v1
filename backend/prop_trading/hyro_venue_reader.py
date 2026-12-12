"""Read-only venue observation contract used by order reconciliation (FIX-R6).

Reconciliation is the only place where the backend is allowed to *conclude*
something about an ambiguous submission, and the conclusion is only as good as
the read that supports it.  The journal previously accepted any ``Mapping``
with a truthy ``readComplete``, which meant:

* a reader returning ``"readComplete": "true"`` (a string) passed the check;
* an ``observed`` order with no venue id was recorded as confirmed-open even
  though nothing could be correlated afterwards;
* a partially filled order was collapsed into "open" with no fill evidence at
  all, so the fill state silently became "unknown but decided".

This module replaces that with an explicit, validating contract.  A reader
that cannot produce a complete observation returns "unavailable" and the
marker stays unresolved — the fail-closed outcome, which is always safe
because an unresolved marker blocks a resend.

The contract deliberately has no mutation verbs: a reader reads.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Protocol, runtime_checkable

# Rejection codes consumed by the journal and surfaced in reconciliation.
READ_UNAVAILABLE = "RECONCILIATION_READER_UNAVAILABLE"
READ_FAILED = "RECONCILIATION_READ_FAILED"
READ_PARTIAL = "RECONCILIATION_READ_PARTIAL"
VENUE_ID_UNCONFIRMED = "RECONCILIATION_VENUE_ID_UNCONFIRMED"
FILL_CONTRACT_UNCONFIRMED = "RECONCILIATION_FILL_CONTRACT_UNCONFIRMED"
CONFIRMED_OPEN = "RECONCILIATION_CONFIRMED_OPEN"
CONFIRMED_ABSENT = "RECONCILIATION_CONFIRMED_ABSENT"

# Fill states a complete read may report.  ``UNKNOWN`` is accepted only when
# no fill claim is made; anything else needs an explicitly confirmed contract.
_FILL_STATES = {
    "UNKNOWN": "UNKNOWN",
    "NO_FILL": "NO_FILL",
    "PARTIALLY_FILLED": "PARTIALLY_FILLED",
    "FILLED": "FILLED",
}


@dataclass(frozen=True)
class VenueOrderObservation:
    """One validated, complete read of a single client order id."""

    observed: bool
    venue_order_id: str | None
    fill_state: str
    status: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "observed": self.observed,
            "venueOrderId": self.venue_order_id,
            "fillState": self.fill_state,
            "status": self.status,
        }


@runtime_checkable
class HyroVenueReader(Protocol):
    """Read-only reader: ``client_order_id`` -> observation mapping."""

    def __call__(self, client_order_id: str) -> Mapping[str, Any]:
        ...


class NullVenueReader:
    """Default reader: no venue read is available, so nothing is concluded."""

    def __call__(self, client_order_id: str) -> Mapping[str, Any]:
        return {
            "readComplete": False,
            "observed": False,
            "detail": READ_UNAVAILABLE,
        }


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def validate_observation(
    payload: Any,
) -> tuple[VenueOrderObservation | None, str | None]:
    """Validate one reader response.

    Returns ``(observation, None)`` for a usable complete read, or
    ``(None, code)`` explaining why nothing may be concluded.  Never raises:
    a malformed reader must not be able to crash the reconciliation loop.
    """

    if not isinstance(payload, Mapping):
        return None, READ_PARTIAL
    if payload.get("readComplete") is not True:
        # Strict identity: the string "true" is not a completed read.
        return None, READ_PARTIAL
    observed = payload.get("observed")
    if not isinstance(observed, bool):
        return None, READ_PARTIAL
    status = _text(payload.get("status")) or ("OPEN" if observed else "ABSENT")
    venue_order_id = _text(payload.get("venueOrderId"))
    raw_fill = payload.get("fillState")
    fill_state = "UNKNOWN"
    if raw_fill is not None:
        if not isinstance(raw_fill, str):
            return None, FILL_CONTRACT_UNCONFIRMED
        normalized = _FILL_STATES.get(raw_fill.strip().upper())
        if normalized is None:
            return None, FILL_CONTRACT_UNCONFIRMED
        fill_state = normalized
    if observed and venue_order_id is None:
        # Confirmed-open without an id cannot be correlated later, so it is not
        # a usable observation.
        return None, VENUE_ID_UNCONFIRMED
    if not observed and venue_order_id is not None:
        # "absent but here is the id" is contradictory.
        return None, READ_PARTIAL
    if fill_state in {"PARTIALLY_FILLED", "FILLED"} and (
        payload.get("fillContract") != "CONFIRMED"
    ):
        # A partial or full fill is a money-moving claim.  Without an explicit
        # fill contract the honest answer is "unresolved", not "open".
        return None, FILL_CONTRACT_UNCONFIRMED
    if not observed and fill_state in {"PARTIALLY_FILLED", "FILLED"}:
        return None, FILL_CONTRACT_UNCONFIRMED
    return (
        VenueOrderObservation(
            observed=observed,
            venue_order_id=venue_order_id,
            fill_state=fill_state,
            status=status,
        ),
        None,
    )


__all__ = [
    "CONFIRMED_ABSENT",
    "CONFIRMED_OPEN",
    "FILL_CONTRACT_UNCONFIRMED",
    "HyroVenueReader",
    "NullVenueReader",
    "READ_FAILED",
    "READ_PARTIAL",
    "READ_UNAVAILABLE",
    "VENUE_ID_UNCONFIRMED",
    "VenueOrderObservation",
    "validate_observation",
]
