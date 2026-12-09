from types import SimpleNamespace

from backend.prop_trading.runtime_binding import prepare_prop_paper_runtime, prop_paper_dedup_path


def test_runtime_records_dedup_path_without_inventing_an_account(tmp_path):
    app = SimpleNamespace(state=SimpleNamespace())
    engine = SimpleNamespace(mode="live", config={"dry_run": False}, exchange=object())
    assert prepare_prop_paper_runtime(app, engine, base_dir=tmp_path) == "NOT_BOUND"
    assert app.state.prop_paper_dedup_path == str(prop_paper_dedup_path(tmp_path))
    assert getattr(app.state, "prop_paper_protection", None) is None


def test_paper_context_stays_unbound_until_a_verified_account_exists(tmp_path):
    app = SimpleNamespace(state=SimpleNamespace())
    engine = SimpleNamespace(mode="paper", config={"dry_run": True}, exchange=None)
    assert prepare_prop_paper_runtime(app, engine, base_dir=tmp_path) == "PAPER_CONTEXT_WITHOUT_VERIFIED_ACCOUNT"
    assert app.state.prop_paper_dedup_path == str(prop_paper_dedup_path(tmp_path))
