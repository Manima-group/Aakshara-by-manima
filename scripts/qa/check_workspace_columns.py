"""Check that every generic web workspace's columns exist in the real API response (no silent "—" columns).

  python scripts/qa/check_workspace_columns.py --api http://localhost:8000 --tenant school-a
Synthetic demo accounts only; refuses non-local API hosts unless --allow-remote.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import re
import struct
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def totp(secret: str) -> str:
    key = base64.b32decode(secret)
    h = hmac.new(key, struct.pack(">Q", int(time.time() // 30)), hashlib.sha1).digest()
    o = h[-1] & 0xF
    return str((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000).zfill(6)


def call(api: str, path: str, token: str | None = None, body: dict | None = None):
    req = urllib.request.Request(api + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 - local QA tool, host checked in main
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, None


def first_list(data) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("items", "rows", "results", "data"):
            if isinstance(data.get(k), list):
                return data[k]
        for v in data.values():
            if isinstance(v, list):
                return v
    return []


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--tenant", default="school-a")
    ap.add_argument("--password", default="Demo@Aakshara2026")
    ap.add_argument("--totp", default="JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP")
    ap.add_argument("--allow-remote", action="store_true")
    a = ap.parse_args()
    host = urllib.parse.urlparse(a.api).hostname
    if host not in ("localhost", "127.0.0.1") and not a.allow_remote:
        sys.exit("refusing non-local API")
    st, out = call(a.api, "/api/v1/auth/login", body={"email": f"owner@{a.tenant}.example", "password": a.password,
                                                      "client": "mobile"})
    if st != 200:
        sys.exit(f"login failed: {st}")
    tok = out["token"]
    if out.get("mfa_required"):
        st, _ = call(a.api, "/api/v1/auth/mfa/verify", tok, {"code": totp(a.totp)})
        if st >= 400:
            sys.exit(f"mfa failed: {st}")
    src = (ROOT / "apps/web/src/lib/module-routes.ts").read_text()
    problems, checked, empty = [], 0, []
    for m in re.finditer(r"\{\s*slug:\s*\"([^\"]+)\"(.*?)\}\s*,?\s*(?=\n\s*(?:\{|//|\]))", src, re.S):
        slug, body = m.group(1), m.group(2)
        ep = re.search(r"endpoint:\s*\"([^\"]+)\"", body)
        cols = re.findall(r"c\(\"([^\"]+)\"", body)
        if not ep or not cols:
            continue
        path = "/api/v1" + ep.group(1)
        pk = re.search(r"picker:\s*\{\s*param:\s*\"([^\"]+)\".*?source:\s*\"([^\"]+)\"", body, re.S)
        if pk:
            s2, d2 = call(a.api, "/api/v1" + pk.group(2), tok)
            opts = first_list(d2) if s2 == 200 else []
            if not opts:
                empty.append(f"{slug} (picker source empty)")
                continue
            path += ("&" if "?" in path else "?") + f"{pk.group(1)}={opts[0]['id']}"
        st, data = call(a.api, path, tok)
        if st == 403 or st == 404:
            continue  # not entitled for this tenant / not in this build: the UI shows a denial state
        if st >= 400:
            problems.append(f"{slug}: GET {path} -> {st}")
            continue
        items = first_list(data)
        checked += 1
        if not items:
            empty.append(slug)
            continue
        keys = set().union(*(set(i) for i in items[:20] if isinstance(i, dict)))
        missing = [c for c in cols if c not in keys]
        if missing:
            problems.append(f"{slug}: columns not in API response: {missing}; response keys: {sorted(keys)[:25]}")
    print(f"[{a.tenant}] checked {checked} workspaces; empty: {', '.join(empty) or 'none'}")
    for p in problems:
        print("  MISMATCH", p)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
