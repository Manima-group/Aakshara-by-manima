"""W2 pure-function evidence: result rules (V4-09), OBE formula (V4-18), timetable solver (V4-08)."""
from decimal import Decimal

import pytest

from aakshara.modules.academics.timetable_solver import LessonSpec, RoomSpec, solve
from aakshara.modules.exams import rules as R


def _sr(i, e, credits=4):
    return R.subject_result({"internal": {"marks": i, "delta": 0}, "external": {"marks": e, "delta": 0}}, R.DEFAULT_RULES, credits)


def test_subject_result_grades_codes_and_component_minimum():
    assert _sr(36, 54)["grade"] == "A1" and _sr(36, 54)["points"] == 10
    assert _sr(40, 15)["status"] == "fail"  # external 25% < 30% component minimum even though total is 55%
    ab = R.subject_result({"internal": {"marks": 30}, "external": {"code": "AB"}}, R.DEFAULT_RULES, 4)
    assert ab["status"] == "absent" and ab["grade"] == "AB" and not ab["passed"]
    mp = R.subject_result({"internal": {"marks": 30}, "external": {"code": "MP"}}, R.DEFAULT_RULES, 4)
    assert mp["status"] == "withheld" and mp["total"] is None
    inc = R.subject_result({"internal": {"marks": 30}}, R.DEFAULT_RULES, 4)
    assert inc["status"] == "incomplete" and inc["missing"] == ["external"]
    mod = R.subject_result({"internal": {"marks": 39, "delta": 5}, "external": {"marks": 60}}, R.DEFAULT_RULES, 4)
    assert mod["total"] == 100  # moderation capped at component maximum


def test_sgpa_credit_weighted_rounding_half_up_and_cgpa():
    subs = {"A": _sr(36, 54, 4), "B": _sr(28, 42, 3), "C": _sr(20, 20, 3)}  # 10, 8 (70%), 4 (40% -> C2=5?)
    assert subs["C"]["grade"] == "C2" and subs["C"]["points"] == 5
    s = R.session_result(subs)
    # (10*4 + 8*3 + 5*3) / 10 = 7.90
    assert s["sgpa"] == "7.90" and s["credits_earned"] == 10 and s["passed"] is True
    assert R.r2(Decimal("2.345")) == Decimal("2.35") and R.r2(Decimal("2.344")) == Decimal("2.34")
    assert R.cgpa([{"sgpa": "8.00", "credits_attempted": 20}, {"sgpa": "7.00", "credits_attempted": 10}]) == "7.67"
    fail = R.session_result({"A": _sr(36, 54), "B": _sr(5, 5)})
    assert fail["backlogs"] == ["B"] and fail["passed"] is False


def test_competition_rank_ties_are_deterministic():
    assert R.competition_rank({"s1": 90, "s2": 95, "s3": 90, "s4": 70}) == {"s2": 1, "s1": 2, "s3": 2, "s4": 4}


def test_rules_validation():
    R.validate_rules(R.DEFAULT_RULES)
    with pytest.raises(ValueError):
        R.validate_rules({**R.DEFAULT_RULES, "components": [{"key": "a", "max": 0}]})
    with pytest.raises(ValueError):
        R.validate_rules({**R.DEFAULT_RULES, "grades": [{"min_pct": 50, "grade": "P", "points": 1}]})


def test_obe_sample_calculation():
    # 10 students, 7 at/above 60% threshold -> 70% -> level 3; indirect 2 -> 0.8*3 + 0.2*2 = 2.80
    scores = [Decimal(x) for x in (90, 80, 75, 70, 65, 60, 60, 55, 40, 10)]
    d = R.co_direct_attainment(scores, 60)
    assert d == {"students": 10, "achieved": 7, "pct": "70.00", "level": 3}
    assert R.co_final(d["level"], Decimal(2)) == "2.80"
    assert R.co_final(1, None) == "1.00"
    assert R.po_attainment({"CO1": Decimal("2.80"), "CO2": Decimal("1.00")}, {"CO1": 3, "CO2": 1}) == "2.35"


def _lessons():
    return [LessonSpec("8A", "MATH", "T1", 4), LessonSpec("8A", "SCI", "T2", 4, duration=2, needs_lab=True),
            LessonSpec("8B", "MATH", "T1", 4), LessonSpec("8B", "ENG", "T3", 4)]


ROOMS = [RoomSpec("R1", 40), RoomSpec("R2", 40), RoomSpec("LAB", 40, "lab")]


def test_solver_valid_deterministic_and_respects_constraints():
    a, b = solve(_lessons(), ROOMS), solve(_lessons(), ROOMS)
    assert a.ok and a.slots == b.slots
    seen = set()
    for s in a.slots:
        for p in range(s["period"], s["period"] + s["duration"]):
            for key in (("sec", s["section"]), ("t", s["teacher"]), ("r", s["room"])):
                assert (key, s["day"], p) not in seen
                seen.add((key, s["day"], p))
    sci = [s for s in a.slots if s["subject"] == "SCI"]
    assert all(s["room"] == "LAB" and s["duration"] == 2 for s in sci)
    blocked = {("T1", d, p) for d in range(5) for p in range(3)}
    c = solve(_lessons(), ROOMS, blocked=blocked)
    assert c.ok and all(not (s["teacher"] == "T1" and s["period"] < 3) for s in c.slots)


def test_solver_infeasibility_reasons():
    r = solve(_lessons(), [RoomSpec("R1", 40)])
    assert not r.ok and r.infeasible[0]["code"] == "no_room_capacity" and r.infeasible[0]["alternatives"]
    r = solve([LessonSpec("8A", "MATH", "T1", 8)], ROOMS, days=1, periods=6)
    assert {x["code"] for x in r.infeasible} >= {"section_overloaded", "faculty_overloaded"}
    r = solve([LessonSpec("8A", "SCI", "T2", 3, duration=2, needs_lab=True)], ROOMS)
    assert r.infeasible[0]["code"] == "duration_mismatch"
    # all faculty time blocked -> explained, nothing silently placed
    r = solve([LessonSpec("8A", "MATH", "T1", 2)], ROOMS, days=1, periods=2, blocked={("T1", 0, 0), ("T1", 0, 1)})
    assert not r.ok and r.slots == []
