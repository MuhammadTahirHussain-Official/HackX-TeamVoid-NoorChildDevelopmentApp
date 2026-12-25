"""Availability on the 15-minute grid (§4.5, §10.5, FR-RTN-04). Pure: rows in, intervals out.

Per date and adult: busy = union of non-free blocks rounded outward; free = complement (so free ∪ busy is the whole
day with no overlap). `flexible` (child can join) and `already_with_child` windows are reported separately; flexible
time is busy for dedicated sessions (FR-RTN-09). Child free time = awake (rounded inward) minus naps, meals, away
blocks and worst windows (rounded outward).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

from nour.modules.routines.grid import (
    DAY,
    Interval,
    complement,
    intersect,
    merge,
    round_busy,
    round_free,
    subtract,
)

WEEKEND = frozenset({5, 6})  # Saturday, Sunday
NOT_BUSY = frozenset({"free", "already_with_child"})
FLEX_KINDS = frozenset({"chores", "cooking", "commute", "errands", "flexible"})


@dataclass(frozen=True)
class Block:
    start: int
    end: int
    kind: str
    day_scope: str = "weekday"  # weekday | weekend | dow
    day_of_week: int | None = None
    can_include_child: bool = False
    energy: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None

    def applies_to(self, d: date) -> bool:
        dow = d.weekday()
        if self.day_scope == "dow":
            return self.day_of_week == dow
        if self.day_scope == "weekend":
            return dow in WEEKEND
        return dow not in WEEKEND

    @property
    def is_override(self) -> bool:
        return self.effective_from is not None

    def covers(self, d: date) -> bool:
        assert self.effective_from is not None
        return self.effective_from <= d <= (self.effective_to or self.effective_from)


@dataclass(frozen=True)
class Exception_:
    date_from: date
    date_to: date
    availability_factor: float

    def covers(self, d: date) -> bool:
        return self.date_from <= d <= self.date_to


@dataclass
class DayAvailability:
    day: date
    busy: list[Interval]
    free: list[Interval]
    flexible: list[Interval] = field(default_factory=list)
    already_with_child: list[Interval] = field(default_factory=list)
    leisure_screen: list[Interval] = field(default_factory=list)
    energy: dict[Interval, str] = field(default_factory=dict)


def blocks_for(blocks: Sequence[Block], d: date) -> list[Block]:
    """Overrides ("this week is different") replace the template on the dates they name.

    The after-midnight part of an override that started the day before (`effective_from < d`) is only added to that
    day: a different Friday night must not wipe out Saturday's normal routine.
    """
    overrides = [b for b in blocks if b.is_override and b.covers(d) and b.applies_to(d)]
    named = [b for b in overrides if b.effective_from == d]
    spill = [b for b in overrides if b.effective_from != d]
    base = named or [b for b in blocks if not b.is_override and b.applies_to(d)]
    return base + spill


def member_day(blocks: Sequence[Block], d: date, exceptions: Iterable[Exception_] = ()) -> DayAvailability:
    if any(ex.covers(d) and ex.availability_factor <= 0 for ex in exceptions):
        return DayAvailability(d, busy=[(0, DAY)], free=[])
    todays = blocks_for(blocks, d)
    busy = merge(round_busy((b.start, b.end)) for b in todays if b.kind not in NOT_BUSY)
    free = complement(busy)
    flexible = merge(
        round_busy((b.start, b.end))
        for b in todays
        if b.kind in FLEX_KINDS and (b.can_include_child or b.kind == "flexible")
    )
    with_child = intersect(merge((b.start, b.end) for b in todays if b.kind == "already_with_child"), free)
    leisure = merge(round_busy((b.start, b.end)) for b in todays if b.kind == "leisure_screen")
    energy: dict[Interval, str] = {}
    for b in todays:
        if b.kind == "free" and b.energy:
            r = round_free((b.start, b.end))
            if r is not None:
                energy[r] = b.energy
    return DayAvailability(d, busy, free, flexible, with_child, leisure, energy)


@dataclass(frozen=True)
class ChildDay:
    wake: int
    bed: int
    unavailable: tuple[Interval, ...] = ()  # naps, meals, away blocks, worst windows (raw minutes)


def child_free(day: ChildDay) -> list[Interval]:
    bed = day.bed if day.bed > day.wake else DAY
    awake = round_free((day.wake, bed))
    if awake is None:
        return []
    return subtract([awake], [round_busy(iv) for iv in day.unavailable])


def joint(*frees: Sequence[Interval]) -> list[Interval]:
    if not frees:
        return []
    acc = list(frees[0])
    for f in frees[1:]:
        acc = intersect(acc, f)
    return acc


def week_dates(week_start: date) -> list[date]:
    if week_start.weekday() != 0:
        raise ValueError("week_start must be a Monday")
    return [week_start + timedelta(days=i) for i in range(7)]
