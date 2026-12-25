"""Plans, slots, suggestions, proposals, session attempts and learning stats (§8.9, §8.10)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    Index,
    LargeBinary,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nour.core.db import Base
from nour.modules.identity.models import _in
from nour.modules.safety.models import ChildOwned

PLAN_STATUSES = ("proposed", "active", "superseded", "archived")
SLOT_STATUSES = ("planned", "done", "partly_done", "skipped", "replaced")
RESPONSES = ("engaged", "partly_engaged", "not_engaged", "did_not_happen")


class PlanRun(ChildOwned, Base):
    __tablename__ = "plan_generation_runs"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed')", name="status"),
        Index(
            "uq_plan_generation_runs_open",
            "child_id",
            unique=True,
            postgresql_where="status IN ('queued', 'running')",
        ),
    )

    week_start: Mapped[date] = mapped_column(Date)
    trigger: Mapped[str] = mapped_column(String(24))
    requested_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(12), default="queued")
    result_status: Mapped[str | None] = mapped_column(String(20))
    input_hash: Mapped[str | None] = mapped_column(String(64))
    diagnostics: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    plan_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    error_code: Mapped[str | None] = mapped_column(String(40))
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class Plan(ChildOwned, Base):
    __tablename__ = "plans"
    __table_args__ = (
        CheckConstraint(_in("status", PLAN_STATUSES), name="status"),
        Index(
            "uq_plans_one_live",
            "child_id",
            "week_start",
            "status",
            unique=True,
            postgresql_where="status IN ('proposed', 'active')",
        ),
    )

    week_start: Mapped[date] = mapped_column(Date)
    starts_on: Mapped[date] = mapped_column(Date)  # first day this version of the week covers
    programme_week: Mapped[int] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(String(12), default="proposed")
    mode: Mapped[str] = mapped_column(String(8), default="normal")  # normal / light
    ruleset_version: Mapped[str] = mapped_column(String(16))
    time_short: Mapped[bool] = mapped_column(default=False)
    minutes_by_member: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    paused_at: Mapped[datetime | None]
    pause_reason: Mapped[str | None] = mapped_column(String(16))
    resume_on: Mapped[date | None] = mapped_column(Date)
    accepted_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    accepted_at: Mapped[datetime | None]
    carried_forward_from: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    row_version: Mapped[int] = mapped_column(default=1)


class PlanSlot(ChildOwned, Base):
    __tablename__ = "plan_slots"
    __table_args__ = (
        CheckConstraint(_in("status", SLOT_STATUSES), name="status"),
        Index("ix_plan_slots_day", "child_id", "date"),
    )

    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"), index=True)
    date: Mapped[date] = mapped_column(Date)
    start: Mapped[str] = mapped_column(String(5))
    minutes: Mapped[int] = mapped_column(SmallInteger)
    reserved_ticks: Mapped[int] = mapped_column(SmallInteger)
    slot_kind: Mapped[str] = mapped_column(String(24))
    domain: Mapped[str] = mapped_column(String(3))
    anchor_type: Mapped[str | None] = mapped_column(String(20))
    activity_id: Mapped[str] = mapped_column(
        String(60)
    )  # activity slug, or strategy slug for routine moments
    level: Mapped[int] = mapped_column(SmallInteger, default=1)
    member_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid))
    alternatives: Mapped[list[str]] = mapped_column(ARRAY(String(60)), default=list)
    reasons: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(String(12), default="planned")
    skip_reason: Mapped[str | None] = mapped_column(String(24))
    source: Mapped[str] = mapped_column(String(16), default="planner")
    row_version: Mapped[int] = mapped_column(default=1)


class TimeSuggestion(ChildOwned, Base):
    """Make-time ideas; visible only to the adult they are about (D-07)."""

    __tablename__ = "shortfall_suggestions"

    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("household_members.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(12))
    dow_mask: Mapped[int] = mapped_column(SmallInteger)
    start: Mapped[str] = mapped_column(String(5))
    end: Mapped[str] = mapped_column(String(5))
    gain_sessions: Mapped[int] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(String(10), default="open")
    decided_at: Mapped[datetime | None]


class Proposal(ChildOwned, Base):
    """Every automatic change is a proposal that an adult accepts or declines (D-19)."""

    __tablename__ = "plan_adaptation_proposals"

    rule_code: Mapped[str] = mapped_column(String(16))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    member_id: Mapped[uuid.UUID | None] = mapped_column(  # set = only this adult sees and decides it
        ForeignKey("household_members.id", ondelete="CASCADE")
    )
    status: Mapped[str] = mapped_column(String(10), default="proposed")
    expires_at: Mapped[datetime]
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None]


class MonthReview(ChildOwned, Base):
    """The question after every four weeks: continue, and with how many activities a day?"""

    __tablename__ = "month_reviews"
    __table_args__ = (
        UniqueConstraint("child_id", "number"),
        CheckConstraint("status IN ('open', 'continued', 'paused')", name="status"),
    )

    number: Mapped[int] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(String(10), default="open")
    planned: Mapped[int] = mapped_column(SmallInteger)
    done: Mapped[int] = mapped_column(SmallInteger)
    target_before: Mapped[int] = mapped_column(SmallInteger)
    target: Mapped[int] = mapped_column(SmallInteger)  # activities a day the new plan aims for
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None]
    analysed_at: Mapped[datetime | None]


class Attempt(ChildOwned, Base):
    __tablename__ = "session_attempts"
    __table_args__ = (
        UniqueConstraint("household_id", "client_event_id"),
        CheckConstraint(_in("response", RESPONSES), name="response"),
        Index("ix_session_attempts_day", "child_id", "date"),
    )

    client_event_id: Mapped[uuid.UUID]
    slot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("plan_slots.id", ondelete="SET NULL"))
    activity_id: Mapped[str] = mapped_column(String(60))
    domain: Mapped[str] = mapped_column(String(3))
    level: Mapped[int] = mapped_column(SmallInteger)
    minutes: Mapped[int] = mapped_column(SmallInteger)
    date: Mapped[date] = mapped_column(Date)
    led_by: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid))
    logged_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    response: Mapped[str] = mapped_column(String(16))
    ease: Mapped[int | None] = mapped_column(SmallInteger)
    success: Mapped[bool] = mapped_column(default=False)
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(24)), default=list)
    context: Mapped[list[str]] = mapped_column(ARRAY(String(24)), default=list)
    skip_reason: Mapped[str | None] = mapped_column(String(24))
    enc_note: Mapped[bytes | None] = mapped_column(LargeBinary)
    occurred_at: Mapped[datetime]


class ActivityStat(Base):
    __tablename__ = "child_activity_stats"

    child_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("children.id", ondelete="CASCADE"), primary_key=True
    )
    activity_id: Mapped[str] = mapped_column(String(60), primary_key=True)
    alpha: Mapped[float] = mapped_column(Float, default=3.0)
    beta: Mapped[float] = mapped_column(Float, default=2.0)
    introduced_on: Mapped[date] = mapped_column(Date)  # week in which it was new (novelty budget)
    last_used_on: Mapped[date | None] = mapped_column(Date)
    cooldown_until: Mapped[date | None] = mapped_column(Date)


class ChildLevel(Base):
    """The accepted level per skill ladder (changed only by an accepted proposal)."""

    __tablename__ = "child_levels"

    child_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("children.id", ondelete="CASCADE"), primary_key=True
    )
    ladder: Mapped[str] = mapped_column(String(24), primary_key=True)
    level: Mapped[int] = mapped_column(SmallInteger)


class ContentSwitch(Base):
    """Kill switch: a row here hides one content item everywhere at once (FR-CNT)."""

    __tablename__ = "content_switches"

    slug: Mapped[str] = mapped_column(String(60), primary_key=True)
    reason: Mapped[str] = mapped_column(String(200))
    disabled_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
