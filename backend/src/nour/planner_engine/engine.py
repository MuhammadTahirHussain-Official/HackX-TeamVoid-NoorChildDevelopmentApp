"""PlannerInput → PlannerOutput (§10.5): solve, fill activities, add routine moments, check, suggest time."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from datetime import timedelta
from typing import Any

from nour.planner_engine.candidates import Candidate, Problem, build_problem, eligible, hhmm, on_day, tick
from nour.planner_engine.checker import check
from nour.planner_engine.contract import MomentOut, PlannerInput, PlannerOutput, SlotOut, SuggestionOut
from nour.planner_engine.solve import SolveResult, greedy, objective, solve

KINDS = {"SOLO": "special_time_solo", "CAREGIVER": "special_time_caregiver", "JOINT": "joint_family"}
TYPE_DOMAINS = {
    "outdoor": {"OUT"},
    "songs_stories": {"RDG", "REG"},
    "building_toys": {"PLY"},
    "helping_chores": {"DLS"},
}


def start_level(inp: PlannerInput, domain: str) -> int:
    """Cold start: one below what the parent reported (§11.5)."""
    c = inp.child
    reported = {"COM": c.communication_level, "PLY": c.play_level, "DLS": c.daily_living_level}
    return max(1, min(3, reported.get(domain, 2) - 1))


class Recommender:
    """Stage B: fills slots in time order with running weekly budgets, so the result is deterministic (§11.3)."""

    def __init__(self, inp: PlannerInput) -> None:
        self.inp = inp
        self.stats: dict[str, dict[str, Any]] = {
            s["activity_id"]: s for s in inp.history.get("activity_stats", [])
        }
        starter = not self.stats
        key = "starter_pack_size" if starter else "new_activities_per_week_max"
        self.new_left = int(inp.rules[key]) - int(inp.history.get("new_activities_this_week", 0))
        self.week: Counter[str] = Counter()
        self.day: set[tuple[int, str]] = set()
        self.members = {m.member_ref: m for m in inp.members}
        self.trigger_ids = {t.trigger_id for t in inp.child.screen_triggers}

    def level_for(self, a: Mapping[str, Any]) -> int:
        levels = self.inp.history.get("levels", {})
        return int(levels.get(a["ladder_code"] or a["domains"][0], start_level(self.inp, a["domains"][0])))

    def score(self, a: Mapping[str, Any], c: Candidate) -> float:
        child, aid = self.inp.child, a["activity_id"]
        stat = self.stats.get(aid, {"alpha": 3.0, "beta": 2.0})
        likes = set(child.interests) & set(a["interest_tags"])
        interest = 1.0 if child.interests[:1] and child.interests[0] in likes else 0.5 if likes else 0.0
        gap = a["level"] - self.level_for(a)
        fit = 1.0 if gap == 0 else 0.5 if gap == -1 else 0.0
        mild = {s.tag for s in child.sensory_avoids if s.strength == "mild"} & set(a["sensory_tags"])
        wanted = {
            d
            for ref in c.leads
            for t in self.members[ref].preferred_activity_types
            for d in TYPE_DOMAINS.get(t, set())
        }
        return float(
            3.0 * (a["domains"][0] == c.domain)
            + 2.0 * interest
            + 2.0 * fit
            + 1.5 * stat["alpha"] / (stat["alpha"] + stat["beta"])
            + 1.5 * (0 < self.week[aid] < 3)
            + 1.0 * bool(c.triggers and a["screen_replacement_fit"])
            + 0.5 * bool(wanted & set(a["domains"]))
            - 2.0 * ((c.day, aid) in self.day)
            - 1.0 * bool(mild)
        )

    def allowed(self, a: Mapping[str, Any]) -> bool:
        """Level no more than one step up, and not resting after a swap."""
        resting = str(self.stats.get(a["activity_id"], {}).get("cooldown_until") or "")
        return a["level"] <= self.level_for(a) + 1 and resting < self.inp.meta.week_start.isoformat()

    def menu(self) -> list[dict[str, Any]]:
        """This week's activities: familiar ones plus at most the weekly number of new ones (D-17). The solver only
        sees these, so every session it places can be filled."""
        child, todo = self.inp.child, [a for a in self.inp.catalogue if self.allowed(a)]
        picked = [a for a in todo if a["activity_id"] in self.stats]

        def uses(a: Mapping[str, Any]) -> set[tuple[str, bool, bool, bool]]:
            joint = a["participants"] == 2
            return {
                (dom, joint, calm, who == "caregiver_ok")
                for dom in a["domains"]
                for calm in (False, True)
                for who in ("parent_ok", "caregiver_ok")
                if eligible(a, child, can_run=[who], joint=joint, calm=calm, outdoor=True)
            }

        def liking(a: Mapping[str, Any]) -> float:
            return self.score(a, Candidate(0, 0, 1, 0, "SOLO", (), a["domains"][0]))

        covered = {u for a in picked for u in uses(a)}
        fresh = [a for a in todo if a["activity_id"] not in self.stats and uses(a)]
        for _ in range(max(0, self.new_left)):
            if not fresh:
                break
            best = max(fresh, key=lambda a: (len(uses(a) - covered) + liking(a), a["activity_id"]))
            fresh.remove(best)
            picked.append(best)
            covered |= uses(best)
        return picked

    def options(self, c: Candidate, catalogue: list[dict[str, Any]]) -> list[dict[str, Any]]:
        inp, rules = self.inp, self.inp.rules
        calm = c.end > tick(inp.child.bed_time) - -(-int(rules["bedtime_buffer_min"]) // 15)
        light = tick(rules["daylight"][0]) <= c.start and c.end <= tick(rules["daylight"][1])
        can = set.intersection(*(set(self.members[m].can_run) for m in c.leads))
        found = [
            a
            for a in catalogue
            if c.domain in a["domains"]
            and self.allowed(a)
            and eligible(a, inp.child, can_run=can, joint=len(c.leads) == 2, calm=calm, outdoor=light)
        ]
        return sorted(found, key=lambda a: (-self.score(a, c), len(a["materials"]), a["activity_id"]))

    def fill(self, c: Candidate, menu: list[dict[str, Any]]) -> SlotOut:
        best = self.options(c, menu)[0]
        aid: str = best["activity_id"]
        others = [a["activity_id"] for a in self.options(c, self.inp.catalogue) if a["activity_id"] != aid]
        self.week[aid] += 1
        self.day.add((c.day, aid))
        return SlotOut(
            date=self.inp.meta.week_start + timedelta(days=c.day),
            start=hhmm(c.start),
            minutes=c.minutes,
            reserved_ticks=c.ticks,
            slot_kind=KINDS[c.kind],
            domain=c.domain,
            member_refs=list(c.leads),
            activity_id=aid,
            level=best["level"],
            alternatives=others[:3],
            replaces_trigger_id=min((t.split(":")[0] for t in c.triggers), default=None),
            reasons=self.reasons(c, best),
        )

    def reasons(self, c: Candidate, a: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Reason codes only: never another adult's routine (§10.11, D-07)."""
        inp = self.inp
        liked = [i for i in inp.child.interests if i in a["interest_tags"]]
        boost: dict[str, int] = next(
            (p["boost"] for p in inp.rules["phases"] if inp.meta.programme_week <= p["weeks"][1]), {}
        )
        buffer = tick(inp.child.bed_time) - 3
        pairs: list[tuple[bool, dict[str, Any]]] = [
            (bool(c.triggers), {"code": "R_REPLACES_SCREEN"}),
            (c.kind == "JOINT", {"code": "R_JOINT_TIME"}),
            (c.best, {"code": "R_BEST_WINDOW"}),
            (bool(liked), {"code": "R_INTEREST", "interest": liked[0] if liked else ""}),
            (c.stable, {"code": "R_STABLE_TIME"}),
            (c.end > buffer, {"code": "R_CALM_BEDTIME"}),
            (c.day in _light_days(inp), {"code": "R_LIGHT_MODE"}),
            (c.domain in boost, {"code": "R_PHASE_FOCUS", "domain": c.domain}),
        ]
        out = [r for ok, r in pairs if ok][:2]
        return [*out, {"code": "R_GOAL", "domain": c.domain}]


