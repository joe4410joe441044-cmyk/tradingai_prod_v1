"""Opt-in PAPER protection. Inputs come from server-owned account authorities."""
import json
from pathlib import Path
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from threading import RLock
from typing import Callable

UTC = timezone.utc
MAX_AGE = timedelta(seconds=5)
PROTECTIVE_EXIT_REASON = "PROP_PAPER_PROTECTIVE_EXIT"


@dataclass(frozen=True)
class PaperPropAccount:
    account_id: str
    provider: str
    challenge: str
    version: str
    phase: str
    initial_balance: Decimal
    daily_limit: Decimal
    maximum_limit: Decimal
    # This adapter supports only these explicitly verified contract bases.
    contract_status: str
    daily_method: str
    maximum_method: str
    maximum_measurement_basis: str
    reset_time: str
    reset_timezone: str
    other_loss_rules: bool


@dataclass(frozen=True)
class PaperPropClosedTrade:
    """One confirmed PAPER close. net_loss is a positive loss amount, fees included."""
    trade_id: str
    account_id: str
    closed_at: datetime
    net_loss: Decimal
    fees_included: bool
    mode: str = "PAPER"
    account_context: str = "PROP_CHALLENGE"


@dataclass(frozen=True)
class PaperPropLoss:
    account_id: str
    balance: Decimal
    equity: Decimal
    realized_net: Decimal
    unrealized_net: Decimal
    day_open_equity: Decimal
    day_open_at: datetime
    observed_at: datetime
    fees_included: bool
    mode: str = "PAPER"
    account_context: str = "PROP_CHALLENGE"
    closed_trades: tuple = ()


@dataclass(frozen=True)
class ProtectionBand:
    stop: Decimal
    warning: Decimal
    buffer: Decimal
    enabled: bool
    warning_enabled: bool


def _finite(value):
    return isinstance(value, Decimal) and value.is_finite()


def _account_verified(account):
    return (
        account.contract_status == "VERIFIED" and account.other_loss_rules is False
        and all(isinstance(value, str) and value.strip() for value in (
            account.account_id, account.provider, account.challenge, account.version, account.phase,
        ))
        and account.daily_method == "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT"
        and account.maximum_method == "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT"
        and account.maximum_measurement_basis == "EQUITY"
        and account.reset_time == "00:00" and account.reset_timezone == "UTC"
        and all(_finite(value) and value > 0 for value in (
            account.initial_balance, account.daily_limit, account.maximum_limit,
        ))
        and account.daily_limit <= account.maximum_limit <= 100
    )


def _band_valid(band, limit):
    return (
        type(band.enabled) is bool and type(band.warning_enabled) is bool
        and all(_finite(value) for value in (band.stop, band.warning, band.buffer))
        and 0 <= band.warning < band.stop < limit
        and 0 < band.buffer <= limit - band.stop
        and all(value.as_tuple().exponent >= -2 for value in (band.stop, band.warning, band.buffer))
    )


def _paper_context(engine):
    # A network-capable exchange is outside this inspected PAPER composition.
    return engine.mode == "paper" and engine.config.get("dry_run") is True and engine.exchange is None


def _loss_period(sample, account, now):
    if not isinstance(sample, PaperPropLoss) or sample.account_id != account.account_id:
        return None
    if sample.mode != "PAPER" or sample.account_context != "PROP_CHALLENGE" or sample.fees_included is not True:
        return None
    if any(not isinstance(stamp, datetime) or stamp.utcoffset() is None for stamp in (
        sample.observed_at, sample.day_open_at,
    )):
        return None
    period = datetime.combine(now.date(), time.min, UTC)
    if sample.day_open_at != period or not period <= sample.observed_at <= now or now - sample.observed_at > MAX_AGE:
        return None
    if not all(_finite(value) for value in (
        sample.balance, sample.equity, sample.realized_net, sample.unrealized_net, sample.day_open_equity,
    )) or sample.day_open_equity <= 0:
        return None
    if account.initial_balance + sample.realized_net != sample.balance or sample.balance + sample.unrealized_net != sample.equity:
        return None
    return period


