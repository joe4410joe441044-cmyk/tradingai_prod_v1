"""Durable, explicit binding between the Hyro route and one registered account.

The account registry records *what the operator owns*.  It deliberately
contains no runtime authority.  This module records the separate, narrower
fact the execution route needs: **which single registered PROP account the
Hyro BOT/MANUAL route is currently bound to**.

Three properties matter and are enforced here:

1. *Explicit*: the binding is written by an operator action, never derived from
   a display selection, a list order, or "the only account".
2. *Durable and release independent*: the document lives under an absolute,
   operator-supplied path so a release switch cannot silently rebind the route.
3. *No authority*: binding an account grants nothing.  It only names the
   identity that the existing safety gates will then evaluate.  Every gate
   (protection capability, available margin, instrument eligibility, PROP
   rules, durable journal) still has to pass on its own.

Fail-closed rules:

* When the store is not configured the status is ``UNCONFIGURED`` and the
  execution route refuses to start rather than falling back to a constant.
* A corrupt, unsafe, or foreign-schema document is reported and refuses
  binding and starting.  It is never silently repaired.
* A cleared binding stays monotonic: the revision increases and the account id
  becomes ``None``, so a replay of an older bind request conflicts instead of
  resurrecting a stale account.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import stat as stat_module
from contextlib import contextmanager
from threading import RLock
import time
from typing import Any, Iterator, Mapping

from backend.accounts.models import (
    ACCOUNT_IDENTITY_SCHEMA_VERSION,
    AccountId,
    AccountIdentity,
    AccountLifecycleState,
    AccountType,
    ExecutionMode,
    ExecutionVenue,
    PropPhase,
    PropProgram,
)

BINDING_SCHEMA_VERSION = "tradingai-hyro-execution-binding/v1"
BINDING_DOCUMENT_SCHEMA_VERSION = "tradingai-hyro-execution-binding-envelope/v1"
BINDING_PATH_ENV = "TRADINGAI_HYRO_EXECUTION_BINDING_PATH"
MAX_BINDING_BYTES = 64 * 1024
BINDING_FILE_NAME = "hyro_execution_account_binding.json"
BINDING_LOCK_NAME = ".hyro_execution_account_binding.lock"
BINDING_PREVIOUS_SUFFIX = ".previous.json"

_ACCOUNT_ID_RE = re.compile(r"^acc_[0-9a-f]{32}$")


class BindingState(str, Enum):
    """Where the binding document stands."""

    UNCONFIGURED = "UNCONFIGURED"
    ABSENT = "ABSENT"
    BOUND = "BOUND"
    CLEARED = "CLEARED"
    CORRUPT = "CORRUPT"
    UNSAFE = "UNSAFE"
    INCOMPATIBLE = "INCOMPATIBLE"


class BindingMutationStatus(str, Enum):
    SAVED = "SAVED"
    IDEMPOTENT_REPLAY = "IDEMPOTENT_REPLAY"
    REVISION_MISMATCH = "REVISION_MISMATCH"
    UNCONFIGURED = "UNCONFIGURED"
    FAILED = "FAILED"
    COMMIT_STATE_UNKNOWN = "COMMIT_STATE_UNKNOWN"


class ExecutionAccountBindingError(RuntimeError):
    """Safe, code-only failure; never carries account content."""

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


def _parse_enum(enum_type, name: str, value: object):
    if not isinstance(value, str) or not value.strip():
        raise ExecutionAccountBindingError(f"INVALID_{name.upper()}")
    try:
        return enum_type(value)
    except ValueError:
        raise ExecutionAccountBindingError(f"INVALID_{name.upper()}") from None


@dataclass(frozen=True)
class ExecutionAccountBinding:
    """One immutable record of the operator's explicit choice."""

    account_id: str
    account_type: AccountType
    execution_mode: ExecutionMode
    execution_venue: ExecutionVenue
    prop_program: PropProgram
    prop_phase: PropPhase
    binding_revision: int
    bound_at: str
    source: str = "OPERATOR_EXPLICIT"

    def __post_init__(self) -> None:
        if not _ACCOUNT_ID_RE.fullmatch(self.account_id):
            raise ExecutionAccountBindingError("INVALID_ACCOUNT_ID")
        if self.account_type is not AccountType.PROP:
            # The Hyro route is PROP only.  A NORMAL account must never be
            # bound here; NORMAL keeps its own KuCoin route.
            raise ExecutionAccountBindingError("BINDING_ACCOUNT_NOT_PROP")
        if self.execution_mode is not ExecutionMode.EXTERNAL_SIMULATION:
            raise ExecutionAccountBindingError("BINDING_MODE_INVALID")
        if self.execution_venue is not ExecutionVenue.HYRO_MCP:
            raise ExecutionAccountBindingError("BINDING_VENUE_INVALID")
        if (
            not isinstance(self.binding_revision, int)
            or isinstance(self.binding_revision, bool)
            or self.binding_revision < 1
        ):
            raise ExecutionAccountBindingError("INVALID_BINDING_REVISION")

    def identity(self) -> AccountIdentity:
        """Project the binding into the shared account identity type."""

        moment = datetime.now(timezone.utc)
        return AccountIdentity(
            schema_version=ACCOUNT_IDENTITY_SCHEMA_VERSION,
            account_id=AccountId(self.account_id),
            account_type=self.account_type,
            execution_mode=self.execution_mode,
            execution_venue=self.execution_venue,
            lifecycle_state=AccountLifecycleState.REGISTERED,
            revision=1,
            created_at=moment,
            updated_at=moment,
            prop_program=self.prop_program,
            prop_phase=self.prop_phase,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "accountId": self.account_id,
            "accountType": self.account_type.value,
            "executionMode": self.execution_mode.value,
            "executionVenue": self.execution_venue.value,
            "propProgram": self.prop_program.value,
            "propPhase": self.prop_phase.value,
            "bindingRevision": self.binding_revision,
            "boundAt": self.bound_at,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "ExecutionAccountBinding":
        if not isinstance(data, Mapping):
            raise ExecutionAccountBindingError("INVALID_BINDING_PAYLOAD")
        expected = {
            "accountId",
            "accountType",
            "executionMode",
            "executionVenue",
            "propProgram",
            "propPhase",
            "bindingRevision",
            "boundAt",
            "source",
        }
        if set(data.keys()) != expected:
            raise ExecutionAccountBindingError("INVALID_BINDING_FIELDS")
        bound_at = data["boundAt"]
        if not isinstance(bound_at, str) or not bound_at.strip():
            raise ExecutionAccountBindingError("INVALID_BOUND_AT")
        revision = data["bindingRevision"]
        if not isinstance(revision, int) or isinstance(revision, bool):
            raise ExecutionAccountBindingError("INVALID_BINDING_REVISION")
        return cls(
            account_id=data["accountId"],
            account_type=_parse_enum(AccountType, "account_type", data["accountType"]),
            execution_mode=_parse_enum(
                ExecutionMode, "execution_mode", data["executionMode"]
            ),
            execution_venue=_parse_enum(
                ExecutionVenue, "execution_venue", data["executionVenue"]
            ),
            prop_program=_parse_enum(
                PropProgram, "prop_program", data["propProgram"]
            ),
            prop_phase=_parse_enum(PropPhase, "prop_phase", data["propPhase"]),
            binding_revision=revision,
            bound_at=bound_at,
            source=str(data["source"]),
        )


@dataclass(frozen=True)
class BindingSnapshot:
    """Result of a read; ``binding`` is None unless the state is BOUND."""

    state: BindingState
    binding: ExecutionAccountBinding | None
    binding_revision: int
    cleared_at: str | None = None
    detail: str | None = None

    @property
    def bound(self) -> bool:
        return self.state is BindingState.BOUND and self.binding is not None

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "state": self.state.value,
            "bound": self.bound,
            "bindingRevision": self.binding_revision,
            "accountId": self.binding.account_id if self.binding else None,
            "clearedAt": self.cleared_at,
            # Binding never confers authority; it only names an identity.
            "grantsAuthority": False,
            "displaySelectionBound": False,
        }
        if self.binding is not None:
            payload["binding"] = self.binding.to_dict()
        if self.detail:
            payload["detail"] = self.detail
        return payload


