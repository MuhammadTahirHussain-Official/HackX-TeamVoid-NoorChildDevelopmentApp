"""Check-ins, private wellbeing, daily logs, referral and safety events (§8.6, §8.7)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, SmallInteger, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nour.core.db import Base
from nour.core.ids import new_id
from nour.modules.identity.models import _in

TIERS = ("URGENT", "PROMPT", "ROUTINE")
EVENT_STATUSES = (
    "new", "seen", "acknowledged", "booked", "seen_professional", "dismissed_with_reason", "superseded",
)  # fmt: skip
OPEN_STATUSES = ("new", "seen", "acknowledged")
CHECKIN_KINDS = ("milestones", "weekly", "three_q")


class ChildOwned:
    """Deleted with the child; every row also names its household for access checks."""

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    child_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("children.id", ondelete="CASCADE"), index=True)
    household_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Checkin(ChildOwned, Base):
    __tablename__ = "checkins"
    __table_args__ = (
        UniqueConstraint("household_id", "client_event_id"),
        CheckConstraint(_in("kind", CHECKIN_KINDS), name="kind"),
    )

    kind: Mapped[str] = mapped_column(String(12))
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("household_members.id", ondelete="SET NULL")
    )
    answers: Mapped[dict[str, Any]] = mapped_column(JSONB)  # never contains the stress answer
    facts: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    client_event_id: Mapped[uuid.UUID]
    submitted_at: Mapped[datetime]


class Wellbeing(Base):
    """Private to its author (D-06); only the level 0–2 is ever used elsewhere."""

    __tablename__ = "adult_wellbeing"
    __table_args__ = (UniqueConstraint("member_id", "week_start"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("household_members.id", ondelete="CASCADE"))
    household_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"))
    week_start: Mapped[date] = mapped_column(Date)
    stress: Mapped[int] = mapped_column(SmallInteger)


class DailyLog(ChildOwned, Base):
    __tablename__ = "daily_logs"
    __table_args__ = (UniqueConstraint("child_id", "log_date", "logged_by"),)

    log_date: Mapped[date] = mapped_column(Date)
    logged_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("household_members.id", ondelete="CASCADE"))
    screen_minutes: Mapped[int | None] = mapped_column(SmallInteger)
    sleep_quality: Mapped[str | None] = mapped_column(String(8))
    meltdowns: Mapped[str | None] = mapped_column(String(4))
    child_unwell: Mapped[bool] = mapped_column(default=False)


class ScreenEstimate(Base):
    __tablename__ = "screen_week_estimates"

    child_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("children.id", ondelete="CASCADE"), primary_key=True
    )
    week_start: Mapped[date] = mapped_column(Date, primary_key=True)
    minutes_per_day: Mapped[int] = mapped_column(SmallInteger)


class ReferralEvent(ChildOwned, Base):
    """Created only by the deterministic rules engine. Guardians only."""

    __tablename__ = "referral_events"
    __table_args__ = (
        CheckConstraint(_in("tier", TIERS), name="tier"),
        CheckConstraint(_in("status", EVENT_STATUSES), name="status"),
        Index(
            "uq_referral_events_open",
            "child_id",
            "rule_code",
            unique=True,
            postgresql_where="status IN ('new', 'seen', 'acknowledged')",
        ),
    )

    rule_code: Mapped[str] = mapped_column(String(12))
    rules_version: Mapped[str] = mapped_column(String(16))
    tier: Mapped[str] = mapped_column(String(8))
    card_key: Mapped[str] = mapped_column(String(24))
    source_type: Mapped[str] = mapped_column(String(16))
    facts: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(24), default="new")
    dismiss_reason: Mapped[str | None] = mapped_column(String(200))
    emergency_tick: Mapped[bool] = mapped_column(default=False)
    reminders_sent: Mapped[int] = mapped_column(SmallInteger, default=0)
    next_reminder_at: Mapped[datetime | None]
    status_changed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("household_members.id", ondelete="SET NULL")
    )
    status_changed_at: Mapped[datetime | None]


class SafetyEvent(Base):
    """A text rule matched. No text is copied; visible to its author only."""

    __tablename__ = "safety_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    household_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("households.id", ondelete="CASCADE"), index=True
    )
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("household_members.id", ondelete="CASCADE"))
    rule_code: Mapped[str] = mapped_column(String(12))
    protocol: Mapped[str] = mapped_column(String(16))
    source_type: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
