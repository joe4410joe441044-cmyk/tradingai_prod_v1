"""Durable pre-send / result journal for the Hyro external execution boundary.

The bounded trial runner already proves that a new order was attempted with an
``O_EXCL`` marker.  The BOT / MANUAL engine route reuses the same idea here so a
process kill, an ACK loss, or a transport exception can never be mistaken for
"nothing was sent" after a restart.

Contract:

* ``record_started`` writes an exclusive, owner-only marker *immediately before*
  the single submission call.  It raises ``FileExistsError`` on replay, so the
  same client order id can never be sent twice.
* ``record_result`` enriches the marker with the observed outcome.  It never
  deletes the file; the file is the durable proof.
* ``blocker`` reports an unresolved prior execution for the same trial binding.
  A new client order id is not a way to bypass it.
* ``reconcile`` may only clear an entry when a *complete* read of the venue
  orders proves the order exists or is absent.  A failed or partial read leaves
  the entry unresolved (fail closed).

No credential or raw account identifier is ever written.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
from typing import Any, Callable, Mapping

from backend.prop_trading.hyro_venue_reader import validate_observation

JOURNAL_VERSION = 1
JOURNAL_PREFIX = "cc_hyro_exec_"
JOURNAL_SUFFIX = "_send_attempt.json"
JOURNAL_GLOB = f"{JOURNAL_PREFIX}*{JOURNAL_SUFFIX}"

PHASE_SEND_STARTED = "SEND_STARTED"
PHASE_RESULT_RECORDED = "RESULT_RECORDED"
PHASE_RECONCILED = "RECONCILED"

RECONCILIATION_CONFIRMED_OPEN = "CONFIRMED_OPEN"
RECONCILIATION_CONFIRMED_ABSENT = "CONFIRMED_ABSENT"
RECONCILIATION_UNRESOLVED = "UNRESOLVED"

STATUS_UNRESOLVED = "UNRESOLVED"
STATUS_RESOLVED = "RESOLVED"

# A client order id becomes part of a filename; keep it to a safe alphabet.
_SAFE_CLIENT_ORDER_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SAFE_BINDING = re.compile(r"^[A-Za-z0-9._-]{0,64}$")
MAX_JOURNAL_BYTES = 64 * 1024

_RESOLVED_ORDER_STATES = frozenset({"REJECTED"})


class HyroExecutionJournalError(RuntimeError):
    """Journal could not be read or written; callers must fail closed."""

    def __init__(self, safe_code: str) -> None:
        self.safe_code = safe_code
        super().__init__(safe_code)


@dataclass(frozen=True)
class ReconciliationOutcome:
    client_order_id: str
    status: str
    code: str
    venue_order_id: str | None = None
    observed_at: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "clientOrderId": self.client_order_id,
            "status": self.status,
            "code": self.code,
            "venueOrderId": self.venue_order_id,
            "observedAt": self.observed_at,
        }


@dataclass(frozen=True)
class ReconciliationReport:
    status: str
    entries: tuple[ReconciliationOutcome, ...]
    unresolved_count: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "unresolvedCount": self.unresolved_count,
            "entries": [entry.as_dict() for entry in self.entries],
        }


def _utc(value: datetime | None) -> str:
    moment = (value or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return moment.isoformat().replace("+00:00", "Z")


def _text(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


class HyroExecutionJournal:
    """One owner-only directory of immutable pre-send markers."""

    def __init__(self, directory: Path | None) -> None:
        self.directory = Path(directory) if directory is not None else None

    # ------------------------------------------------------------------ paths

    def path_for(self, client_order_id: str) -> Path:
        if self.directory is None:
            raise HyroExecutionJournalError("HYRO_JOURNAL_UNAVAILABLE")
        if not isinstance(client_order_id, str) or not _SAFE_CLIENT_ORDER_ID.match(
            client_order_id
        ):
            raise HyroExecutionJournalError("HYRO_CLIENT_ORDER_ID_INVALID")
        return self.directory / f"{JOURNAL_PREFIX}{client_order_id}{JOURNAL_SUFFIX}"

    def _ensure_directory(self) -> Path:
        directory = self.directory
        if directory is None:
            raise HyroExecutionJournalError("HYRO_JOURNAL_UNAVAILABLE")
        try:
            if not directory.exists():
                old_umask = os.umask(0o077)
                try:
                    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
                finally:
                    os.umask(old_umask)
            info = os.lstat(directory)
        except OSError:
            raise HyroExecutionJournalError("HYRO_JOURNAL_UNAVAILABLE") from None
        # Owner-only: never share a durable execution marker with other users.
        if info.st_mode & 0o077:
            try:
                os.chmod(directory, 0o700)
            except OSError:
                raise HyroExecutionJournalError(
                    "HYRO_JOURNAL_PERMISSIONS_UNSAFE"
                ) from None
        return directory

    # ------------------------------------------------------------------- write

    def _write(self, path: Path, payload: Mapping[str, Any]) -> None:
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if len(raw) > MAX_JOURNAL_BYTES:
            raise HyroExecutionJournalError("HYRO_JOURNAL_TOO_LARGE")
        directory = path.parent
        temporary = directory / f".{path.name}.tmp-{os.getpid()}"
        descriptor = None
        old_umask = os.umask(0o077)
        try:
            descriptor = os.open(
                temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600
            )
            with os.fdopen(descriptor, "wb") as handle:
                descriptor = None
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
            try:
                dir_fd = os.open(directory, os.O_RDONLY)
            except OSError:
                dir_fd = None
            if dir_fd is not None:
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
        except OSError:
            raise HyroExecutionJournalError("HYRO_JOURNAL_WRITE_FAILED") from None
        finally:
            os.umask(old_umask)
            if descriptor is not None:
                os.close(descriptor)
            try:
                if temporary.exists():
                    temporary.unlink()
            except OSError:
                pass

    def record_started(
        self,
        *,
        client_order_id: str,
        binding: str,
        symbol: str,
        side: str,
        quantity: str,
        order_type: str,
        recorded_at: datetime | None = None,
    ) -> None:
        """Write the exclusive pre-send marker.

        Raises ``FileExistsError`` when this client order id was already
        attempted, and ``HyroExecutionJournalError`` when the marker cannot be
        persisted.  Both must stop the caller before submission.
        """

        if not _SAFE_BINDING.match(binding or ""):
            raise HyroExecutionJournalError("HYRO_JOURNAL_BINDING_INVALID")
        path = self.path_for(client_order_id)
        self._ensure_directory()
        payload = {
            "version": JOURNAL_VERSION,
            "clientOrderId": client_order_id,
            "binding": binding,
            "symbol": symbol,
            "side": side,
            "quantity": quantity,
            "orderType": order_type,
            "phase": PHASE_SEND_STARTED,
            "recordedAt": _utc(recorded_at),
            "venueOrderId": None,
            "orderState": None,
            "safeCode": None,
            "fillState": "UNKNOWN",
        }
        old_umask = os.umask(0o077)
        try:
            try:
                descriptor = os.open(
                    path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
                )
            except FileExistsError:
                raise
            except OSError:
                raise HyroExecutionJournalError(
                    "HYRO_JOURNAL_WRITE_FAILED"
                ) from None
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, sort_keys=True)
                    handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())
            except OSError:
                # Classify like ``_write``: callers only catch this error type,
                # and an unclassified OSError would leave the pre-send marker
                # behind without a safe code reaching the operator.
                raise HyroExecutionJournalError(
                    "HYRO_JOURNAL_WRITE_FAILED"
                ) from None
            # This marker is the only duplicate-submission barrier across a
            # crash, and a file fsync does not portably promise that the new
            # directory entry survives.  Flush the parent like ``_write`` does.
            try:
                dir_fd = os.open(path.parent, os.O_RDONLY)
            except OSError:
                dir_fd = None
            if dir_fd is not None:
                try:
                    os.fsync(dir_fd)
                except OSError:
                    raise HyroExecutionJournalError(
                        "HYRO_JOURNAL_WRITE_FAILED"
                    ) from None
                finally:
                    os.close(dir_fd)
        finally:
            os.umask(old_umask)

    def record_result(
        self,
        *,
        client_order_id: str,
        order_state: str,
        order_accepted: bool,
        venue_order_id: str | None,
        safe_code: str | None,
        fill_state: str = "UNKNOWN",
        recorded_at: datetime | None = None,
    ) -> None:
        """Enrich the marker with the observed outcome; never delete it."""

        path = self.path_for(client_order_id)
        existing = self.read(client_order_id)
        if not existing:
            raise HyroExecutionJournalError("HYRO_JOURNAL_MARKER_MISSING")
        payload = dict(existing)
        payload.update(
            {
                "version": JOURNAL_VERSION,
                "phase": PHASE_RESULT_RECORDED,
                "recordedAt": _utc(recorded_at),
                "orderState": order_state,
                "orderAccepted": bool(order_accepted),
                "venueOrderId": _text(venue_order_id),
                "safeCode": _text(safe_code),
                "fillState": fill_state or "UNKNOWN",
            }
        )
        self._write(path, payload)

    # -------------------------------------------------------------------- read

    def read(self, client_order_id: str) -> dict[str, Any]:
        path = self.path_for(client_order_id)
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return {}
        except OSError:
            raise HyroExecutionJournalError("HYRO_JOURNAL_READ_FAILED") from None
        # lstat does not follow a symlink: only a regular owner file is a marker.
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_JOURNAL_BYTES:
            raise HyroExecutionJournalError("HYRO_JOURNAL_READ_FAILED")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise HyroExecutionJournalError("HYRO_JOURNAL_CORRUPT") from None
        return dict(data) if isinstance(data, Mapping) else {}

    def entries(self) -> tuple[dict[str, Any], ...]:
        directory = self.directory
        if directory is None or not directory.is_dir():
            return ()
        collected: list[dict[str, Any]] = []
        try:
            paths = sorted(directory.glob(JOURNAL_GLOB))
        except OSError:
            raise HyroExecutionJournalError("HYRO_JOURNAL_READ_FAILED") from None
        for path in paths:
            try:
                info = os.lstat(path)
                if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_JOURNAL_BYTES:
                    raise ValueError("unsafe journal marker")
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                # A corrupt marker is itself an unresolved execution.
                collected.append(
                    {
                        "clientOrderId": path.name[
                            len(JOURNAL_PREFIX):-len(JOURNAL_SUFFIX)
                        ],
                        "phase": "CORRUPT",
                        "orderState": "UNKNOWN",
                        "fillState": "UNKNOWN",
                    }
                )
                continue
            if isinstance(data, Mapping):
                collected.append(dict(data))
        return tuple(collected)

    # ------------------------------------------------------------- resolution

    @staticmethod
    def is_unresolved(entry: Mapping[str, Any]) -> bool:
        phase = entry.get("phase")
        if phase in (PHASE_SEND_STARTED, "CORRUPT"):
            return True
        if phase == PHASE_RECONCILED:
            return False
        if phase != PHASE_RESULT_RECORDED:
            return True
        if entry.get("orderAccepted") is not True:
            # A pre-send rejection is terminal; anything else is ambiguous.
            return str(entry.get("orderState") or "").upper() not in _RESOLVED_ORDER_STATES
        return str(entry.get("fillState") or "UNKNOWN").upper() != "CONFIRMED"

    def unresolved_entries(self, *, binding: str | None = None) -> tuple[dict[str, Any], ...]:
        result = []
        for entry in self.entries():
            # A corrupt marker carries no trustworthy binding, so it blocks every
            # binding instead of being filtered away.
            if (
                binding is not None
                and entry.get("phase") != "CORRUPT"
                and entry.get("binding") != binding
            ):
                continue
            if self.is_unresolved(entry):
                result.append(entry)
        return tuple(result)

    def blocker(self, *, binding: str | None = None) -> dict[str, Any] | None:
        """Return the first unresolved prior execution, or ``None``."""

        try:
            unresolved = self.unresolved_entries(binding=binding)
        except HyroExecutionJournalError:
            # Unreadable journal must block, not allow.
            return {"clientOrderId": None, "phase": "UNREADABLE"}
        return unresolved[0] if unresolved else None

    # --------------------------------------------------------- reconciliation

    def reconcile(
        self,
        reader: Callable[[str], Mapping[str, Any]] | None,
        *,
        binding: str | None = None,
        recorded_at: datetime | None = None,
    ) -> ReconciliationReport:
        """Resolve ambiguous markers against a complete venue order read.

        ``reader`` must return a mapping validated by
        :func:`backend.prop_trading.hyro_venue_reader.validate_observation`:
        ``readComplete`` must be exactly ``True``, ``observed`` must be a real
        boolean, a confirmed-open observation must carry a venue order id, and a
        partial/full fill claim must be backed by an explicit
        ``fillContract == "CONFIRMED"``.  Any exception, partial read, or
        unsupported claim leaves the entry unresolved.
        """

        outcomes: list[ReconciliationOutcome] = []
        unresolved_count = 0
        for entry in self.entries():
            if binding is not None and entry.get("binding") != binding:
                continue
            client_order_id = str(entry.get("clientOrderId") or "")
            if not client_order_id or not self.is_unresolved(entry):
                continue
            if reader is None:
                outcomes.append(
                    ReconciliationOutcome(
                        client_order_id=client_order_id,
                        status=RECONCILIATION_UNRESOLVED,
                        code="RECONCILIATION_READER_UNAVAILABLE",
                    )
                )
                unresolved_count += 1
                continue
            try:
                observation = reader(client_order_id)
            except Exception:
                outcomes.append(
                    ReconciliationOutcome(
                        client_order_id=client_order_id,
                        status=RECONCILIATION_UNRESOLVED,
                        code="RECONCILIATION_READ_FAILED",
                    )
                )
                unresolved_count += 1
                continue
            # FIX-R6: a loose Mapping was accepted before, so a string
            # "true", an id-less "observed", or an unbacked partial fill could
            # all be recorded as a resolution.  The contract now validates
            # every field and returns a code when nothing may be concluded.
            validated, rejection = validate_observation(observation)
            if validated is None:
                outcomes.append(
                    ReconciliationOutcome(
                        client_order_id=client_order_id,
                        status=RECONCILIATION_UNRESOLVED,
                        code=rejection or "RECONCILIATION_READ_PARTIAL",
                    )
                )
                unresolved_count += 1
                continue
            observed = validated.observed
            venue_order_id = validated.venue_order_id
            code = (
                RECONCILIATION_CONFIRMED_OPEN
                if observed
                else RECONCILIATION_CONFIRMED_ABSENT
            )
            try:
                updated = dict(entry)
                updated.update(
                    {
                        "version": JOURNAL_VERSION,
                        "phase": PHASE_RECONCILED,
                        "reconciledAt": _utc(recorded_at),
                        "reconciliation": code,
                        "venueOrderId": venue_order_id,
                        "observedFillState": validated.fill_state,
                        "observedStatus": validated.status,
                    }
                )
                self._write(self.path_for(client_order_id), updated)
            except HyroExecutionJournalError:
                outcomes.append(
                    ReconciliationOutcome(
                        client_order_id=client_order_id,
                        status=RECONCILIATION_UNRESOLVED,
                        code="RECONCILIATION_WRITE_FAILED",
                        venue_order_id=venue_order_id,
                    )
                )
                unresolved_count += 1
                continue
            outcomes.append(
                ReconciliationOutcome(
                    client_order_id=client_order_id,
                    status=STATUS_RESOLVED,
                    code=code,
                    venue_order_id=venue_order_id,
                    observed_at=_utc(recorded_at),
                )
            )
        status = (
            RECONCILIATION_UNRESOLVED if unresolved_count else "COMPLETE"
        )
        return ReconciliationReport(
            status=status,
            entries=tuple(outcomes),
            unresolved_count=unresolved_count,
        )


__all__ = [
    "HyroExecutionJournal",
    "HyroExecutionJournalError",
    "ReconciliationOutcome",
    "ReconciliationReport",
    "JOURNAL_GLOB",
    "PHASE_SEND_STARTED",
    "PHASE_RESULT_RECORDED",
    "PHASE_RECONCILED",
]
