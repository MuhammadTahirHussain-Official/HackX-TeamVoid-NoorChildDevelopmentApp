"""Greedy plan and CP-SAT model (§10.6–10.8). The solver result is used only when it scores at least as well."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from ortools.sat.python import cp_model

from nour.planner_engine.candidates import DOMAINS, Candidate, Problem


def feasible(p: Problem, plan: Sequence[Candidate], c: Candidate) -> bool:
    """May `c` join `plan`? (H1, H2, H4–H6, H10, H11, H13; the share rules H8/H9 are checked on the week.)"""
    day = [x for x in plan if x.day == c.day]
    if any(c.start < x.end + p.gap and x.start < c.end + p.gap for x in day):
        return False
    if len(day) >= (1 if c.day in p.light_days else int(p.rules["sessions_per_day"]["max"])):
        return False
    free_share = 100 - int(p.rules["unscheduled_free_time_min_pct"])
    for m in c.leads:
        own = [x for x in plan if m in x.leads]
        today = [x for x in own if x.day == c.day]
        if len(today) >= p.max_sessions[m, c.day]:
            return False
        if sum(x.minutes for x in today) + c.minutes > p.max_minutes[m]:
            return False
        if 100 * (sum(x.minutes for x in own if not x.make) + (0 if c.make else c.minutes)) > (
            free_share * p.free_minutes[m]
        ):
            return False
        if p.parts[m] and not p.parts[m] - {x.part for x in own} - {c.part}:
            return False
    return True


def care_ok(p: Problem, plan: Sequence[Candidate]) -> bool:
    care = sum(c.kind == "CAREGIVER" for c in plan)
    return 100 * care <= int(p.rules["caregiver_share_max_pct"][p.household_type]) * len(plan)


def shares_ok(p: Problem, plan: Sequence[Candidate]) -> bool:
    n = len(plan)
    if not care_ok(p, plan):
        return False
    cap = p.rules["domain_cap"]
    top = max(Counter(c.domain for c in plan).values(), default=0)
    return n < int(cap["from_sessions"]) or 100 * top <= int(cap["max_pct"]) * n


def objective(p: Problem, plan: Sequence[Candidate]) -> int:
    """Score ×100 (integers only), the same formula as the CP-SAT objective."""
    w = p.rules["weights"]
    total = 0
    per_day = Counter(c.day for c in plan)
    for d in p.days:
        target = 1 if d in p.light_days else int(p.rules["sessions_per_day"]["target"])
        total -= w["W_SHORT"] * max(0, target - per_day[d])
        total -= w["W_EXTRA"] * max(0, per_day[d] - target)
        total -= w["W_EMPTY_DAY"] * (per_day[d] == 0)
    total += w["W_REPLACE"] * len({t for c in plan for t in c.triggers})
    if len(p.parents) > 1 and p.household_type != "single_parent":
        joint = sum(c.kind == "JOINT" for c in plan)
        total -= w["W_JOINT"] * max(0, int(p.rules["joint_sessions_per_week_min"]) - joint)
    domains = Counter(c.domain for c in plan)
    total -= w["W_DOMAIN"] * sum(max(0, n - domains[g]) for g, n in p.domain_min.items())
    total += sum(w["W_STABLE"] * c.stable + w["W_BEST"] * c.best - w["W_LATE"] * c.late for c in plan)
    total -= w["W_MAKE"] * sum(c.make is not None for c in plan)
    return int(100 * total - w["W_FAIR"] * _unfair(p, plan))


def _free_shares(p: Problem) -> dict[str, int]:
    """Each parent's share of the parents' free time, in percent; fairness only exists between two or more."""
    total = sum(p.free_minutes[m] for m in p.parents)
    if len([m for m in p.parents if p.free_minutes[m]]) < 2:
        return {}
    return {m: round(100 * p.free_minutes[m] / total) for m in p.parents if p.free_minutes[m]}


def _unfair(p: Problem, plan: Sequence[Candidate]) -> int:
    """Fairness on solo time only (D-14), counted in sessions because all sessions of a child are equally long.
    Being outside the 25–75% band counts five times."""
    shares = _free_shares(p)
    solo = {m: sum(c.kind == "SOLO" and m in c.leads for c in plan) for m in shares}
    total = sum(solo.values())
    low, high = p.rules["fairness_band_pct"]
    out = 0
    for m, share in shares.items():
        out += 5 * max(0, low * total - 100 * solo[m], 100 * solo[m] - high * total)
        out += abs(100 * solo[m] - share * total)
    return out


def greedy(p: Problem) -> list[Candidate]:
    plan: list[Candidate] = []

    def value(c: Candidate) -> tuple[int, int, int]:
        return objective(p, [*plan, c]), -c.day, -c.start

    def mixed(c: Candidate) -> bool:
        """Never a third session of one domain before the share rule starts to count, or the plan gets stuck.
        A caregiver joins only once there are enough parent sessions to carry the share."""
        if c.kind == "CAREGIVER" and not care_ok(p, [*plan, c]):
            return False
        same = sum(x.domain == c.domain for x in plan)
        return same < 2 if len(plan) < 4 else shares_ok(p, [*plan, c])

    def place(test: Callable[[Candidate], bool]) -> bool:
        options = [c for c in p.candidates if not c.make and test(c) and feasible(p, plan, c) and mixed(c)]
        if options:
            plan.append(max(options, key=value))
        return bool(options)

    for trig in sorted(p.triggers):
        if not any(trig in c.triggers for c in plan):
            place(lambda c, trig=trig: trig in c.triggers)  # type: ignore[misc]
    while sum(c.kind == "JOINT" for c in plan) < int(p.rules["joint_sessions_per_week_min"]):
        if not place(lambda c: c.kind == "JOINT"):
            break
    for target in range(1, int(p.rules["sessions_per_day"]["target"]) + 1):
        for d in p.days:
            if sum(c.day == d for c in plan) < target:
                place(lambda c, d=d: c.day == d)  # type: ignore[misc]
    while plan and not shares_ok(
        p, plan
    ):  # small weeks: of the group that is too large, drop what hurts least
        top = Counter(c.domain for c in plan).most_common(1)[0][0]
        over = [c for c in plan if (c.domain == top if care_ok(p, plan) else c.kind == "CAREGIVER")]
        plan.remove(max(over, key=lambda c: (objective(p, [x for x in plan if x is not c]), c.day, c.start)))
    return plan


@dataclass(frozen=True)
class SolveResult:
    plan: list[Candidate]
    status: str
    objective: int
    greedy_objective: int
    bound: int
    gap_pct: float
    solve_ms: int


def solve(p: Problem, seed: int) -> SolveResult:
    began = time.perf_counter()
    base = greedy(p)
    base_score = objective(p, base)
    plan, status, bound = base, "GREEDY_FALLBACK", base_score
    try:
        found, bound = _cpsat(p, base, seed)
        if found is not None:
            better = objective(p, found) >= base_score
            plan = found if better else base
            status = (
                ("OPTIMAL" if bound <= objective(p, found) else "FEASIBLE") if better else "GREEDY_BETTER"
            )
    except (RuntimeError, ValueError):  # solver unavailable: the greedy plan is always valid
        pass
    score = objective(p, plan)
    gap = round(100 * max(0, bound - score) / max(1, abs(bound)), 2)
    return SolveResult(
        sorted(plan, key=lambda c: (c.day, c.start)),
        status,
        score,
        base_score,
        bound,
        gap,
        int((time.perf_counter() - began) * 1000),
    )


def _cpsat(p: Problem, hint: list[Candidate], seed: int) -> tuple[list[Candidate] | None, int]:
    m = cp_model.CpModel()
    cands, w, rules = p.candidates, p.rules["weights"], p.rules
    x = [m.new_bool_var(f"x{i}") for i in range(len(cands))]
    chosen = set(hint)
    for i, c in enumerate(cands):
        m.add_hint(x[i], c in chosen)
    every = range(len(cands))
    by_day = {d: [i for i in every if cands[i].day == d] for d in p.days}
    total = sum(x)
    score: list[cp_model.LinearExprT] = []

    for d, ids in by_day.items():
        # H1, H2, H4: at each tick at most one session is running or inside its rest gap.
        cover: dict[int, list[cp_model.IntVar]] = {}
        for i in ids:
            for t in range(cands[i].start, cands[i].end + p.gap):
                cover.setdefault(t, []).append(x[i])
        for group in cover.values():
            m.add_at_most_one(group)
        light = d in p.light_days
        m.add(sum(x[i] for i in ids) <= (1 if light else int(rules["sessions_per_day"]["max"])))
        target = 1 if light else int(rules["sessions_per_day"]["target"])
        short = m.new_int_var(0, target, f"short{d}")
        m.add(short >= target - sum(x[i] for i in ids))
        extra = m.new_int_var(0, len(ids), f"extra{d}")  # more than the family agreed to
        m.add(extra >= sum(x[i] for i in ids) - target)
        empty = m.new_bool_var(f"empty{d}")
        m.add(empty >= 1 - sum(x[i] for i in ids))
        score += [-w["W_SHORT"] * short, -w["W_EXTRA"] * extra, -w["W_EMPTY_DAY"] * empty]

    for lead, parts in p.parts.items():
        mine = [i for i in every if lead in cands[i].leads]
        for d in p.days:
            today = [i for i in mine if cands[i].day == d]
            m.add(sum(x[i] for i in today) <= p.max_sessions[lead, d])
            m.add(sum(cands[i].minutes * x[i] for i in today) <= p.max_minutes[lead])
        share = 100 - int(rules["unscheduled_free_time_min_pct"])
        own_time = sum(cands[i].minutes * x[i] for i in mine if not cands[i].make)
        m.add(100 * own_time <= share * p.free_minutes[lead])
        if parts:  # H13: one free day-part stays empty
            rest = []
            for part in sorted(parts):
                r = m.new_bool_var(f"rest{lead}{part}")
                for i in mine:
                    if cands[i].part == part:
                        m.add_implication(r, ~x[i])
                rest.append(r)
            m.add_at_least_one(rest)

    care = sum(x[i] for i in every if cands[i].kind == "CAREGIVER")
    m.add(100 * care <= int(rules["caregiver_share_max_pct"][p.household_type]) * total)
    cap, most = rules["domain_cap"], int(rules["sessions_per_day"]["max"]) * 7
    big = m.new_bool_var("big")
    m.add(total >= int(cap["from_sessions"])).only_enforce_if(big)
    m.add(total <= int(cap["from_sessions"]) - 1).only_enforce_if(~big)
    for g in DOMAINS:
        in_g = sum(x[i] for i in every if cands[i].domain == g)
        m.add(100 * in_g <= int(cap["max_pct"]) * total + (1 - big) * 100 * most)
        need = p.domain_min.get(g, 0)
        miss = m.new_int_var(0, need, f"miss{g}")
        m.add(miss >= need - in_g)
        score.append(-w["W_DOMAIN"] * miss)

    for trig in sorted(p.triggers):
        rep = m.new_bool_var(f"rep{trig}")
        m.add(rep <= sum(x[i] for i in every if trig in cands[i].triggers))
        score.append(w["W_REPLACE"] * rep)
    if len(p.parents) > 1 and p.household_type != "single_parent":
        need = int(rules["joint_sessions_per_week_min"])
        jshort = m.new_int_var(0, need, "jshort")
        m.add(jshort >= need - sum(x[i] for i in every if cands[i].kind == "JOINT"))
        score.append(-w["W_JOINT"] * jshort)
    for i, c in enumerate(cands):
        gain = w["W_STABLE"] * c.stable + w["W_BEST"] * c.best - w["W_LATE"] * c.late
        gain -= w["W_MAKE"] * (c.make is not None)
        if gain:
            score.append(gain * x[i])

    fair: list[cp_model.LinearExprT] = []
    shares = _free_shares(p)
    low, high = rules["fairness_band_pct"]
    solo = {
        lead: sum(x[i] for i, c in enumerate(cands) if c.kind == "SOLO" and lead in c.leads)
        for lead in shares
    }
    solo_total = sum(solo.values())
    top = 100 * most
    for lead, share_pct in shares.items():
        band, prop = m.new_int_var(0, top, f"band{lead}"), m.new_int_var(0, top, f"prop{lead}")
        m.add(band >= low * solo_total - 100 * solo[lead])
        m.add(band >= 100 * solo[lead] - high * solo_total)
        m.add(prop >= 100 * solo[lead] - share_pct * solo_total)
        m.add(prop >= share_pct * solo_total - 100 * solo[lead])
        fair += [5 * band, prop]
    m.maximize(100 * sum(score) - w["W_FAIR"] * sum(fair))

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.linearization_level = 2  # finds and proves the best week in a second; without it some weeks never got better than the simple plan
    solver.parameters.random_seed = seed
    solver.parameters.max_time_in_seconds = float(rules["solver"]["max_seconds"])
    solver.parameters.max_deterministic_time = float(rules["solver"]["deterministic"])
    result = solver.solve(m)
    bound = round(solver.best_objective_bound)
    if result not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, objective(p, hint)
    return [c for i, c in enumerate(cands) if solver.value(x[i])], bound
