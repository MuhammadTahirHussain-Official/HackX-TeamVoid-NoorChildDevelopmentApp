"""Turn a PlannerInput into a solver problem: session candidates on the 15-minute grid (§10.5)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from math import ceil
from typing import Any, Literal

from nour.planner_engine.contract import ChildIn, MemberIn, PlannerInput

TICK = 15
DOMAINS = ("ENG", "COM", "PLY", "DLS", "REG", "RDG", "OUT")
CALM_DOMAINS = frozenset({"RDG", "REG"})
GUARDIANS = ("primary_guardian", "co_guardian")
Kind = Literal["SOLO", "CAREGIVER", "JOINT"]


def tick(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return (int(h) * 60 + int(m)) // TICK


def hhmm(t: int) -> str:
    return f"{t * TICK // 60:02d}:{t * TICK % 60:02d}"


@dataclass(frozen=True)
class Candidate:
    day: int
    start: int
    ticks: int
    minutes: int
    kind: Kind
    leads: tuple[str, ...]
    domain: str
    triggers: frozenset[str] = frozenset()
    best: bool = False
    stable: bool = False
    late: bool = False  # close to bedtime: allowed, but an equally good earlier time is better
    make: str | None = None  # MT-* code: only in the suggestion-only solve (D-16)

    @property
    def end(self) -> int:
        return self.start + self.ticks

    @property
    def part(self) -> tuple[int, int]:
        """Day-part for the rest rule: morning, afternoon, evening."""
        hour = self.start * TICK // 60
        return self.day, 0 if hour < 12 else 1 if hour < 17 else 2


@dataclass
class Problem:
    candidates: list[Candidate]
    rules: Mapping[str, Any]
    days: list[int]  # days of the week still to plan
    light_days: set[int]
    household_type: str
    parents: list[str]
    free_minutes: dict[str, int]
    parts: dict[str, set[tuple[int, int]]]  # day-parts in which a lead has free time
    max_sessions: dict[tuple[str, int], int]
    max_minutes: dict[str, int]
    domain_min: dict[str, int]
    triggers: set[str] = field(default_factory=set)

    @property
    def gap(self) -> int:
        return ceil(int(self.rules["rest_gap_min"]) / TICK)


def on_day(mask: int, day: int) -> bool:
    return bool(mask >> day & 1)


def most_a_day(p: Problem) -> int:
    """Activities that fit on the family's best day within the minutes each adult said they have."""
    if not p.candidates:
        return 0
    minutes = p.candidates[0].minutes
    return max(
        sum(min(n, p.max_minutes[lead] // minutes) for (lead, day), n in p.max_sessions.items() if day == d)
        for d in p.days
    )


def session_minutes(child: ChildIn, rules: Mapping[str, Any]) -> int:
    return int(rules["session_length_min"][child.age_band])


def child_free(child: ChildIn, day: int) -> set[int]:
    """Ticks when the child is awake and not at a meal, nap, school, therapy or a hard time of day."""
    out = set(range(tick(child.wake_time), tick(child.bed_time)))
    for r in (*child.naps, *child.meals, *child.away_blocks, *child.worst_windows):
        if on_day(r.dow_mask, day):
            out -= set(range(tick(r.start), tick(r.end)))
    return out


def eligible(
    act: Mapping[str, Any], child: ChildIn, *, can_run: Iterable[str], joint: bool, calm: bool, outdoor: bool
) -> bool:
    """Hard filters E1–E8 (§11.2) for one activity."""
    strong = {a.tag for a in child.sensory_avoids if a.strength == "strong"}
    return bool(
        not act.get("disabled")
        and act["age_min"] <= child.age_months <= act["age_max"]
        and (act["participants"] == 2) == joint
        and set(act["who_can_run"]) & set(can_run)
        and not strong & set(act["sensory_tags"])
        and (not calm or act["calm_level"] == 1)
        and (outdoor or set(act["setting"]) - {"outdoor"})
        and (act["no_materials_variant"] or set(act["materials"]) <= set(child.materials_at_home))
    )


def _prune(domains: list[str], day: int) -> list[str]:
    """At most four domains per slot: the two core ones plus a rotating pair, so each gets its turn."""
    core = [d for d in domains if d in ("ENG", "COM")]
    rest = [d for d in domains if d not in core]
    turn = day * 2 % max(1, len(rest))
    return core + (rest[turn:] + rest[:turn])[: 4 - len(core)]


def build_problem(inp: PlannerInput, *, make_time: bool = False, from_day: int = 0) -> Problem:
    rules, child, hh = inp.rules, inp.child, inp.household
    minutes = session_minutes(child, rules)
    ticks = ceil(minutes / TICK)
    week = inp.meta.week_start
    days = [d for d in range(7) if d >= from_day]
    light = {d for d in days if hh.mode == "light" or week + timedelta(days=d) in hh.light_mode_days}
    blocked = {
        (e.member_ref, d)
        for e in inp.exceptions
        for d in days
        if e.availability_factor == 0 and e.date_from <= week + timedelta(days=d) <= e.date_to
    }
    leads = [m for m in inp.members if m.is_16_plus and m.plan_participant]
    parents = [m for m in leads if m.household_role in GUARDIANS]
    buffer_start = tick(child.bed_time) - ceil(int(rules["bedtime_buffer_min"]) / TICK)
    late_from = tick(child.bed_time) - ceil(int(rules["prefer_before_bed_min"]) / TICK)
    day_from, day_to = (tick(x) for x in rules["daylight"])
    first_tick = tick(inp.meta.first_day_from)
    previous = {
        (s["dow"], tick(s["start"]) + shift, tuple(sorted(s["member_refs"])))
        for s in (inp.previous_week or {}).get("slots", [])
        for shift in (-1, 0, 1)
    }

    free: dict[tuple[str, int], set[int]] = {}
    extra: dict[tuple[str, int], dict[int, str]] = {}
    for m in leads:
        for d in days:
            date = week + timedelta(days=d)
            off = (m.member_ref, d) in blocked or (None, d) in blocked
            mine: set[int] = set()
            for w in m.windows:
                if w.date == date and w.kind == "free":
                    mine |= set(range(tick(w.start), tick(w.end)))
            for s in inp.accepted_suggestions:
                if s["member_ref"] == m.member_ref and on_day(int(s["dow_mask"]), d):
                    mine |= set(range(tick(s["start"]), tick(s["end"])))
            free[m.member_ref, d] = set() if off else mine
            make: dict[int, str] = {}
            if make_time and not off:
                for w in m.windows:
                    if w.date == date and w.kind == "flexible":
                        make |= dict.fromkeys(range(tick(w.start), tick(w.end)), "MT-COMBINE")
                for lw in m.leisure_screen_windows:
                    if lw.date == date:
                        make |= dict.fromkeys(range(tick(lw.start), tick(lw.end)), "MT-PHONE")
            extra[m.member_ref, d] = {t: c for t, c in make.items() if t not in mine}

    def options(who: list[MemberIn], calm: bool, outdoor: bool) -> list[str]:
        joint = len(who) == 2
        shared = set.intersection(*(set(m.can_run) for m in who))
        found = {
            dom
            for a in inp.catalogue
            if eligible(a, child, can_run=shared, joint=joint, calm=calm, outdoor=outdoor)
            for dom in a["domains"]
        }
        return [d for d in DOMAINS if d in found]

    groups: list[tuple[Kind, list[MemberIn]]] = [
        ("SOLO" if m.household_role in GUARDIANS else "CAREGIVER", [m]) for m in leads
    ]
    if hh.household_type != "single_parent":
        groups += [("JOINT", [a, b]) for i, a in enumerate(parents) for b in parents[i + 1 :]]

    out: list[Candidate] = []
    for d in days:
        awake = child_free(child, d)
        triggers = [
            (t.trigger_id, tick(t.start), tick(t.end)) for t in child.screen_triggers if on_day(t.dow_mask, d)
        ]
        best = {
            x for w in child.best_windows if on_day(w.dow_mask, d) for x in range(tick(w.start), tick(w.end))
        }
        for kind, who in groups:
            refs = tuple(m.member_ref for m in who)
            open_ticks = set.intersection(*(free[r, d] for r in refs)) & awake
            makeable = {t: c for t, c in extra[refs[0], d].items() if t in awake} if len(refs) == 1 else {}
            cache: dict[tuple[bool, bool], list[str]] = {}
            for start in sorted(open_ticks | set(makeable)):
                if d == from_day and start < first_tick:
                    continue
                span = range(start, start + ticks)
                if not all(t in open_ticks or t in makeable for t in span):
                    continue
                code = next((makeable[t] for t in span if t in makeable), None)
                calm = start + ticks > buffer_start
                outdoor = day_from <= start and start + ticks <= day_to
                key = calm, outdoor
                if key not in cache:
                    doms = options(who, calm, outdoor)
                    cache[key] = _prune([x for x in doms if d not in light or x in CALM_DOMAINS], d)
                hits = frozenset(f"{tid}:{d}" for tid, a, b in triggers if start < b and start + ticks > a)
                for dom in cache[key]:
                    stable = (d, start, tuple(sorted(refs))) in previous
                    out.append(
                        Candidate(
                            d,
                            start,
                            ticks,
                            minutes,
                            kind,
                            refs,
                            dom,
                            hits,
                            start in best,
                            stable,
                            start + ticks > late_from,
                            code,
                        )
                    )

    cap = rules["lead_daily_cap"]
    fulltime = int(cap["fulltime_workday_sessions"])
    maxs = {
        (m.member_ref, d): min(
            int(cap["sessions"]),
            fulltime if m.employment in ("fulltime", "shift") and d < 5 else 99,
            99 if m.max_sessions_per_day_override is None else m.max_sessions_per_day_override,
        )
        for m in leads
        for d in days
    }
    load = {p["payload"]["member_ref"]: int(p["payload"]["reduce_pct"]) for p in inp.accepted_proposals
            if p["rule_code"] == "LOAD-REDUCE"}  # fmt: skip
    boost: dict[str, int] = next(
        (p["boost"] for p in rules["phases"] if inp.meta.programme_week <= p["weeks"][1]), {}
    )
    return Problem(
        candidates=out,
        rules=rules,
        days=days,
        light_days=light,
        household_type=hh.household_type,
        parents=[m.member_ref for m in parents],
        free_minutes={m.member_ref: sum(len(free[m.member_ref, d]) for d in days) * TICK for m in leads},
        parts={
            m.member_ref: {
                Candidate(d, t, 1, 0, "SOLO", (), "").part for d in days for t in free[m.member_ref, d]
            }
            for m in leads
        },
        max_sessions=maxs,
        max_minutes={
            m.member_ref: max(
                minutes,
                min(int(cap["minutes"]), m.realistic_minutes_per_day)
                * (100 - load.get(m.member_ref, 0))
                // 100,
            )
            for m in leads
        },
        domain_min={g: int(n) * int(boost.get(g, 1)) for g, n in rules["domain_min_per_week"].items()},
        triggers={x for c in out for x in c.triggers},
    )
