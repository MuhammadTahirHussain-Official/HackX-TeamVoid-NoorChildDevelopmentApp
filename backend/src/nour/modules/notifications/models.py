"""Notifications, their channels and preferences (M15)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, SmallInteger, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nour.core.db import Base
from nour.core.ids import new_id


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint("channel IN ('push', 'email', 'in_app')", name="channel"),
        Index("ix_notifications_user", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(48))
    channel: Mapped[str] = mapped_column(String(8), default="in_app")
    urgent: Mapped[bool] = mapped_column(default=False)
    # Generic text keys + deep link only: no nickname, no condition, no reasons (§8.13, T7).
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    scheduled_for: Mapped[datetime | None]
    sent_at: Mapped[datetime | None]
    read_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(String(12), default="pending")
    dedupe_key: Mapped[str | None] = mapped_column(String(120), unique=True)
    attempts: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Preference(Base):
    __tablename__ = "notification_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    push: Mapped[bool]
    email: Mapped[bool]
    activity_reminders: Mapped[bool]
    nudges: Mapped[bool]
    quiet_start: Mapped[str] = mapped_column(String(5))
    quiet_end: Mapped[str] = mapped_column(String(5))
    daily_cap: Mapped[int] = mapped_column(SmallInteger)

    @classmethod
    def defaults(cls, user_id: object) -> Preference:
        return cls(
            user_id=user_id, push=True, email=False, activity_reminders=True, nudges=True, quiet_start="22:00",
            quiet_end="07:00", daily_cap=4,
        )  # fmt: skip


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    endpoint: Mapped[str] = mapped_column(String(1000), unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
