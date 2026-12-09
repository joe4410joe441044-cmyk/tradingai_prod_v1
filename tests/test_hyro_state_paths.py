from pathlib import Path

from backend.prop_trading import hyro_state_paths
from backend.prop_trading.hyro_state_paths import HYRO_STATE_DIR_ENV, hyro_state_root


def test_default_state_root_is_absolute_and_outside_the_backend_package(monkeypatch):
    monkeypatch.delenv(HYRO_STATE_DIR_ENV, raising=False)
    root = hyro_state_root()
    assert root.is_absolute()
    assert root.name == "chatgpt_reviews"
    assert Path("backend") not in root.parts


def test_absolute_override_is_used_verbatim(monkeypatch, tmp_path):
    monkeypatch.setenv(HYRO_STATE_DIR_ENV, str(tmp_path / "shared"))
    assert hyro_state_root() == tmp_path / "shared"


def test_relative_override_is_ignored_and_default_is_kept(monkeypatch):
    monkeypatch.setenv(HYRO_STATE_DIR_ENV, "relative/journal")
    assert hyro_state_root() == hyro_state_paths._DEFAULT_STATE_DIR
    assert hyro_state_root().is_absolute()


def test_journal_and_session_paths_follow_the_shared_root(monkeypatch, tmp_path):
    shared = tmp_path / "shared"
    monkeypatch.setattr(hyro_state_paths, "_DEFAULT_STATE_DIR", shared)
    monkeypatch.delenv(HYRO_STATE_DIR_ENV, raising=False)
    assert hyro_state_root() == shared
    from backend.prop_trading.hyro_session_runner import send_journal_path
    assert send_journal_path("exec-test").parent == shared
