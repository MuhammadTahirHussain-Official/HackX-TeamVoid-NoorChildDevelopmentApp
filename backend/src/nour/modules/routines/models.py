"""Adults' routines and availability (M4, §8.5). Block detail is private to its owner (D-07)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, SmallInteger, String, Time
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from nour.core.db import Base
from nour.core.ids import new_id
from nour.modules.identity.models import _in

EMPLOYMENT = ("fulltime", "parttime", "home", "shift", "student", "retired", "none")
WINDOW_KINDS = (
    "work",
    "commute",
    "chores",
    "cooking",
    "errands",
    "prayer",
    "personal_care",
    "care_for_others",
    "leisure_screen",
    "rest",
    "free",
    "flexible",
    "already_with_child",
)
CHILD_CAN_JOIN = frozenset({"chores", "cooking", "commute", "errands"})
ENERGY = ("low", "medium", "high")
ROUTINE_SOURCES = ("self", "template", "estimated_by_other", "accepted_suggestion")
ACTIVITY_TYPES = ("outdoor", "songs_stories", "building_toys", "helping_chores")
EXCEPTION_KINDS = (
    "ramadan",
    "eid",
    "travel",
    "illness_child",
    "illness_adult",
    "guests",
    "exams",
    "wedding",
    "other",
)
PLAN_MODES = ("normal", "light", "holiday", "occasion")


class RoutineProfile(Base):
    __tablename__ = "member_routine_profiles"
    __table_args__ = (
        CheckConstraint(_in("employment", EMPLOYMENT), name="employment"),
        CheckConstraint(_in("source", ROUTINE_SOURCES), name="source"),
        CheckConstraint("realistic_child_minutes_per_day BETWEEN 0 AND 240", name="minutes"),
    )

    member_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("household_members.id", ondelete="CASCADE"), primary_key=True
    )
    household_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("households.id", ondelete="CASCADE"), index=True
    )
    employment: Mapped[str] = mapped_column(String(10), default="none")
    wake_time: Mapped[time] = mapped_column(Time)
    sleep_time: Mapped[time] = mapped_column(Time)
    weekend_wake_time: Mapped[time | None] = mapped_column(Time)
    weekend_sleep_time: Mapped[time | None] = mapped_column(Time)
    realistic_child_minutes_per_day: Mapped[int] = mapped_column(SmallInteger, default=20)
    leisure_screen_min_per_day: Mapped[int | None] = mapped_column(SmallInteger)
    prefers_domains: Mapped[list[str]] = mapped_column(ARRAY(String(8)), default=list)
    preferred_activity_types: Mapped[list[str]] = mapped_column(ARRAY(String(16)), default=list)
    max_sessions_per_day_override: Mapped[int | None] = mapped_column(SmallInteger)
    source: Mapped[str] = mapped_column(String(20), default="self")
    estimated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("household_members.id", ondelete="SET NULL")
    )
    confirmed_by_member_at: Mapped[datetime | None]
    updated_at: Mapped[datetime]
    row_version: Mapped[int] = mapped_column(Integer, default=1)


class AvailabilityWindow(Base):
    """One block on the 15-minute grid; cross-midnight blocks are stored as two rows.

    Template rows have no `effective_from`; "this week is different" rows carry the dates they cover.
    """

    __tablename__ = "availability_windows"
    __table_args__ = (
        CheckConstraint(_in("kind", WINDOW_KINDS), name="kind"),
        CheckConstraint("day_scope IN ('weekday', 'weekend', 'dow')", name="day_scope"),
        CheckConstraint("end_min > start_min AND start_min >= 0 AND end_min <= 1440", name="range"),
        CheckConstraint("start_min % 15 = 0 AND end_min % 15 = 0", name="grid"),
        Index("ix_availability_member", "member_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("household_members.id", ondelete="CASCADE"))
    household_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"))
    day_scope: Mapped[str] = mapped_column(String(8))
    day_of_week: Mapped[int | None] = mapped_column(SmallInteger)
    start_min: Mapped[int] = mapped_column(SmallInteger)
    end_min: Mapped[int] = mapped_column(SmallInteger)
    kind: Mapped[str] = mapped_column(String(20))
    can_include_child: Mapped[bool] = mapped_column(Boolean, default=False)
    energy: Mapped[str | None] = mapped_column(String(6))
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(20), default="self")


class CalendarException(Base):
    __tablename__ = "calendar_exceptions"
    __table_args__ = (
        CheckConstraint(_in("kind", EXCEPTION_KINDS), name="kind"),
        CheckConstraint(_in("plan_mode", PLAN_MODES), name="plan_mode"),
        CheckConstraint("date_to >= date_from", name="range"),
        CheckConstraint("availability_factor BETWEEN 0 AND 1", name="factor"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    household_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("households.id", ondelete="CASCADE"), index=True
    )
    member_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("household_members.id", ondelete="CASCADE")
    )
    date_from: Mapped[date] = mapped_column(Date)
    date_to: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(14))
    availability_factor: Mapped[float] = mapped_column(default=0.0)
    plan_mode: Mapped[str] = mapped_column(String(10), default="normal")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime]
