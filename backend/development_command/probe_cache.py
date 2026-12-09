"""Bounded TTL cache with single-flight for expensive read-only DC probes.

DC-13B: the Supervisor page fanned out roughly sixteen read-only API calls at
once, and several of them run OS subprocesses (bubblewrap, ``opencode``,
``systemctl``, ``git``) or sweep the running runtime over HTTP. Each probe cost
seconds, every panel and every browser tab re-ran the same probes, and the
synchronous handlers queued behind each other until the browser's request
timeout fired even though the backend eventually produced a valid answer.

This module bounds that cost without inventing results:

* a result is cached for a short TTL,
* concurrent callers share one in-flight computation (single flight),
* a caller that cannot obtain a fresh value within ``wait_seconds`` receives
  the last *real* observation together with its age instead of an error,
* a failed computation is never cached, so a failure can never be replayed as
  a success.

Cached payloads keep their own ``generatedAt`` timestamps; callers that expose
a result also report ``ageSeconds`` so a stale-but-real observation is visible
rather than silently presented as live.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

DEFAULT_TTL_SECONDS = 60.0
DEFAULT_WAIT_SECONDS = 8.0


@dataclass(frozen=True)
class Cached:
    """A cached probe result plus how old it is."""

    value: Any
    age_seconds: float
    stale: bool

    def meta(self) -> dict:
        return {
            "ageSeconds": round(self.age_seconds, 3),
            "stale": self.stale,
        }


class ProbeComputeTimeout(RuntimeError):
    """Raised when no value is available and the in-flight computation is slow."""


class ProbeCache:
    """TTL cache for one expensive probe, with shared (single-flight) compute."""

    def __init__(
        self,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
        *,
        wait_seconds: float = DEFAULT_WAIT_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ttl_seconds = float(ttl_seconds)
        self.wait_seconds = float(wait_seconds)
        self._clock = clock
        self._state_lock = threading.Lock()
        self._compute_lock = threading.Lock()
        self._value: Any = None
        self._stored_at = 0.0
        self.compute_count = 0

    # -- internals ---------------------------------------------------------
    def _fresh_locked(self) -> Optional[Cached]:
        if self._value is None:
            return None
        age = self._clock() - self._stored_at
        if age < self.ttl_seconds:
            return Cached(self._value, age, False)
        return None

    def _last_locked(self) -> Optional[Cached]:
        if self._value is None:
            return None
        return Cached(self._value, self._clock() - self._stored_at, True)

    # -- public API --------------------------------------------------------
    def peek(self) -> Optional[Cached]:
        """Return a fresh value when one exists, without computing."""
        with self._state_lock:
            return self._fresh_locked()

    def get(self, compute: Callable[[], Any]) -> Cached:
        """Return a fresh value, sharing one computation across callers."""
        with self._state_lock:
            fresh = self._fresh_locked()
        if fresh is not None:
            return fresh

        if not self._compute_lock.acquire(timeout=self.wait_seconds):
            with self._state_lock:
                last = self._last_locked()
            if last is not None:
                return last
            raise ProbeComputeTimeout("probe is still being computed")

        try:
            # Another caller may have finished while we waited.
            with self._state_lock:
                fresh = self._fresh_locked()
            if fresh is not None:
                return fresh

            value = compute()  # never cached when it raises
            with self._state_lock:
                self._value = value
                self._stored_at = self._clock()
                self.compute_count += 1
            return Cached(value, 0.0, False)
        finally:
            self._compute_lock.release()

    def store_safely(self, compute: Callable[[], Any], fallback: Any) -> Cached:
        """Compute, but degrade to ``fallback`` instead of raising.

        Used by read-only status endpoints that must always answer: an
        unreachable probe is reported as UNKNOWN, never as a success.
        """
        try:
            return self.get(compute)
        except ProbeComputeTimeout:
            with self._state_lock:
                last = self._last_locked()
            if last is not None:
                return last
            return Cached(fallback, 0.0, True)

    def invalidate(self) -> None:
        with self._state_lock:
            self._value = None
            self._stored_at = 0.0


def unwrap(cached: Cached) -> Any:
    """Convenience: the raw value of a cache hit."""
    return cached.value
