from types import SimpleNamespace

from backend.prop_trading.runtime_binding import prepare_prop_paper_runtime, prop_paper_dedup_path


def test_runtime_records_dedup_path_without_inventing_an_account(tmp_path):
    app = SimpleNamespace(state=SimpleNamespace())
    engine = SimpleNamespace(mode="live", config={"dry_run": False}, exchange=object())
    assert prepare_prop_paper_runtime(app, engine, base_dir=tmp_path) == "NOT_BOUND"
    assert app.state.prop_paper_dedup_path == str(prop_paper_dedup_path(tmp_path))
    assert getattr(app.state, "prop_paper_protection", None) is None


def test_internal_paper_stays_normal_until_prop_authority_is_explicit(tmp_path):
    app = SimpleNamespace(state=SimpleNamespace())
    engine = SimpleNamespace(mode="paper", config={"dry_run": True}, exchange=None)
    assert prepare_prop_paper_runtime(app, engine, base_dir=tmp_path) == "INTERNAL_PAPER_NOT_PROP"
    assert app.state.prop_paper_dedup_path == str(prop_paper_dedup_path(tmp_path))
