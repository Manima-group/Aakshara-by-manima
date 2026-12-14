"""Build docs/traceability.csv from the spec catalog, mapping rules, workstream rows and real test results.

  uv run --project apps/api python scripts/traceability/build.py \
      --junit docs/evidence/junit-api.xml --junit docs/evidence/junit-web.xml

Status is computed, never typed by hand (see rules.py). A row is `tested` only if every mapped test exists in
the supplied junit files and passed. `accepted` comes only from docs/traceability/acceptance.csv (Manima sign-off).
"""
from __future__ import annotations

import argparse
import collections
import csv
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "apps/api"))
from rules import R  # noqa: E402

COLUMNS = ["requirement_id", "source_section", "feature_key", "edition", "priority", "owner", "dependencies", "schema",
           "endpoint", "screen", "tests", "status", "commit", "evidence", "blocker", "requirement_text"]
TERMINAL = ("tests", "hint", "evidence", "blocker", "verified")


def load_junit(paths: list[Path]) -> dict[str, bool]:
    cases: dict[str, bool] = {}
    for p in paths:
        for tc in ET.parse(p).getroot().iter("testcase"):
            key = f"{tc.get('classname', '')}::{tc.get('name', '')}"
            failed = any(tc.find(t) is not None for t in ("failure", "error", "skipped"))
            cases[key] = cases.get(key, True) and not failed
    return cases


def registry() -> dict[str, object]:
    try:
        from aakshara.registry.features import FEATURES
        return {f.key: f for f in FEATURES}
    except Exception:  # noqa: BLE001 - registry is optional context for the matrix
        return {}


def match(req: dict) -> dict:
    hay = f"{req['heading']} {req['text']}"
    out: dict = {}
    done_terminal = False
    for r in R:
        if not re.search(r["ids"], req["requirement_id"]):
            continue
        if r["text"] and not re.search(r["text"], hay, re.I):
            continue
        for k, v in r.items():
            if k in ("ids", "text"):
                continue
            if k in TERMINAL:
                if done_terminal:
                    continue
            if k not in out:
                out[k] = v
        if any(k in r for k in ("tests", "hint")):
            done_terminal = True
        if done_terminal and "feature" in out and "owner" in out and "priority" in out:
            break
    return out


def status_for(tests: list[str], hint: str | None, cases: dict[str, bool], verified: bool = True
               ) -> tuple[str, str, list[str]]:
    """Return (status, extra_blocker, resolved_case_ids). Unverified (keyword-related) tests never yield `tested`."""
    resolved: list[str] = []
    missing, failing = [], []
    for t in tests:
        hits = [k for k in cases if t in k]
        if not hits:
            missing.append(t)
        elif not all(cases[h] for h in hits):
            failing.append(t)
        resolved.extend(hits)
    if hint == "informative":
        return "informative", "", resolved
    if hint == "blocked":
        return "blocked", "", resolved
    if tests and not missing and not failing and verified:
        return "tested", "", resolved
    extra = "; ".join(filter(None, [f"failing: {', '.join(failing)}" if failing else "",
                                    f"no result for: {', '.join(missing)}" if missing else ""]))
    if tests or hint == "implementing":
        return "implementing", extra, resolved
    return "planned", extra, resolved


