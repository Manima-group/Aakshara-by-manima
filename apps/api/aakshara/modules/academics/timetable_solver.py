"""Deterministic constraint-based timetable generator (V4-08). Own backtracking search, no external solver.

Hard constraints: section/faculty/room overlaps, faculty blocked time, room capacity >= section size,
practical lessons need a lab and `duration` consecutive periods in one day, section load fits the grid.
Soft constraints (scored, lower is better): same subject twice in a day (+10), last period (+1).
Infeasible inputs return explanatory reasons and alternatives instead of silently violating constraints.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class LessonSpec:
    section: str
    subject: str
    teacher: str
    periods_per_week: int
    duration: int = 1
    needs_lab: bool = False
    size: int = 30
    label: str = ""


@dataclass(frozen=True)
class RoomSpec:
    id: str
    capacity: int
    kind: str = "classroom"


@dataclass
class SolveResult:
    slots: list[dict] = field(default_factory=list)
    infeasible: list[dict] = field(default_factory=list)
    soft_score: int = 0
    nodes: int = 0

    @property
    def ok(self) -> bool:
        return not self.infeasible


def _prechecks(lessons, rooms, days, periods, blocked) -> list[dict]:
    reasons = []
    grid = days * periods
    load: dict[str, int] = {}
    tload: dict[str, int] = {}
    for ls in lessons:
        load[ls.section] = load.get(ls.section, 0) + ls.periods_per_week
        tload[ls.teacher] = tload.get(ls.teacher, 0) + ls.periods_per_week
        if ls.periods_per_week % ls.duration:
            reasons.append({"code": "duration_mismatch", "lesson": ls.label or ls.subject,
                            "detail": f"{ls.periods_per_week} periods not divisible by block of {ls.duration}"})
        kind = "lab" if ls.needs_lab else "classroom"
        fit = [r for r in rooms if r.kind == kind and r.capacity >= ls.size]
        if not fit:
            alt = sorted((r for r in rooms if r.kind == kind), key=lambda r: -r.capacity)
            reasons.append({"code": "no_room_capacity", "lesson": ls.label or ls.subject,
                            "detail": f"needs a {kind} for {ls.size} students",
                            "alternatives": [f"split section", *[f"enlarge {r.id} (cap {r.capacity})" for r in alt[:2]]]
                            if alt else [f"add a {kind} room"]})
    for s, n in load.items():
        if n > grid:
            reasons.append({"code": "section_overloaded", "section": s, "detail": f"{n} periods > {grid} slots"})
    for t, n in tload.items():
        free = grid - sum(1 for (bt, _d, _p) in blocked if bt == t)
        if n > free:
            reasons.append({"code": "faculty_overloaded", "teacher": t, "detail": f"{n} periods > {free} available",
                            "alternatives": ["assign a co-teacher", "reduce blocked time"]})
    return reasons


def solve(lessons: list[LessonSpec], rooms: list[RoomSpec], days: int = 5, periods: int = 6,
          blocked: set[tuple[str, int, int]] | None = None, max_nodes: int = 200_000) -> SolveResult:
    blocked = blocked or set()
    res = SolveResult()
    res.infeasible = _prechecks(lessons, rooms, days, periods, blocked)
    if res.infeasible:
        return res
    units: list[LessonSpec] = []
    for ls in lessons:
        units.extend([ls] * (ls.periods_per_week // ls.duration))
    tload: dict[str, int] = {}
    for u in units:
        tload[u.teacher] = tload.get(u.teacher, 0) + u.duration
    units.sort(key=lambda u: (not u.needs_lab, -u.duration, -tload[u.teacher], u.section, u.subject))
    sec_busy: set = set()
    tea_busy: set = set()
    room_busy: set = set()
    day_subject: dict[tuple, int] = {}
    placed: list[dict] = []
    failed_at = {"idx": -1}

    def candidates(u: LessonSpec):
        opts = []
        for d in range(days):
            for p in range(periods - u.duration + 1):
                span = [(d, q) for q in range(p, p + u.duration)]
                if any((u.section, *x) in sec_busy or (u.teacher, *x) in tea_busy or (u.teacher, *x) in blocked
                       for x in span):
                    continue
                cost = 10 * day_subject.get((u.section, u.subject, d), 0) + (1 if p + u.duration == periods else 0)
                opts.append((cost, d, p))
        opts.sort()
        return opts

    def rooms_for(u: LessonSpec, d: int, p: int):
        kind = "lab" if u.needs_lab else "classroom"
        for r in sorted((r for r in rooms if r.kind == kind and r.capacity >= u.size), key=lambda r: (r.capacity, r.id)):
            if all((r.id, d, q) not in room_busy for q in range(p, p + u.duration)):
                yield r

    def place(i: int) -> bool:
        if i == len(units):
            return True
        if res.nodes > max_nodes:
            return False
        u = units[i]
        for cost, d, p in candidates(u):
            for r in rooms_for(u, d, p):
                res.nodes += 1
                span = range(p, p + u.duration)
                for q in span:
                    sec_busy.add((u.section, d, q))
                    tea_busy.add((u.teacher, d, q))
                    room_busy.add((r.id, d, q))
                day_subject[(u.section, u.subject, d)] = day_subject.get((u.section, u.subject, d), 0) + 1
                placed.append({"section": u.section, "subject": u.subject, "teacher": u.teacher, "room": r.id,
                               "day": d, "period": p, "duration": u.duration, "cost": cost})
                if place(i + 1):
                    return True
                placed.pop()
                day_subject[(u.section, u.subject, d)] -= 1
                for q in span:
                    sec_busy.discard((u.section, d, q))
                    tea_busy.discard((u.teacher, d, q))
                    room_busy.discard((r.id, d, q))
        failed_at["idx"] = max(failed_at["idx"], i)
        return False

    if place(0):
        res.slots = placed
        res.soft_score = sum(s["cost"] for s in placed)
    else:
        u = units[failed_at["idx"]] if failed_at["idx"] >= 0 else units[0]
        res.infeasible = [{"code": "no_feasible_slot" if res.nodes <= max_nodes else "search_limit",
                           "lesson": u.label or u.subject, "section": u.section, "teacher": u.teacher,
                           "detail": "no combination of free section/faculty/room periods satisfies hard constraints",
                           "alternatives": ["add periods per day", "add a room/lab", "relax faculty blocked time",
                                            "assign another qualified faculty"]}]
    return res
