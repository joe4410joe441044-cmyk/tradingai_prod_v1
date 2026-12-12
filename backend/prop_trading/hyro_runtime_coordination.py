"""Cross-process coordination between the Hyro runtime and its binding document.

The execution-account binding answers *which* account the route should use.  A
binding mutation is only safe while **no runtime is live anywhere**, because a
live runtime holds an identity captured at START and will keep sending against
it even after the document changes.  Before this module existed the binding
document could be rewritten under a running route, which let ``status`` describe
an account that was not the one receiving orders.

Two durable artifacts fix that:

``runtime lease``
    Written by ``HyroAutomationService.start`` *before* execution authority is
    enabled and removed by ``stop``/detach.  It records the runtime id, the
    captured account id and the captured binding revision, so "is a runtime
    live" and "which account does it actually execute against" are answerable
    from durable state — not from a client-held reference and not from process
    memory.  A second runtime in another process is refused.

``coordination lock``
    One flock per state directory.  ``start`` and every binding mutation take it
    for the *check-then-write* critical section only, which makes the pair
    atomic across processes without holding a lock across the slow provider
    handshake.

Fail-closed rules:

* A lease that cannot be parsed, is unsafe, or comes from a foreign schema
  blocks a binding mutation; it is never treated as absent.
* A lease whose owner process is dead is ``ORPHANED``, not ``ABSENT``.  It is
  cleared only by an explicit operator reconciliation, because a dead process
  may have left an unresolved order behind.
* A lease recorded on another host cannot be probed, so it is treated as
  ``ACTIVE``.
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
import socket
import stat as stat_module
import time
from threading import RLock
from typing import Any, Callable, Iterator, Mapping

LEASE_PATH_ENV = "TRADINGAI_HYRO_RUNTIME_LEASE_PATH"
LEASE_SCHEMA_VERSION = "tradingai-hyro-runtime-lease/v1"
LEASE_DOCUMENT_SCHEMA_VERSION = "tradingai-hyro-runtime-lease-envelope/v1"
LEASE_FILE_NAME = "hyro_runtime_lease.json"
COORDINATION_LOCK_NAME = ".hyro_coordination.lock"
MAX_LEASE_BYTES = 64 * 1024
DEFAULT_LOCK_TIMEOUT = 10.0


class RuntimeLeaseState(str, Enum):
    """Where the runtime lease stands."""

    ABSENT = "ABSENT"
    ACTIVE = "ACTIVE"
    ORPHANED = "ORPHANED"
    CORRUPT = "CORRUPT"
    UNSAFE = "UNSAFE"
    INCOMPATIBLE = "INCOMPATIBLE"


class RuntimeLeaseError(RuntimeError):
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


def _host_identity() -> str:
    try:
        return socket.gethostname() or "UNKNOWN_HOST"
    except OSError:
        return "UNKNOWN_HOST"


def _default_process_alive(pid: int) -> bool | None:
    """Best-effort liveness probe; ``None`` means "cannot tell".

    Only a same-host, positive pid can be probed.  ``PermissionError`` means the
    process exists but belongs to someone else, which still counts as alive.
    """

    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


@dataclass(frozen=True)
class RuntimeLease:
    """One durable record of a live runtime and the account it captured."""

    runtime_id: str
    account_id: str
    binding_revision: int
    acquired_at: str
    pid: int
    host: str
    runtime_state: str = "RUNNING"

    def __post_init__(self) -> None:
        if not isinstance(self.runtime_id, str) or not self.runtime_id.strip():
            raise RuntimeLeaseError("INVALID_RUNTIME_ID")
        if not isinstance(self.account_id, str) or not self.account_id.strip():
            raise RuntimeLeaseError("INVALID_ACCOUNT_ID")
        if (
            not isinstance(self.binding_revision, int)
            or isinstance(self.binding_revision, bool)
            or self.binding_revision < 1
        ):
            raise RuntimeLeaseError("INVALID_BINDING_REVISION")
        if not isinstance(self.pid, int) or isinstance(self.pid, bool) or self.pid <= 0:
            raise RuntimeLeaseError("INVALID_PID")

    def to_dict(self) -> dict[str, Any]:
        return {
            "runtimeId": self.runtime_id,
            "accountId": self.account_id,
            "bindingRevision": self.binding_revision,
            "acquiredAt": self.acquired_at,
            "pid": self.pid,
            "host": self.host,
            "runtimeState": self.runtime_state,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "RuntimeLease":
        if not isinstance(data, Mapping):
            raise RuntimeLeaseError("INVALID_LEASE_PAYLOAD")
        expected = {
            "runtimeId",
            "accountId",
            "bindingRevision",
            "acquiredAt",
            "pid",
            "host",
            "runtimeState",
        }
        if set(data.keys()) != expected:
            raise RuntimeLeaseError("INVALID_LEASE_FIELDS")
        for name in ("runtimeId", "accountId", "acquiredAt", "host", "runtimeState"):
            if not isinstance(data[name], str) or not data[name].strip():
                raise RuntimeLeaseError(f"INVALID_{name.upper()}")
        return cls(
            runtime_id=data["runtimeId"],
            account_id=data["accountId"],
            binding_revision=data["bindingRevision"],
            acquired_at=data["acquiredAt"],
            pid=data["pid"],
            host=data["host"],
            runtime_state=data["runtimeState"],
        )


@dataclass(frozen=True)
class RuntimeLeaseSnapshot:
    """Result of a read; ``lease`` is set whenever a document exists."""

    state: RuntimeLeaseState
    lease: RuntimeLease | None = None
    detail: str | None = None

    @property
    def active(self) -> bool:
        return self.state is RuntimeLeaseState.ACTIVE

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "state": self.state.value,
            "active": self.active,
            # A lease records existence, never permission.
            "grantsAuthority": False,
        }
        if self.lease is not None:
            payload["lease"] = self.lease.to_dict()
        if self.detail:
            payload["detail"] = self.detail
        return payload


def _envelope(payload: Mapping[str, Any]) -> bytes:
    payload_bytes = _canonical_json(dict(payload))
    envelope = {
        "schemaVersion": LEASE_DOCUMENT_SCHEMA_VERSION,
        "digestAlgorithm": "SHA256",
        "payloadSha256": hashlib.sha256(payload_bytes).hexdigest(),
        "payload": payload,
    }
    encoded = _canonical_json(envelope)
    if len(encoded) > MAX_LEASE_BYTES:
        raise RuntimeLeaseError("LEASE_DOCUMENT_TOO_LARGE")
    return encoded


def _validate_directory(directory: Path) -> None:
    try:
        info = os.lstat(directory)
    except FileNotFoundError:
        raise RuntimeLeaseError("LEASE_DIRECTORY_UNAVAILABLE") from None
    except OSError:
        raise RuntimeLeaseError("LEASE_DIRECTORY_UNSAFE") from None
    if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISDIR(info.st_mode):
        raise RuntimeLeaseError("LEASE_DIRECTORY_UNSAFE")


@contextmanager
def coordination_lock(
    directory: Path | str, *, timeout: float = DEFAULT_LOCK_TIMEOUT
) -> Iterator[None]:
    """Exclusive advisory lock shared by START/STOP and binding mutations.

    The lock is a file lock, so it excludes other *processes* as well as other
    threads.  Callers hold it only for a check-then-write critical section; it
    must never be held across a provider call.
    """

    target = Path(directory)
    _validate_directory(target)
    lock_path = target / COORDINATION_LOCK_NAME
    flags = os.O_WRONLY | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(str(lock_path), flags, 0o600)
    except OSError:
        raise RuntimeLeaseError("COORDINATION_LOCK_UNAVAILABLE") from None
    try:
        os.fchmod(descriptor, 0o600)
        deadline = time.monotonic() + float(timeout)
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeLeaseError("COORDINATION_LOCK_TIMEOUT") from None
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


class HyroRuntimeLeaseStore:
    """Single-document durable lease with flock, CAS and digest sealing."""

    def __init__(
        self,
        path: Path | str,
        *,
        lock_timeout: float = DEFAULT_LOCK_TIMEOUT,
        process_alive: Callable[[int], bool | None] | None = None,
        host: str | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        candidate = Path(path)
        if not candidate.is_absolute():
            raise ValueError("runtime lease path must be absolute")
        self.path = candidate
        self.lock_timeout = float(lock_timeout)
        self._process_alive = process_alive or _default_process_alive
        self._host = host or _host_identity()
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._thread_lock = RLock()

    # ---------------------------------------------------------------- reading
    def read(self) -> RuntimeLeaseSnapshot:
        with self._thread_lock:
            return self._read_locked()

    def _read_locked(self) -> RuntimeLeaseSnapshot:
        try:
            info = os.lstat(self.path)
        except FileNotFoundError:
            return RuntimeLeaseSnapshot(RuntimeLeaseState.ABSENT)
        except OSError:
            return RuntimeLeaseSnapshot(
                RuntimeLeaseState.UNSAFE, detail="LEASE_STAT_FAILED"
            )
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
            return RuntimeLeaseSnapshot(
                RuntimeLeaseState.UNSAFE, detail="LEASE_NOT_REGULAR_FILE"
            )
        if info.st_mode & 0o077:
            return RuntimeLeaseSnapshot(
                RuntimeLeaseState.UNSAFE, detail="LEASE_PERMISSIONS_UNSAFE"
            )
        if info.st_size > MAX_LEASE_BYTES:
            return RuntimeLeaseSnapshot(
                RuntimeLeaseState.CORRUPT, detail="LEASE_DOCUMENT_TOO_LARGE"
            )
        try:
            raw = self.path.read_bytes()
        except OSError:
            return RuntimeLeaseSnapshot(
                RuntimeLeaseState.UNSAFE, detail="LEASE_READ_FAILED"
            )
        try:
            envelope = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return RuntimeLeaseSnapshot(
                RuntimeLeaseState.CORRUPT, detail="LEASE_INVALID_JSON"
            )
        if not isinstance(envelope, Mapping):
            return RuntimeLeaseSnapshot(
                RuntimeLeaseState.CORRUPT, detail="LEASE_INVALID_ENVELOPE"
            )
        if envelope.get("schemaVersion") != LEASE_DOCUMENT_SCHEMA_VERSION:
            return RuntimeLeaseSnapshot(
                RuntimeLeaseState.INCOMPATIBLE, detail="LEASE_UNSUPPORTED_SCHEMA"
            )
        if set(envelope.keys()) != {
            "schemaVersion",
            "digestAlgorithm",
            "payloadSha256",
            "payload",
        }:
            return RuntimeLeaseSnapshot(
                RuntimeLeaseState.CORRUPT, detail="LEASE_INVALID_ENVELOPE"
            )
        if envelope.get("digestAlgorithm") != "SHA256":
            return RuntimeLeaseSnapshot(
                RuntimeLeaseState.CORRUPT, detail="LEASE_UNSUPPORTED_DIGEST"
            )
        payload = envelope.get("payload")
        if not isinstance(payload, Mapping):
            return RuntimeLeaseSnapshot(
                RuntimeLeaseState.CORRUPT, detail="LEASE_INVALID_PAYLOAD"
            )
        expected = hashlib.sha256(_canonical_json(dict(payload))).hexdigest()
        recorded = envelope.get("payloadSha256")
        if not isinstance(recorded, str) or not hmac.compare_digest(expected, recorded):
            return RuntimeLeaseSnapshot(
                RuntimeLeaseState.CORRUPT, detail="LEASE_DIGEST_MISMATCH"
            )
        try:
            lease = RuntimeLease.from_dict(payload)
        except RuntimeLeaseError as error:
            return RuntimeLeaseSnapshot(
                RuntimeLeaseState.CORRUPT, detail=error.safe_code
            )
        return RuntimeLeaseSnapshot(self._liveness_state(lease), lease)

    def _liveness_state(self, lease: RuntimeLease) -> RuntimeLeaseState:
        """ACTIVE unless this host can prove the owner process is gone."""

        if lease.host != self._host:
            # A runtime on another host still owns this state directory.
            return RuntimeLeaseState.ACTIVE
        alive = self._process_alive(lease.pid)
        if alive is False:
            return RuntimeLeaseState.ORPHANED
        if alive is True:
            return RuntimeLeaseState.ACTIVE
        # Cannot probe (bad pid/permission/OS error): fail closed.
        return RuntimeLeaseState.ACTIVE

    # ---------------------------------------------------------------- writing
    def _write(self, payload: Mapping[str, Any]) -> None:
        _validate_directory(self.path.parent)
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
            raise RuntimeLeaseError("LEASE_WRITE_FAILED") from None
        finally:
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except OSError:
                    pass

    def _unlink(self) -> None:
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            return
        except OSError:
            raise RuntimeLeaseError("LEASE_WRITE_FAILED") from None
        dir_flags = getattr(os, "O_DIRECTORY", 0) | os.O_RDONLY
        try:
            dir_fd = os.open(str(self.path.parent), dir_flags)
        except OSError:
            return
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)

    def acquire(
        self,
        *,
        account_id: str,
        binding_revision: int,
        runtime_id: str,
        pid: int | None = None,
        runtime_state: str = "RUNNING",
    ) -> RuntimeLeaseSnapshot:
        """Take the single runtime slot; refuse when any lease exists.

        The caller is expected to hold :func:`coordination_lock` so the
        check-then-write pair is atomic with a concurrent binding mutation.
        """

        with self._thread_lock:
            current = self._read_locked()
            if current.state is not RuntimeLeaseState.ABSENT:
                raise RuntimeLeaseError(
                    "HYRO_EXECUTION_RUNTIME_LEASE_ACTIVE"
                    if current.state is RuntimeLeaseState.ACTIVE
                    else "HYRO_EXECUTION_RUNTIME_LEASE_UNTRUSTED"
                    if current.state
                    in {
                        RuntimeLeaseState.CORRUPT,
                        RuntimeLeaseState.UNSAFE,
                        RuntimeLeaseState.INCOMPATIBLE,
                    }
                    else "HYRO_EXECUTION_RUNTIME_LEASE_ORPHANED"
                )
            lease = RuntimeLease(
                runtime_id=runtime_id,
                account_id=account_id,
                binding_revision=binding_revision,
                acquired_at=_utc(self._clock()),
                pid=pid if pid is not None else os.getpid(),
                host=self._host,
                runtime_state=runtime_state,
            )
            self._write(lease.to_dict())
            return RuntimeLeaseSnapshot(RuntimeLeaseState.ACTIVE, lease)

    def release(self, *, runtime_id: str | None = None) -> bool:
        """Remove the lease; only the owning runtime id may do so."""

        with self._thread_lock:
            current = self._read_locked()
            if current.lease is None:
                # Nothing recorded means nothing to release.
                return current.state is RuntimeLeaseState.ABSENT
            if runtime_id is not None and current.lease.runtime_id != runtime_id:
                return False
            self._unlink()
            return True

    def clear_orphan(
        self, *, expected_runtime_id: str | None = None
    ) -> tuple[str, RuntimeLeaseSnapshot]:
        """Operator reconciliation of a lease whose owner process is gone.

        Returns ``(status, snapshot)`` where status is ``CLEARED``,
        ``NOT_ORPHANED`` or ``RUNTIME_ID_MISMATCH``.  An active lease is never
        cleared by this call.
        """

        with self._thread_lock:
            current = self._read_locked()
            if current.state is RuntimeLeaseState.ABSENT:
                return "ABSENT", current
            if current.lease is not None and expected_runtime_id is not None:
                if current.lease.runtime_id != expected_runtime_id:
                    return "RUNTIME_ID_MISMATCH", current
            if current.state is not RuntimeLeaseState.ORPHANED:
                return "NOT_ORPHANED", current
            self._unlink()
            return "CLEARED", self._read_locked()


def resolve_runtime_lease_path(binding_path: Path | None = None) -> Path | None:
    """Absolute lease path, or ``None`` when there is no durable root.

    Precedence, chosen so the lease always shares a directory with the binding
    document it coordinates with:

    1. ``TRADINGAI_HYRO_RUNTIME_LEASE_PATH`` when absolute.
    2. the directory of the resolved binding document.
    3. ``<TRADINGAI_HYRO_STATE_DIR>`` when that shared root is configured.
    """

    raw = os.environ.get(LEASE_PATH_ENV)
    if raw:
        candidate = Path(raw.strip())
        if candidate.is_absolute():
            return candidate
    if binding_path is not None:
        return Path(binding_path).parent / LEASE_FILE_NAME
    from backend.prop_trading.execution_account_binding import resolve_binding_path

    resolved = resolve_binding_path()
    if resolved is not None:
        return resolved.parent / LEASE_FILE_NAME
    return None


def resolve_lease_store(
    binding_path: Path | None = None,
) -> HyroRuntimeLeaseStore | None:
    path = resolve_runtime_lease_path(binding_path)
    return HyroRuntimeLeaseStore(path) if path is not None else None


def binding_mutation_block(
    *, lease: RuntimeLeaseSnapshot | None, in_process_bound: bool
) -> str | None:
    """Return the block code for a binding mutation, or ``None`` when allowed.

    The whitelist is deliberately narrow: a mutation is allowed only when the
    runtime is proven stopped (no lease) *and* this process holds no bound
    manager.  Everything else — a live runtime, an orphaned runtime, an
    untrusted document, or an unreadable state — refuses.
    """

    if in_process_bound:
        return "HYRO_EXECUTION_BINDING_RUNTIME_ACTIVE"
    if lease is None:
        # No durable placeholder at all: the caller cannot prove "stopped", so
        # it must not mutate.  This mirrors the binding store's UNCONFIGURED
        # behaviour and keeps the gate fail-closed rather than optimistic.
        return "HYRO_EXECUTION_BINDING_COORDINATION_UNAVAILABLE"
    if lease.state is RuntimeLeaseState.ABSENT:
        return None
    if lease.state is RuntimeLeaseState.ACTIVE:
        return "HYRO_EXECUTION_BINDING_RUNTIME_ACTIVE"
    if lease.state is RuntimeLeaseState.ORPHANED:
        return "HYRO_EXECUTION_RUNTIME_LEASE_ORPHANED"
    return "HYRO_EXECUTION_RUNTIME_LEASE_UNTRUSTED"


__all__ = [
    "COORDINATION_LOCK_NAME",
    "DEFAULT_LOCK_TIMEOUT",
    "HyroRuntimeLeaseStore",
    "LEASE_PATH_ENV",
    "LEASE_SCHEMA_VERSION",
    "RuntimeLease",
    "RuntimeLeaseError",
    "RuntimeLeaseSnapshot",
    "RuntimeLeaseState",
    "binding_mutation_block",
    "coordination_lock",
    "resolve_lease_store",
    "resolve_runtime_lease_path",
]
