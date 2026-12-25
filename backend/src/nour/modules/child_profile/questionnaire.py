"""Intake questionnaire content (`content/questionnaires/intake_v<N>.yaml`) and answer validation (FR-CHD-01..05)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from nour.modules.routines.grid import GridError, parse_hhmm

LOCALES = ("en", "ur", "ur-Latn")
TYPES = frozenset({"single", "multi", "number", "time", "level", "text"})
UNKNOWN = "unknown"


class QuestionnaireError(ValueError):
    pass


class AnswerError(ValueError):
    def __init__(self, question: str, code: str) -> None:
        super().__init__(f"{question}: {code}")
        self.question = question
        self.code = code


@dataclass(frozen=True)
class Question:
    code: str
    section: str
    type: str
    required: bool
    essential: bool
    fact: bool
    private: bool
    options: tuple[Any, ...]
    minimum: int | None
    maximum: int | None
    default: tuple[str, ...] | None

    @property
    def is_text(self) -> bool:
        return self.type == "text"


@dataclass(frozen=True)
class Questionnaire:
    code: str
    version: int
    review_status: str
    sections: tuple[str, ...]
    questions: dict[str, Question]
    raw: dict[str, Any] = field(repr=False, compare=False)

    def in_section(self, section: str) -> list[Question]:
        return [q for q in self.questions.values() if q.section == section]

    @property
    def required(self) -> list[Question]:
        return [q for q in self.questions.values() if q.required]

    @property
    def facts(self) -> list[Question]:
        return [q for q in self.questions.values() if q.fact]


def _check_locales(node: dict[str, Any], where: str) -> None:
    for loc in LOCALES:
        if not str(node.get(loc, "")).strip():
            raise QuestionnaireError(f"{where}: missing {loc}")


def parse(data: dict[str, Any]) -> Questionnaire:
    option_sets: dict[str, list[dict[str, Any]]] = data.get("option_sets", {})
    for name, opts in option_sets.items():
        for o in opts:
            _check_locales(o, f"option_set {name}.{o.get('value')}")
    questions: dict[str, Question] = {}
    sections: list[str] = []
    for sec in data["sections"]:
        sid = sec["id"]
        _check_locales(sec, f"section {sid}")
        sections.append(sid)
        for q in sec["questions"]:
            code = q["code"]
            if not re.fullmatch(rf"{sid}\.[a-z0-9_]+", code):
                raise QuestionnaireError(f"{code}: code must start with section {sid}")
            if code in questions:
                raise QuestionnaireError(f"duplicate question {code}")
            if q["type"] not in TYPES:
                raise QuestionnaireError(f"{code}: unknown type {q['type']}")
            _check_locales(q, code)
            opts = q.get("options") or option_sets.get(q.get("option_set", ""), [])
            if q["type"] in ("single", "multi", "level") and not opts:
                raise QuestionnaireError(f"{code}: no options")
            for o in opts:
                _check_locales(o, f"{code}.{o.get('value')}")
            questions[code] = Question(
                code=code,
                section=sid,
                type=q["type"],
                required=bool(q.get("required")),
                essential=bool(q.get("essential")),
                fact=bool(q.get("fact")),
                private=bool(q.get("private")),
                options=tuple(o["value"] for o in opts),
                minimum=q.get("min"),
                maximum=q.get("max"),
                default=tuple(q["default"]) if q.get("default") else None,
            )
    if data.get("review_status") != "sample_unapproved" and data.get("review_status") != "approved":
        raise QuestionnaireError("review_status must be set")
    return Questionnaire(
        code=data["code"],
        version=int(data["version"]),
        review_status=data["review_status"],
        sections=tuple(sections),
        questions=questions,
        raw=data,
    )


@lru_cache(maxsize=4)
def load(root: Path, version: int = 1) -> Questionnaire:
    path = root / "questionnaires" / f"intake_v{version}.yaml"
    with path.open(encoding="utf-8") as fh:
        return parse(yaml.safe_load(fh))


def validate_answer(q: Question, value: Any) -> Any:
    """Return the normalised value or raise AnswerError. Required questions never accept "unknown"."""
    if value == UNKNOWN and q.type != "multi" and q.type != "text":
        if q.required:
            raise AnswerError(q.code, "required")
        return UNKNOWN
    if q.type == "single":
        if value not in q.options:
            raise AnswerError(q.code, "invalid_option")
        return value
    if q.type == "level":
        if isinstance(value, bool) or not isinstance(value, int) or value not in q.options:
            raise AnswerError(q.code, "invalid_option")
        return value
    if q.type == "multi":
        if not isinstance(value, list) or len(set(map(str, value))) != len(value):
            raise AnswerError(q.code, "invalid_list")
        if any(v not in q.options for v in value):
            raise AnswerError(q.code, "invalid_option")
        if q.required and not value:
            raise AnswerError(q.code, "required")
        return value
    if q.type == "number":
        if isinstance(value, bool) or not isinstance(value, int):
            raise AnswerError(q.code, "invalid_number")
        if (q.minimum is not None and value < q.minimum) or (q.maximum is not None and value > q.maximum):
            raise AnswerError(q.code, "out_of_range")
        return value
    if q.type == "time":
        if not isinstance(value, str):
            raise AnswerError(q.code, "invalid_time")
        try:
            minutes = parse_hhmm(value)
        except GridError as exc:
            raise AnswerError(q.code, "invalid_time") from exc
        if minutes >= 1440:
            raise AnswerError(q.code, "invalid_time")
        return value
    # text
    if not isinstance(value, str) or len(value) > (q.maximum or 500):
        raise AnswerError(q.code, "invalid_text")
    return value.strip()
