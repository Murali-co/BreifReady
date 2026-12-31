"""In-memory per-IP sliding window rate limiter and request size guard."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    """Thread-safe per-IP sliding window rate limiter."""

    def __init__(self, max_requests_per_minute: int) -> None:
        self._limit = max_requests_per_minute
        self._window_seconds = 60.0
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def set_limit(self, max_requests_per_minute: int) -> None:
        with self._lock:
            self._limit = max_requests_per_minute

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def check(self, client_ip: str) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        if self._limit <= 0:
            return True, 0
        now = time.monotonic()
        cutoff = now - self._window_seconds
        with self._lock:
            q = self._hits[client_ip]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= self._limit:
                retry_after = max(1, int(q[0] + self._window_seconds - now) + 1)
                return False, retry_after
            q.append(now)
            return True, 0
