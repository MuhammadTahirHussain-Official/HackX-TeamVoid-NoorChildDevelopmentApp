"""Independent re-check of every hard planning rule (§10.5). Works on the finished plan only and shares no code
with the solver, so a modelling mistake cannot hide itself."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import timedelta
from itertools import pairwise

from nour.planner_engine.contract import MemberIn, PlannerInput, SlotOut


def _min(v: str) -> int:
    return int(v[:2]) * 60 + int(v[3:])


def _windows(inp: PlannerInput, m: MemberIn, day: int) -> list[tuple[int, int]]:
    date = inp.meta.week_start + timedelta(days=day)
    for e in inp.exceptions:
        mine = e.member_ref in (None, m.member_ref) and e.availability_factor == 0
        if mine and e.date_from <= date <= e.date_to:
            return []
    spans = [(_min(w.start), _min(w.end)) for w in m.windows if w.date == date and w.kind == "free"]
    spans += [
        (_min(s["start"]), _min(s["end"]))
        for s in inp.accepted_suggestions
        if s["member_ref"] == m.member_ref and int(s["dow_mask"]) >> day & 1
    ]
    merged: list[tuple[int, int]] = []
    for a, b in sorted(spans):
        if merged and a <= merged[-1][1]:
            merged[-1] = merged[-1][0], max(b, merged[-1][1])
        else:
            merged.append((a, b))
    return merged


def check(inp: PlannerInput, slots: Sequence[SlotOut], *, from_day: int = 0) -> list[str]:
    """Returns the broken rules; an empty list means the plan is valid. A rule about an adult names that adult, so a
    clash of one adult never hides the same clash of another when two versions of a plan are compared."""
    bad: list[str] = []
    rules, child = inp.rules, inp.child
    people = {m.member_ref: m for m in inp.members}
    catalogue = {a["activity_id"]: a for a in inp.catalogue}
    avoid = {a.tag for a in child.sensory_avoids if a.strength == "strong"}
    by_day: dict[int, list[SlotOut]] = defaultdict(list)
    load: Counter[str] = Counter()
    used_parts: dict[str, set[tuple[int, int]]] = defaultdict(set)
    per_lead_day: dict[tuple[str, int], list[SlotOut]] = defaultdict(list)

    for s in slots:
        day = (s.date - inp.meta.week_start).days
        start, end = _min(s.start), _min(s.start) + 15 * s.reserved_ticks
        by_day[day].append(s)
        name = f"{s.date} {s.start}"
        if not from_day <= day <= 6:
            bad.append(f"day outside the week: {name}")
        if day == from_day and start < _min(inp.meta.first_day_from):
            bad.append(f"already past: {name}")
        if start % 15 or s.minutes > 15 * s.reserved_ticks:
            bad.append(f"not on the grid: {name}")
        if start < _min(child.wake_time) or end > _min(child.bed_time):
            bad.append(f"child asleep: {name}")
        for label, blocks in (
            ("nap", child.naps),
            ("meal", child.meals),
            ("away", child.away_blocks),
            ("worst", child.worst_windows),
        ):
            for b in blocks:
                if b.dow_mask >> day & 1 and start < _min(b.end) and end > _min(b.start):
                    bad.append(f"overlaps {label}: {name}")
        calm_needed = end > _min(child.bed_time) - int(rules["bedtime_buffer_min"])
        act = catalogue.get(s.activity_id or "")
        if act is None:
            bad.append(f"unknown activity: {name}")
        else:
            if calm_needed and act["calm_level"] != 1:
                bad.append(f"not calm before bed: {name}")
            if not act["age_min"] <= child.age_months <= act["age_max"] or avoid & set(act["sensory_tags"]):
                bad.append(f"activity does not fit the child: {name}")
            if (act["participants"] == 2) != (len(s.member_refs) == 2) or s.domain not in act["domains"]:
                bad.append(f"activity does not fit the slot: {name}")
        if len(s.member_refs) == 2 and (
            inp.household.household_type == "single_parent"
            or any(people[r].household_role == "caregiver" for r in s.member_refs)
        ):
            bad.append(f"joint session not allowed: {name}")
        for ref in s.member_refs:
            member = people[ref]
            if not member.is_16_plus:
                bad.append(f"lead under 16: {name}")
            if not any(a <= start and end <= b for a, b in _windows(inp, member, day)):
                bad.append(f"lead is busy: {name} {ref}")
            load[ref] += s.minutes
            used_parts[ref].add((day, 0 if start < 720 else 1 if start < 1020 else 2))
            per_lead_day[ref, day].append(s)

    for day, today in by_day.items():
        today.sort(key=lambda s: s.start)
        date = inp.meta.week_start + timedelta(days=day)
        light = inp.household.mode == "light" or date in inp.household.light_mode_days
        if len(today) > (1 if light else int(rules["sessions_per_day"]["max"])):
            bad.append(f"too many sessions on {date}")
        if light and any(s.domain not in ("RDG", "REG") for s in today):
            bad.append(f"light day is not calm on {date}")
        for prev, nxt in pairwise(today):
            if _min(nxt.start) - (_min(prev.start) + 15 * prev.reserved_ticks) < int(rules["rest_gap_min"]):
                bad.append(f"rest gap too short on {date}")

    cap = rules["lead_daily_cap"]
    for (ref, day), today in per_lead_day.items():
        m = people[ref]
        most = int(cap["sessions"])
        if m.employment in ("fulltime", "shift") and day < 5:
            most = min(most, int(cap["fulltime_workday_sessions"]))
        if len(today) > most or sum(s.minutes for s in today) > int(cap["minutes"]):
            bad.append(f"too much for one adult: day {day} {ref}")
    for ref, minutes in load.items():
        free = [(d, w) for d in range(from_day, 7) for w in _windows(inp, people[ref], d)]
        total = sum(b - a for _, (a, b) in free)
        if 100 * minutes > (100 - int(rules["unscheduled_free_time_min_pct"])) * total:
            bad.append(f"too little free time left: {ref}")
        edges = ((0, 720), (720, 1020), (1020, 1440))
        parts = {(d, i) for d, (a, b) in free for i, (lo, hi) in enumerate(edges) if a < hi and b > lo}
        if parts and not parts - used_parts[ref]:
            bad.append(f"no rest day-part: {ref}")
    n = len(slots)
    care = sum(
        len(s.member_refs) == 1 and people[s.member_refs[0]].household_role == "caregiver" for s in slots
    )
    if 100 * care > int(rules["caregiver_share_max_pct"][inp.household.household_type]) * n:
        bad.append("caregiver share too high")
    top = max(Counter(s.domain for s in slots).values(), default=0)
    if n >= int(rules["domain_cap"]["from_sessions"]) and 100 * top > int(rules["domain_cap"]["max_pct"]) * n:
        bad.append("one domain dominates")
    return bad
