"""Wiring that connects a saved PROP configuration to the MANUAL entry gate.

FIX-R1 records *that* a revision was applied.  FIX-R2 needs the runtime to know
*which* configuration a MANUAL intent must match.  Both halves are only useful
if something connects them, and that connection has to be honest about
ambiguity: there is no single "current" PROP configuration, because the
operator can save several (provider / challenge / phase / account) tuples.

The rule used here is deliberately strict:

* exactly **one** configuration may be both applied at its current revision and
  contract-verified;
* zero means "no runtime configuration is in force" -> the provider returns
  ``None`` and a Hyro MANUAL entry is denied;
* more than one means the runtime cannot tell which contract governs the
  account -> the provider returns ``None`` as well.

Nothing is inferred from recency, list order, or a display selection, and the
provider grants no authority: it only names the revision a request must match.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Mapping

__all__ = [
    "build_configuration_authority_provider",
    "resolve_governing_configuration",
]

# The exact shape a registry-issued account id has (see ``AccountId``).  A
# segment that does not match is not an account, so it cannot identify the
# account a contract governs.
_BOUND_ACCOUNT_SEGMENT = re.compile(r"\Aacc_[0-9a-f]{32}\Z")


def _bound_account_segment(key: object) -> str | None:
    """The account segment of a ``provider|challenge|phase|account`` key.

    Returns ``None`` when the key does not name a formally bound account.  A
    short or malformed key (``HYROTRADER|CORE|PHASE_1``) and the ``UNLINKED``
    draft sentinel both answer ``None``: neither identifies an account.
    """

    if not isinstance(key, str) or "|" not in key:
        return None
    segment = key.rsplit("|", 1)[-1].strip()
    return segment if _BOUND_ACCOUNT_SEGMENT.match(segment) else None


def resolve_governing_configuration(
    configurations: Mapping[str, Any] | None,
    applied: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """Return the single governing configuration, or ``None`` when ambiguous.

    ``configurations`` maps ``configuration_key`` -> configuration object with
    ``configuration_revision`` and ``is_contract_verified``.  ``applied`` maps
    ``configuration_key`` -> application projection with ``state`` and
    ``appliedRevision``.

    FIX-U2: a configuration whose account segment is ``UNLINKED`` (or absent)
    has no formal account binding and is never eligible.  It is skipped rather
    than counted, so:

    * an applied ``UNLINKED`` draft can never govern a route, and
    * a leftover ``UNLINKED`` record cannot make a correctly bound
      configuration ambiguous by inflating the candidate count.
    """

    if not isinstance(configurations, Mapping) or not isinstance(applied, Mapping):
        return None
    governing: list[dict[str, Any]] = []
    for key, configuration in configurations.items():
        record = applied.get(key)
        if not isinstance(record, Mapping):
            continue
        if record.get("state") != "APPLIED":
            continue
        revision = getattr(configuration, "configuration_revision", None)
        if not isinstance(revision, int) or isinstance(revision, bool):
            continue
        if record.get("appliedRevision") != revision:
            continue
        if not getattr(configuration, "is_contract_verified", False):
            continue
        account = getattr(configuration, "account_id", None)
        segment = _bound_account_segment(key)
        if segment is None:
            # Not a registry-issued account: the UNLINKED draft sentinel, a
            # shortened key, or a segment this build cannot recognise.
            continue
        if not isinstance(account, str) or account != segment:
            # The document must name the same formally bound account its key
            # names.  A draft, or a pair that disagrees with itself, governs
            # nothing.
            continue
        governing.append({"key": key, "revision": revision})
    if len(governing) != 1:
        return None
    return governing[0]


def build_configuration_authority_provider(
    *,
    configuration_store: Any,
    application_store: Any,
) -> Callable[[], dict[str, Any] | None]:
    """Build the zero-argument provider the BotManager expects.

    Returns ``None`` (never a guess) when the durable stores are unavailable,
    unreadable, or hold zero/multiple governing configurations.
    """

    def provider() -> dict[str, Any] | None:
        if configuration_store is None or application_store is None:
            return None
        try:
            snapshot = configuration_store.load()
            configurations = getattr(snapshot, "configurations", None)
            if not isinstance(configurations, Mapping):
                return None
            applied: dict[str, Any] = {}
            for key in configurations:
                try:
                    applied[key] = application_store.get(key)
                except Exception:
                    return None
            return resolve_governing_configuration(configurations, applied)
        except Exception:
            return None

    return provider
