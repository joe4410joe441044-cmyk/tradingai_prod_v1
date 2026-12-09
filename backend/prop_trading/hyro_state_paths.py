"""Shared, release-independent storage root for Hyro read/execution state.

The observation, pretrade, saved-snapshot, session-runner and automation
modules must not resolve their durable state relative to the *deployed code*
directory: a release switch replaces that directory and would silently reset
the pre-send journal and the read-only projections.

``TRADINGAI_HYRO_STATE_DIR`` lets the operator point all of these modules at a
single shared directory (for example the same runtime volume that already
holds the durable account registry).  When it is unset the historical
``<repo>/tmp/chatgpt_reviews`` location is preserved so existing worktrees and
tests keep their current layout.
"""

from __future__ import annotations

from pathlib import Path
import os

HYRO_STATE_DIR_ENV = "TRADINGAI_HYRO_STATE_DIR"

_DEFAULT_STATE_DIR = Path(__file__).resolve().parents[2] / "tmp" / "chatgpt_reviews"


def hyro_state_root() -> Path:
    """Return the single durable root for Hyro state files.

    The override must be an absolute path so a typo cannot silently create a
    relative directory inside the release.
    """

    raw = os.environ.get(HYRO_STATE_DIR_ENV)
    if raw:
        candidate = Path(raw)
        if candidate.is_absolute():
            return candidate
    return _DEFAULT_STATE_DIR


__all__ = ["HYRO_STATE_DIR_ENV", "hyro_state_root"]
