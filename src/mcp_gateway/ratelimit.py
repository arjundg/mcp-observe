"""Rate limiting engine for MCP Gateway.

Implements a sliding window rate limiter with in-memory storage.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import NamedTuple


class RateLimitResult(NamedTuple):
    """Result of a rate limit check."""

    allowed: bool
    limit: int
    remaining: int
    reset_at: float  # Unix timestamp when the window resets


class RateLimiter:
    """Sliding window rate limiter with in-memory storage.

    Tracks requests per consumer within a sliding time window.
    Each consumer has a configurable requests-per-minute (RPM) limit.
    """

    def __init__(self, default_rpm: int = 60) -> None:
        self._default_rpm = default_rpm
        # consumer_id → deque of request timestamps
        self._windows: dict[str, deque[float]] = defaultdict(deque)

    def check(self, consumer_id: str, rpm_limit: int | None = None) -> RateLimitResult:
        """Check if a request is allowed under the rate limit.

        Args:
            consumer_id: The consumer making the request.
            rpm_limit: Override rate limit for this consumer. Uses default if None.

        Returns:
            RateLimitResult with allowed status and rate limit info.
        """
        limit = rpm_limit or self._default_rpm
        now = time.monotonic()
        window_start = now - 60.0  # 1-minute sliding window

        window = self._windows[consumer_id]

        # Evict expired entries
        while window and window[0] < window_start:
            window.popleft()

        if len(window) >= limit:
            # Rate limit exceeded
            reset_at = window[0] + 60.0  # When the oldest entry expires
            return RateLimitResult(
                allowed=False,
                limit=limit,
                remaining=0,
                reset_at=reset_at,
            )

        # Allow the request
        window.append(now)
        remaining = max(0, limit - len(window))
        reset_at = window[0] + 60.0 if window else now + 60.0

        return RateLimitResult(
            allowed=True,
            limit=limit,
            remaining=remaining,
            reset_at=reset_at,
        )

    def reset(self, consumer_id: str) -> None:
        """Reset the rate limit window for a consumer."""
        self._windows.pop(consumer_id, None)

    def reset_all(self) -> None:
        """Reset all rate limit windows."""
        self._windows.clear()
