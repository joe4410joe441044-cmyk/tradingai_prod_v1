"""API budget controller (DC-08 Phase D).

The single gatekeeper for paid agent runs. Responsibilities:

* **Pre-check** — refuse a run when the policy is not hard-enforced (no cost
  cap, unknown model price, or an estimation-only tier). Unknown-priced models
  are refused outright.
* **Reserve** — create a persisted allocation *before* the subprocess starts.
* **Record** — accumulate measured token/cost usage after the run (audit).
* **Exhaust** — flag an allocation EXHAUSTED when any limit is exceeded.
* **Restore** — on restart, release any dangling ACTIVE allocation so no orphan
  reservation survives.

This controller never *fabricates* a billed amount: unverifiable cost is stored
as ``None`` and reported as UNKNOWN. A run is only allowed when
``enforce`` below returns an allowed verdict.
"""

from __future__ import annotations

import threading
from typing import Any, Dict, Optional

from backend.development_command import budget_policy as bp
from backend.development_command.budget_store import (
    BudgetStore,
    STATUS_ACTIVE,
    STATUS_COMPLETED,
    STATUS_EXHAUSTED,
    STATUS_RELEASED,
    get_budget_store,
)


class BudgetBlocked(RuntimeError):
    """Raised when a paid run cannot be budgeted safely."""


class BudgetController:
    def __init__(self, store: Optional[BudgetStore] = None):
        self.store = store or get_budget_store()
        self._lock = threading.RLock()

    def enforce(self, policy: bp.BudgetPolicy) -> Dict[str, Any]:
        """Return the pre-check verdict for a policy (no reservation yet)."""
        verdict = bp.evaluate(policy)
        if not verdict["enforced"]:
            raise BudgetBlocked(
                "API budget enforcement is not active: "
                + "; ".join(verdict["blocking_conditions"] or ["blocked"])
                + "."
            )
        return verdict

    def reserve(
        self,
        task_id: str,
        policy: bp.BudgetPolicy,
        *,
        enforcement_tier: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Pre-check then create a persisted allocation (RESERVED)."""
        verdict = self.enforce(policy)
        with self._lock:
            alloc = self.store.create(
                task_id=task_id,
                provider=policy.provider,
                model=policy.model,
                max_cost_usd=policy.max_cost_usd,
                max_input_tokens=policy.max_input_tokens,
                max_output_tokens=policy.max_output_tokens,
                max_requests=policy.max_requests,
                max_runtime_seconds=policy.max_runtime_seconds,
                reserved_cost_usd=policy.max_cost_usd,
                enforcement_tier=enforcement_tier or policy.enforcement_tier,
            )
        alloc["verdict"] = verdict
        return alloc

    def activate(self, allocation_id: str) -> Optional[Dict[str, Any]]:
        return self.store.update_status(allocation_id, STATUS_ACTIVE)

    def record_usage(
        self,
        allocation_id: str,
        *,
        actual_cost_usd: Optional[float] = None,
        actual_input_tokens: Optional[int] = None,
        actual_output_tokens: Optional[int] = None,
        requests_used: int = 1,
    ) -> Optional[Dict[str, Any]]:
        return self.store.record_usage(
            allocation_id,
            actual_cost_usd=actual_cost_usd,
            actual_input_tokens=actual_input_tokens,
            actual_output_tokens=actual_output_tokens,
            requests_used=requests_used,
        )

    def is_exhausted(self, allocation: Dict[str, Any]) -> bool:
        """True when any configured limit is exceeded by measured usage."""
        def _over(limit, actual):
            return limit is not None and actual is not None and actual > limit

        return (
            _over(allocation.get("max_cost_usd"), allocation.get("actual_cost_usd"))
            or _over(allocation.get("max_input_tokens"), allocation.get("actual_input_tokens"))
            or _over(allocation.get("max_output_tokens"), allocation.get("actual_output_tokens"))
            or (
                allocation.get("max_requests") is not None
                and (allocation.get("requests_used") or 0) > allocation["max_requests"]
            )
        )

    def finalize(
        self,
        allocation_id: str,
        *,
        actual_cost_usd: Optional[float] = None,
        actual_input_tokens: Optional[int] = None,
        actual_output_tokens: Optional[int] = None,
        requests_used: int = 1,
    ) -> Dict[str, Any]:
        """Record usage then close the allocation as COMPLETED or EXHAUSTED."""
        alloc = self.record_usage(
            allocation_id,
            actual_cost_usd=actual_cost_usd,
            actual_input_tokens=actual_input_tokens,
            actual_output_tokens=actual_output_tokens,
            requests_used=requests_used,
        )
        if alloc is None:
            raise BudgetBlocked(f"unknown allocation {allocation_id}")
        status = STATUS_EXHAUSTED if self.is_exhausted(alloc) else STATUS_COMPLETED
        return self.store.update_status(allocation_id, status) or {}

    def release(self, allocation_id: str) -> Optional[Dict[str, Any]]:
        return self.store.update_status(allocation_id, STATUS_RELEASED)

    def restore(self) -> int:
        return self.store.restore_active()

    def summary(self, limit: int = 200) -> Dict[str, Any]:
        allocs = self.store.list_allocations(limit=limit)
        total_actual = 0.0
        exhausted = 0
        for a in allocs:
            total_actual += a.get("actual_cost_usd") or 0.0
            if a.get("status") == STATUS_EXHAUSTED:
                exhausted += 1
        return {
            "allocations": allocs,
            "count": len(allocs),
            "total_actual_cost_usd": total_actual,
            "exhausted": exhausted,
        }
