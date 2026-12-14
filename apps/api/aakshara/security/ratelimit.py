"""SEC-04 rate limiting. Fixed-window counters keyed by (bucket, subject). Redis in deployed envs."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass

from ..config import get_settings


@dataclass(frozen=True)
class Limit:
    name: str
    max_hits: int
    window_s: int


# Chosen limits (documented in docs/security/SEC-04.md)
LOGIN_IP = Limit("login_ip", 20, 300)
LOGIN_ACCOUNT = Limit("login_account", 8, 900)
MFA_ACCOUNT = Limit("mfa_account", 6, 300)
OTP_ACCOUNT = Limit("otp_account", 5, 900)
RESET_IP = Limit("reset_ip", 5, 900)
RESET_ACCOUNT = Limit("reset_account", 3, 3600)
PUBLIC_FORM_IP = Limit("public_form_ip", 10, 600)
VERIFY_IP = Limit("verify_ip", 30, 60)
EXPENSIVE_TENANT = Limit("expensive_tenant", 30, 60)  # reports/exports/dry-runs per tenant
EXPENSIVE_USER = Limit("expensive_user", 10, 60)
WEBHOOK_IP = Limit("webhook_ip", 600, 60)
API_USER = Limit("api_user", 1200, 60)


class _MemoryStore:
    def __init__(self) -> None:
        self._d: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, window: int) -> int:
        now = time.time()
        with self._lock:
            count, exp = self._d.get(key, (0, now + window))
            if now > exp:
                count, exp = 0, now + window
            count += 1
            self._d[key] = (count, exp)
            return count

    def reset(self) -> None:
        with self._lock:
            self._d.clear()


_memory = _MemoryStore()
_redis = None

_log = logging.getLogger("aakshara.ratelimit")


def _redis_client():
    global _redis
    if _redis is None:
        import redis

        # Short timeouts: a Redis outage must not stall requests (falls back below).
        _redis = redis.Redis.from_url(get_settings().redis_url, socket_timeout=0.5, socket_connect_timeout=0.5)
    return _redis


class RateLimited(Exception):
    def __init__(self, limit: Limit):
        self.limit = limit
        super().__init__(limit.name)


def check(limit: Limit, subject: str) -> None:
    key = f"rl:{limit.name}:{subject}"
    count = None
    if get_settings().rate_limit_backend == "redis":
        try:
            r = _redis_client()
            pipe = r.pipeline()
            pipe.incr(key)
            pipe.expire(key, limit.window_s, nx=True)
            count = pipe.execute()[0]
        except Exception as exc:  # noqa: BLE001 - any Redis failure degrades to the local limiter
            # T-12: keep limiting (per process) instead of failing open or turning a cache outage into an API outage.
            _log.warning("rate_limit_redis_unavailable fallback=memory error=%s", type(exc).__name__)
    if count is None:
        count = _memory.hit(key, limit.window_s)
    if count > limit.max_hits:
        raise RateLimited(limit)


def reset_memory() -> None:
    _memory.reset()
