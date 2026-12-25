"""What Noor remembers about a child. Only codes from fixed lists, never words that somebody wrote or said."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from nour.core.db import Base
from nour.modules.safety.models import ChildOwned

# What parents would like help with (the same list as in the first questions) -> the area a plan practises more.
NEEDS = {
    "talking": "COM", "playing_with_others": "PLY", "behaviour": "REG", "sleep": "REG", "eating": "DLS",
    "toilet": "DLS", "independence": "DLS", "screen_time": "PLY",
}  # fmt: skip
LIKES = (
    "vehicles", "animals", "music", "water", "blocks", "books", "balls", "drawing", "spinning_things",
    "numbers_letters", "dolls_figures", "outdoors",
)  # fmt: skip
TIMES = {"morning": ("06:00", "12:00"), "afternoon": ("12:00", "17:00"), "evening": ("17:00", "21:00")}
KINDS = ("need", "likes", "time")


class ChildNote(ChildOwned, Base):
    """In use at once, nobody is asked. `owner_id` is set when a note comes from one adult's private chat: only that
    adult can see it (D-06). A `removed` one stays as a mark, so that the next month does not bring it back."""

    __tablename__ = "child_notes"
    __table_args__ = (
        CheckConstraint("kind IN ('need', 'likes', 'time')", name="kind"),
        CheckConstraint("status IN ('active', 'removed')", name="status"),
        Index(
            "uq_child_notes_value",
            "child_id",
            "kind",
            "value",
            "owner_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )

    kind: Mapped[str] = mapped_column(String(8))
    value: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(10), default="active")
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("household_members.id", ondelete="CASCADE"), index=True
    )


async def in_use(
    session: AsyncSession, child_id: uuid.UUID, viewer: uuid.UUID | None = None
) -> dict[str, list[str]]:
    """What plans use, newest first. With a `viewer`: without the notes from another adult's chats."""
    query = select(ChildNote).where(ChildNote.child_id == child_id, ChildNote.status == "active")
    if viewer:
        query = query.where(or_(ChildNote.owner_id.is_(None), ChildNote.owner_id == viewer))
    out: dict[str, list[str]] = {k: [] for k in KINDS}
    for n in await session.scalars(query.order_by(ChildNote.created_at.desc(), ChildNote.id)):
        if n.value not in out[n.kind]:
            out[n.kind].append(n.value)
    return out


def shape_input(raw: dict[str, Any], notes: dict[str, list[str]]) -> None:
    """The notes steer the plan: the loved thing first, the good time added, the main need practised more."""
    child, rules = raw["child"], raw["rules"]
    child["interests"] = list(dict.fromkeys([*notes["likes"], *child["interests"]]))
    child["best_windows"] = [
        *child["best_windows"],
        *({"dow_mask": 127, "start": TIMES[t][0], "end": TIMES[t][1]} for t in notes["time"]),
    ]
    focus = {NEEDS[n]: 2 for n in notes["need"]}
    rules["phases"] = [p | {"boost": p["boost"] | focus} for p in rules["phases"]]
