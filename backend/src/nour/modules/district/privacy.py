"""Turns exact counts into numbers that are safe to share. Pure; every number of a report goes through here."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def rounded(value: float, step: float = 5) -> float | int:
    out = step * int(value / step + 0.5)
    return int(out) if float(out).is_integer() else out


def cell(n: int, total: int, least: int, step: int) -> dict[str, Any]:
    """A group and, just as important, everybody who is not in it must both be large enough."""
    if n < least:
        return {"hidden": True}
    if 0 < total - n < least:
        return {
            "n": rounded(total - least, step),
            "pct": rounded(100 * (total - least) / total),
            "at_least": True,
        }
    return {"n": rounded(n, step), "pct": rounded(100 * n / total)}


def split(groups: Mapping[str, int], least: int, step: int) -> list[dict[str, Any]]:
    """Groups that add up to the total. One hidden group could be worked out, so then a second one is hidden too."""
    total = sum(groups.values())
    out = {
        k: {"hidden": True} if n < least else {"n": rounded(n, step), "pct": rounded(100 * n / total)}
        for k, n in groups.items()
    }
    shown = [k for k in groups if "hidden" not in out[k]]
    if len(shown) == len(groups) - 1 and shown:
        out[min(shown, key=lambda k: groups[k])] = {"hidden": True}
    return [{"key": k, **v} for k, v in out.items()]
