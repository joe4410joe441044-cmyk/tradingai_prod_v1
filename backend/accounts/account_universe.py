"""Account-scoped market universe authority (fail-closed).

The official universe is never inferred from a provider-wide listing, never
substituted from a KuCoin universe, and never fabricated.  ``get_instruments``
on the Hyro provider is symbol-required (confirmed in CC-DEV-007/008), so the
only verifiable universe is the set of individually confirmed instruments.

A universe therefore carries an explicit completeness status; the default is
``UNCONFIRMED_NOT_CALLED`` with no symbols, which downstream market selection
must treat as ``NO_EXECUTABLE_SYMBOL``.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re
from typing import Protocol

from .models import AccountId, ExecutionVenue

_SYMBOL = re.compile(r"^[A-Z0-9]{2,20}$")


class UniverseCompleteness(str, Enum):
    UNCONFIRMED_NOT_CALLED = "UNCONFIRMED_NOT_CALLED"
    UNKNOWN_UNIVERSE = "UNKNOWN_UNIVERSE"
    RESTRICTED_REGISTERED_UNIVERSE = "RESTRICTED_REGISTERED_UNIVERSE"
    PARTIAL_UNIVERSE = "PARTIAL_UNIVERSE"
    FULL_PROVIDER_SNAPSHOT = "FULL_PROVIDER_SNAPSHOT"


@dataclass(frozen=True)
class AccountUniverseResult:
    """The symbols usable for an account at a point in time, with honesty flags."""

    account_id: AccountId
    venue: ExecutionVenue
    completeness: UniverseCompleteness
    revision: str | None
    symbols: tuple[str, ...] = ()
    authority: str = "UNCONFIRMED"

    def __post_init__(self) -> None:
        if not isinstance(self.account_id, AccountId):
            raise TypeError("account_id must be AccountId")
        if not isinstance(self.venue, ExecutionVenue):
            raise TypeError("venue must be ExecutionVenue")
        try:
            completeness = UniverseCompleteness(self.completeness)
        except (TypeError, ValueError) as exc:
            raise ValueError("unknown universe completeness") from exc
        object.__setattr__(self, "completeness", completeness)
        if self.revision is not None and (not isinstance(self.revision, str) or not self.revision):
            raise ValueError("revision must be a non-empty string or None")
        if not isinstance(self.symbols, tuple) or any(
            not isinstance(item, str) or not _SYMBOL.fullmatch(item) for item in self.symbols
        ):
            raise ValueError("symbols must be a tuple of uppercase symbol strings")
        if len(set(self.symbols)) != len(self.symbols):
            raise ValueError("symbols must not contain duplicates")
        if not isinstance(self.authority, str) or not self.authority:
            raise ValueError("authority must be a non-empty string")

    @property
    def has_executable_symbols(self) -> bool:
        return self.completeness is not UniverseCompleteness.UNCONFIRMED_NOT_CALLED and bool(self.symbols)

    def to_dict(self) -> dict[str, object]:
        return {
            "account_id": self.account_id.value,
            "venue": self.venue.value,
            "completeness": self.completeness.value,
            "revision": self.revision,
            "symbols": list(self.symbols),
            "authority": self.authority,
        }


class AccountUniverseAuthority(Protocol):
    def universe_for(self, account_id: AccountId, venue: ExecutionVenue) -> AccountUniverseResult: ...


class FailClosedAccountUniverseAuthority:
    """Default authority: nothing is confirmed, so nothing is executable."""

    def universe_for(self, account_id: AccountId, venue: ExecutionVenue) -> AccountUniverseResult:
        return AccountUniverseResult(
            account_id,
            venue,
            UniverseCompleteness.UNCONFIRMED_NOT_CALLED,
            None,
            (),
            "UNCONFIRMED",
        )