class PaperPropProtection:
    """One server-bound PAPER engine and a verified, immutable contract binding.

    The reader is injected by the server composition, never by an HTTP client.
    Ordinary BotManager engines have no binding.
    """

    def __init__(self, engine, account: PaperPropAccount, read_loss: Callable, *, clock=None, dedup_path=None):
        if not _paper_context(engine) or getattr(engine, "paper_prop_protection", None) is not None:
            raise ValueError("PAPER_ENGINE_REQUIRED")
        if (engine.actual_position or engine.pending_order or engine.paper_orders or engine.paper_fills
                or engine.trade_history or not engine.portfolio or engine.portfolio.get_positions()):
            raise ValueError("DEDICATED_FLAT_PAPER_ENGINE_REQUIRED")
        self.engine = engine
        self.account = account
        self.read_loss = read_loss
        self.clock = clock or (lambda: datetime.now(UTC))
        self.lock = RLock()
        self.revision = 0
        self.bands = {}
        self.exit_on_stop = False
        self.applied_at = None
        self.stop_periods = {}
        self.breached = set()
        self.stop_at = None
        self.last_sample = None
        self.last_evaluated_at = None
        self.last_state_change_at = None
        self.position_action = None
        self.latest = None
        self.judged_trade_ids = set()
        self.per_trade_loss = None
        self.pending_closes = []
        self.dedup_path = dedup_path
        self.dedup_persistence = "NOT_CONFIGURED"
        self._load_judged_trades()
        engine.paper_prop_protection = self

    def apply(self, *, account_id, contract_version, expected_revision, daily, maximum, exit_on_stop, per_trade=None):
        with self.lock:
            if not _paper_context(self.engine) or not _account_verified(self.account):
                raise ValueError("ACCOUNT_OR_CONTRACT_UNVERIFIED")
            if account_id != self.account.account_id or contract_version != self.account.version:
                raise ValueError("ACCOUNT_OR_CONTRACT_MISMATCH")
            if type(expected_revision) is not int or expected_revision != self.revision:
                raise ValueError("REVISION_CONFLICT")
            if type(exit_on_stop) is not bool or not _band_valid(daily, self.account.daily_limit) or not _band_valid(maximum, self.account.maximum_limit):
                raise ValueError("INVALID_PROTECTION")
            per_trade = self._normalize_per_trade(per_trade)
            active = (daily, maximum, per_trade) if per_trade is not None else (daily, maximum)
            if any(band.enabled or band.warning_enabled for band in active):
                if _loss_period(self._read_loss(), self.account, self.clock().astimezone(UTC)) is None:
                    raise ValueError("LOSS_CALCULATION_UNVERIFIED")
            self.bands = {"DAILY": daily, "MAXIMUM": maximum}
            if per_trade is not None:
                self.bands["PER_TRADE"] = per_trade
            self.exit_on_stop = exit_on_stop
            self.applied_at = self.clock()
            self.revision += 1
            return self._evaluate()

    def evaluate(self):
        with self.lock:
            return self._evaluate()

    def status(self):
        with self.lock:
            if self.latest is None:
                return {
                    "accountId": self.account.account_id,
                    "runtimeApplicationStatus": "NOT_APPLIED",
                    "evaluationStatus": "NOT_EVALUATED",
                    "dataFreshness": "UNKNOWN",
                }
            projection = {key: value for key, value in self.latest.items() if key != "_states"}
            now = self.clock()
            sample_stale = self.last_sample is not None and (
                now - self.last_sample.observed_at > MAX_AGE or now < self.last_sample.observed_at
            )
            if sample_stale or now - self.last_evaluated_at > MAX_AGE or not _paper_context(self.engine):
                return {**projection, "tradingMode": self.engine.mode.upper(),
                        "evaluationStatus": "UNKNOWN", "dataFreshness": "UNKNOWN",
                        "runtimeApplicationStatus": projection["runtimeApplicationStatus"] if _paper_context(self.engine) else "NOT_APPLIED",
                        "warningState": "UNKNOWN", "entryBlockState": "UNKNOWN", "positionProtectionState": "UNKNOWN", "positionState": "UNKNOWN",
                        "effectiveBands": projection["effectiveBands"] if _paper_context(self.engine) else None,
                        "lossAuthority": "UNKNOWN", "lossPercent": None,
                        "restartEligibility": "UNKNOWN"}
            return projection

    def _read_loss(self):
        try:
            return self.read_loss()
        except Exception:
            return None

    def _evaluate(self):
        now = self.clock().astimezone(UTC)
        if not _paper_context(self.engine):
            return self._publish(now, "NOT_APPLIED")
        if not self.bands:
            return self._publish(now, "NOT_CONFIGURED")
        sample = self._read_loss()
        period = _loss_period(sample, self.account, now)
        if period is None or (self.last_sample and (
            sample.observed_at < self.last_sample.observed_at
            or (sample.observed_at == self.last_sample.observed_at and sample != self.last_sample)
            or (sample.day_open_at == self.last_sample.day_open_at
                and sample.day_open_equity != self.last_sample.day_open_equity)
        )):
            enabled = any(band.enabled for band in self.bands.values())
            return self._publish(now, "UNKNOWN", blocked=enabled or bool(self.stop_periods or self.breached))
        self.last_sample = sample
        losses = {
            "DAILY": (sample.day_open_equity - sample.equity) * 100 / self.account.initial_balance,
            "MAXIMUM": (self.account.initial_balance - sample.equity) * 100 / self.account.initial_balance,
        }
        per_trade_loss = self._judge_closed_trades(sample, now)
        if per_trade_loss is not None:
            losses["PER_TRADE"] = per_trade_loss
        limits = {"DAILY": self.account.daily_limit, "MAXIMUM": self.account.maximum_limit}
        for key, band in self.bands.items():
            if key not in losses:
                continue
            if key in limits and losses[key] > limits[key]:
                self.breached.add(key)
                self.stop_at = self.stop_at or now
            if band.enabled and losses[key] >= band.stop:
                if key == "DAILY":
                    self.stop_periods[key] = period
                else:
                    self.stop_periods.setdefault(key, period)
                self.stop_at = self.stop_at or now
        daily_period = self.stop_periods.get("DAILY")
        if daily_period is not None and period > daily_period and losses["DAILY"] < self.bands["DAILY"].stop:
            self.stop_periods.pop("DAILY")
        warnings = tuple(key for key, band in self.bands.items() if key in losses and band.warning_enabled and losses[key] >= band.warning)
        return self._publish(now, "FRESH", warnings=warnings, losses=losses, blocked=bool(self.stop_periods or self.breached))

    def _publish(self, now, evaluation, *, warnings=(), losses=None, blocked=False):
        is_bound_paper = _paper_context(self.engine)
        position = self.engine.actual_position if is_bound_paper else None
        action = self.position_action
        position_state = action["state"] if action else "INACTIVE"
        if position and (action is None or action["id"] != self.position_id(position)):
            position_state = "INACTIVE"
            if blocked:
                position_state = "ACTION_REQUIRED"
            elif warnings:
                position_state = "WARNING"
        reasons = tuple(sorted(self.breached | self.stop_periods.keys()))
        stop_reason = ("PROP_CONTRACT_BREACH" if self.breached else "PROP_PROTECTION_STOP") if reasons else None
        if evaluation == "UNKNOWN" and blocked and not reasons:
            stop_reason = "PROP_LOSS_AUTHORITY_UNKNOWN"
        if not reasons:
            self.stop_at = None
        states = (evaluation, warnings, blocked, position_state, reasons)
        if self.latest is None or self.latest["_states"] != states:
            self.last_state_change_at = now
        self.last_evaluated_at = now
        self.latest = {
            "_states": states,
            "accountId": self.account.account_id, "accountContext": "PROP_CHALLENGE", "tradingMode": self.engine.mode.upper(),
            "provider": self.account.provider, "challenge": self.account.challenge, "contractVersion": self.account.version,
            "accountSize": str(self.account.initial_balance), "phase": self.account.phase, "contractRuleStatus": self.account.contract_status,
            "protectionConfigId": f"paper-prop:{self.account.account_id}", "protectionConfigRevision": self.revision,
            "protectionEnabled": any(band.enabled for band in self.bands.values()),
            "protectionAppliedAt": self.applied_at,
            "runtimeApplicationStatus": "APPLIED" if self.bands and is_bound_paper else "NOT_APPLIED",
            "effectiveBands": {
                key: {"stop": str(band.stop), "warning": str(band.warning), "buffer": str(band.buffer),
                      "enabled": band.enabled, "warningEnabled": band.warning_enabled}
                for key, band in self.bands.items()
            } if is_bound_paper else None,
            "evaluationStatus": evaluation,
            "dataFreshness": evaluation if evaluation in {"FRESH", "UNKNOWN"} else "UNKNOWN",
            "lossAuthority": "SERVER_BOUND_PAPER_PROP_LEDGER" if evaluation == "FRESH" else "UNKNOWN",
            "warningState": "ACTIVE" if warnings else "UNKNOWN" if evaluation == "UNKNOWN" and any(
                band.warning_enabled for band in self.bands.values()
            ) else "INACTIVE",
            "warningRules": warnings,
            "entryBlockState": "BLOCKED" if blocked else "INACTIVE",
            "positionState": ("OPEN" if position else "FLAT") if is_bound_paper else "UNKNOWN",
            "positionProtectionState": position_state,
            "stopReason": stop_reason, "stopRules": reasons, "stopTriggeredAt": self.stop_at,
            "perTradeProtectionStatus": self._per_trade_status(),
            "dedupPersistence": self.dedup_persistence,
            "releaseCondition": "CONTRACT_REVIEW_REQUIRED" if self.breached else (
                "REVALIDATE_AND_OPERATOR_RESTART" if any(rule in reasons for rule in ("MAXIMUM", "PER_TRADE"))
                else "VERIFIED_UTC_RESET_AND_NEW_BASELINE" if reasons else None
            ),
            "restartEligibility": "ELIGIBLE_FOR_OPERATOR_REVIEW" if losses and not self.breached
                and reasons and set(reasons) <= {"MAXIMUM", "PER_TRADE"}
                and ("MAXIMUM" not in reasons or losses["MAXIMUM"] < self.bands["MAXIMUM"].stop)
                and not position and not self.engine.pending_order else "NOT_ELIGIBLE" if blocked else "NOT_REQUIRED",
            "lossPercent": {key: str(value) for key, value in losses.items()} if losses else None,
            "lastEvaluatedAt": now, "lastStateChangeAt": self.last_state_change_at,
        }
        return {key: value for key, value in self.latest.items() if key != "_states"}



    def _load_judged_trades(self):
        if not self.dedup_path:
            self.dedup_persistence = "NOT_CONFIGURED"
            return
        path = Path(self.dedup_path)
        if not path.is_file():
            self.dedup_persistence = "ABSENT"
            return
        try:
            payload = json.loads(path.read_text())
        except (OSError, ValueError):
            self.dedup_persistence = "UNREADABLE"
            return
        if not isinstance(payload, dict) or payload.get("accountId") != self.account.account_id:
            self.dedup_persistence = "ACCOUNT_MISMATCH"
            return
        ids = payload.get("judgedTradeIds")
        if isinstance(ids, list) and all(isinstance(item, str) and item.strip() for item in ids):
            self.judged_trade_ids.update(ids)
            self.dedup_persistence = "RESTORED"
            return
        self.dedup_persistence = "UNREADABLE"

    def _store_judged_trades(self):
        if not self.dedup_path:
            self.dedup_persistence = "NOT_CONFIGURED"
            return
        path = Path(self.dedup_path)
        payload = json.dumps({
            "accountId": self.account.account_id,
            "judgedTradeIds": sorted(self.judged_trade_ids),
        })
        temporary = path.with_suffix(path.suffix + ".tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(payload)
            temporary.replace(path)
        except OSError:
            self.dedup_persistence = "PERSIST_FAILED"
            return
        self.dedup_persistence = "PERSISTED"

    def _per_trade_status(self):
        if not _paper_context(self.engine) or "PER_TRADE" not in self.bands:
            return "NOT_APPLIED"
        if "PER_TRADE" in self.stop_periods or "PER_TRADE" in self.breached:
            return "BLOCKED"
        return "ACTIVE" if self.bands["PER_TRADE"].enabled else "INACTIVE"

    @staticmethod
    def _normalize_per_trade(band):
        if band is None:
            return None
        if not isinstance(band, ProtectionBand):
            raise ValueError("INVALID_PROTECTION")
        if band.stop == 0:
            if any(value != 0 for value in (band.warning, band.buffer)) or band.enabled or band.warning_enabled:
                raise ValueError("INVALID_PROTECTION")
            return ProtectionBand(Decimal("0"), Decimal("0"), Decimal("0"), False, False)
        if not _band_valid(band, Decimal("100")) or band.stop <= 0:
            raise ValueError("INVALID_PROTECTION")
        return band

    def observe_settled_close(self, trade):
        """Queue one settled internal PAPER close. A NORMAL engine has no service."""
        with self.lock:
            if not _paper_context(self.engine) or not isinstance(trade, PaperPropClosedTrade):
                return
            self.pending_closes.append(trade)

    def _close_timing_ok(self, trade, now):
        applied = self.applied_at
        return (
            isinstance(trade, PaperPropClosedTrade) and isinstance(trade.trade_id, str) and trade.trade_id.strip()
            and trade.account_id == self.account.account_id and trade.mode == "PAPER"
            and trade.account_context == "PROP_CHALLENGE" and trade.fees_included is True
            and isinstance(trade.closed_at, datetime) and trade.closed_at.utcoffset() is not None
            and applied is not None and applied.utcoffset() is not None
            and trade.closed_at >= applied.astimezone(UTC) and trade.closed_at <= now
            and _finite(trade.net_loss)
        )

    def _closed_trade_percent(self, trade, now):
        if not self._close_timing_ok(trade, now) or trade.net_loss < 0:
            return None
        return trade.net_loss * 100 / self.account.initial_balance

    def _judge_closed_trades(self, sample, now):
        band = self.bands.get("PER_TRADE")
        if band is None or not band.enabled or band.stop <= 0:
            return self.per_trade_loss if "PER_TRADE" in self.stop_periods else None
        supplied = tuple(getattr(sample, "closed_trades", ()) or ())
        worst = None
        for trade in supplied + tuple(self.pending_closes):
            if not isinstance(trade, PaperPropClosedTrade) or trade.trade_id in self.judged_trade_ids:
                continue
            percent = self._closed_trade_percent(trade, now)
            if percent is None:
                if self._close_timing_ok(trade, now) and trade.net_loss < 0:
                    self.judged_trade_ids.add(trade.trade_id)
                    self._store_judged_trades()
                continue
            self.judged_trade_ids.add(trade.trade_id)
            self._store_judged_trades()
            worst = percent if worst is None else max(worst, percent)
            if percent >= band.stop:
                self.stop_periods["PER_TRADE"] = trade.trade_id
                self.stop_at = self.stop_at or now
                self.per_trade_loss = max(self.per_trade_loss or percent, percent)
        self.pending_closes = [
            trade for trade in self.pending_closes if trade.trade_id not in self.judged_trade_ids
        ]
        if "PER_TRADE" in self.stop_periods and self.per_trade_loss is not None:
            return self.per_trade_loss if worst is None else max(worst, self.per_trade_loss)
        return worst

    def restart(self, account_id, expected_revision):
        with self.lock:
            if account_id != self.account.account_id or type(expected_revision) is not int or expected_revision != self.revision:
                raise ValueError("ACCOUNT_OR_REVISION_MISMATCH")
            state = self._evaluate()
            if state["restartEligibility"] != "ELIGIBLE_FOR_OPERATOR_REVIEW" or self.engine.actual_position or self.engine.pending_order:
                raise ValueError("RESTART_NOT_ELIGIBLE")
            self.stop_periods.pop("MAXIMUM", None)
            self.stop_periods.pop("PER_TRADE", None)
            self.per_trade_loss = None
            return self._evaluate()

    @staticmethod
    def position_id(position):
        return position.get("position_id") or position.get("order_id")

    def on_mark(self, price):
        with self.lock:
            state = self._evaluate()
            position = self.engine.actual_position
            identity = self.position_id(position) if position else None
            if not (identity and self.exit_on_stop and state["evaluationStatus"] == "FRESH"
                    and state["entryBlockState"] == "BLOCKED"):
                return
            if not any(self.bands[key].enabled and Decimal(state["lossPercent"][key]) >= self.bands[key].stop
                       for key in self.stop_periods):
                return
            if self.position_action and self.position_action["id"] == identity:
                return
            self.position_action = {"id": identity, "state": "PROTECTIVE_EXIT_PENDING"}
            # Serialize an isolated simulated close with configuration changes.
            try:
                result = self.engine.close_prop_paper_position(price, identity)
            except Exception:
                result = "PROTECTIVE_EXIT_FAILED"
            self.position_action = {"id": identity, "state": result}
            self._evaluate()
