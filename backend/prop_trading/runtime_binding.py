"""Server-side PAPER protection binding. No Hyro account is invented here."""
from pathlib import Path

from backend.prop_trading.pre_breach import _paper_context

DEDUP_DIRECTORY = Path("prop-paper")
DEDUP_FILENAME = "judged-closes.json"


def prop_paper_dedup_path(base_dir) -> Path:
    return Path(base_dir) / DEDUP_DIRECTORY / DEDUP_FILENAME


def prepare_prop_paper_runtime(app, engine, *, base_dir) -> str:
    """Record the dedup location. Bind a service only when one already exists."""
    path = prop_paper_dedup_path(base_dir)
    app.state.prop_paper_dedup_path = str(path)
    existing = getattr(app.state, "prop_paper_protection", None)
    if existing is not None:
        if getattr(existing, "dedup_path", None) is None:
            existing.dedup_path = path
        return "ALREADY_BOUND"
    if engine is None or not _paper_context(engine):
        return "NOT_BOUND"
    return "PAPER_CONTEXT_WITHOUT_VERIFIED_ACCOUNT"
