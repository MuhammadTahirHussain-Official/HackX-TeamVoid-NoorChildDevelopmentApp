"""Child profile (M3, §8.4). Birth month + year only (D-02); no photos, no full name, no exact DOB (FR-CHD-02)."""

from __future__ import annotations

import uuid
from datetime import datetime, time

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    Time,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nour.core.db import Base
from nour.core.ids import new_id
from nour.modules.identity.models import _in

SEXES = ("girl", "boy", "prefer_not")
BORN_EARLY = ("no", "lt4", "w4_8", "gt8", "unknown")
DIAGNOSIS = (
    "none",
    "concern_no_assessment",
    "under_assessment",
    "diagnosed_asd",
    "diagnosed_other",
    "prefer_not",
)
CHILD_STATUSES = ("active", "aged_out", "archived", "deleted")
AVATARS = tuple(f"avatar-{i:02d}" for i in range(1, 13))
TIMELINE_TYPES = (
    "nap",
    "meal",
    "bath",
    "dressing",
    "toileting",
    "screen",
    "independent_play",
    "play_with_adult",
    "outdoor",
    "daycare_school",
    "madrassa",
    "therapy",
    "travel",
    "errands",
    "visiting",
    "other",
)
AWAY_TYPES = frozenset({"daycare_school", "madrassa", "therapy", "visiting"})
MEAL_ANCHORS = ("breakfast", "lunch", "dinner", "snack")
DAY_SCOPES = ("weekday", "weekend", "dow")
PREF_KINDS = ("best", "worst")
PREF_REASONS = ("alert_happy", "hungry", "tired", "after_school", "other")
TRIGGER_CONTEXTS = (
    "meal",
    "cooking",
    "parent_rest",
    "travel",
    "bedtime",
    "visitors",
    "calming",
    "background_tv",
    "other",
)
DEVICES = ("tv", "phone", "tablet", "mixed")


class Child(Base):
    __tablename__ = "children"
    __table_args__ = (
        CheckConstraint("char_length(nickname) BETWEEN 1 AND 30", name="nickname_len"),
        CheckConstraint("birth_month BETWEEN 1 AND 12", name="birth_month"),
        CheckConstraint("birth_year BETWEEN 2000 AND 2100", name="birth_year"),
        CheckConstraint(_in("sex", SEXES), name="sex"),
        CheckConstraint(_in("born_early", BORN_EARLY), name="born_early"),
        CheckConstraint(_in("diagnosis_status", DIAGNOSIS), name="diagnosis_status"),
        CheckConstraint(_in("status", CHILD_STATUSES), name="status"),
        CheckConstraint(_in("avatar_code", AVATARS), name="avatar_code"),
        Index("ix_children_household", "household_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    household_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"))
    nickname: Mapped[str] = mapped_column(String(30))
    birth_year: Mapped[int] = mapped_column(SmallInteger)
    birth_month: Mapped[int] = mapped_column(SmallInteger)
    sex: Mapped[str] = mapped_column(String(12), default="prefer_not")
    born_early: Mapped[str] = mapped_column(String(8), default="unknown")
    home_languages: Mapped[list[str]] = mapped_column(ARRAY(String(16)), default=list)
    diagnosis_status: Mapped[str] = mapped_column(String(24), default="prefer_not")
    enc_diagnosis_detail: Mapped[bytes | None] = mapped_column(LargeBinary)
    in_therapy: Mapped[bool] = mapped_column(Boolean, default=False)
    therapy_types: Mapped[list[str]] = mapped_column(ARRAY(String(24)), default=list)
    avatar_code: Mapped[str] = mapped_column(String(12), default="avatar-01")
    status: Mapped[str] = mapped_column(String(12), default="active")
    is_fictional: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    under_24_starter: Mapped[bool] = mapped_column(Boolean, default=False)
    intake_submitted_at: Mapped[datetime | None]
    age_out_notified_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    row_version: Mapped[int] = mapped_column(Integer, default=1)


