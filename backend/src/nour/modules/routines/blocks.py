"""Validate and normalise entered blocks (§17.3 step 2, §10.5). Pure.

1. Zero-length blocks are rejected; `end <= start` means the block crosses midnight and is split at 00:00
   (the morning part moves to the next day for `dow` blocks).
2. Busy kinds round outward; free kinds (`free`, `already_with_child`) round inward. A free block that disappears
   after rounding is rejected (`too_short`).
3. Per concrete weekday: blocks of the same kind that overlap merge; different kinds that overlap are rejected.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise

from nour.modules.routines.grid import (
    GridError,
    Interval,
    merge,
    parse_hhmm,
    round_busy,
    round_free,
    split_midnight,
)

FREE_KINDS = frozenset({"free", "already_with_child"})
WEEKDAYS = (0, 1, 2, 3, 4)
WEEKEND = (5, 6)


class BlockError(ValueError):
    def __init__(self, code: str, index: int | None = None) -> None:
        super().__init__(code if index is None else f"{code} (block {index})")
        self.code = code
        self.index = index


@dataclass(frozen=True)
class RawBlock:
    start: str
    end: str
    kind: str
    day_scope: str = "weekday"
    day_of_week: int | None = None
    can_include_child: bool = False
    energy: str | None = None
    meal_anchor: str | None = None
    extra: tuple[str, ...] = ()


@dataclass(frozen=True)
class NormBlock:
    start_min: int
    end_min: int
    kind: str
    day_scope: str
    day_of_week: int | None
    can_include_child: bool = False
    energy: str | None = None
    meal_anchor: str | None = None
    extra: tuple[str, ...] = ()
    spill: bool = False  # the after-midnight part of a block that started the day before

    def days(self) -> tuple[int, ...]:
        if self.day_scope == "dow":
            assert self.day_of_week is not None
            return (self.day_of_week,)
        return WEEKEND if self.day_scope == "weekend" else WEEKDAYS


def dow_mask(days: Iterable[int]) -> int:
    mask = 0
    for d in days:
        mask |= 1 << d
    return mask


def normalise(
    raw: Sequence[RawBlock],
    *,
    free_kinds: frozenset[str] = FREE_KINDS,
    overlap_ok: frozenset[str] = frozenset(),
    cyclic: bool = True,
) -> list[NormBlock]:
    pieces: list[NormBlock] = []
    for i, b in enumerate(raw):
        if b.day_scope == "dow":
            if b.day_of_week is None or not 0 <= b.day_of_week <= 6:
                raise BlockError("day_of_week_required", i)
        elif b.day_scope in ("weekday", "weekend"):
            if b.day_of_week is not None:
                raise BlockError("day_of_week_not_allowed", i)
        else:
            raise BlockError("invalid_day_scope", i)
        try:
            start, end = parse_hhmm(b.start), parse_hhmm(b.end)
            parts = split_midnight(start, end)
        except GridError as exc:
            raise BlockError("zero_length" if "zero" in str(exc) else "invalid_time", i) from exc
        for n, (s, e) in enumerate(parts):
            dow = b.day_of_week
            if n == 1 and dow is not None:
                dow = (dow + 1) % 7
            rounded: Interval | None
            rounded = round_free((s, e)) if b.kind in free_kinds else round_busy((s, e))
            if rounded is None:
                raise BlockError("too_short", i)
            pieces.append(
                NormBlock(
                    rounded[0],
                    rounded[1],
                    b.kind,
                    b.day_scope,
                    dow,
                    b.can_include_child,
                    b.energy,
                    b.meal_anchor,
                    b.extra,
                    n == 1,
                )
            )
    return _merge_and_check(pieces, overlap_ok, cyclic)


def _merge_and_check(pieces: list[NormBlock], overlap_ok: frozenset[str], cyclic: bool) -> list[NormBlock]:
    # merge same-kind overlaps within the same scope
    groups: dict[tuple[object, ...], list[NormBlock]] = defaultdict(list)
    for p in pieces:
        groups[
            (
                p.day_scope,
                p.day_of_week,
                p.kind,
                p.can_include_child,
                p.energy,
                p.meal_anchor,
                p.extra,
                p.spill,
            )
        ].append(p)
    merged: list[NormBlock] = []
    for items in groups.values():
        for s, e in merge((p.start_min, p.end_min) for p in items):
            merged.append(replace(items[0], start_min=s, end_min=e))
    # different kinds may not overlap on the same concrete day
    per_day: dict[int, list[NormBlock]] = defaultdict(list)
    for m in merged:
        if m.kind in overlap_ok:
            continue
        for d in m.days():
            # in a single dated week, Sunday night runs into the *next* Monday, not this week's
            per_day[7 if m.spill and d == 0 and not cyclic else d].append(m)
    for items in per_day.values():
        items.sort(key=lambda x: (x.start_min, x.end_min))
        for a, b in pairwise(items):
            same_kind_spill = a.kind == b.kind and a.spill != b.spill
            if b.start_min < a.end_min and not same_kind_spill:
                raise BlockError("overlap")
    merged.sort(key=lambda x: (x.day_scope, x.day_of_week or 0, x.start_min))
    return merged
