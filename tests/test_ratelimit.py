"""Tests for the rate limiter."""

from __future__ import annotations

import time
from unittest.mock import patch

import pytest

from mcp_gateway.ratelimit import RateLimiter


def test_allows_within_limit() -> None:
    """Requests within the limit should be allowed."""
    limiter = RateLimiter(default_rpm=5)

    for i in range(5):
        result = limiter.check("consumer-1")
        assert result.allowed is True
        assert result.remaining == 5 - (i + 1)


def test_blocks_over_limit() -> None:
    """Requests over the limit should be blocked."""
    limiter = RateLimiter(default_rpm=3)

    for _ in range(3):
        result = limiter.check("consumer-1")
        assert result.allowed is True

    result = limiter.check("consumer-1")
    assert result.allowed is False
    assert result.remaining == 0


def test_per_consumer_isolation() -> None:
    """Different consumers have separate rate limit windows."""
    limiter = RateLimiter(default_rpm=2)

    # Consumer A uses up their limit
    limiter.check("consumer-a")
    limiter.check("consumer-a")
    assert limiter.check("consumer-a").allowed is False

    # Consumer B should still be allowed
    assert limiter.check("consumer-b").allowed is True


def test_custom_rpm_override() -> None:
    """Per-consumer RPM override should work."""
    limiter = RateLimiter(default_rpm=100)

    # Override with a tight limit
    limiter.check("tight-consumer", rpm_limit=1)
    result = limiter.check("tight-consumer", rpm_limit=1)
    assert result.allowed is False


def test_reset_consumer() -> None:
    """Resetting a consumer should clear their window."""
    limiter = RateLimiter(default_rpm=1)

    limiter.check("consumer-1")
    assert limiter.check("consumer-1").allowed is False

    limiter.reset("consumer-1")
    assert limiter.check("consumer-1").allowed is True


def test_reset_all() -> None:
    """Resetting all consumers should clear all windows."""
    limiter = RateLimiter(default_rpm=1)

    limiter.check("a")
    limiter.check("b")

    limiter.reset_all()

    assert limiter.check("a").allowed is True
    assert limiter.check("b").allowed is True
