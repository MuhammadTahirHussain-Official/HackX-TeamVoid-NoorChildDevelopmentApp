"""Operational settings staff can change while the app runs (FR-ADM-02/03).

Clinical values (planner rules, red flags, cards) are not here on purpose: they change only through a reviewed commit.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Identity, String, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from nour.core.db import Base


class ConfigChange(Base):
    """Append-only history; the newest row of a key is its value."""

    __tablename__ = "app_config_history"

    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    key: Mapped[str] = mapped_column(String(48), index=True)
    value: Mapped[Any] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(String(200))
    changed_by: Mapped[str] = mapped_column(String(60))
    changed_at: Mapped[datetime] = mapped_column(server_default=func.now())


@dataclass(frozen=True)
class Key:
    default: bool | int
    low: int = 0
    high: int = 1

    def valid(self, value: object) -> bool:
        if type(value) is not type(self.default):
            return False
        return isinstance(value, bool) or (isinstance(value, int) and self.low <= value <= self.high)


KEYS: dict[str, Key] = {
    "assistant.enabled": Key(True),
    "assistant.per_adult_day": Key(15, 1, 40),
    "assistant.per_household_day": Key(45, 1, 120),
    "ai.daily_call_cap": Key(1000, 10, 20000),
}


async def current(session: AsyncSession) -> dict[str, bool | int]:
    newest = select(func.max(ConfigChange.id)).group_by(ConfigChange.key)
    rows = await session.scalars(select(ConfigChange).where(ConfigChange.id.in_(newest)))
    stored = {r.key: r.value for r in rows}
    return {
        k: stored[k] if k in stored and spec.valid(stored[k]) else spec.default for k, spec in KEYS.items()
    }
