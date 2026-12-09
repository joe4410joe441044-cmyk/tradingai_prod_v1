"""Internal PAPER protection binding.

TradingAI PAPER is the in-process simulator. It is not a Hyro account and
not an external paper account. Production startup records the dedup path
and does not select PROP. A service is created only when the caller passes
the explicit runtime authority PROP_PAPER plus an already verified contract.
"""
from pathlib import Path

from backend.prop_trading.pre_breach import PaperPropProtection, _paper_context

DEDUP_DIRECTORY = Path("prop-paper")
DEDUP_FILENAME = "judged-closes.json"
PROP_PAPER_AUTHORITY = "PROP_PAPER"


def prop_paper_dedup_path(base_dir) -> Path:
    return Path(base_dir) / DEDUP_DIRECTORY / DEDUP_FILENAME


def prepare_prop_paper_runtime(app, engine, *, base_dir) -> str:
    """Record where a future PROP PAPER service would persist judged closes.

    This does not create a protection service and does not change NORMAL PAPER.
    """
    path = prop_paper_dedup_path(base_dir)
    app.state.prop_paper_dedup_path = str(path)
    existing = getattr(app.state, "prop_paper_protection", None)
    if existing is not None:
        if getattr(existing, "dedup_path", None) is None:
            existing.dedup_path = path
        return "ALREADY_BOUND"
    if engine is None or not _paper_context(engine):
        return "NOT_BOUND"
    return "INTERNAL_PAPER_NOT_PROP"


def bind_internal_paper_prop_runtime(app, engine, account, read_loss, *, base_dir, authority) -> str:
    """Attach protection to the existing internal paper engine.

    ``authority`` must be PROP_PAPER. Any other value leaves the engine as
    NORMAL PAPER. This function does not create an account and does not
    contact HyroTrader.
    """
    path = prop_paper_dedup_path(base_dir)
    app.state.prop_paper_dedup_path = str(path)
    if authority != PROP_PAPER_AUTHORITY:
        return "NORMAL_PAPER_UNCHANGED"
    if engine is None or not _paper_context(engine):
        return "NOT_BOUND"
    existing = getattr(app.state, "prop_paper_protection", None)
    if existing is not None:
        if getattr(existing, "dedup_path", None) is None:
            existing.dedup_path = path
        return "ALREADY_BOUND"
    service = PaperPropProtection(engine, account, read_loss, dedup_path=path)
    app.state.prop_paper_protection = service
    return "BOUND"
