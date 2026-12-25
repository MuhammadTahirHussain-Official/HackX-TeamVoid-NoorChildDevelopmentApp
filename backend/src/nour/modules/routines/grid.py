"""15-minute time grid (D-11, §10.5). Pure functions over minute intervals within one day [0, 1440].

- Busy blocks (sleep, work, naps, meals, away) round **outward**; free windows round **inward**.
- A block whose end is not after its start crosses midnight and is split at 00:00.
- Zero-length blocks are rejected.
"""

from __future__ import annotations

from collections.abc import Iterable

TICK = 15
DAY = 1440

Interval = tuple[int, int]


class GridError(ValueError):
    pass


def parse_hhmm(value: str) -> int:
    try:
        hh, mm = value.split(":")
        h, m = int(hh), int(mm)
    except ValueError as exc:
        raise GridError(f"bad time {value!r}") from exc
    if not (0 <= h <= 24 and 0 <= m < 60) or (h == 24 and m != 0) or len(hh) != 2 or len(mm) != 2:
        raise GridError(f"bad time {value!r}")
    return h * 60 + m


def fmt(minutes: int) -> str:
    if not 0 <= minutes <= DAY:
        raise GridError(f"out of range {minutes}")
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def floor_tick(m: int) -> int:
    return (m // TICK) * TICK


def ceil_tick(m: int) -> int:
    return -((-m) // TICK) * TICK


def round_busy(iv: Interval) -> Interval:
    return floor_tick(iv[0]), min(DAY, ceil_tick(iv[1]))


def round_free(iv: Interval) -> Interval | None:
    s, e = ceil_tick(iv[0]), floor_tick(iv[1])
    return (s, e) if e > s else None


def split_midnight(start: int, end: int) -> list[Interval]:
    """`end <= start` means the block runs past midnight (22:00–06:00 → 22:00–24:00 + 00:00–06:00)."""
    if start == end:
        raise GridError("zero-length block")
    if not (0 <= start < DAY and 0 <= end <= DAY):
        raise GridError("time out of range")
    if end > start:
        return [(start, end)]
    parts = [(start, DAY)]
    if end > 0:
        parts.append((0, end))
    return parts


def merge(intervals: Iterable[Interval]) -> list[Interval]:
    out: list[Interval] = []
    for s, e in sorted(iv for iv in intervals if iv[1] > iv[0]):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def subtract(base: Iterable[Interval], cut: Iterable[Interval]) -> list[Interval]:
    result = merge(base)
    for cs, ce in merge(cut):
        nxt: list[Interval] = []
        for s, e in result:
            if ce <= s or cs >= e:
                nxt.append((s, e))
                continue
            if s < cs:
                nxt.append((s, cs))
            if ce < e:
                nxt.append((ce, e))
        result = nxt
    return result


def intersect(a: Iterable[Interval], b: Iterable[Interval]) -> list[Interval]:
    out: list[Interval] = []
    bm = merge(b)
    for s, e in merge(a):
        for bs, be in bm:
            lo, hi = max(s, bs), min(e, be)
            if hi > lo:
                out.append((lo, hi))
    return merge(out)


def complement(busy: Iterable[Interval]) -> list[Interval]:
    return subtract([(0, DAY)], busy)


def on_grid(iv: Interval) -> bool:
    return iv[0] % TICK == 0 and iv[1] % TICK == 0
