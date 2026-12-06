"""Account-scoped observation retrieval (fail-closed, never provider-name keyed).

An observation is only ever bound to an immutable ``AccountId``.  Retrieval
therefore takes an account id, not a provider, trial key, or display label.
Values that were never obtained remain ``None``; they are never zero-filled and
never estimated from equity or balance.  The store is read-only: it serves a
previously persisted, anonymized account-scoped observation, and never calls an
external provider.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
import json
import os
from pathlib import Path
from typing import Any, Mapping, Optional, Protocol

from .models import AccountId

OBSERVATION_SCHEMA_VERSION = "tradingai-account-observation/v1"
# Environment variable naming the directory of account-scoped observation files.
# When unset the store is simply unavailable (fail-closed), never a default path.
OBSERVATION_STORE_DIR_ENV = "TRADINGAI_ACCOUNT_OBSERVATION_DIR"
MAX_OBSERVATION_BYTES = 64 * 1024


class ObservationFreshness(str, Enum):
    FRESH = "FRESH"
    STALE = "STALE"
    NO_OBSERVATION = "NO_OBSERVATION"


_SAFE_OPAQUE = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.:-")


def _opaque(name: str, value: object, *, maximum: int = 128) -> str:
    if not isinstance(value, str) or not value or len(value) > maximum:
        raise ValueError(f"{name} must be a bounded opaque string")
    if any(char not in _SAFE_OPAQUE for char in value):
        raise ValueError(f"{name} must be a bounded opaque string")
    return value


def _decimal(name: str, value: object) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, Decimal):
        raise TypeError(f"{name} must be Decimal or None")
    if not value.is_finite():
        raise ValueError(f"{name} must be finite")
    return value


def _utc(name: str, value: object) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise TypeError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class AccountObservationRecord:
    """A single account-scoped financial observation with explicit quality."""

    schema_version: str
    account_id: AccountId
    observed_at: datetime
    provenance: str
    balance: Decimal | None
    equity: Decimal | None
    available_balance: Decimal | None
    available_margin: Decimal | None
    margin_balance: Decimal | None
    used_margin: Decimal | None
    realized_pnl: Decimal | None
    unrealized_pnl: Decimal | None
    currency: str | None
    completeness: str
    source_ref: str

    def __post_init__(self) -> None:
        if self.schema_version != OBSERVATION_SCHEMA_VERSION:
            raise ValueError("unsupported observation schema version")
        if not isinstance(self.account_id, AccountId):
            raise TypeError("account_id must be AccountId")
        object.__setattr__(self, "observed_at", _utc("observed_at", self.observed_at))
        object.__setattr__(self, "provenance", _opaque("provenance", self.provenance))
        for name in (
            "balance", "equity", "available_balance", "available_margin",
            "margin_balance", "used_margin", "realized_pnl", "unrealized_pnl",
        ):
            object.__setattr__(self, name, _decimal(name, getattr(self, name)))
        if self.currency is not None:
            object.__setattr__(self, "currency", _opaque("currency", self.currency, maximum=16).upper())
        object.__setattr__(self, "completeness", _opaque("completeness", self.completeness, maximum=32))
        object.__setattr__(self, "source_ref", _opaque("source_ref", self.source_ref, maximum=160))

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "account_id": self.account_id.value,
            "observed_at": self.observed_at.isoformat().replace("+00:00", "Z"),
            "provenance": self.provenance,
            "balance": str(self.balance) if self.balance is not None else None,
            "equity": str(self.equity) if self.equity is not None else None,
            "available_balance": str(self.available_balance) if self.available_balance is not None else None,
            "available_margin": str(self.available_margin) if self.available_margin is not None else None,
            "margin_balance": str(self.margin_balance) if self.margin_balance is not None else None,
            "used_margin": str(self.used_margin) if self.used_margin is not None else None,
            "realized_pnl": str(self.realized_pnl) if self.realized_pnl is not None else None,
            "unrealized_pnl": str(self.unrealized_pnl) if self.unrealized_pnl is not None else None,
            "currency": self.currency,
            "completeness": self.completeness,
            "source_ref": self.source_ref,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "AccountObservationRecord":
        if not isinstance(data, Mapping):
            raise TypeError("observation must be a mapping")
        expected = {item.name for item in fields(cls)}
        if set(data) != expected:
            raise ValueError("observation fields do not match the schema")
        values = dict(data)
        values["account_id"] = AccountId(values["account_id"])
        values["observed_at"] = datetime.fromisoformat(str(values["observed_at"]).replace("Z", "+00:00"))
        for name in (
            "balance", "equity", "available_balance", "available_margin",
            "margin_balance", "used_margin", "realized_pnl", "unrealized_pnl",
        ):
            values[name] = Decimal(values[name]) if values[name] is not None else None
        return cls(**values)

    @property
    def missing_fields(self) -> tuple[str, ...]:
        """Report which financial fields are unconfirmed (never zero-filled)."""
        missing: list[str] = []
        for name in (
            "balance", "equity", "available_balance", "available_margin",
            "margin_balance", "used_margin", "realized_pnl", "unrealized_pnl",
            "currency",
        ):
            if getattr(self, name) is None:
                missing.append(name)
        return tuple(missing)


class AccountObservationIndex(Protocol):
    """Read-only, account-keyed observation source."""

    def latest(self, account_id: AccountId) -> AccountObservationRecord | None: ...


class UnavailableAccountObservationIndex:
    """Fail-closed default: no observation is ever fabricated."""

    def latest(self, account_id: AccountId) -> AccountObservationRecord | None:
        return None


class FileAccountObservationStore:
    """Serve previously persisted account-scoped observations from a directory.

    Each file is named ``acc_<32-hex>.json`` and contains exactly one record for
    that account.  The directory is resolved only from ``OBSERVATION_STORE_DIR_ENV``;
    there is no implicit default path, and the constructor never creates files.
    """

    def __init__(self, directory: Path | None = None) -> None:
        raw = os.environ.get(OBSERVATION_STORE_DIR_ENV) if directory is None else str(directory)
        self.directory = Path(raw) if raw else None

    def latest(self, account_id: AccountId) -> AccountObservationRecord | None:
        if self.directory is None:
            return None
        path = self.directory / f"{account_id.value}.json"
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError:
            return None
        if len(raw) > MAX_OBSERVATION_BYTES:
            return None
        try:
            document = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        try:
            record = AccountObservationRecord.from_dict(document)
        except (TypeError, ValueError):
            return None
        if record.account_id != account_id:
            return None
        return record


def freshness_for(
    account_id: AccountId,
    record: AccountObservationRecord | None,
    *,
    max_age_seconds: int = 900,
    now: datetime | None = None,
) -> tuple[ObservationFreshness, AccountObservationRecord | None]:
    """Classify an account-scoped observation without inventing data."""
    if not isinstance(account_id, AccountId):
        raise TypeError("account_id must be AccountId")
    if record is None:
        return ObservationFreshness.NO_OBSERVATION, None
    if not isinstance(record, AccountObservationRecord) or record.account_id != account_id:
        return ObservationFreshness.NO_OBSERVATION, None
    if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds < 1:
        raise ValueError("max_age_seconds must be a positive integer")
    reference = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    age = (reference - record.observed_at).total_seconds()
    if age > max_age_seconds:
        return ObservationFreshness.STALE, record
    return ObservationFreshness.FRESH, record
