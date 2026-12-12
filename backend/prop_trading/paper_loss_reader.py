"""Server-owned loss reader for the INTERNAL PAPER PROP profile.

The reader samples the existing in-process PAPER engine. It never asks a client
for a balance and never infers a value. The day-open baseline and the running
equity peak are persisted so that a process restart keeps the same judgment.

The values are constructed so the protection engine's coherence checks hold by
definition:

    initial_balance + realized_net == balance
    balance + unrealized_net == equity
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from threading import RLock
from typing import Callable, Optional

from .pre_breach import PaperPropLoss, trading_day_start

UTC = timezone.utc
BASELINE_DIRECTORY = "prop-paper"
BASELINE_FILENAME = "day-baseline.json"
BASELINE_SCHEMA = "prop-paper-day-baseline-v1"
BASELINE_PATH_ENVIRONMENT_VARIABLE = "TRADINGAI_PROP_PAPER_BASELINE_PATH"


def baseline_path(base_dir) -> Path:
    override = os.environ.get(BASELINE_PATH_ENVIRONMENT_VARIABLE)
    if override and override.strip():
        return Path(override.strip())
    return Path(base_dir) / BASELINE_DIRECTORY / BASELINE_FILENAME


def _amount(value) -> Decimal:
    """Exact decimal for a finite float, quantized at 1e-8."""

    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("non-finite amount")
    return number.quantize(Decimal("0.00000001"))


def _snapshot(engine):
    portfolio = getattr(engine, "portfolio", None)
    if portfolio is None:
        raise ValueError("paper portfolio unavailable")
    balance = _amount(portfolio.balance)
    initial = _amount(portfolio.initial_balance)
    unrealized = _amount(getattr(engine, "unrealized_pnl", 0) or 0)
    equity = balance + unrealized
    return initial, balance, equity, unrealized


class PaperLossReader:
    """Read the internal PAPER ledger as a ``PaperPropLoss`` sample."""

    def __init__(self, engine, account, *, path, clock: Optional[Callable] = None):
        self.engine = engine
        self.account = account
        self.path = Path(path)
        self.clock = clock or (lambda: datetime.now(UTC))
        self._lock = RLock()
        self.last_period = None
        self.last_error = None

    # ------------------------------------------------------------------
    # Baseline persistence
    # ------------------------------------------------------------------

    def _read_baseline(self):
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except (OSError, UnicodeDecodeError):
            return None
        try:
            payload = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            return None
        if not isinstance(payload, dict) or payload.get("schema") != BASELINE_SCHEMA:
            return None
        if payload.get("accountId") != self.account.account_id:
            return None
        try:
            period = datetime.fromisoformat(str(payload.get("period")))
            if period.utcoffset() is None:
                return None
            if period.tzinfo is not UTC:
                period = period.astimezone(UTC)
            open_balance = _amount(payload.get("openBalance"))
            open_equity = _amount(payload.get("openEquity"))
            peak = _amount(payload.get("peakEquity"))
        except (TypeError, ValueError, ArithmeticError):
            return None
        if open_balance <= 0 or open_equity <= 0 or peak <= 0:
            return None
        return {
            "period": period,
            "openBalance": open_balance,
            "openEquity": open_equity,
            "peakEquity": peak,
        }

    def _write_baseline(self, payload) -> None:
        document = {
            "schema": BASELINE_SCHEMA,
            "accountId": self.account.account_id,
            "period": payload["period"].isoformat(),
            "openBalance": format(payload["openBalance"], "f"),
            "openEquity": format(payload["openEquity"], "f"),
            "peakEquity": format(payload["peakEquity"], "f"),
            "updatedAt": self.clock().astimezone(UTC).isoformat(),
        }
        path = self.path
        temporary = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload_bytes = json.dumps(
                document, ensure_ascii=True, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
            descriptor, temporary = tempfile.mkstemp(
                prefix=".prop-paper-baseline-", suffix=".tmp", dir=str(path.parent)
            )
            try:
                os.fchmod(descriptor, 0o600)
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(payload_bytes)
                    handle.flush()
                    os.fsync(handle.fileno())
            except Exception:
                try:
                    os.close(descriptor)
                except OSError:
                    pass
                raise
            os.replace(temporary, str(path))
            temporary = None
        except OSError:
            # A missing baseline is a hard failure for the protection engine:
            # it reports loss authority UNKNOWN and blocks entries.
            raise
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    # ------------------------------------------------------------------
    # Sample
    # ------------------------------------------------------------------

    def read(self) -> Optional[PaperPropLoss]:
        try:
            with self._lock:
                return self._read_locked()
        except Exception as exc:  # fail closed: the engine reports UNKNOWN
            self.last_error = type(exc).__name__
            return None

    def _read_locked(self):
        now = self.clock().astimezone(UTC)
        initial, balance, equity, unrealized = _snapshot(self.engine)
        if initial != self.account.initial_balance:
            # The PAPER capital was reset after binding. Refuse to judge the
            # new account against the old profile baseline.
            self.last_error = "SIMULATION_CAPITAL_CHANGED"
            return None
        period = trading_day_start(now, self.account.reset_time, self.account.reset_timezone)
        baseline = self._read_baseline()
        if baseline is None:
            baseline = {
                "period": period,
                "openBalance": balance,
                "openEquity": equity,
                "peakEquity": equity,
            }
            self._write_baseline(baseline)
        elif baseline["period"] != period:
            baseline = {
                "period": period,
                "openBalance": balance,
                "openEquity": equity,
                "peakEquity": max(baseline["peakEquity"], equity),
            }
            self._write_baseline(baseline)
        elif equity > baseline["peakEquity"]:
            baseline = {**baseline, "peakEquity": equity}
            self._write_baseline(baseline)
        self.last_period = period
        self.last_error = None
        return PaperPropLoss(
            account_id=self.account.account_id,
            balance=balance,
            equity=equity,
            realized_net=balance - initial,
            unrealized_net=unrealized,
            day_open_equity=baseline["openEquity"],
            day_open_at=period,
            observed_at=now,
            fees_included=True,
            day_open_balance=baseline["openBalance"],
            peak_equity=baseline["peakEquity"],
        )
