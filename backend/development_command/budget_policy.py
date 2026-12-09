"""API budget policy (DC-08 Phase D).

The enforcement priority order is fixed and strict:

    1. PROVIDER_SIDE_HARD_LIMIT      — provider enforces the cap at billing time
    2. TRUSTED_GATEWAY_HARD_LIMIT    — all model traffic passes a DC-controlled
                                       gateway that enforces the cap
    3. VERIFIED_REQUEST_LEVEL_ENFORCEMENT — DC intercepts every request (only
                                       possible via a gateway)
    4. ESTIMATION_ONLY               — post-hoc measurement; NOT enforcement

``ESTIMATION_ONLY`` is never treated as enforcement. A budget policy is only
"enforced" when its tier is 1, 2, or 3 *and* a positive ``max_cost_usd`` is
configured. Unknown-priced models are refused (they cannot be budgeted).

This module never fabricates a billed amount. Estimates and actuals stay
distinct, and an unverified cost is reported as ``UNKNOWN`` rather than 0.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

TIER_PROVIDER_SIDE = "PROVIDER_SIDE_HARD_LIMIT"
TIER_GATEWAY = "TRUSTED_GATEWAY_HARD_LIMIT"
TIER_REQUEST_LEVEL = "VERIFIED_REQUEST_LEVEL_ENFORCEMENT"
TIER_ESTIMATION = "ESTIMATION_ONLY"

ENFORCEMENT_TIERS = (TIER_PROVIDER_SIDE, TIER_GATEWAY, TIER_REQUEST_LEVEL, TIER_ESTIMATION)

# DC-09 Phase D: execution-path classification for API usage/cost visibility.
# These are *reporting* classifications; only HARD_LIMIT_VERIFIED maps to an
# enforced hard limit. MONITORING_ONLY/ESTIMATION_ONLY/UNVERIFIED are never
# presented as a guaranteed cap.
HARD_LIMIT_VERIFIED = "HARD_LIMIT_VERIFIED"
MONITORING_ONLY = "MONITORING_ONLY"
ESTIMATION_ONLY = "ESTIMATION_ONLY"
UNVERIFIED = "UNVERIFIED"

EXECUTION_PATH_TIERS = (HARD_LIMIT_VERIFIED, MONITORING_ONLY, ESTIMATION_ONLY, UNVERIFIED)


def classify_execution_path(policy: "BudgetPolicy") -> str:
    """Classify the execution path's cost-control strength.

    - HARD_LIMIT_VERIFIED: an enforcing (verified) tier + positive cost cap.
    - MONITORING_ONLY: a positive cost cap but no hard-enforcement tier.
    - ESTIMATION_ONLY: an estimation tier (post-hoc measurement only).
    - UNVERIFIED: no cap, no tier — nothing is being measured or enforced.
    """
    verdict = evaluate(policy)
    if verdict["enforced"]:
        return HARD_LIMIT_VERIFIED
    if policy.max_cost_usd is not None and policy.max_cost_usd > 0:
        return MONITORING_ONLY
    if verdict["tier"] == TIER_ESTIMATION:
        return ESTIMATION_ONLY
    return UNVERIFIED


@dataclass
class BudgetPolicy:
    """A bounded spending policy for one paid agent run."""

    provider: str = "deepseek"
    model: str = "deepseek/deepseek-flash"
    max_cost_usd: Optional[float] = None
    max_input_tokens: Optional[int] = None
    max_output_tokens: Optional[int] = None
    max_requests: int = 1
    max_runtime_seconds: int = 600
    max_concurrent: int = 1
    # Claimed enforcement tier. This is *never* trusted on its own — it must be
    # backed by verifiable evidence (see _verified_tier): a provider-side hard
    # limit flag set by the operator, or a reachable gateway.
    enforcement_tier: Optional[str] = None
    # Verifiable evidence backing the enforcement claim.
    gateway_url: Optional[str] = None
    provider_side_hard_limit_verified: bool = False
    # Whether the model's per-token price is known (unknown-priced models are
    # refused when a cost cap is required).
    price_known: bool = False
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "max_cost_usd": self.max_cost_usd,
            "max_input_tokens": self.max_input_tokens,
            "max_output_tokens": self.max_output_tokens,
            "max_requests": self.max_requests,
            "max_runtime_seconds": self.max_runtime_seconds,
            "max_concurrent": self.max_concurrent,
            "enforcement_tier": self.enforcement_tier,
            "gateway_url": self.gateway_url,
            "provider_side_hard_limit_verified": self.provider_side_hard_limit_verified,
            "price_known": self.price_known,
            "notes": self.notes,
        }


def policy_from_env() -> BudgetPolicy:
    """Build a policy from environment. No budget cap means no enforcement.

    The cap itself is never invented; an unset cap yields ``max_cost_usd=None``
    and tier ``ESTIMATION_ONLY`` (or ``None`` if not even estimation is wired).
    """
    cap = os.environ.get("DC_BUDGET_MAX_COST_USD")
    max_cost = float(cap) if cap not in (None, "") else None
    tier = os.environ.get("DC_BUDGET_ENFORCEMENT_TIER") or None
    provider = os.environ.get("DC_BUDGET_PROVIDER", "deepseek")
    model = os.environ.get("DC_BUDGET_MODEL", "deepseek/deepseek-flash")
    return BudgetPolicy(
        provider=provider,
        model=model,
        max_cost_usd=max_cost,
        max_input_tokens=_int_or_none(os.environ.get("DC_BUDGET_MAX_INPUT_TOKENS")),
        max_output_tokens=_int_or_none(os.environ.get("DC_BUDGET_MAX_OUTPUT_TOKENS")),
        max_requests=int(os.environ.get("DC_BUDGET_MAX_REQUESTS", "1")),
        max_runtime_seconds=int(os.environ.get("DC_BUDGET_MAX_RUNTIME_SECONDS", "600")),
        max_concurrent=int(os.environ.get("DC_BUDGET_MAX_CONCURRENT", "1")),
        enforcement_tier=tier,
        gateway_url=os.environ.get("DC_BUDGET_GATEWAY_URL") or None,
        provider_side_hard_limit_verified=os.environ.get("DC_BUDGET_PROVIDER_HARD_LIMIT_VERIFIED", "false") == "true",
        price_known=os.environ.get("DC_BUDGET_PRICE_KNOWN", "false") == "true",
    )


def _int_or_none(value: Optional[str]) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except ValueError:
        return None


def gateway_reachable(url: str, timeout: float = 2.0) -> bool:
    """Best-effort reachability check for a budget gateway.

    A tier claim of GATEWAY/REQUEST_LEVEL is only trusted when the gateway is
    actually reachable (so a self-declared env var can never stand in for a
    real gateway). Uses only stdlib urllib; a short timeout keeps this cheap.
    """
    try:
        import urllib.request

        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status < 500
    except Exception:
        return False


def verified_tier(policy: BudgetPolicy) -> Optional[str]:
    """Return the *verified* enforcement tier, downgrading unverified claims.

    - PROVIDER_SIDE_HARD_LIMIT requires ``provider_side_hard_limit_verified``.
    - TRUSTED_GATEWAY_HARD_LIMIT / VERIFIED_REQUEST_LEVEL_ENFORCEMENT require a
      reachable ``gateway_url``.
    Anything unverified degrades to ESTIMATION_ONLY (never treated as hard
    enforcement).
    """
    tier = policy.enforcement_tier
    if tier == TIER_PROVIDER_SIDE and policy.provider_side_hard_limit_verified:
        return tier
    if tier in (TIER_GATEWAY, TIER_REQUEST_LEVEL) and policy.gateway_url:
        if gateway_reachable(policy.gateway_url):
            return tier
        return TIER_ESTIMATION
    if tier in ENFORCEMENT_TIERS:
        return TIER_ESTIMATION
    return None


def is_enforcing_tier(tier: Optional[str]) -> bool:
    return tier in (TIER_PROVIDER_SIDE, TIER_GATEWAY, TIER_REQUEST_LEVEL)


def evaluate(policy: BudgetPolicy) -> Dict[str, Any]:
    """Return the budget-enforcement verdict for a policy.

    ``enforced`` is True only when a hard cap is present AND the *verified*
    tier is a real enforcement tier AND the model price is known (when a cost
    cap is set). A self-declared tier without evidence is downgraded to
    ESTIMATION_ONLY and never counts as enforcement.
    """
    blocking: List[str] = []
    tier = verified_tier(policy)
    has_cap = policy.max_cost_usd is not None and policy.max_cost_usd > 0

    if not has_cap:
        blocking.append("BUDGET_MAX_COST_UNSET")
    if not is_enforcing_tier(tier):
        blocking.append("BUDGET_ENFORCEMENT_TIER_NOT_HARD")
    if has_cap and not policy.price_known:
        blocking.append("MODEL_PRICE_UNKNOWN")
    if policy.max_requests < 1:
        blocking.append("MAX_REQUESTS_INVALID")
    if policy.max_runtime_seconds < 1:
        blocking.append("MAX_RUNTIME_INVALID")

    # Hard-enforceable dimensions regardless of cost cap (DC-controlled).
    hard_dimensions = {
        "concurrency": True,  # store-level single consumer
        "requests": True,  # single run
        "runtime": True,  # subprocess timeout kills process tree
    }
    # Token/cost are only hard-enforceable via provider/gateway/request-level.
    cost_hard = is_enforcing_tier(tier)

    enforced = (
        has_cap
        and is_enforcing_tier(tier)
        and policy.price_known
        and not any(b in blocking for b in ("MAX_REQUESTS_INVALID", "MAX_RUNTIME_INVALID"))
    )

    return {
        "enforced": enforced,
        "claimed_tier": policy.enforcement_tier,
        "tier": tier,
        "tier_is_enforcement": is_enforcing_tier(tier),
        "has_cost_cap": has_cap,
        "price_known": policy.price_known,
        "hard_dimensions": hard_dimensions,
        "cost_hard_enforced": cost_hard,
        "blocking_conditions": blocking,
        "budget_enforcement_acceptance": "PASS" if enforced else "BLOCKED",
        "notes": policy.notes,
    }
