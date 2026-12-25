"""Derived profile snapshot across informants (FR-CHD-12, IL-21). Pure.

- Activity levels (communication, play, daily living, word band): the **lower** known level.
- Referral facts: the **most concerning** answer; "unknown" ranks between concerning and reassuring answers, so
  rules see it explicitly instead of treating it as "no" (FR-CHD-04).
- Lists (interests, calming, triggers, materials, languages): union. Times: the latest answer.
- Disagreements between informants are kept in `informant_conflicts` (display is P2).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from nour.modules.routines.grid import parse_hhmm

UNKNOWN = "unknown"

YNU = {"no": 0, UNKNOWN: 1, "yes": 2}
FREQ_GOOD_IS_USUAL = {"usually": 0, UNKNOWN: 1, "sometimes": 2, "rarely": 3}
CONCERN: dict[str, dict[str, int]] = {
    "D.responds_to_name": FREQ_GOOD_IS_USUAL,
    "D.understands_simple_instructions": FREQ_GOOD_IS_USUAL,
    "D.lost_words_or_skills": YNU,
    "E.shared_enjoyment": FREQ_GOOD_IS_USUAL,
    "E.imitation": FREQ_GOOD_IS_USUAL,
    "E.interest_in_children": FREQ_GOOD_IS_USUAL,
    "H.weight_or_growth_concern": YNU,
    "I.self_injury": YNU,
    "I.wandering_or_bolting": YNU,
    "I.seizure_like_episodes": YNU,
    "I.aggression": {"none": 0, UNKNOWN: 1, "long_standing": 2, "new": 3},
    "J.walks_independently": {"yes": 0, UNKNOWN: 1, "no": 2},
    "K.hearing_tested": {"yes_ok": 0, "no": 1, UNKNOWN: 1, "yes_concern": 2},
    "K.vision_concern": YNU,
}
LEVELS = ("D.communication_level", "E.play_level", "J.daily_living_level")
WORD_BANDS = {"lt10": 0, "w10_50": 1, "gt50": 2}
UNIONS = {
    "L.interests": "interest_tags",
    "I.calming_strategies": "calming_strategies",
    "I.triggers": "triggers",
    "M.materials": "materials",
    "A.home_languages": "home_languages",
}
SENSES = ("F.sound", "F.touch", "F.movement", "F.sight", "F.taste_smell")


@dataclass(frozen=True)
class Answer:
    member_id: str
    value: Any
    answered_at: datetime


@dataclass
class SnapshotData:
    communication_level: int | None = None
    word_count_band: str | None = None
    play_level: int | None = None
    daily_living_level: int | None = None
    responds_to_name: str | None = None
    interest_tags: list[str] = field(default_factory=list)
    sensory_seeks: list[str] = field(default_factory=list)
    sensory_avoids: list[dict[str, str]] = field(default_factory=list)
    calming_strategies: list[str] = field(default_factory=list)
    triggers: list[str] = field(default_factory=list)
    materials: list[str] = field(default_factory=list)
    home_languages: list[str] = field(default_factory=list)
    main_language: str | None = None
    wake_time: str | None = None
    bed_time: str | None = None
    sleep_hours: float | None = None
    screen_min_weekday: int | None = None
    screen_min_weekend: int | None = None
    facts: dict[str, Any] = field(default_factory=dict)
    informant_conflicts: dict[str, dict[str, Any]] = field(default_factory=dict)


def _known(answers: Sequence[Answer]) -> list[Answer]:
    return [a for a in answers if a.value != UNKNOWN]


def _conflict(answers: Sequence[Answer]) -> dict[str, Any] | None:
    known = _known(answers)
    values = {repr(sorted(a.value) if isinstance(a.value, list) else a.value) for a in known}
    if len(values) > 1:
        return {a.member_id: a.value for a in known}
    return None


def most_concerning(code: str, answers: Sequence[Answer]) -> Any:
    ranks = CONCERN[code]
    return max((a.value for a in answers), key=lambda v: ranks.get(v, 1), default=None)


def lowest(answers: Sequence[Answer]) -> Any:
    known = [a.value for a in _known(answers)]
    return min(known) if known else None


def latest(answers: Sequence[Answer]) -> Any:
    known = _known(answers)
    return max(known, key=lambda a: a.answered_at).value if known else None


def compute(
    by_question: Mapping[str, Sequence[Answer]], default_materials: Sequence[str] = ()
) -> SnapshotData:
    snap = SnapshotData()

    def get(code: str) -> Sequence[Answer]:
        return by_question.get(code, ())

    for code, values in by_question.items():
        if code.startswith(("K.known", "K.medications", "K.therapist", "L.good_at", "C.parent_phone")):
            continue  # free text and private answers never feed the snapshot
        conflict = _conflict(values)
        if conflict:
            snap.informant_conflicts[code] = conflict
    snap.communication_level = lowest(get("D.communication_level"))
    snap.play_level = lowest(get("E.play_level"))
    snap.daily_living_level = lowest(get("J.daily_living_level"))
    bands = [a.value for a in _known(get("D.word_count_band"))]
    snap.word_count_band = min(bands, key=lambda b: WORD_BANDS.get(b, 0)) if bands else None
    for code in CONCERN:
        if get(code):
            snap.facts[code] = most_concerning(code, get(code))
    snap.responds_to_name = snap.facts.get("D.responds_to_name")
    for code, attr in UNIONS.items():
        merged: list[str] = []
        for a in get(code):
            for v in a.value if isinstance(a.value, list) else []:
                if v not in merged:
                    merged.append(v)
        setattr(snap, attr, merged)
    if not get("M.materials"):
        snap.materials = list(default_materials)
    snap.main_language = latest(get("A.main_language"))
    snap.wake_time = latest(get("B.wake_time"))
    snap.bed_time = latest(get("B.bed_time"))
    if snap.wake_time and snap.bed_time:
        wake, bed = parse_hhmm(snap.wake_time), parse_hhmm(snap.bed_time)
        snap.sleep_hours = round(((wake - bed) % 1440) / 60, 2)
    weekday = [a.value for a in _known(get("C.screen_minutes_weekday"))]
    weekend = [a.value for a in _known(get("C.screen_minutes_weekend"))]
    snap.screen_min_weekday = max(weekday) if weekday else None
    snap.screen_min_weekend = max(weekend) if weekend else None
    avoid_rank = {"avoids_mild": 1, "avoids_strong": 2}
    for sense in SENSES:
        values = [a.value for a in _known(get(sense))]
        tag = sense.split(".", 1)[1]
        worst_avoid = max((avoid_rank.get(v, 0) for v in values), default=0)
        if worst_avoid:
            snap.sensory_avoids.append({"tag": tag, "strength": "strong" if worst_avoid == 2 else "mild"})
        elif "seeks" in values:
            snap.sensory_seeks.append(tag)
    return snap
