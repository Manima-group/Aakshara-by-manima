"""T-12: Redis outage degrades rate limiting to the in-process limiter; it neither fails open nor raises 500."""
from __future__ import annotations

import pytest

from aakshara.security import ratelimit


class _Down:
    def pipeline(self):
        raise ConnectionError("redis down")


def test_redis_outage_falls_back_to_memory_and_still_limits(monkeypatch):
    s = ratelimit.get_settings()
    monkeypatch.setattr(s, "rate_limit_backend", "redis")
    monkeypatch.setattr(ratelimit, "_redis", _Down())
    ratelimit.reset_memory()
    lim = ratelimit.Limit("unit_fallback", 3, 60)
    for _ in range(3):
        ratelimit.check(lim, "subject-1")
    with pytest.raises(ratelimit.RateLimited):
        ratelimit.check(lim, "subject-1")
    ratelimit.check(lim, "subject-2")  # other subjects unaffected
