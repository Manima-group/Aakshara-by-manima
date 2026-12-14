"""Generate reference docs from the code (never hand-edit the outputs):

  docs/reference/features.csv     feature registry (V4-31/32)
  docs/reference/permissions.csv  role x permission matrix (V4-30) incl. privileged/MFA flags
  docs/reference/routes.csv       every API route with its declared access policy (SEC-02)
  docs/reference/screens.csv      web + mobile screen inventory (V4-33)
  docs/reference/erd.md           Mermaid ERD from SQLAlchemy metadata (V4-27/28)

  uv run --project apps/api python scripts/docs/generate.py [--check]
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/api"))
os.environ.setdefault("AAKSHARA_ENV", "test")
os.environ.setdefault("AAKSHARA_DATABASE_URL", "postgresql+psycopg://x:x@localhost/x")
OUT = ROOT / "docs/reference"


def csv_text(header: list[str], rows: list[list]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def features() -> str:
    from aakshara.registry.features import FEATURES
    rows = [[f.key, f.name, f.domain, f.edition, "yes" if f.core else "", ";".join(f.depends), f.quota_unit or "",
             f.provider or "", "yes" if f.history_protected else "", f.description] for f in FEATURES]
    return csv_text(["feature_key", "name", "domain", "edition", "core_protected", "depends_on", "quota_unit",
                     "provider_readiness", "history_protected", "description"], rows)


def permissions() -> str:
    from aakshara.registry import permissions as P
    roles = sorted(P.ROLE_PERMISSIONS)
    priv = P.PRIVILEGED_TENANT_ROLES | P.PRIVILEGED_PLATFORM_ROLES
    rows = [["(requires MFA)"] + ["MFA" if r in priv else "" for r in roles],
            ["(scope)"] + ["platform" if r in P.PLATFORM_ROLES else "tenant" for r in roles]]
    for p in P.PERMISSIONS:
        rows.append([p] + ["Y" if p in P.ROLE_PERMISSIONS[r] else "" for r in roles])
    return csv_text(["permission"] + roles, rows)


def routes() -> str:
    from aakshara.core.access import route_policy
    from aakshara.main import create_app, iter_routes
    app = create_app()
    rows = []
    for r in iter_routes(app.routes):
        methods = sorted(getattr(r, "methods", None) or [])
        if not methods or not getattr(r, "path", "").startswith("/api"):
            continue
        pol = route_policy(r) or {}
        detail = pol.get("feature") or pol.get("provider") or pol.get("reason") or ""
        rows.append([",".join(m for m in methods if m != "HEAD"), r.path, pol.get("kind", "MISSING"), detail,
                     pol.get("permission", ""), "yes" if pol.get("history") else ""])
    rows.sort(key=lambda x: (x[1], x[0]))
    return csv_text(["methods", "path", "policy", "feature_or_reason", "permission", "history_access"], rows)


def screens() -> str:
    src = (ROOT / "apps/web/src/lib/module-routes.ts").read_text()
    rows = []
    for m in re.finditer(r"\{\s*slug:\s*\"([^\"]+)\"(.*?)\}(?=,\s*(?:\n|//|\{|\]))", src, re.S):
        body = m.group(2)
        g = lambda k: (re.search(rf"{k}:\s*\"([^\"]*)\"", body) or [None, ""])[1]  # noqa: E731
        arr = lambda k: ";".join(re.findall(r"\"([^\"]+)\"", (re.search(rf"{k}:\s*\[([^\]]*)\]", body) or [None, ""])[1]))  # noqa: E731
        rows.append(["web", f"/app/{m.group(1)}", g("label"), g("group"), arr("features"), arr("permissions") or "(any staff)",
                     g("endpoint"), g("edition") or "both", "generic workspace" if "workspace: true" in body else "dedicated"])
    pages = sorted(p.parent.relative_to(ROOT / "apps/web/src/app").as_posix()
                   for p in (ROOT / "apps/web/src/app").rglob("page.tsx"))
    listed = {r[1] for r in rows}
    for p in pages:
        path = "/" + p if p != "." else "/"
        if path in listed or path == "/app/[module]":
            continue
        group = ("Control Centre" if path.startswith("/platform") else "Public" if not path.startswith(("/app", "/parent"))
                 else "Parent" if path.startswith("/parent") else "Institution")
        rows.append(["web", path, "", group, "", "", "", "both", "dedicated page"])
    for p in sorted((ROOT / "apps/mobile/src/screens").rglob("*.tsx")):
        rows.append(["mobile", p.relative_to(ROOT / "apps/mobile/src/screens").as_posix(), p.stem, "Mobile", "", "", "",
                     "both", "native screen"])
    return csv_text(["app", "route", "label", "group", "features_any", "permissions_any", "api_endpoint", "edition",
                     "kind"], rows)


def erd() -> str:
    from aakshara.models_all import Base
    domains: dict[str, list] = {}
    for t in sorted(Base.metadata.tables.values(), key=lambda t: t.name):
        mod = next((c.__module__ for c in Base.registry._class_registry.values()  # noqa: SLF001
                    if getattr(c, "__table__", None) is t), "")
        dom = mod.split(".")[2] if mod.startswith("aakshara.modules.") else "core"
        domains.setdefault(dom, []).append(t)
    out = ["# Entity relationship diagram (generated)", "",
           f"Generated from SQLAlchemy metadata by `scripts/docs/generate.py`: {len(Base.metadata.tables)} tables. "
           "Every tenant-owned table carries `tenant_id` and is protected by PostgreSQL RLS (see SEC-01 tests). "
           "One diagram per domain; cross-domain foreign keys are listed under each diagram.", ""]
    for dom, tables in sorted(domains.items()):
        names = {t.name for t in tables}
        out += [f"## {dom}", "", "```mermaid", "erDiagram"]
        cross = []
        for t in tables:
            cols = []
            for c in t.columns:
                key = "PK" if c.primary_key else ("FK" if c.foreign_keys else "")
                typ = re.sub(r"[^A-Za-z0-9_]", "_", str(c.type).split("(")[0]) or "type"
                cols.append(f"        {typ} {c.name}{(' ' + key) if key else ''}")
            out += [f"    {t.name} {{", *cols, "    }"]
            for fk in sorted(t.foreign_keys, key=lambda f: (f.parent.name, f.target_fullname)):
                tgt = fk.column.table.name
                if tgt == t.name:
                    continue
                if tgt in names:
                    out.append(f"    {tgt} ||--o{{ {t.name} : \"{fk.parent.name}\"")
                elif tgt != "tenant":
                    cross.append(f"`{t.name}.{fk.parent.name}` → `{tgt}`")
        out += ["```", ""]
        if cross:
            out += ["Cross-domain references: " + ", ".join(sorted(set(cross))), ""]
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="fail if committed outputs are stale")
    a = ap.parse_args()
    outputs = {"features.csv": features(), "permissions.csv": permissions(), "routes.csv": routes(),
               "screens.csv": screens(), "erd.md": erd()}
    OUT.mkdir(parents=True, exist_ok=True)
    stale = []
    for name, text in outputs.items():
        p = OUT / name
        if a.check:
            if not p.exists() or p.read_text() != text:
                stale.append(name)
        else:
            p.write_text(text)
    if stale:
        sys.exit(f"stale generated docs: {', '.join(stale)} (run scripts/docs/generate.py)")
    print("docs/reference " + ("up to date" if a.check else "written") + ": " + ", ".join(outputs), file=sys.stderr)


if __name__ == "__main__":
    main()
