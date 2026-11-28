"""Durable, isolated persistence for PROP Challenge configurations (V5).

Each provider / challenge / phase / account tuple is stored independently.
The store is atomic, fails closed on corrupt data, and never writes to the
NORMAL money-management configuration file.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Dict, Mapping, Optional, Tuple

from .configuration import (
    PROP_CONFIGURATION_STORE_SCHEMA_VERSION,
    PropConfiguration,
    configuration_key,
    normalize_account_id,
    build_saved_configuration,
)


DEFAULT_CONFIG_RELATIVE_PATH = ("logs", "runtime", "prop_configuration.json")
CONFIG_PATH_ENVIRONMENT_VARIABLE = "TRADINGAI_PROP_CONFIGURATION_CONFIG_PATH"


class PropConfigurationStoreError(RuntimeError):
    """Safe persistence failure without leaking configuration content."""


class PropConfigurationCorruptError(PropConfigurationStoreError):
    """The persisted PROP store is unreadable or structurally invalid."""


class PropConfigurationConflictError(PropConfigurationStoreError):
    """The caller's expected revision is stale."""

    def __init__(self, current_revision: int):
        super().__init__("PROP_CONFIGURATION_REVISION_CONFLICT")
        self.current_revision = current_revision


@dataclass(frozen=True)
class PropConfigurationStoreSnapshot:
    configurations: Mapping[str, PropConfiguration]

    @property
    def count(self) -> int:
        return len(self.configurations)

    def accounts(self) -> Tuple[str, ...]:
        return tuple(
            sorted({config.account_id for config in self.configurations.values()})
        )


def resolve_default_store_path() -> Path:
    override = os.environ.get(CONFIG_PATH_ENVIRONMENT_VARIABLE)
    if override and override.strip():
        return Path(override.strip())
    return Path(__file__).resolve().parents[2].joinpath(*DEFAULT_CONFIG_RELATIVE_PATH)


def _fsync_directory(directory: Path) -> None:
    flags = getattr(os, "O_DIRECTORY", 0) | os.O_RDONLY
    try:
        descriptor = os.open(str(directory), flags)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _atomic_write(path: Path, payload: bytes) -> None:
    directory = path.parent
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PropConfigurationStoreError(
            "PROP_CONFIGURATION_DIRECTORY_UNAVAILABLE"
        ) from exc
    descriptor = None
    temporary = None
    try:
        descriptor, temporary = tempfile.mkstemp(
            prefix=".prop-configuration-",
            suffix=".tmp",
            dir=str(directory),
        )
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = None
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, str(path))
        temporary = None
    except OSError as exc:
        raise PropConfigurationStoreError(
            "PROP_CONFIGURATION_WRITE_FAILED"
        ) from exc
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
    _fsync_directory(directory)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


class PropConfigurationStore:
    """Atomic, per-account PROP configuration store."""

    def __init__(self, path=None, timestamp_source=None):
        self._path = Path(path if path is not None else resolve_default_store_path())
        self._timestamp_source = timestamp_source or (
            lambda: datetime.now(timezone.utc)
        )
        if not callable(self._timestamp_source):
            raise TypeError("timestamp source must be callable")
        self._lock = RLock()

    @property
    def path(self) -> Path:
        return self._path

    def _now(self) -> datetime:
        value = self._timestamp_source()
        if (
            not isinstance(value, datetime)
            or value.tzinfo is None
            or value.utcoffset() is None
        ):
            raise TypeError("timestamp source must return a timezone-aware datetime")
        return value.astimezone(timezone.utc)

    def _read_envelope(self) -> Dict[str, PropConfiguration]:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeDecodeError) as exc:
            raise PropConfigurationCorruptError(
                "PROP_CONFIGURATION_UNREADABLE"
            ) from exc
        try:
            envelope = json.loads(raw)
        except (json.JSONDecodeError, ValueError) as exc:
            raise PropConfigurationCorruptError(
                "PROP_CONFIGURATION_INVALID_JSON"
            ) from exc
        if not isinstance(envelope, Mapping):
            raise PropConfigurationCorruptError(
                "PROP_CONFIGURATION_INVALID_ENVELOPE"
            )
        if envelope.get("schemaVersion") != PROP_CONFIGURATION_STORE_SCHEMA_VERSION:
            raise PropConfigurationCorruptError(
                "PROP_CONFIGURATION_UNSUPPORTED_SCHEMA"
            )
        configurations = envelope.get("configurations")
        if not isinstance(configurations, Mapping):
            raise PropConfigurationCorruptError(
                "PROP_CONFIGURATION_INVALID_ENVELOPE"
            )
        parsed: Dict[str, PropConfiguration] = {}
        for key, value in configurations.items():
            if not isinstance(key, str):
                raise PropConfigurationCorruptError(
                    "PROP_CONFIGURATION_INVALID_KEY"
                )
            try:
                configuration = PropConfiguration.from_dict(value)
            except (TypeError, ValueError) as exc:
                raise PropConfigurationCorruptError(
                    "PROP_CONFIGURATION_INVALID_ENTRY"
                ) from exc
            expected = configuration.key
            if key != expected:
                raise PropConfigurationCorruptError(
                    "PROP_CONFIGURATION_KEY_MISMATCH"
                )
            parsed[key] = configuration
        return parsed

    def _write(self, configurations: Mapping[str, PropConfiguration]) -> None:
        envelope = {
            "schemaVersion": PROP_CONFIGURATION_STORE_SCHEMA_VERSION,
            "configurations": {
                key: configuration.to_dict()
                for key, configuration in configurations.items()
            },
        }
        payload = json.dumps(
            envelope,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        _atomic_write(self._path, payload)

    def load(self) -> PropConfigurationStoreSnapshot:
        with self._lock:
            return PropConfigurationStoreSnapshot(self._read_envelope())

    def get(
        self,
        provider_id: str,
        challenge_id: str,
        phase_id: str,
        account_id: Any,
    ) -> Optional[PropConfiguration]:
        key = configuration_key(
            provider_id,
            challenge_id,
            phase_id,
            normalize_account_id(account_id),
        )
        with self._lock:
            return self._read_envelope().get(key)

    def accounts(self) -> Tuple[str, ...]:
        try:
            return self.load().accounts()
        except PropConfigurationStoreError:
            raise

    def save(
        self,
        *,
        provider_id: str,
        challenge_id: str,
        phase_id: str,
        account_id: Any,
        expected_revision: int,
        contract_rules: Any,
        user_preferences: Any,
    ) -> PropConfiguration:
        if (
            not isinstance(expected_revision, int)
            or isinstance(expected_revision, bool)
            or expected_revision < 0
        ):
            raise ValueError("expectedRevision must be a non-negative integer")
        with self._lock:
            existing = self._read_envelope()
            key = configuration_key(
                provider_id,
                challenge_id,
                phase_id,
                normalize_account_id(account_id),
            )
            current = existing.get(key)
            current_revision = (
                current.configuration_revision if current is not None else 0
            )
            if expected_revision != current_revision:
                raise PropConfigurationConflictError(current_revision)
            now = self._now()
            saved = build_saved_configuration(
                provider_id=provider_id,
                challenge_id=challenge_id,
                phase_id=phase_id,
                account_id=account_id,
                configuration_revision=current_revision + 1,
                contract_rules=contract_rules,
                user_preferences=user_preferences,
                created_at=(
                    current.created_at if current is not None else now
                ),
                now=now,
                existing=current,
            )
            updated = dict(existing)
            updated[key] = saved
            self._write(updated)
            return saved
