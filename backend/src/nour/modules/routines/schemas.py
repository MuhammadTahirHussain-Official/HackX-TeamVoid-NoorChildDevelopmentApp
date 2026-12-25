"""Routine API models (§9.2 M4). Others only ever receive free/busy projections (D-07)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from nour.modules.routines.models import (
    ACTIVITY_TYPES,
    EMPLOYMENT,
    ENERGY,
    EXCEPTION_KINDS,
    PLAN_MODES,
    WINDOW_KINDS,
)

Kind = Literal[WINDOW_KINDS]  # type: ignore[valid-type]
Employment = Literal[EMPLOYMENT]  # type: ignore[valid-type]
Energy = Literal[ENERGY]  # type: ignore[valid-type]
ActivityType = Literal[ACTIVITY_TYPES]  # type: ignore[valid-type]
ExceptionKind = Literal[EXCEPTION_KINDS]  # type: ignore[valid-type]
PlanMode = Literal[PLAN_MODES]  # type: ignore[valid-type]
HHMM = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$|^24:00$")
HHMM_DAY = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BlockIn(_In):
    day_scope: Literal["weekday", "weekend", "dow"] = "weekday"
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    start: str = HHMM
    end: str = HHMM
    kind: Kind
    can_include_child: bool = False
    energy: Energy | None = None


class RoutineProfileIn(_In):
    employment: Employment = "none"
    wake_time: str = HHMM_DAY
    sleep_time: str = HHMM_DAY
    weekend_wake_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    weekend_sleep_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    realistic_child_minutes_per_day: int = Field(default=20, ge=0, le=240)
    leisure_screen_min_per_day: int | None = Field(default=None, ge=0, le=1440)
    preferred_activity_types: list[ActivityType] = Field(default_factory=list, max_length=4)
    max_sessions_per_day_override: int | None = Field(default=None, ge=0, le=6)


class RoutineIn(_In):
    profile: RoutineProfileIn
    blocks: list[BlockIn] = Field(max_length=120)


class BlockOut(BaseModel):
    day_scope: str
    day_of_week: int | None
    start: str
    end: str
    kind: str
    can_include_child: bool
    energy: str | None


class RoutineOut(BaseModel):
    member_id: uuid.UUID
    exists: bool
    source: str | None = None
    needs_confirmation: bool = False
    row_version: int = 0
    profile: RoutineProfileIn | None = None
    blocks: list[BlockOut] = []
    overrides: dict[str, list[BlockOut]] = {}


class WeekOverrideIn(_In):
    blocks: list[BlockIn] = Field(max_length=120)


class Segment(BaseModel):
    start: str
    end: str
    available: bool
    joint_possible: bool = False
    kind: str | None = None  # only on the caller's own rows


class MemberDay(BaseModel):
    member_id: uuid.UUID
    display_name: str
    date: date
    own: bool
    estimated: bool
    segments: list[Segment]


class FreeBusyOut(BaseModel):
    days: list[MemberDay]


class ExceptionIn(_In):
    date_from: date
    date_to: date
    kind: ExceptionKind
    member_id: uuid.UUID | None = None
    availability_factor: float = Field(default=0.0, ge=0, le=1)
    plan_mode: PlanMode = "normal"


class ExceptionOut(BaseModel):
    id: uuid.UUID
    date_from: date
    date_to: date
    kind: str
    member_id: uuid.UUID | None
    availability_factor: float
    plan_mode: str
    created_at: datetime