def git_head() -> str:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", type=Path, default=ROOT / "docs/requirements/spec_catalog.csv")
    ap.add_argument("--junit", type=Path, action="append", default=[])
    ap.add_argument("--workstreams", type=Path, default=ROOT / "docs/traceability")
    ap.add_argument("--out", type=Path, default=ROOT / "docs/traceability.csv")
    ap.add_argument("--summary", type=Path, default=ROOT / "docs/traceability-summary.md")
    a = ap.parse_args()

    cases = load_junit(a.junit)
    if not cases:
        sys.exit("no junit results supplied; refusing to compute statuses without evidence")
    reg = registry()
    accepted = {}
    acc_path = a.workstreams / "acceptance.csv"
    if acc_path.exists():
        accepted = {r["requirement_id"]: r for r in csv.DictReader(acc_path.open())}
    head = git_head()
    vmap: dict[str, dict] = {}
    vpath = a.workstreams / "verified_map.csv"
    if vpath.exists():
        vmap = {r["requirement_id"]: r for r in csv.DictReader(vpath.open()) if r.get("requirement_id")}
    rows: list[dict] = []

    for req in csv.DictReader(a.catalog.open()):
        m = match(req)
        v = vmap.get(req["requirement_id"])
        if v:  # hand-verified: these tests exercise exactly this sentence (verdict full) or part of it (partial)
            tests = [t.strip() for t in v["tests"].split(";") if t.strip()]
            keep = ("informative",) if v["verdict"] == "full" else ("blocked", "informative")
            st, extra, resolved = status_for(tests, m.get("hint") if m.get("hint") in keep else "implementing", cases,
                                             verified=v["verdict"] == "full")
            if v["verdict"] != "full":
                extra = "; ".join(filter(None, [f"partial: {v.get('note', '')}", extra]))
        else:
            tests = m.get("tests", [])
            st, extra, resolved = status_for(tests, m.get("hint") or ("implementing" if tests else None), cases,
                                             verified=bool(m.get("verified")))
        feat = m.get("feature", "")
        f = reg.get(feat)
        acc = accepted.get(req["requirement_id"])
        if acc and st == "tested":
            st = "accepted"
        rows.append({
            "requirement_id": req["requirement_id"], "source_section": req["source"], "feature_key": feat,
            "edition": getattr(f, "edition", "both") if f else "both", "priority": m.get("priority", ""),
            "owner": m.get("owner", ""), "dependencies": ";".join(getattr(f, "depends", ())) if f else "",
            "schema": m.get("schema", ""), "endpoint": m.get("endpoint", ""), "screen": m.get("screen", ""),
            "tests": ("" if (st != "tested" and not v and resolved) else
                      ";".join(sorted(set(resolved))) if resolved else ";".join(tests)),
            "status": st, "commit": head if st in ("tested", "accepted") else "",
            "evidence": ("; ".join(filter(None, [m.get("evidence", ""), acc.get("evidence", "") if acc else "",
                                                 (v or {}).get("note", "") if v and v["verdict"] == "full" else "",
                                                 ("related (unverified) tests: " + ", ".join(sorted({x.split('::')[-1]
                                                  for x in resolved}))) if (resolved and st != "tested" and not v)
                                                 else ""]))
                         or ("junit: " + ", ".join(p.name for p in a.junit) if st == "tested" else "")),
            "blocker": "; ".join(filter(None, [m.get("blocker", ""), extra])),
            "requirement_text": f"[{req['heading']}] {req['text']}",
        })

    # Workstream-level rows (W1..W5) keep their IDs; status recomputed from the same junit evidence.
    for p in sorted(a.workstreams.glob("w*.csv")):
        for w in csv.DictReader(p.open()):
            tests = sorted(set(re.findall(r"test_[A-Za-z0-9_]+", w.get("tests", ""))))
            st, extra, resolved = status_for(tests, "implementing" if w.get("status") in ("implemented", "tested")
                                             else None, cases)
            if w.get("status") == "blocked":
                st = "blocked"
            rows.append({**{c: w.get(c, "") for c in COLUMNS if c in w},
                         "requirement_id": f"WS:{w['requirement_id']}", "source_section": f"{w['source_section']} ({p.name})",
                         "tests": ";".join(sorted(set(resolved))) if resolved else w.get("tests", ""),
                         "status": st, "commit": head if st == "tested" else "",
                         "blocker": "; ".join(filter(None, [w.get("blocker", ""), extra])),
                         "requirement_text": "workstream decomposition row"})

    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.open("w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=COLUMNS)
        wr.writeheader()
        wr.writerows(rows)

    spec_rows = [r for r in rows if not r["requirement_id"].startswith("WS:")]
    by = collections.Counter(r["status"] for r in spec_rows)
    sect = collections.defaultdict(collections.Counter)
    for r in spec_rows:
        sect[r["requirement_id"].split(".")[0]][r["status"]] += 1
    order = ["tested", "implementing", "blocked", "planned", "informative", "accepted"]
    passed = sum(1 for v in cases.values() if v)
    lines = [
        "# Traceability summary", "",
        f"Generated by `scripts/traceability/build.py` at commit `{head}` from {len(cases)} test results "
        f"({passed} passed, {len(cases) - passed} failed/skipped) in: {', '.join(p.name for p in a.junit)}.", "",
        "Status meanings: **tested** = a human-verified mapping (docs/traceability/verified_map.csv, or the T-01..T-12 "
        "rules) names tests that exercise this sentence, and every one ran and passed; **implementing** = the row "
        "belongs to a module that exists in code, but no verified passing test covers this exact sentence yet (it may be "
        "fully, partly or not yet built — related tests are listed as unverified evidence); **blocked** = needs an external provider, credentials or an owner decision; "
        "**planned** = not built; **informative** = context/illustration, not a build requirement; **accepted** = "
        "Manima sign-off recorded (none yet).", "",
        f"Spec atomic requirements: **{len(spec_rows)}** — " + ", ".join(f"{k} {by.get(k, 0)}" for k in order), "",
        "| Section | " + " | ".join(order) + " |", "|---|" + "---|" * len(order),
    ]
    for s in sorted(sect, key=lambda x: (x[0] != "V", x)):
        lines.append(f"| {s} | " + " | ".join(str(sect[s].get(k, 0)) for k in order) + " |")
    lines += ["", f"Workstream decomposition rows (WS:*): {len(rows) - len(spec_rows)}.", "",
              "No row is `accepted`: acceptance requires Manima reviewer sign-off (SEC-17, V4-36)."]
    a.summary.write_text("\n".join(lines) + "\n")
    print(f"{len(rows)} rows -> {a.out}; spec statuses: {dict(by)}", file=sys.stderr)


if __name__ == "__main__":
    main()
