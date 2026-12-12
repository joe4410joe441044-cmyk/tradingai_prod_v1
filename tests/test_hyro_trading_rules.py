"""Tests for the documented HyroTrader program-rules reference module.

These tests assert only the values transcribed from the official public site.
They never open a network connection and never touch the execution adapter.
"""

from decimal import Decimal

import pytest

from backend.prop_trading.hyro_trading_rules import (
    CONFIRMED_AT,
    HYRO_PROGRAM_RULES,
    OFFICIAL_SOURCE_URLS,
    daily_loss_limit,
    funded_margin_exposure_limit,
    funded_notional_limit,
    maximum_loss_limit,
    resolve_program_rules,
)


def test_program_rules_match_official_trading_rules_page():
    assert resolve_program_rules("HYRO_CORE").daily_loss_pct == Decimal("3")
    assert resolve_program_rules("HYRO_CORE").max_loss_pct == Decimal("5")
    assert resolve_program_rules("HYRO_CORE").profit_target_pct == Decimal("10")
    assert resolve_program_rules("HYRO_CORE").min_trading_days == 4

    assert resolve_program_rules("HYRO_ONE_STEP").daily_loss_pct == Decimal("4")
    assert resolve_program_rules("HYRO_ONE_STEP").max_loss_pct == Decimal("8")
    assert resolve_program_rules("HYRO_ONE_STEP").min_trading_days == 3

    assert resolve_program_rules("HYRO_TWO_STEP").daily_loss_pct == Decimal("5")
    assert resolve_program_rules("HYRO_TWO_STEP").max_loss_pct == Decimal("10")
    # The 40%-per-day distribution rule applies to Two-Step too.
    assert resolve_program_rules("HYRO_TWO_STEP").per_day_profit_cap_pct == Decimal("40")


def test_instant_and_legacy_zero_step_rules():
    instant = resolve_program_rules("HYRO_INSTANT")
    assert instant.daily_loss_pct == Decimal("3")
    assert instant.max_loss_pct == Decimal("5")
    assert instant.max_loss_per_trade_pct == Decimal("2")
    assert instant.funded_from_day_one is True

    zero = resolve_program_rules("HYRO_ZERO_STEP")
    assert zero.daily_loss_pct == Decimal("3")
    assert zero.max_loss_pct == Decimal("5")


def test_core_25k_matches_existing_reference_guard():
    # The execution adapter's Core 25K reference guard uses 750 daily / 1250
    # max.  These are exactly 3% and 5% of a 25,000 initial balance.
    assert daily_loss_limit("HYRO_CORE", "25000") == Decimal("750")
    assert maximum_loss_limit("HYRO_CORE", "25000") == Decimal("1250")


def test_funded_exposure_limits():
    assert funded_margin_exposure_limit("10000") == Decimal("2500")
    assert funded_notional_limit("10000") == Decimal("20000")


def test_unknown_program_resolves_to_none_and_never_fabricates_limits():
    assert resolve_program_rules(None) is None
    assert resolve_program_rules("") is None
    assert resolve_program_rules("NOT_A_REAL_PROGRAM") is None
    assert daily_loss_limit("NOT_A_REAL_PROGRAM", "25000") is None
    assert maximum_loss_limit("NOT_A_REAL_PROGRAM", "25000") is None


def test_program_lookup_is_case_and_whitespace_insensitive():
    assert resolve_program_rules(" hyro_core ").program == "HYRO_CORE"


def test_invalid_balance_does_not_fabricate_a_limit():
    assert daily_loss_limit("HYRO_CORE", None) is None
    assert daily_loss_limit("HYRO_CORE", "-1") is None
    assert daily_loss_limit("HYRO_CORE", "0") is None
    assert maximum_loss_limit("HYRO_CORE", "not-a-number") is None
    assert funded_margin_exposure_limit("nan") is None
    assert funded_notional_limit("0") is None


def test_sources_and_confirmation_date_are_recorded():
    assert CONFIRMED_AT == "2026-12-12"
    assert any("hyrotrader.com" in url for url in OFFICIAL_SOURCE_URLS)
    assert all(url.startswith("https://") for url in OFFICIAL_SOURCE_URLS)
    assert len(HYRO_PROGRAM_RULES) >= 5