def _light_days(inp: PlannerInput) -> set[int]:
    week = inp.meta.week_start
    return {
        d
        for d in range(7)
        if inp.household.mode == "light" or week + timedelta(days=d) in inp.household.light_mode_days
    }


def routine_moments(
    inp: PlannerInput, strategies: list[Mapping[str, Any]], from_day: int = 0
) -> list[MomentOut]:
    """Stage C: strategies on everyday anchors. Whoever is usually there does it; else guardians take turns."""
    adults = [m.member_ref for m in inp.members if m.household_role != "caregiver"] or [
        inp.members[0].member_ref
    ]
    out: list[MomentOut] = []
    for d in range(from_day, 7):
        for n, anchor in enumerate(sorted(inp.routine_anchors, key=lambda a: a.time)):
            fits = [s for s in strategies if s["anchor"] == anchor.type]
            if not fits or not on_day(anchor.dow_mask, d):
                continue
            if d == from_day and anchor.time < inp.meta.first_day_from:
                continue
            who = anchor.who_usually_present or [adults[(d + n) % len(adults)]]
            shared = anchor.type == "dinner" and inp.household.household_type != "single_parent"
            out.append(
                MomentOut(
                    date=inp.meta.week_start + timedelta(days=d),
                    start=anchor.time,
                    anchor_type=anchor.type,
                    member_refs=adults if shared else who[:1],
                    strategy_id=fits[d % len(fits)]["slug"],
                )
            )
    return out


