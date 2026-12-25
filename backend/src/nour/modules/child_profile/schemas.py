"""Child profile API models. Inputs forbid unknown fields; there is no photo/file field anywhere (FR-CHD-02)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from nour.modules.child_profile.models import (
    AVATARS,
    BORN_EARLY,
    DEVICES,
    DIAGNOSIS,
    MEAL_ANCHORS,
    PREF_REASONS,
    SEXES,
    TIMELINE_TYPES,
    TRIGGER_CONTEXTS,
)

Avatar = Literal[AVATARS]  # type: ignore[valid-type]
Sex = Literal[SEXES]  # type: ignore[valid-type]
BornEarly = Literal[BORN_EARLY]  # type: ignore[valid-type]
Diagnosis = Literal[DIAGNOSIS]  # type: ignore[valid-type]
TimelineType = Literal[TIMELINE_TYPES]  # type: ignore[valid-type]
MealAnchor = Literal[MEAL_ANCHORS]  # type: ignore[valid-type]
Reason = Literal[PREF_REASONS]  # type: ignore[valid-type]
Context = Literal[TRIGGER_CONTEXTS]  # type: ignore[valid-type]
Device = Literal[DEVICES]  # type: ignore[valid-type]
HHMM = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$|^24:00$")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChildIn(_In):
    nickname: str = Field(min_length=1, max_length=30)
    birth_year: int = Field(ge=2000, le=2100)
    birth_month: int = Field(ge=1, le=12)
    sex: Sex = "prefer_not"
    avatar_code: Avatar = "avatar-01"
    home_languages: list[str] = Field(default_factory=list, max_length=9)
    born_early: BornEarly = "unknown"
    diagnosis_status: Diagnosis = "prefer_not"
    diagnosis_detail: str | None = Field(default=None, max_length=300)
    in_therapy: bool = False
    therapy_types: list[str] = Field(default_factory=list, max_length=8)


class ChildPatch(_In):
    nickname: str | None = Field(default=None, min_length=1, max_length=30)
    birth_year: int | None = Field(default=None, ge=2000, le=2100)
    birth_month: int | None = Field(default=None, ge=1, le=12)
    sex: Sex | None = None
    avatar_code: Avatar | None = None
    home_languages: list[str] | None = Field(default=None, max_length=9)
    born_early: BornEarly | None = None
    diagnosis_status: Diagnosis | None = None
    diagnosis_detail: str | None = Field(default=None, max_length=300)
    in_therapy: bool | None = None
    therapy_types: list[str] | None = Field(default=None, max_length=8)


class ChildOut(BaseModel):
    id: uuid.UUID
    household_id: uuid.UUID
    nickname: str
    birth_year: int
    birth_month: int
    age_months: int
    age_band: str
    sex: str
    avatar_code: str
    status: str
    under_24_starter: bool
    intake_submitted: bool
    age_out_on: str
    row_version: int
    # guardians only (None for caregivers)
    home_languages: list[str] | None = None
    born_early: str | None = None
    diagnosis_status: str | None = None
    diagnosis_detail: str | None = None
    in_therapy: bool | None = None
    therapy_types: list[str] | None = None
    review_status: str = "sample_unapproved"


class AnswersIn(_In):
    answers: dict[str, Any] = Field(max_length=40)


class AnswersOut(BaseModel):
    section: str
    answers: dict[str, Any]
    updated: list[str] = []


class SectionProgress(BaseModel):
    section: str
    total: int
    answered_by_me: int
    answered_by_anyone: int


class MissingField(BaseModel):
    field: str
    section: str


class IntakeStatusOut(BaseModel):
    questionnaire_version: int
    sections: list[SectionProgress]
    missing: list[MissingField]
    essential_complete: bool
    submitted: bool


class ProfileOut(BaseModel):
    child: ChildOut
    snapshot: dict[str, Any] | None
    missing: list[MissingField]
    essential_complete: bool
    routine_ready: bool
    can_build_plan: bool
    fired_rules: list[str] = []


class TimelineBlockIn(_In):
    day_scope: Literal["weekday", "weekend", "dow"] = "weekday"
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    start: str = HHMM
    end: str = HHMM
    block_type: TimelineType
    meal_anchor: MealAnchor | None = None
    who_usually_present: list[uuid.UUID] = Field(default_factory=list, max_length=8)


class TimelineIn(_In):
    blocks: list[TimelineBlockIn] = Field(max_length=80)
    weekend_same_as_weekday: bool = False


class TimelineBlockOut(BaseModel):
    id: uuid.UUID
    day_scope: str
    day_of_week: int | None
    start: str
    end: str
    block_type: str
    meal_anchor: str | None
    who_usually_present: list[uuid.UUID]


class TimelineOut(BaseModel):
    row_version: int
    blocks: list[TimelineBlockOut]


class TimePrefIn(_In):
    kind: Literal["best", "worst"]
    dow_mask: int = Field(default=127, ge=1, le=127)
    start: str = HHMM
    end: str = HHMM
    reason: Reason = "other"
    derived: bool = False
    confirmed: bool = True


class TimePrefsIn(_In):
    items: list[TimePrefIn] = Field(max_length=20)


class TimePrefOut(BaseModel):
    id: uuid.UUID
    kind: str
    dow_mask: int
    start: str
    end: str
    reason: str
    derived: bool
    confirmed: bool


class ScreenTriggerIn(_In):
    dow_mask: int = Field(default=127, ge=1, le=127)
    start: str = HHMM
    end: str = HHMM
    context: Context
    who_gives_member_id: uuid.UUID | None = None
    child_self: bool = False
    device: Device = "mixed"


class ScreenTriggersIn(_In):
    items: list[ScreenTriggerIn] = Field(max_length=20)


class ScreenTriggerOut(BaseModel):
    id: uuid.UUID
    dow_mask: int
    start: str
    end: str
    context: str
    who_gives_member_id: uuid.UUID | None
    child_self: bool
    device: str


class SuggestionIn(_In):
    question_code: str = Field(max_length=48)
    proposed_answer: Any
    note: str | None = Field(default=None, max_length=300)


class SuggestionOut(BaseModel):
    id: uuid.UUID
    question_code: str
    proposed_answer: Any
    note: str | None
    status: str
    suggested_by_member_id: uuid.UUID
    created_at: datetime


class DecisionIn(_In):
    decision: Literal["approve", "reject"]


class HistoryItem(BaseModel):
    member_id: uuid.UUID
    value: Any
    answered_at: datetime
    superseded_at: datetime | None
