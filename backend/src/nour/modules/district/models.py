"""Monthly district reports: rounded group totals only. No column here can point to a family."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import CheckConstraint, Date, String, Text, UniqueConstraint, Uuid, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from nour.core.db import Base
from nour.core.ids import new_id


class DistrictReport(Base):
    __tablename__ = "district_reports"
    __table_args__ = (
        UniqueConstraint("city_code", "month"),
        CheckConstraint("status IN ('draft', 'approved', 'rejected')", name="status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    city_code: Mapped[str] = mapped_column(String(8))
    month: Mapped[date] = mapped_column(Date)  # first day
    status: Mapped[str] = mapped_column(String(10), default="draft")
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB)  # fixed once made: two versions could be compared
    summary: Mapped[str | None] = mapped_column(Text)  # written by a model; empty = the page words it itself
    steps: Mapped[list[str]] = mapped_column(ARRAY(String(32)), default=list)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    reviewed_at: Mapped[datetime | None]
    note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
