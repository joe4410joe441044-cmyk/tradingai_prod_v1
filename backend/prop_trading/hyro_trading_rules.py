"""HyroTrader program rules, transcribed from the official public site.

These are reference facts only.  They are NOT an order authorization, they do
not replace the server-authoritative challenge state returned by the Hyro MCP
(``get_challenge`` / ``get_stage_metrics``), and they never turn a saved
observation into a live trading decision.

Sources (public, unauthenticated, re-read at 2026-12-12 UTC):

* Trading rules: https://www.hyrotrader.com/trading-rules/
* Funded-account rules: https://www.hyrotrader.com/faq/rules/are-there-any-other-rules-for-a-funded-account/
* Hyro Core: https://www.hyrotrader.com/faq/getting-started/what-is-hyro-core/
* Static daily drawdown: https://www.hyrotrader.com/faq/rules/what-is-the-difference-between-standard-trailing-and-swing-fixed-daily-drawdown/
* Leverage: https://www.hyrotrader.com/faq/hyro-platform/what-leverage-can-i-use-on-hyro/

Every value below is a percentage of the *initial* balance, matching the
official "static" loss model: the daily floor is the equity at 00:00 UTC minus
the daily limit, and it never moves up when the account is in profit.

Loss limits that matter for an entry gate are ``daily_loss_pct`` and
``max_loss_pct``.  Profit target, minimum trading days and profit distribution
are recorded for completeness but are not entry blockers.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Mapping, Optional

# Official sources.  Kept as data so a later re-verification can update them
# without touching the code paths that consume the resolved values.
OFFICIAL_SOURCE_URLS: tuple[str, ...] = (
    "https://www.hyrotrader.com/trading-rules/",
    "https://www.hyrotrader.com/faq/rules/are-there-any-other-rules-for-a-funded-account/",
    "https://www.hyrotrader.com/faq/getting-started/what-is-hyro-core/",
    "https://www.hyrotrader.com/faq/rules/what-is-the-difference-between-standard-trailing-and-swing-fixed-daily-drawdown/",
    "https://www.hyrotrader.com/faq/hyro-platform/what-leverage-can-i-use-on-hyro/",
    # Free-trial terms (5% target / 5% daily / 10% maximum loss, seven days).
    "https://www.hyrotrader.com/free-trial/",
    "https://www.hyrotrader.com/blog/what-is-a-prop-firm/",
)
CONFIRMED_AT = "2026-12-12"

# Funded-account exposure limits apply to every funded account and to
# Hyro Instant from day one.  They do NOT apply during the evaluation phase.
FUNDED_MAXIMUM_TOTAL_MARGIN_PCT = Decimal("25")
FUNDED_MAXIMUM_NOTIONAL_MULTIPLE = Decimal("2")


@dataclass(frozen=True)
class HyroProgramRules:
    """Documented rule set for one program, as percentages of initial balance."""

    program: str
    daily_loss_pct: Decimal
    max_loss_pct: Decimal
    max_loss_per_trade_pct: Optional[Decimal]
    profit_target_pct: Optional[Decimal]
    min_trading_days: int
    per_day_profit_cap_pct: Optional[Decimal]
    profit_split_pct: int
    funded_from_day_one: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "program": self.program,
            "dailyLossPct": format(self.daily_loss_pct, "f"),
            "maxLossPct": format(self.max_loss_pct, "f"),
            "maxLossPerTradePct": (
                format(self.max_loss_per_trade_pct, "f")
                if self.max_loss_per_trade_pct is not None else None
            ),
            "profitTargetPct": (
                format(self.profit_target_pct, "f")
                if self.profit_target_pct is not None else None
            ),
            "minTradingDays": self.min_trading_days,
            "perDayProfitCapPct": (
                format(self.per_day_profit_cap_pct, "f")
                if self.per_day_profit_cap_pct is not None else None
            ),
            "profitSplitPct": self.profit_split_pct,
            "fundedFromDayOne": self.funded_from_day_one,
        }


# Documented program rules.  Keyed by a stable internal code; the mapping from
# an account's actual program to one of these codes must come from the account,
# not from a guess.  Unknown programs resolve to ``None`` (fail-closed).
HYRO_PROGRAM_RULES: Mapping[str, HyroProgramRules] = {
    "HYRO_CORE": HyroProgramRules(
        program="HYRO_CORE",
        daily_loss_pct=Decimal("3"),
        max_loss_pct=Decimal("5"),
        max_loss_per_trade_pct=None,
        profit_target_pct=Decimal("10"),
        min_trading_days=4,
        per_day_profit_cap_pct=Decimal("40"),
        profit_split_pct=80,
        funded_from_day_one=False,
    ),
    "HYRO_ONE_STEP": HyroProgramRules(
        program="HYRO_ONE_STEP",
        daily_loss_pct=Decimal("4"),
        max_loss_pct=Decimal("8"),
        max_loss_per_trade_pct=None,
        profit_target_pct=Decimal("10"),
        min_trading_days=3,
        per_day_profit_cap_pct=Decimal("40"),
        profit_split_pct=80,
        funded_from_day_one=False,
    ),
    "HYRO_TWO_STEP": HyroProgramRules(
        program="HYRO_TWO_STEP",
        daily_loss_pct=Decimal("5"),
        max_loss_pct=Decimal("10"),
        max_loss_per_trade_pct=None,
        profit_target_pct=Decimal("10"),
        min_trading_days=8,
        # The Profit Distribution Rule is 40% of the target per day on Two-Step
        # as well (official rules page, read 2026-12-12); the earlier table
        # omitted it.
        per_day_profit_cap_pct=Decimal("40"),
        profit_split_pct=80,
        funded_from_day_one=False,
    ),
    "HYRO_INSTANT": HyroProgramRules(
        program="HYRO_INSTANT",
        daily_loss_pct=Decimal("3"),
        max_loss_pct=Decimal("5"),
        max_loss_per_trade_pct=Decimal("2"),
        profit_target_pct=None,
        min_trading_days=0,
        per_day_profit_cap_pct=None,
        profit_split_pct=80,
        funded_from_day_one=True,
    ),
    "HYRO_ZERO_STEP": HyroProgramRules(
        program="HYRO_ZERO_STEP",
        daily_loss_pct=Decimal("3"),
        max_loss_pct=Decimal("5"),
        max_loss_per_trade_pct=None,
        profit_target_pct=Decimal("10"),
        min_trading_days=1,
        per_day_profit_cap_pct=Decimal("50"),
        profit_split_pct=80,
        funded_from_day_one=False,
    ),
}


def resolve_program_rules(program: object) -> Optional[HyroProgramRules]:
    """Return the documented rules for a program code, or ``None`` (fail-closed).

    ``None``/unknown input is deliberately not matched, so a program the
    account has not confirmed can never silently fall back to another
    program's loss limits.
    """

    if not isinstance(program, str) or not program.strip():
        return None
    return HYRO_PROGRAM_RULES.get(program.strip().upper())


def _percent_limit(initial_balance: object, pct: object) -> Optional[Decimal]:
    if isinstance(initial_balance, bool) or not isinstance(initial_balance, (str, int, Decimal)):
        return None
    try:
        balance = Decimal(str(initial_balance))
    except (InvalidOperation, ValueError):
        return None
    if not balance.is_finite() or balance <= 0:
        return None
    if isinstance(pct, bool) or not isinstance(pct, Decimal):
        return None
    if not pct.is_finite() or pct < 0:
        return None
    return balance * pct / Decimal("100")


def daily_loss_limit(program: object, initial_balance: object) -> Optional[Decimal]:
    """Absolute daily-loss limit for a program, or ``None`` when unknown."""

    rules = resolve_program_rules(program)
    if rules is None:
        return None
    return _percent_limit(initial_balance, rules.daily_loss_pct)


def maximum_loss_limit(program: object, initial_balance: object) -> Optional[Decimal]:
    """Absolute maximum-loss limit for a program, or ``None`` when unknown."""

    rules = resolve_program_rules(program)
    if rules is None:
        return None
    return _percent_limit(initial_balance, rules.max_loss_pct)


def funded_margin_exposure_limit(initial_balance: object) -> Optional[Decimal]:
    """25% maximum margin exposure for funded accounts and Hyro Instant."""

    return _percent_limit(initial_balance, FUNDED_MAXIMUM_TOTAL_MARGIN_PCT)


def funded_notional_limit(initial_balance: object) -> Optional[Decimal]:
    """2x initial-balance notional cap for funded accounts and Hyro Instant."""

    if isinstance(initial_balance, bool) or not isinstance(initial_balance, (str, int, Decimal)):
        return None
    try:
        balance = Decimal(str(initial_balance))
    except (InvalidOperation, ValueError):
        return None
    if not balance.is_finite() or balance <= 0:
        return None
    return balance * FUNDED_MAXIMUM_NOTIONAL_MULTIPLE
