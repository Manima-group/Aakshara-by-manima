"""Mixed read/write API load test against a running stack (synthetic demo accounts only).

    uv run --project apps/api python scripts/load/loadtest.py --base http://localhost:8000 --users 100 --seconds 60

Sessions are shared by virtual users (login rate limits are per IP). Reports p50/p95/p99 per operation, error and
rate-limit counts, and checks the V4-35 proposed target: p95 < 500 ms for ordinary indexed reads/writes.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import time
from collections import defaultdict

import httpx
import pyotp

PASSWORD = "Demo@Aakshara2026"
TOTP = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
TENANTS = ["school-a", "school-b", "college-c"]


_CACHE: dict = {}


async def login(base: str, email: str) -> tuple[httpx.AsyncClient, str]:
    """Reuse a cached session (login is rate limited per IP by design, SEC-04)."""
    c = httpx.AsyncClient(base_url=base, timeout=30, limits=httpx.Limits(max_connections=200, max_keepalive_connections=200))
    if email in _CACHE:
        c.cookies.update(_CACHE[email]["cookies"])
        if (await c.get("/api/v1/me")).status_code == 200:
            return c, _CACHE[email]["csrf"]
    r = await c.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD, "portal": "institution"})
    r.raise_for_status()
    csrf = r.json()["csrf_token"]
    if r.json().get("mfa_required"):
        v = await c.post("/api/v1/auth/mfa/verify", json={"code": pyotp.TOTP(TOTP).now()}, headers={"X-CSRF-Token": csrf})
        v.raise_for_status()
    _CACHE[email] = {"cookies": dict(c.cookies), "csrf": csrf}
    return c, csrf


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--users", type=int, default=100)
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--out", default=None)
    ap.add_argument("--session-cache", default="/tmp/aakshara-load-sessions.json")
    ap.add_argument("--tokens", default=None, help="JSON from mint_sessions.py: one bearer session per virtual user")
    ap.add_argument("--think-min", type=float, default=0.0)
    ap.add_argument("--think-max", type=float, default=0.0)
    a = ap.parse_args()
    if a.tokens:
        await token_mode(a)
        return
    try:
        with open(a.session_cache) as f:
            _CACHE.update(json.load(f))
    except (OSError, ValueError):
        pass

    sessions = {}
    for t in TENANTS:
        for role in ("owner", "principal", "accounts"):
            sessions[(t, role)] = await login(a.base, f"{role}@{t}.example")
    with open(a.session_cache, "w") as f:
        json.dump(_CACHE, f)
    # a sample of student ids per tenant for object reads
    ids = {}
    for t in TENANTS:
        c, _ = sessions[(t, "owner")]
        ids[t] = [s["id"] for s in (await c.get("/api/v1/students", params={"limit": 50, "q": "Synth1"})).json()["items"]]

    lat: dict[str, list[float]] = defaultdict(list)
    codes: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    stop = time.monotonic() + a.seconds

    async def op(name: str, coro):
        t0 = time.perf_counter()
        try:
            r = await coro
            code = r.status_code
        except httpx.HTTPError:
            code = 599
        dt = (time.perf_counter() - t0) * 1000
        codes[name][code] += 1
        if code < 400:
            lat[name].append(dt)

    async def vu(i: int):
        rnd = random.Random(i)
        t = TENANTS[i % 3]
        owner, _ = sessions[(t, "owner")]
        acc, _ = sessions[(t, "accounts")]
        pr, csrf = sessions[(t, "principal")]
        while time.monotonic() < stop:
            x = rnd.random()
            if x < 0.40:
                await op("students.search", owner.get("/api/v1/students", params={"limit": 25, "q": f"Synth{rnd.randint(1, 99)}"}))
            elif x < 0.60:
                await op("students.get", owner.get(f"/api/v1/students/{rnd.choice(ids[t])}"))
            elif x < 0.75:
                await op("me.capabilities", owner.get("/api/v1/me/capabilities"))
            elif x < 0.85:
                await op("finance.invoices", acc.get("/api/v1/finance/invoices", params={"limit": 25}))
            elif x < 0.95:
                await op("academics.sections", owner.get("/api/v1/academics/sections"))
            else:
                await op("connect.notice.create", pr.post("/api/v1/connect/notices", headers={"X-CSRF-Token": csrf},
                                                         json={"title": f"Load test notice {i}", "body": "Synthetic",
                                                               "audience": "staff"}))

    t0 = time.monotonic()
    await asyncio.gather(*(vu(i) for i in range(a.users)))
    elapsed = time.monotonic() - t0
    report = {"users": a.users, "seconds": round(elapsed, 1), "operations": {}}
    total = sum(sum(v.values()) for v in codes.values())
    for name in sorted(codes):
        xs = sorted(lat[name])
        q = (lambda p: round(xs[min(len(xs) - 1, int(p * len(xs)))], 1)) if xs else (lambda p: None)
        report["operations"][name] = {"count": sum(codes[name].values()), "status": dict(codes[name]),
                                      "p50_ms": q(0.50), "p95_ms": q(0.95), "p99_ms": q(0.99),
                                      "mean_ms": round(statistics.fmean(xs), 1) if xs else None}
    errors = sum(n for v in codes.values() for c, n in v.items() if c >= 500)
    limited = sum(n for v in codes.values() for c, n in v.items() if c == 429)
    report.update({"total_requests": total, "throughput_rps": round(total / elapsed, 1), "server_errors": errors,
                   "rate_limited": limited,
                   "p95_target_met": all((o["p95_ms"] or 0) < 500 for o in report["operations"].values())})
    print(json.dumps(report, indent=2))
    if a.out:
        with open(a.out, "w") as f:
            json.dump(report, f, indent=2)
    with open(a.session_cache, "w") as f:
        json.dump(_CACHE, f)
    for c, _ in sessions.values():
        await c.aclose()


def summarize(a, lat, codes, elapsed, extra=None) -> dict:
    report = {"users": a.users, "seconds": round(elapsed, 1), "think_s": [a.think_min, a.think_max], "operations": {}}
    total = sum(sum(v.values()) for v in codes.values())
    for name in sorted(codes):
        xs = sorted(lat[name])
        q = (lambda p, xs=xs: round(xs[min(len(xs) - 1, int(p * len(xs)))], 1)) if xs else (lambda p: None)
        report["operations"][name] = {"count": sum(codes[name].values()), "status": dict(codes[name]),
                                      "p50_ms": q(0.50), "p95_ms": q(0.95), "p99_ms": q(0.99)}
    report.update({"total_requests": total, "throughput_rps": round(total / elapsed, 1),
                   "server_errors": sum(n for v in codes.values() for c, n in v.items() if c >= 500),
                   "rate_limited": sum(n for v in codes.values() for c, n in v.items() if c == 429),
                   "p95_target_met": all((o["p95_ms"] or 0) < 500 for o in report["operations"].values())})
    report.update(extra or {})
    return report


async def token_mode(a) -> None:
    """Each virtual user is its own signed-in staff member with think time between actions."""
    toks = json.load(open(a.tokens))[: a.users]
    a.users = len(toks)
    lat: dict[str, list[float]] = defaultdict(list)
    codes: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    limits = httpx.Limits(max_connections=a.users + 10, max_keepalive_connections=a.users + 10)
    client = httpx.AsyncClient(base_url=a.base, timeout=30, limits=limits)
    owner_ids: dict[str, list[str]] = {}
    for t in TENANTS:
        tok = next(x["token"] for x in toks if x["tenant"] == t and x["role"] == "principal")
        r = await client.get("/api/v1/students", params={"limit": 50, "q": "Synth1"}, headers={"Authorization": f"Bearer {tok}"})
        owner_ids[t] = [s["id"] for s in r.json()["items"]]
    stop = time.monotonic() + a.seconds

    async def op(name, method, path, h, **kw):
        t0 = time.perf_counter()
        try:
            code = (await client.request(method, path, headers=h, **kw)).status_code
        except httpx.HTTPError:
            code = 599
        codes[name][code] += 1
        if code < 400:
            lat[name].append((time.perf_counter() - t0) * 1000)

    async def vu(i: int, s: dict):
        rnd = random.Random(i)
        h = {"Authorization": f"Bearer {s['token']}"}
        await asyncio.sleep(rnd.uniform(0, max(a.think_max, 1.0)))  # ramp-up spread
        while time.monotonic() < stop:
            x, role, t = rnd.random(), s["role"], s["tenant"]
            if x < 0.25:
                await op("me.capabilities", "GET", "/api/v1/me/capabilities", h)
            elif role == "accountant":
                await op("finance.invoices", "GET", "/api/v1/finance/invoices", h, params={"limit": 25})
            elif role == "faculty":
                await op("connect.notices", "GET", "/api/v1/connect/notices", h, params={"limit": 25})
            elif role == "admission_counsellor":
                if t != "school-b":
                    await op("admissions.leads", "GET", "/api/v1/admissions/leads", h, params={"limit": 25})
                else:  # admissions is not entitled in School B; counsellors also lack notices read (deny-by-default)
                    await op("me.capabilities", "GET", "/api/v1/me/capabilities", h)
            elif x < 0.65:
                await op("students.search", "GET", "/api/v1/students", h, params={"limit": 25, "q": f"Synth{rnd.randint(1, 99)}"})
            elif x < 0.93:
                await op("students.get", "GET", f"/api/v1/students/{rnd.choice(owner_ids[t])}", h)
            else:
                await op("connect.notice.create", "POST", "/api/v1/connect/notices", h,
                         json={"title": f"Load test notice {i}", "body": "Synthetic", "audience": "staff"})
            await asyncio.sleep(rnd.uniform(a.think_min, a.think_max))

    t0 = time.monotonic()
    await asyncio.gather(*(vu(i, s) for i, s in enumerate(toks)))
    report = summarize(a, lat, codes, time.monotonic() - t0, {"mode": "one session per user (minted)"})
    print(json.dumps(report, indent=2))
    if a.out:
        with open(a.out, "w") as f:
            json.dump(report, f, indent=2)
    await client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
