"""Atomic, isolated persistence for the INTERNAL PROP PAPER PROFILE.

The profile is stored in its own file. It never shares a file with the NORMAL
money-management configuration or with the external PROP configuration store.
A corrupt file is reported, never silently replaced with defaults.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Mapping, Optional

from .paper_profile import (
    PROFILE_ID,
    PROFILE_SCHEMA_VERSION,
    InternalPaperProfile,
)

STORE_SCHEMA_VERSION = 1
DEFAULT_CONFIG_RELATIVE_PATH = ("logs", "runtime", "prop_paper_profile.json")
CONFIG_PATH_ENVIRONMENT_VARIABLE = "TRADINGAI_PROP_PAPER_PROFILE_PATH"
LOG_DIRECTORY_ENVIRONMENT_VARIABLE = "TRADINGAI_LOG_DIR"


class PaperProfileStoreError(RuntimeError):
    """Safe persistence failure without leaking profile content."""


class PaperProfileCorruptError(PaperProfileStoreError):
    """The persisted profile is unreadable or structurally invalid."""


class PaperProfileRevisionConflict(PaperProfileStoreError):
    def __init__(self, current_revision: int):
        super().__init__("PROFILE_REVISION_CONFLICT")
        self.current_revision = current_revision


def resolve_default_store_path() -> Path:
    override = os.environ.get(CONFIG_PATH_ENVIRONMENT_VARIABLE)
    if isinstance(override, str) and override.strip():
        return Path(override.strip())
    # Production runs the backend from a versioned release directory while the
    # operator-writable runtime root is the stable ``TRADINGAI_LOG_DIR``.  Using
    # the release-relative fallback there would make a saved profile disappear
    # on the next release switch, so the stable root always wins when present.
    log_directory = os.environ.get(LOG_DIRECTORY_ENVIRONMENT_VARIABLE)
    if isinstance(log_directory, str) and log_directory.strip():
        candidate = Path(log_directory.strip())
        if candidate.is_absolute():
            return candidate.joinpath(*DEFAULT_CONFIG_RELATIVE_PATH[1:])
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
        raise PaperProfileStoreError("PROFILE_DIRECTORY_UNAVAILABLE") from exc
    descriptor = None
    temporary = None
    try:
        descriptor, temporary = tempfile.mkstemp(
            prefix=".prop-paper-profile-", suffix=".tmp", dir=str(directory)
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
        raise PaperProfileStoreError("PROFILE_WRITE_FAILED") from exc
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


class PaperProfileStore:
    """Single-profile store. The internal PAPER engine has exactly one profile."""

    def __init__(self, path=None, timestamp_source=None):
        self._path = Path(path if path is not None else resolve_default_store_path())
        self._timestamp_source = timestamp_source or (lambda: datetime.now(timezone.utc))
        self._lock = RLock()

    @property
    def path(self) -> Path:
        return self._path

    def _now(self) -> datetime:
        value = self._timestamp_source()
        if not isinstance(value, datetime) or value.utcoffset() is None:
            raise TypeError("timestamp source must return a timezone-aware datetime")
        return value.astimezone(timezone.utc)

    def exists(self) -> bool:
        return self._path.is_file()

    def load(self) -> Optional[InternalPaperProfile]:
        with self._lock:
            return self._read()

    def _read(self) -> Optional[InternalPaperProfile]:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except (OSError, UnicodeDecodeError) as exc:
            raise PaperProfileCorruptError("PROFILE_UNREADABLE") from exc
        try:
            envelope = json.loads(raw)
        except (json.JSONDecodeError, ValueError) as exc:
            raise PaperProfileCorruptError("PROFILE_INVALID_JSON") from exc
        if not isinstance(envelope, Mapping):
            raise PaperProfileCorruptError("PROFILE_INVALID_ENVELOPE")
        if envelope.get("schemaVersion") != STORE_SCHEMA_VERSION:
            raise PaperProfileCorruptError("PROFILE_UNSUPPORTED_SCHEMA")
        payload = envelope.get("profile")
        if payload is None:
            return None
        if not isinstance(payload, Mapping):
            raise PaperProfileCorruptError("PROFILE_INVALID_ENTRY")
        if payload.get("profileId") != PROFILE_ID:
            raise PaperProfileCorruptError("PROFILE_ID_MISMATCH")
        if payload.get("schemaVersion") not in (None, PROFILE_SCHEMA_VERSION):
            raise PaperProfileCorruptError("PROFILE_UNSUPPORTED_SCHEMA")
        try:
            return InternalPaperProfile.from_dict(payload)
        except (TypeError, ValueError) as exc:
            raise PaperProfileCorruptError("PROFILE_INVALID_ENTRY") from exc

    def _write(self, profile: Optional[InternalPaperProfile]) -> None:
        envelope: dict[str, Any] = {
            "schemaVersion": STORE_SCHEMA_VERSION,
            "profile": None if profile is None else profile.to_dict(),
        }
        payload = json.dumps(
            envelope, ensure_ascii=True, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        _atomic_write(self._path, payload)

    def save(
        self,
        profile: InternalPaperProfile,
        *,
        expected_revision: Optional[int] = None,
    ) -> InternalPaperProfile:
        if expected_revision is not None:
            if type(expected_revision) is not int or expected_revision < 0:
                raise ValueError("expectedRevision must be a non-negative integer")
        with self._lock:
            current = self._read()
            current_revision = current.profile_revision if current is not None else -1
            if expected_revision is not None and expected_revision != current_revision:
                raise PaperProfileRevisionConflict(current_revision)
            self._write(profile)
            return profile

    def clear(self) -> None:
        with self._lock:
            self._write(None)
