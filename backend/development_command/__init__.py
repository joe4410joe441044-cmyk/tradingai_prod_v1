"""TradingAI Development Command — read-only foundation.

WORKSTREAM: DC
TASK_ID: TRADINGAI-DC-01-INTEGRATED-FOUNDATION-V1

This package exposes a READ-ONLY status surface that consolidates:
  - Workstream Registry (Git-observed state; Production state is UNKNOWN)
  - Cross-Tab Integration Registry
  - Knowledge Hub reuse status
  - OpenCode Task Controller status (design + safe scaffold)

Nothing in this package mutates Production, the trading runtime, or the
Knowledge Hub store. It only reads static registry data plus Git metadata.
"""

__all__ = ["__version__"]

__version__ = "0.1.0"
