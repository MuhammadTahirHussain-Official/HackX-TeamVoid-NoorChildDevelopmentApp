"""Weekly adaptation rules (§11.6). Pure. They only ever produce proposals; adults decide (D-19)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

NOT_THE_ACTIVITY = frozenset({"tired", "hungry", "unwell"})


@dataclass(frozen=True)
class Tried:
    activity_id: str
    ladder: str | None
    level: int
    response: str  # engaged / partly_engaged / not_engaged
    success: bool = False
    context: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Adult:
    member_id: str
    planned: int  # sessions planned for this adult over the last two weeks
    done: int
    weeks: int
    stress: int | None = None
    had_load_cut: bool = False


@dataclass(frozen=True)
class Idea:
    rule_code: str
    payload: dict[str, Any] = field(default_factory=dict)
    member_id: str | None = None


def beta(tries: Sequence[Tried], alpha: float = 3.0, b: float = 2.0) -> tuple[float, float]:
    """Success estimate for one activity (§11.4); tries when the child was tired, hungry or unwell don't count."""
    for t in tries:
        if not t.context & NOT_THE_ACTIVITY:
            gain = {"engaged": 1.0, "partly_engaged": 0.5}.get(t.response, 0.0)
            alpha, b = alpha + gain, b + 1 - gain
    return alpha, b


def level_ideas(tries: Sequence[Tried], levels: Mapping[str, int], rules: Mapping[str, Any]) -> list[Idea]:
    """AD-UP, AD-DOWN and SW-1 per skill ladder, from the oldest to the newest try."""
    need, window = rules["up_engaged_of_last"]
    few, long = rules["down_of_last"]
    out: list[Idea] = []
    for ladder in sorted({t.ladder for t in tries if t.ladder}):
        mine = [t for t in tries if t.ladder == ladder and not t.context & NOT_THE_ACTIVITY]
        if not mine:
            continue
        level = levels.get(ladder, mine[-1].level)
        here = [t for t in mine if t.level == level]
        last = here[-window:]
        misses = 0
        for t in reversed(here):
            if t.response != "not_engaged":
                break
            misses += 1
        good = sum(t.response in ("engaged", "partly_engaged") for t in here[-long:])
        if (
            level < 3
            and sum(t.response == "engaged" for t in last) >= need
            and sum(t.success for t in here) >= 2
        ):
            out.append(Idea("AD-UP", {"ladder": ladder, "from": level, "to": level + 1}))
        elif misses >= rules["down_consecutive"] or (len(here) >= long and good <= few):
            if level > 1:
                out.append(Idea("AD-DOWN", {"ladder": ladder, "from": level, "to": level - 1}))
            else:
                out.append(Idea("SW-1", {"activity_id": here[-1].activity_id}))
    return out


def load_ideas(adults: Sequence[Adult], rules: Mapping[str, Any]) -> list[Idea]:
    """LOAD-REDUCE: only for, and only visible to, the adult concerned."""
    out = []
    for a in adults:
        low = (
            a.weeks >= 2 and a.planned > 0 and 100 * a.done < rules["load_reduce_completion_pct"] * a.planned
        )
        stressed = a.stress is not None and a.stress >= rules["stress_threshold"]
        if (low or stressed) and not a.had_load_cut:
            out.append(Idea("LOAD-REDUCE", {"reduce_pct": rules["load_reduce_pct"]}, a.member_id))
    return out


def next_target(done: int, planned: int, target: int, highest: int, rules: Mapping[str, Any]) -> int:
    """After a month: one more activity a day if most of the plan was done, never above the limit, never fewer."""
    went_well = planned > 0 and 100 * done >= rules["up_completion_pct"] * planned
    return min(highest, target + 1) if went_well else target


def screen_target(baseline: int, age_months: int, week: int) -> int:
    """PR-12 taper: a calm, stepwise routine target in minutes a day, never a treatment claim."""
    goal = 0 if age_months < 24 else 60
    share = {1: 100, 2: 75, 3: 50}.get(week, 0)
    return max(min(baseline, goal), baseline * share // 100)
