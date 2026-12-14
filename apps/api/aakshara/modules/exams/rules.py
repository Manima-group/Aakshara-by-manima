"""Deterministic, versioned result rules (V4-09). Pure functions; inputs are returned with outputs.

Rounding: Decimal ROUND_HALF_UP to 2 places. Ranking: standard competition ranking (1, 2, 2, 4).
Codes: AB (absent) -> subject failed with grade AB; MP (malpractice) -> result withheld; EX (exempt) -> excluded.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

DEFAULT_RULES = {
    "components": [{"key": "internal", "max": 40}, {"key": "external", "max": 60}],
    "pass_pct": 35,
    "component_min_pct": {"external": 30},
    "grades": [
        {"min_pct": 90, "grade": "A1", "points": 10}, {"min_pct": 80, "grade": "A2", "points": 9},
        {"min_pct": 70, "grade": "B1", "points": 8}, {"min_pct": 60, "grade": "B2", "points": 7},
        {"min_pct": 50, "grade": "C1", "points": 6}, {"min_pct": 40, "grade": "C2", "points": 5},
        {"min_pct": 35, "grade": "D", "points": 4}, {"min_pct": 0, "grade": "F", "points": 0},
    ],
    "revaluation_fee_minor": 50000,
    "currency": "INR",
}

TWO = Decimal("0.01")


def r2(x: Decimal) -> Decimal:
    return x.quantize(TWO, rounding=ROUND_HALF_UP)


def validate_rules(rules: dict) -> None:
    comps = rules.get("components") or []
    if not comps or any(int(c.get("max", 0)) <= 0 for c in comps):
        raise ValueError("components with positive max are required")
    keys = [c["key"] for c in comps]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate component keys")
    bands = rules.get("grades") or []
    if not bands or min(b["min_pct"] for b in bands) != 0:
        raise ValueError("grade bands must cover 0%")
    if not 0 <= rules.get("pass_pct", -1) <= 100:
        raise ValueError("pass_pct must be 0..100")


def grade_for(pct: Decimal, rules: dict, passed: bool) -> tuple[str, int]:
    if not passed:
        fail = min(rules["grades"], key=lambda b: b["min_pct"])
        return fail["grade"], 0
    for band in sorted(rules["grades"], key=lambda b: -b["min_pct"]):
        if pct >= Decimal(str(band["min_pct"])):
            return band["grade"], int(band["points"])
    return "F", 0


def subject_result(entries: dict[str, dict], rules: dict, credits: int = 0) -> dict:
    """entries: component -> {"marks": int|None, "code": str|None, "delta": int}."""
    comps = {c["key"]: int(c["max"]) for c in rules["components"]}
    codes = {e.get("code") for e in entries.values() if e.get("code")}
    max_total = sum(comps.values())
    if "MP" in codes:
        return {"status": "withheld", "grade": "WH", "points": 0, "total": None, "max": max_total, "pct": None,
                "passed": False, "credits": credits, "inputs": entries}
    if "AB" in codes:
        return {"status": "absent", "grade": "AB", "points": 0, "total": 0, "max": max_total, "pct": "0.00",
                "passed": False, "credits": credits, "inputs": entries}
    missing = [k for k in comps if k not in entries or entries[k].get("marks") is None]
    if missing:
        return {"status": "incomplete", "missing": missing, "passed": False, "credits": credits, "inputs": entries,
                "grade": None, "points": 0, "total": None, "max": max_total, "pct": None}
    total = 0
    comp_ok = True
    for k, mx in comps.items():
        m = min(mx, int(entries[k]["marks"]) + int(entries[k].get("delta", 0)))
        total += m
        mn = (rules.get("component_min_pct") or {}).get(k)
        if mn is not None and Decimal(m * 100) / Decimal(mx) < Decimal(str(mn)):
            comp_ok = False
    pct = r2(Decimal(total * 100) / Decimal(max_total))
    passed = comp_ok and pct >= Decimal(str(rules["pass_pct"]))
    g, pts = grade_for(pct, rules, passed)
    return {"status": "pass" if passed else "fail", "grade": g, "points": pts, "total": total, "max": max_total,
            "pct": str(pct), "passed": passed, "credits": credits, "inputs": entries}


def session_result(subjects: dict[str, dict]) -> dict:
    """subjects: subject_code -> subject_result. SGPA credit-weighted; school (0 credits) = mean points."""
    valid = [s for s in subjects.values() if s["status"] not in ("incomplete",)]
    credits = sum(s["credits"] for s in valid)
    if credits > 0:
        sgpa = r2(Decimal(sum(s["points"] * s["credits"] for s in valid)) / Decimal(credits))
    elif valid:
        sgpa = r2(Decimal(sum(s["points"] for s in valid)) / Decimal(len(valid)))
    else:
        sgpa = Decimal("0.00")
    total = sum(s["total"] or 0 for s in valid)
    mx = sum(s["max"] for s in valid)
    withheld = any(s["status"] == "withheld" for s in subjects.values())
    backlogs = sorted(code for code, s in subjects.items() if s["status"] in ("fail", "absent"))
    return {"sgpa": str(sgpa), "total": total, "max": mx, "pct": str(r2(Decimal(total * 100) / Decimal(mx))) if mx else "0.00",
            "passed": not backlogs and not withheld and all(s["status"] == "pass" for s in subjects.values()),
            "withheld": withheld, "backlogs": backlogs, "credits_attempted": credits,
            "credits_earned": sum(s["credits"] for s in valid if s["passed"])}


def competition_rank(scores: dict[str, int]) -> dict[str, int]:
    """Standard competition ranking: equal scores share a rank; next rank skips."""
    ordered = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    ranks: dict[str, int] = {}
    prev, prev_rank = None, 0
    for i, (k, v) in enumerate(ordered, start=1):
        if v != prev:
            prev_rank, prev = i, v
        ranks[k] = prev_rank
    return ranks


def cgpa(sessions: list[dict]) -> str:
    """Credit-weighted across sessions using each subject's latest attempt."""
    pts = credits = 0
    for s in sessions:
        pts += Decimal(s["sgpa"]) * s["credits_attempted"]
        credits += s["credits_attempted"]
    return str(r2(Decimal(pts) / Decimal(credits))) if credits else "0.00"


# ---- OBE (formula version obe-v1) ----
OBE_FORMULA = "obe-v1"
OBE_LEVELS = [(70, 3), (60, 2), (50, 1)]


def co_direct_attainment(scores_pct: list[Decimal], threshold_pct: int) -> dict:
    """% of students scoring >= threshold on CO-mapped components -> level 0..3."""
    n = len(scores_pct)
    achieved = sum(1 for s in scores_pct if s >= Decimal(threshold_pct))
    pct = r2(Decimal(achieved * 100) / Decimal(n)) if n else Decimal("0")
    level = next((lv for cut, lv in OBE_LEVELS if pct >= cut), 0)
    return {"students": n, "achieved": achieved, "pct": str(pct), "level": level}


def co_final(direct_level: int, indirect_level: Decimal | None) -> str:
    if indirect_level is None:
        return str(r2(Decimal(direct_level)))
    return str(r2(Decimal("0.8") * direct_level + Decimal("0.2") * Decimal(indirect_level)))


def po_attainment(co_levels: dict[str, Decimal], correlations: dict[str, int]) -> str:
    num = sum(Decimal(co_levels[c]) * w for c, w in correlations.items() if c in co_levels)
    den = sum(w for c, w in correlations.items() if c in co_levels)
    return str(r2(num / Decimal(den))) if den else "0.00"