def suggestions(inp: PlannerInput, base: list[Candidate], from_day: int) -> list[SuggestionOut]:
    """Solve 2 (D-16): the same model plus time the adult could free up. Never becomes a session by itself."""
    p = build_problem(inp, make_time=True, from_day=from_day)
    better = solve(p, inp.meta.seed).plan
    gain = len(better) - len(base)
    out: dict[tuple[str, str, int], SuggestionOut] = {}
    for c in better:
        if c.make and gain > 0:
            key = c.leads[0], c.make, c.start
            mask = 1 << c.day | (out[key].dow_mask if key in out else 0)
            out[key] = SuggestionOut(
                code=c.make,
                member_ref=c.leads[0],
                dow_mask=mask,
                start=hhmm(c.start),
                end=hhmm(c.end),
                gain_sessions=mask.bit_count(),
            )
    return sorted(out.values(), key=lambda s: -s.gain_sessions)[:3]


def _fill(inp: PlannerInput, menu: list[dict[str, Any]], plan: list[Candidate]) -> list[SlotOut]:
    rec = Recommender(inp)
    return [rec.fill(c, menu) for c in sorted(plan, key=lambda c: (c.day, c.start))]


def make_plan(inp: PlannerInput, strategies: list[Mapping[str, Any]], *, from_day: int = 0) -> PlannerOutput:
    menu = Recommender(inp).menu()
    planning = inp.model_copy(update={"catalogue": menu})
    p: Problem = build_problem(planning, from_day=from_day)
    res: SolveResult = solve(p, inp.meta.seed)
    slots = _fill(inp, menu, res.plan)
    broken = check(inp, slots, from_day=from_day)
    if broken:  # never show an unchecked plan: go back to the simple one, then shorten it until it is valid
        plan = greedy(p)
        slots = _fill(inp, menu, plan)
        while slots and check(inp, slots, from_day=from_day):
            plan = plan[:-1]
            slots = _fill(inp, menu, plan)
        res = replace(res, status="GREEDY_FALLBACK", plan=plan, objective=objective(p, plan))
    floor = int(inp.rules["weekly_floor_sessions"])
    short = len(slots) < floor
    minutes: dict[str, dict[str, int]] = {m.member_ref: {"solo": 0, "joint": 0} for m in inp.members}
    for s in slots:
        for ref in s.member_refs:
            minutes[ref]["joint" if len(s.member_refs) == 2 else "solo"] += s.minutes
    return PlannerOutput(
        status=res.status,
        objective=res.objective,
        greedy_objective=res.greedy_objective,
        gap_pct=res.gap_pct,
        solve_ms=res.solve_ms,
        slots=slots,
        routine_moments=routine_moments(inp, strategies, from_day),
        minutes_by_member=minutes,
        time_short=short,
        suggestions=suggestions(planning, res.plan, from_day) if short else [],
        checker_notes=broken,
    )