def _envelope(payload: Mapping[str, Any]) -> bytes:
    payload_bytes = _canonical_json(dict(payload))
    envelope = {
        "schemaVersion": BINDING_DOCUMENT_SCHEMA_VERSION,
        "digestAlgorithm": "SHA256",
        "payloadSha256": hashlib.sha256(payload_bytes).hexdigest(),
        "payload": payload,
    }
    encoded = _canonical_json(envelope)
    if len(encoded) > MAX_BINDING_BYTES:
        raise ExecutionAccountBindingError("BINDING_DOCUMENT_TOO_LARGE")
    return encoded


class ExecutionAccountBindingStore:
    """Single-document durable store with flock, CAS and digest sealing."""

    def __init__(self, path: Path | str, *, lock_timeout: float = 10.0) -> None:
        candidate = Path(path)
        if not candidate.is_absolute():
            raise ValueError("execution binding path must be absolute")
        self.path = candidate
        self.lock_path = candidate.with_name(BINDING_LOCK_NAME)
        self.previous_path = candidate.with_name(
            candidate.name.replace(".json", "") + BINDING_PREVIOUS_SUFFIX
        )
        self.lock_timeout = float(lock_timeout)
        self._thread_lock = RLock()

    # ------------------------------------------------------------ primitives
    @contextmanager
    def _locked(self) -> Iterator[None]:
        """Exclusive advisory lock across threads *and* processes.

        The in-process ``RLock`` alone cannot stop two workers from both
        passing the revision check and then writing; the last writer would win
        and the revision would not strictly increase.
        """

        with self._thread_lock:
            self._validate_directory()
            flags = os.O_WRONLY | os.O_CREAT
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            try:
                descriptor = os.open(str(self.lock_path), flags, 0o600)
            except OSError:
                raise ExecutionAccountBindingError(
                    "BINDING_LOCK_UNAVAILABLE"
                ) from None
            try:
                deadline = time.monotonic() + self.lock_timeout
                while True:
                    try:
                        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise ExecutionAccountBindingError(
                                "BINDING_LOCK_TIMEOUT"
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

    def _validate_directory(self) -> Path:
        directory = self.path.parent
        try:
            info = os.lstat(directory)
        except FileNotFoundError:
            raise ExecutionAccountBindingError(
                "BINDING_DIRECTORY_UNAVAILABLE"
            ) from None
        except OSError:
            raise ExecutionAccountBindingError("BINDING_DIRECTORY_UNSAFE") from None
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISDIR(info.st_mode):
            raise ExecutionAccountBindingError("BINDING_DIRECTORY_UNSAFE")
        if info.st_mode & 0o077:
            raise ExecutionAccountBindingError("BINDING_DIRECTORY_PERMISSIONS_UNSAFE")
        return directory

    def _read_document(
        self,
    ) -> tuple[dict[str, Any] | None, BindingState | None, str | None]:
        """Return ``(payload, error_state, detail)``.

        ``error_state`` is None when the envelope was structurally valid; the
        caller then decides BOUND/CLEARED/CORRUPT from the payload itself.
        """

        try:
            info = os.lstat(self.path)
        except FileNotFoundError:
            return None, BindingState.ABSENT, None
        except OSError:
            return None, BindingState.UNSAFE, "BINDING_STAT_FAILED"
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
            return None, BindingState.UNSAFE, "BINDING_NOT_REGULAR_FILE"
        if info.st_mode & 0o077:
            return None, BindingState.UNSAFE, "BINDING_PERMISSIONS_UNSAFE"
        if info.st_size > MAX_BINDING_BYTES:
            return None, BindingState.CORRUPT, "BINDING_DOCUMENT_TOO_LARGE"
        try:
            raw = self.path.read_bytes()
        except OSError:
            return None, BindingState.UNSAFE, "BINDING_READ_FAILED"
        try:
            envelope = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None, BindingState.CORRUPT, "BINDING_INVALID_JSON"
        if not isinstance(envelope, Mapping):
            return None, BindingState.CORRUPT, "BINDING_INVALID_ENVELOPE"
        if envelope.get("schemaVersion") != BINDING_DOCUMENT_SCHEMA_VERSION:
            return None, BindingState.INCOMPATIBLE, "BINDING_UNSUPPORTED_SCHEMA"
        if set(envelope.keys()) != {
            "schemaVersion",
            "digestAlgorithm",
            "payloadSha256",
            "payload",
        }:
            return None, BindingState.CORRUPT, "BINDING_INVALID_ENVELOPE"
        if envelope.get("digestAlgorithm") != "SHA256":
            return None, BindingState.CORRUPT, "BINDING_UNSUPPORTED_DIGEST"
        payload = envelope.get("payload")
        if not isinstance(payload, Mapping):
            return None, BindingState.CORRUPT, "BINDING_INVALID_PAYLOAD"
        expected = hashlib.sha256(_canonical_json(dict(payload))).hexdigest()
        recorded = envelope.get("payloadSha256")
        if not isinstance(recorded, str) or not hmac.compare_digest(expected, recorded):
            return None, BindingState.CORRUPT, "BINDING_DIGEST_MISMATCH"
        return dict(payload), None, None

    # ------------------------------------------------------------------ read
    def read(self) -> BindingSnapshot:
        with self._thread_lock:
            payload, error_state, detail = self._read_document()
            if payload is None:
                state = error_state or BindingState.CORRUPT
                return BindingSnapshot(
                    state=state, binding=None, binding_revision=0, detail=detail
                )
            revision = payload.get("bindingRevision")
            if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
                return BindingSnapshot(
                    state=BindingState.CORRUPT,
                    binding=None,
                    binding_revision=0,
                    detail="BINDING_INVALID_REVISION",
                )
            account_id = payload.get("accountId")
            cleared_at = payload.get("clearedAt")
            if account_id is None:
                return BindingSnapshot(
                    state=BindingState.CLEARED,
                    binding=None,
                    binding_revision=revision,
                    cleared_at=cleared_at if isinstance(cleared_at, str) else None,
                )
            try:
                binding = ExecutionAccountBinding.from_dict(payload)
            except ExecutionAccountBindingError as error:
                return BindingSnapshot(
                    state=BindingState.CORRUPT,
                    binding=None,
                    binding_revision=revision,
                    detail=error.safe_code,
                )
            if binding.binding_revision != revision:
                return BindingSnapshot(
                    state=BindingState.CORRUPT,
                    binding=None,
                    binding_revision=revision,
                    detail="BINDING_REVISION_INCONSISTENT",
                )
            return BindingSnapshot(
                state=BindingState.BOUND,
                binding=binding,
                binding_revision=revision,
                cleared_at=None,
            )

    # ----------------------------------------------------------------- write
    def _write(self, payload: Mapping[str, Any]) -> None:
        self._validate_directory()
        raw = _envelope(payload)
        self._write_file(self.previous_path, raw, commit_target=False)
        self._write_file(self.path, raw, commit_target=True)

    def _write_file(self, target: Path, raw: bytes, *, commit_target: bool) -> None:
        temporary = target.with_name(f".{target.name}.tmp")
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = None
        try:
            descriptor = os.open(temporary, flags, 0o600)
            os.fchmod(descriptor, 0o600)
            view = memoryview(raw)
            while view:
                written = os.write(descriptor, view)
                view = view[written:]
            os.fsync(descriptor)
            os.close(descriptor)
            descriptor = None
            os.replace(temporary, target)
            os.chmod(target, 0o600, follow_symlinks=False)
            directory = target.parent
            dir_flags = getattr(os, "O_DIRECTORY", 0) | os.O_RDONLY
            dir_fd = os.open(str(directory), dir_flags)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            raise ExecutionAccountBindingError(
                "BINDING_WRITE_FAILED"
            ) from None
        finally:
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except OSError:
                    pass

    def bind(
        self,
        *,
        account_id: str,
        account_type: AccountType,
        execution_mode: ExecutionMode,
        execution_venue: ExecutionVenue,
        prop_program: PropProgram,
        prop_phase: PropPhase,
        expected_revision: int,
        now: datetime | None = None,
    ) -> tuple[BindingMutationStatus, BindingSnapshot]:
        if (
            not isinstance(expected_revision, int)
            or isinstance(expected_revision, bool)
            or expected_revision < 0
        ):
            raise ExecutionAccountBindingError("INVALID_EXPECTED_REVISION")
        with self._locked():
            current = self.read()
            if current.state in {
                BindingState.CORRUPT,
                BindingState.UNSAFE,
                BindingState.INCOMPATIBLE,
            }:
                raise ExecutionAccountBindingError(
                    f"BINDING_STORE_{current.state.value}"
                )
            if expected_revision != current.binding_revision:
                return BindingMutationStatus.REVISION_MISMATCH, current
            existing = current.binding
            if (
                existing is not None
                and existing.account_id == account_id
                and existing.account_type is account_type
                and existing.execution_mode is execution_mode
                and existing.execution_venue is execution_venue
                and existing.prop_program is prop_program
                and existing.prop_phase is prop_phase
            ):
                return BindingMutationStatus.IDEMPOTENT_REPLAY, current
            binding = ExecutionAccountBinding(
                account_id=account_id,
                account_type=account_type,
                execution_mode=execution_mode,
                execution_venue=execution_venue,
                prop_program=prop_program,
                prop_phase=prop_phase,
                binding_revision=current.binding_revision + 1,
                bound_at=_utc(now),
            )
            try:
                self._write(binding.to_dict())
            except ExecutionAccountBindingError:
                raise
            return BindingMutationStatus.SAVED, self.read()

    def clear(
        self, *, expected_revision: int, now: datetime | None = None
    ) -> tuple[BindingMutationStatus, BindingSnapshot]:
        if (
            not isinstance(expected_revision, int)
            or isinstance(expected_revision, bool)
            or expected_revision < 0
        ):
            raise ExecutionAccountBindingError("INVALID_EXPECTED_REVISION")
        with self._locked():
            current = self.read()
            if current.state in {
                BindingState.CORRUPT,
                BindingState.UNSAFE,
                BindingState.INCOMPATIBLE,
            }:
                raise ExecutionAccountBindingError(
                    f"BINDING_STORE_{current.state.value}"
                )
            if current.state is BindingState.CLEARED:
                if expected_revision != current.binding_revision:
                    return BindingMutationStatus.REVISION_MISMATCH, current
                return BindingMutationStatus.IDEMPOTENT_REPLAY, current
            if expected_revision != current.binding_revision:
                return BindingMutationStatus.REVISION_MISMATCH, current
            payload = {
                "accountId": None,
                "bindingRevision": current.binding_revision + 1,
                "clearedAt": _utc(now),
            }
            self._write(payload)
            return BindingMutationStatus.SAVED, self.read()


def resolve_binding_path() -> Path | None:
    """Absolute configured path, or ``None`` when no durable root exists.

    Precedence:

    1. ``TRADINGAI_HYRO_EXECUTION_BINDING_PATH`` when absolute.
    2. ``<TRADINGAI_HYRO_STATE_DIR>/hyro_execution_account_binding.json`` when
       that shared root is configured.

    A relative value is ignored rather than resolved against the release
    directory, because a release switch would then silently move the execution
    binding.  When neither is available the route has no durable place to
    record an explicit choice, so it reports UNCONFIGURED and the execution
    entry point refuses to start rather than falling back to a constant.
    """

    raw = os.environ.get(BINDING_PATH_ENV)
    if raw:
        candidate = Path(raw.strip())
        if candidate.is_absolute():
            return candidate
    from backend.prop_trading.hyro_state_paths import (
        hyro_state_root,
        hyro_state_root_is_configured,
    )

    if hyro_state_root_is_configured():
        return hyro_state_root() / BINDING_FILE_NAME
    return None


def resolve_store() -> ExecutionAccountBindingStore | None:
    """Store for the configured path, else ``None`` (=> UNCONFIGURED)."""

    path = resolve_binding_path()
    return ExecutionAccountBindingStore(path) if path is not None else None


def unconfigured_snapshot() -> BindingSnapshot:
    return BindingSnapshot(
        state=BindingState.UNCONFIGURED,
        binding=None,
        binding_revision=0,
        detail="HYRO_EXECUTION_BINDING_UNCONFIGURED",
    )


def registry_eligibility(
    binding: ExecutionAccountBinding, account_projection: Mapping[str, Any]
) -> str | None:
    """Return a block code when a registry record cannot be the bound account.

    The binding document is the operator's *intent*.  The registry is the
    source of truth for what the account actually is, so both have to agree
    before the route may use it.
    """

    if account_projection.get("accountType") != AccountType.PROP.value:
        return "HYRO_EXECUTION_ACCOUNT_NOT_PROP"
    if account_projection.get("executionVenue") != ExecutionVenue.HYRO_MCP.value:
        return "HYRO_EXECUTION_VENUE_MISMATCH"
    lifecycle = account_projection.get("lifecycleState")
    if lifecycle in {
        AccountLifecycleState.RETIRED.value,
        AccountLifecycleState.DISABLED.value,
    }:
        return "HYRO_EXECUTION_ACCOUNT_INACTIVE"
    if account_projection.get("program") != binding.prop_program.value:
        return "HYRO_EXECUTION_ACCOUNT_PROGRAM_MISMATCH"
    if account_projection.get("phase") != binding.prop_phase.value:
        return "HYRO_EXECUTION_ACCOUNT_PHASE_MISMATCH"
    return None


__all__ = [
    "BINDING_PATH_ENV",
    "BindingMutationStatus",
    "BindingSnapshot",
    "BindingState",
    "ExecutionAccountBinding",
    "ExecutionAccountBindingError",
    "ExecutionAccountBindingStore",
    "registry_eligibility",
    "resolve_binding_path",
    "resolve_store",
    "unconfigured_snapshot",
]