class ProfileAnswer(Base):
    """One informant's answer; history kept by superseding (FR-CHD-10)."""

    __tablename__ = "profile_answers"
    __table_args__ = (
        Index(
            "uq_profile_answer_current",
            "child_id",
            "question_code",
            "member_id",
            unique=True,
            postgresql_where=text("superseded_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    child_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("children.id", ondelete="CASCADE"), index=True)
    household_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"))
    question_code: Mapped[str] = mapped_column(String(48))
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("household_members.id", ondelete="CASCADE"))
    answer: Mapped[dict[str, object]] = mapped_column(JSONB)
    enc_text: Mapped[bytes | None] = mapped_column(LargeBinary)
    answered_at: Mapped[datetime]
    superseded_at: Mapped[datetime | None]


class ProfileSnapshot(Base):
    __tablename__ = "child_profile_snapshots"
    __table_args__ = (
        Index("uq_snapshot_current", "child_id", unique=True, postgresql_where=text("is_current")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    child_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("children.id", ondelete="CASCADE"), index=True)
    questionnaire_version: Mapped[int] = mapped_column(SmallInteger)
    communication_level: Mapped[int | None] = mapped_column(SmallInteger)
    word_count_band: Mapped[str | None] = mapped_column(String(12))
    play_level: Mapped[int | None] = mapped_column(SmallInteger)
    daily_living_level: Mapped[int | None] = mapped_column(SmallInteger)
    responds_to_name: Mapped[str | None] = mapped_column(String(12))
    interest_tags: Mapped[list[str]] = mapped_column(ARRAY(String(32)), default=list)
    sensory_seeks: Mapped[list[str]] = mapped_column(ARRAY(String(16)), default=list)
    sensory_avoids: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list)
    calming_strategies: Mapped[list[str]] = mapped_column(ARRAY(String(32)), default=list)
    triggers: Mapped[list[str]] = mapped_column(ARRAY(String(32)), default=list)
    materials: Mapped[list[str]] = mapped_column(ARRAY(String(32)), default=list)
    home_languages: Mapped[list[str]] = mapped_column(ARRAY(String(16)), default=list)
    main_language: Mapped[str | None] = mapped_column(String(16))
    sleep_hours: Mapped[float | None]
    wake_time: Mapped[time | None] = mapped_column(Time)
    bed_time: Mapped[time | None] = mapped_column(Time)
    screen_min_weekday: Mapped[int | None] = mapped_column(Integer)
    screen_min_weekend: Mapped[int | None] = mapped_column(Integer)
    facts: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    informant_conflicts: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    computed_at: Mapped[datetime]


class EditSuggestion(Base):
    __tablename__ = "profile_edit_suggestions"
    __table_args__ = (CheckConstraint(_in("status", ("pending", "approved", "rejected")), name="status"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    child_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("children.id", ondelete="CASCADE"), index=True)
    suggested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("household_members.id", ondelete="CASCADE"))
    question_code: Mapped[str] = mapped_column(String(48))
    proposed_answer: Mapped[dict[str, object]] = mapped_column(JSONB)
    note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="pending")
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("household_members.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None]
    created_at: Mapped[datetime]


class TimelineBlock(Base):
    __tablename__ = "child_timeline_blocks"
    __table_args__ = (
        CheckConstraint(_in("block_type", TIMELINE_TYPES), name="block_type"),
        CheckConstraint(_in("day_scope", DAY_SCOPES), name="day_scope"),
        CheckConstraint("end_min > start_min AND start_min >= 0 AND end_min <= 1440", name="range"),
        CheckConstraint("start_min % 15 = 0 AND end_min % 15 = 0", name="grid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    child_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("children.id", ondelete="CASCADE"), index=True)
    day_scope: Mapped[str] = mapped_column(String(8))
    day_of_week: Mapped[int | None] = mapped_column(SmallInteger)
    start_min: Mapped[int] = mapped_column(SmallInteger)
    end_min: Mapped[int] = mapped_column(SmallInteger)
    block_type: Mapped[str] = mapped_column(String(20))
    meal_anchor: Mapped[str | None] = mapped_column(String(10))
    who_usually_present: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid()), default=list)
    source: Mapped[str] = mapped_column(String(12), default="self")


class TimePreference(Base):
    __tablename__ = "child_time_preferences"
    __table_args__ = (
        CheckConstraint(_in("kind", PREF_KINDS), name="kind"),
        CheckConstraint(_in("reason", PREF_REASONS), name="reason"),
        CheckConstraint("end_min > start_min", name="range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    child_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("children.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(6))
    dow_mask: Mapped[int] = mapped_column(SmallInteger, default=127)
    start_min: Mapped[int] = mapped_column(SmallInteger)
    end_min: Mapped[int] = mapped_column(SmallInteger)
    reason: Mapped[str] = mapped_column(String(14), default="other")
    derived: Mapped[bool] = mapped_column(Boolean, default=False)
    confirmed_at: Mapped[datetime | None]


class ScreenTrigger(Base):
    __tablename__ = "screen_triggers"
    __table_args__ = (
        CheckConstraint(_in("context", TRIGGER_CONTEXTS), name="context"),
        CheckConstraint(_in("device", DEVICES), name="device"),
        CheckConstraint("end_min > start_min", name="range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    child_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("children.id", ondelete="CASCADE"), index=True)
    dow_mask: Mapped[int] = mapped_column(SmallInteger, default=127)
    start_min: Mapped[int] = mapped_column(SmallInteger)
    end_min: Mapped[int] = mapped_column(SmallInteger)
    context: Mapped[str] = mapped_column(String(14))
    who_gives_member_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("household_members.id", ondelete="SET NULL")
    )
    child_self: Mapped[bool] = mapped_column(Boolean, default=False)
    device: Mapped[str] = mapped_column(String(8), default="mixed")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
