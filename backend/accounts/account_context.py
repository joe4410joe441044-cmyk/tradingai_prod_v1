"""Integrated account context: one immutable AccountId threaded end-to-end.

This assembles a read-only, cross-checked projection across the canonical
stages: registry identity -> verification -> observation -> universe -> (display
account).  It never grants execution authority and never binds by a display
label, provider key, or trial key — only the immutable ``AccountId``.

Display vs runtime separation is enforced structurally: ``display_label`` is
carried only as an operator-facing label, while every authority projection is
keyed by ``account_id``.  Money Management and PROP rule evaluation remain
external dependencies (DD/DDA) that a downstream consumer must resolve against
``account_id``, never the label.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .account_observation import AccountObservationRecord
from .account_universe import AccountUniverseResult
from .models import AccountId, AccountIdentity, AccountLifecycleState


@dataclass(frozen=True)
class IntegratedAccountContext:
    """Cross-checked, read-only threading of one AccountId."""

    account_id: AccountId
    identity: AccountIdentity
    lifecycle_state: AccountLifecycleState
    verification: str
    observation: AccountObservationRecord | None
    universe: AccountUniverseResult | None

    def __post_init__(self) -> None:
        if not isinstance(self.account_id, AccountId):
            raise TypeError("account_id must be AccountId")
        if not isinstance(self.identity, AccountIdentity):
            raise TypeError("identity must be AccountIdentity")
        if self.identity.account_id != self.account_id:
            raise ValueError("identity does not belong to the context account")
        object.__setattr__(self, "lifecycle_state", AccountLifecycleState(self.lifecycle_state))
        if not isinstance(self.verification, str) or not self.verification:
            raise ValueError("verification must be a non-empty string")
        if self.observation is not None:
            if not isinstance(self.observation, AccountObservationRecord):
                raise TypeError("observation must be AccountObservationRecord or None")
            if self.observation.account_id != self.account_id:
                raise ValueError("observation does not belong to the context account")
        if self.universe is not None:
            if not isinstance(self.universe, AccountUniverseResult):
                raise TypeError("universe must be AccountUniverseResult or None")
            if self.universe.account_id != self.account_id:
                raise ValueError("universe does not belong to the context account")

    def to_dict(self) -> dict[str, Any]:
        identity = self.identity
        return {
            "accountId": self.account_id.value,
            "displayLabel": None,  # filled by the builder from the registry record
            "accountType": identity.account_type.value,
            "executionMode": identity.execution_mode.value,
            "executionVenue": identity.execution_venue.value,
            "program": identity.prop_program.value if identity.prop_program else None,
            "phase": identity.prop_phase.value if identity.prop_phase else None,
            "lifecycleState": self.lifecycle_state.value,
            "verification": self.verification,
            "executionAuthority": False,
            "moneyManagement": {
                "authority": "EXTERNAL_DEPENDENCY",
                "accountId": self.account_id.value,
            },
            "propRules": {
                "authority": "EXTERNAL_DEPENDENCY",
                "accountId": self.account_id.value,
            },
        }


def build_integrated_account_context(
    account_id: AccountId,
    *,
    identity: AccountIdentity,
    verification: str,
    observation: AccountObservationRecord | None = None,
    universe: AccountUniverseResult | None = None,
) -> IntegratedAccountContext:
    """Assemble a cross-checked context; rejects any cross-account mismatch."""
    return IntegratedAccountContext(
        account_id=account_id,
        identity=identity,
        lifecycle_state=identity.lifecycle_state,
        verification=verification,
        observation=observation,
        universe=universe,
    )
