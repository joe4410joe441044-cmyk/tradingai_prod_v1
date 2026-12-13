"""Guards for the independent pre-deployment audit findings (2026-12-13).

These are structural guards rather than behavioural tests: each one pins a
property that is easy to reintroduce by accident and expensive to notice.

F1 (HIGH) — the MANUAL configuration gate must compare against the *armed*
account, never against the account a request claims.  Behavioural coverage lives
in ``test_cc01_account_scoped_configuration_authority.py``.

F3 (MEDIUM) — ``HyroAutomationService.submit_strategy_order`` must not call the
transport directly: it owns no durable pre-send marker, so a send from there
would be an unrecorded second route to ``place_order``.
"""

from pathlib import Path

SERVICE = Path("backend/prop_trading/hyro_automation_service.py")


def test_the_internal_ingress_cannot_reach_the_adapter_submit_directly():
    if not SERVICE.is_file():
        # DC-PRES excludes the execution service from this release, so the
        # unjournaled ingress cannot exist here at all.
        assert not SERVICE.exists()
        return
    source = SERVICE.read_text(encoding="utf-8")
    assert "self._adapter.submit_strategy_order(" not in source


def test_the_internal_ingress_refuses_with_a_coded_reason():
    if not SERVICE.is_file():
        assert not SERVICE.exists()
        return
    source = SERVICE.read_text(encoding="utf-8")
    assert "HYRO_STRATEGY_ORDER_JOURNAL_REQUIRED" in source


def test_the_manual_gate_does_not_scope_by_the_request_account():
    """The gate must not derive an account from ``expectedConfigurationKey``."""

    source = Path("backend/bot_manager/bot_manager.py").read_text(encoding="utf-8")
    assert "expectedConfigurationKey" in source
    # The regression this pins: asking the provider about the claimed account.
    assert "provider(claimed_account)" not in source
    assert "claimed_account" not in source
