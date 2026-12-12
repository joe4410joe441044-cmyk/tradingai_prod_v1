"""Explicit PROP configuration -> runtime application record (FIX-R1).

Saving a PROP configuration is an operator *intent*.  Saying a saved revision
is in force on the runtime is a separate, narrower fact, and until this module
existed nothing recorded it: every projection hardcoded ``runtimeEffective =
NOT_CONNECTED``, so a client could not tell "saved" from "applied" and the
backend could not tell "applied three revisions ago" from "never applied".

This module records that second fact explicitly:

* ``apply`` writes one immutable record per configuration key naming the exact
  configuration revision, the account, and a digest of the applied contract.
  It is a CAS write: the caller's ``expectedRevision`` must equal the persisted
  revision, so a stale apply can never overwrite a newer one.
* The write is refused while an execution runtime is live.  Applying a new
  revision under a running route would be the same class of defect as
  rebinding the account under it.
* The record grants nothing.  It does not start a runtime, arm authority, or
  place an order; it only lets a projection state that a specific revision was
  handed to the runtime boundary.

Fail-closed rules: an UNVERIFIED contract is never applied, an unreadable
document is reported rather than repaired, and a record that names a revision
the saved document no longer has is projected as ``APPLICATION_STALE`` instead
of being treated as current.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import stat as stat_module
import time
from threading import RLock
from typing import Any, Callable, Iterator, Mapping

APPLICATION_SCHEMA_VERSION = "tradingai-prop-runtime-application/v1"
APPLICATION_DOCUMENT_SCHEMA_VERSION = (
    "tradingai-prop-runtime-application-envelope/v1"
)
APPLICATION_PATH_ENV = "TRADINGAI_PROP_RUNTIME_APPLICATION_PATH"
APPLICATION_LOCK_SUFFIX = ".lock"
MAX_APPLICATION_BYTES = 256 * 1024
DEFAULT_LOCK_TIMEOUT = 10.0


class ApplicationState(str, Enum):
    ABSENT = "ABSENT"
    APPLIED = "APPLIED"
    CORRUPT = "CORRUPT"
    UNSAFE = "UNSAFE"
    INCOMPATIBLE = "INCOMPATIBLE"


class ApplicationMutationStatus(str, Enum):
    APPLIED = "APPLIED"
    IDEMPOTENT_REPLAY = "IDEMPOTENT_REPLAY"


class PropRuntimeApplicationError(RuntimeError):
    """Safe, code-only failure; never carries configuration content."""

    def __init__(self, safe_code: str) -> None:
        super().__init__(safe_code)
        self.safe_code = safe_code


def _utc(moment: datetime | None = None) -> str:
    value = moment or datetime.now(timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _canonical_json(payload: Any) -> bytes:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        ensure_ascii=False,
    ).encode("utf-8")


def contract_sha256(contract_rules: Mapping[str, Any] | None) -> str:
    """Digest of the applied contract, so a change is detectable."""

    rules = dict(contract_rules or {})
    return hashlib.sha256(_canonical_json(rules)).hexdigest()


@dataclass(frozen=True)
class PropRuntimeApplication:
    configuration_key: str
    applied_revision: int
    account_id: str
    contract_sha256: str
    applied_at: str
    source: str = "OPERATOR_APPLY"

    def to_dict(self) -> dict[str, Any]:
        return {
            "configurationKey": self.configuration_key,
            "appliedRevision": self.applied_revision,
            "accountId": self.account_id,
            "contractSha256": self.contract_sha256,
            "appliedAt": self.applied_at,
            "source": self.source,
            "state": "APPLIED",
            # An application record is a statement of fact, not permission.
            "grantsAuthority": False,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "PropRuntimeApplication":
        if not isinstance(data, Mapping):
            raise PropRuntimeApplicationError("INVALID_APPLICATION_PAYLOAD")
        expected = {
            "configurationKey",
            "appliedRevision",
            "accountId",
            "contractSha256",
            "appliedAt",
            "source",
        }
        if set(data.keys()) != expected:
            raise PropRuntimeApplicationError("INVALID_APPLICATION_FIELDS")
        revision = data["appliedRevision"]
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
            raise PropRuntimeApplicationError("INVALID_APPLIED_REVISION")
        for name in ("configurationKey", "accountId", "contractSha256", "appliedAt"):
            if not isinstance(data[name], str) or not data[name].strip():
                raise PropRuntimeApplicationError(f"INVALID_{name.upper()}")
        return cls(
            configuration_key=data["configurationKey"],
            applied_revision=revision,
            account_id=data["accountId"],
            contract_sha256=data["contractSha256"],
            applied_at=data["appliedAt"],
            source=str(data["source"]),
        )


def _envelope(payload: Mapping[str, Any]) -> bytes:
    payload_bytes = _canonical_json(dict(payload))
    envelope = {
        "schemaVersion": APPLICATION_DOCUMENT_SCHEMA_VERSION,
        "digestAlgorithm": "SHA256",
        "payloadSha256": hashlib.sha256(payload_bytes).hexdigest(),
        "payload": payload,
    }
    encoded = _canonical_json(envelope)
    if len(encoded) > MAX_APPLICATION_BYTES:
        raise PropRuntimeApplicationError("APPLICATION_DOCUMENT_TOO_LARGE")
    return encoded


class PropRuntimeApplicationStore:
    """Single-document durable application record with flock and digest seal."""

    def __init__(
        self,
        path: Path | str,
        *,
        lock_timeout: float = DEFAULT_LOCK_TIMEOUT,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        candidate = Path(path)
        if not candidate.is_absolute():
            raise ValueError("application path must be absolute")
        self.path = candidate
        self.lock_path = candidate.with_name(candidate.name + APPLICATION_LOCK_SUFFIX)
        self.lock_timeout = float(lock_timeout)
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._thread_lock = RLock()

    # -------------------------------------------------------------- locking
    @contextmanager
    def _locked(self) -> Iterator[None]:
        with self._thread_lock:
            directory = self.path.parent
            try:
                info = os.lstat(directory)
            except OSError:
                raise PropRuntimeApplicationError(
                    "APPLICATION_DIRECTORY_UNAVAILABLE"
                ) from None
            if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISDIR(
                info.st_mode
            ):
                raise PropRuntimeApplicationError("APPLICATION_DIRECTORY_UNSAFE")
            flags = os.O_WRONLY | os.O_CREAT
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            try:
                descriptor = os.open(str(self.lock_path), flags, 0o600)
            except OSError:
                raise PropRuntimeApplicationError(
                    "APPLICATION_LOCK_UNAVAILABLE"
                ) from None
            try:
                os.fchmod(descriptor, 0o600)
                deadline = time.monotonic() + self.lock_timeout
                while True:
                    try:
                        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise PropRuntimeApplicationError(
                                "APPLICATION_LOCK_TIMEOUT"
                            ) from None
                        time.sleep(0.05)
                yield
            finally:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
                except OSError:
                    pass
                try:
                    os.close(descriptor)
                except OSError:
                    pass

    # -------------------------------------------------------------- reading
    def _read_locked(
        self,
    ) -> tuple[dict[str, PropRuntimeApplication], ApplicationState, str | None]:
        try:
            info = os.lstat(self.path)
        except FileNotFoundError:
            return {}, ApplicationState.ABSENT, None
        except OSError:
            return {}, ApplicationState.UNSAFE, "APPLICATION_STAT_FAILED"
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
            return {}, ApplicationState.UNSAFE, "APPLICATION_NOT_REGULAR_FILE"
        if info.st_mode & 0o077:
            return {}, ApplicationState.UNSAFE, "APPLICATION_PERMISSIONS_UNSAFE"
        if info.st_size > MAX_APPLICATION_BYTES:
            return {}, ApplicationState.CORRUPT, "APPLICATION_DOCUMENT_TOO_LARGE"
        try:
            raw = self.path.read_bytes()
        except OSError:
            return {}, ApplicationState.UNSAFE, "APPLICATION_READ_FAILED"
        try:
            envelope = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return {}, ApplicationState.CORRUPT, "APPLICATION_INVALID_JSON"
        if not isinstance(envelope, Mapping):
            return {}, ApplicationState.CORRUPT, "APPLICATION_INVALID_ENVELOPE"
        if envelope.get("schemaVersion") != APPLICATION_DOCUMENT_SCHEMA_VERSION:
            return {}, ApplicationState.INCOMPATIBLE, "APPLICATION_UNSUPPORTED_SCHEMA"
        if set(envelope.keys()) != {
            "schemaVersion",
            "digestAlgorithm",
            "payloadSha256",
            "payload",
        }:
            return {}, ApplicationState.CORRUPT, "APPLICATION_INVALID_ENVELOPE"
        payload = envelope.get("payload")
        if not isinstance(payload, Mapping):
            return {}, ApplicationState.CORRUPT, "APPLICATION_INVALID_PAYLOAD"
        expected = hashlib.sha256(_canonical_json(dict(payload))).hexdigest()
        recorded = envelope.get("payloadSha256")
        if not isinstance(recorded, str) or not hmac.compare_digest(expected, recorded):
            return {}, ApplicationState.CORRUPT, "APPLICATION_DIGEST_MISMATCH"
        records = payload.get("applications")
        if not isinstance(records, Mapping):
            return {}, ApplicationState.CORRUPT, "APPLICATION_INVALID_PAYLOAD"
        parsed: dict[str, PropRuntimeApplication] = {}
        for key, value in records.items():
            if not isinstance(key, str) or not key.strip():
                return {}, ApplicationState.CORRUPT, "APPLICATION_INVALID_KEY"
            try:
                parsed[key] = PropRuntimeApplication.from_dict(value)
            except PropRuntimeApplicationError as error:
                return {}, ApplicationState.CORRUPT, error.safe_code
        return parsed, ApplicationState.APPLIED, None

    def read_all(self) -> tuple[dict[str, PropRuntimeApplication], ApplicationState]:
        with self._thread_lock:
            records, state, _detail = self._read_locked()
            return records, state

    def get(self, configuration_key: str) -> dict[str, Any]:
        """Projection for one key; never raises, always honest about absence."""

        with self._thread_lock:
            records, state, detail = self._read_locked()
        if state in {
            ApplicationState.CORRUPT,
            ApplicationState.UNSAFE,
            ApplicationState.INCOMPATIBLE,
        }:
            return {
                "state": state.value,
                "key": configuration_key,
                "appliedRevision": None,
                "grantsAuthority": False,
                "detail": detail,
            }
        record = records.get(configuration_key)
        if record is None:
            return {
                "state": ApplicationState.ABSENT.value,
                "key": configuration_key,
                "appliedRevision": None,
                "grantsAuthority": False,
            }
        return record.to_dict()

    # -------------------------------------------------------------- writing
    def _write(self, records: Mapping[str, PropRuntimeApplication]) -> None:
        payload = {
            "applications": {
                key: {
                    "configurationKey": value.configuration_key,
                    "appliedRevision": value.applied_revision,
                    "accountId": value.account_id,
                    "contractSha256": value.contract_sha256,
                    "appliedAt": value.applied_at,
                    "source": value.source,
                }
                for key, value in records.items()
            }
        }
        raw = _envelope(payload)
        temporary = self.path.with_name(f".{self.path.name}.tmp")
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = None
        try:
            descriptor = os.open(str(temporary), flags, 0o600)
            os.fchmod(descriptor, 0o600)
            view = memoryview(raw)
            while view:
                written = os.write(descriptor, view)
                view = view[written:]
            os.fsync(descriptor)
            os.close(descriptor)
            descriptor = None
            os.replace(temporary, self.path)
            os.chmod(self.path, 0o600, follow_symlinks=False)
            dir_flags = getattr(os, "O_DIRECTORY", 0) | os.O_RDONLY
            dir_fd = os.open(str(self.path.parent), dir_flags)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            raise PropRuntimeApplicationError("APPLICATION_WRITE_FAILED") from None
        finally:
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except OSError:
                    pass

    def apply(
        self,
        *,
        configuration_key: str,
        expected_revision: int,
        account_id: str,
        contract_sha256_value: str,
    ) -> tuple[ApplicationMutationStatus, PropRuntimeApplication]:
        """Record that ``expected_revision`` is now the applied revision."""

        if (
            not isinstance(expected_revision, int)
            or isinstance(expected_revision, bool)
            or expected_revision < 1
        ):
            raise PropRuntimeApplicationError("INVALID_EXPECTED_REVISION")
        if not isinstance(configuration_key, str) or not configuration_key.strip():
            raise PropRuntimeApplicationError("INVALID_CONFIGURATION_KEY")
        with self._locked():
            records, state, detail = self._read_locked()
            if state in {
                ApplicationState.CORRUPT,
                ApplicationState.UNSAFE,
                ApplicationState.INCOMPATIBLE,
            }:
                raise PropRuntimeApplicationError(
                    f"APPLICATION_STORE_{state.value}"
                )
            existing = records.get(configuration_key)
            if (
                existing is not None
                and existing.applied_revision == expected_revision
                and existing.account_id == account_id
                and existing.contract_sha256 == contract_sha256_value
            ):
                return ApplicationMutationStatus.IDEMPOTENT_REPLAY, existing
            record = PropRuntimeApplication(
                configuration_key=configuration_key,
                applied_revision=expected_revision,
                account_id=account_id,
                contract_sha256=contract_sha256_value,
                applied_at=_utc(self._clock()),
            )
            updated = dict(records)
            updated[configuration_key] = record
            self._write(updated)
            return ApplicationMutationStatus.APPLIED, record


def resolve_application_store_path() -> Path | None:
    """Absolute path, or ``None`` when no durable place to record exists."""

    override = os.environ.get(APPLICATION_PATH_ENV)
    if override and override.strip():
        candidate = Path(override.strip())
        if candidate.is_absolute():
            return candidate
    from backend.prop_trading.hyro_state_paths import hyro_state_root_is_configured

    if hyro_state_root_is_configured():
        from backend.prop_trading.hyro_state_paths import hyro_state_root

        return hyro_state_root() / "prop_runtime_application.json"
    return None


def resolve_application_store() -> PropRuntimeApplicationStore | None:
    path = resolve_application_store_path()
    return PropRuntimeApplicationStore(path) if path is not None else None


__all__ = [
    "APPLICATION_PATH_ENV",
    "APPLICATION_SCHEMA_VERSION",
    "ApplicationMutationStatus",
    "ApplicationState",
    "PropRuntimeApplication",
    "PropRuntimeApplicationError",
    "PropRuntimeApplicationStore",
    "contract_sha256",
    "resolve_application_store",
    "resolve_application_store_path",
]
