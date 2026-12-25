"""Registers module callbacks on household life-cycle hooks (purge, export, due work). Called once at startup."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from nour.core.clock import Clock
from nour.modules.assistant.service import purge_private_chats
from nour.modules.child_profile.models import (
    Child,
    ProfileAnswer,
    ProfileSnapshot,
    ScreenTrigger,
    TimelineBlock,
    TimePreference,
)
from nour.modules.child_profile.service import process_age
from nour.modules.household import hooks
from nour.modules.household.models import Household, Member
from nour.modules.memory.models import ChildNote
from nour.modules.planner.models import Attempt, Proposal, TimeSuggestion
from nour.modules.routines.grid import fmt
from nour.modules.routines.models import AvailabilityWindow, CalendarException, RoutineProfile
from nour.modules.safety.models import SafetyEvent, Wellbeing

PRIVATE_QUESTIONS = ("C.parent_phone_use",)
_registered = False


async def purge_child(session: AsyncSession, household_id: uuid.UUID, child_id: uuid.UUID | None) -> None:
    stmt = delete(Child).where(Child.household_id == household_id)
    if child_id is not None:
        stmt = stmt.where(Child.id == child_id)
    await session.execute(
        stmt
    )  # ON DELETE CASCADE removes answers, snapshots, timeline, triggers, suggestions


async def purge_private(session: AsyncSession, household_id: uuid.UUID, user_id: uuid.UUID) -> None:
    member_ids = list(
        await session.scalars(
            select(Member.id).where(Member.household_id == household_id, Member.user_id == user_id)
        )
    )
    if not member_ids:
        return
    await session.execute(delete(AvailabilityWindow).where(AvailabilityWindow.member_id.in_(member_ids)))
    await session.execute(delete(RoutineProfile).where(RoutineProfile.member_id.in_(member_ids)))
    await session.execute(delete(CalendarException).where(CalendarException.member_id.in_(member_ids)))
    await session.execute(
        delete(ProfileAnswer).where(
            ProfileAnswer.member_id.in_(member_ids), ProfileAnswer.question_code.in_(PRIVATE_QUESTIONS)
        )
    )


async def purge_private_care(session: AsyncSession, household_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Wellbeing answers, safety events and ideas that only this adult could see."""
    mine = select(Member.id).where(Member.household_id == household_id, Member.user_id == user_id)
    for model in (Wellbeing, SafetyEvent, TimeSuggestion, Proposal):
        await session.execute(delete(model).where(model.member_id.in_(mine)))
    await session.execute(delete(ChildNote).where(ChildNote.owner_id.in_(mine)))


async def on_withdrawn(
    session: AsyncSession, household_id: uuid.UUID, user_id: uuid.UUID, consent_type: str
) -> None:
    """What the notices promise: no helper, no chats; and what was learned from the chats goes too."""
    if consent_type in ("ai_assistant", "chat_insights"):
        mine = select(Member.id).where(Member.household_id == household_id, Member.user_id == user_id)
        await session.execute(delete(ChildNote).where(ChildNote.owner_id.in_(mine)))
    if consent_type == "ai_assistant":
        await purge_private_chats(session, household_id, user_id)


async def export_care(
    session: AsyncSession, household_id: uuid.UUID, user_id: uuid.UUID, is_guardian: bool
) -> tuple[str, Any]:
    """Own wellbeing answers, plus the practice log for guardians."""
    mine = select(Member.id).where(Member.household_id == household_id, Member.user_id == user_id)
    stress = await session.scalars(select(Wellbeing).where(Wellbeing.member_id.in_(mine)))
    tries: Iterable[Attempt] = (
        await session.scalars(
            select(Attempt).where(Attempt.household_id == household_id).order_by(Attempt.date)
        )
        if is_guardian
        else []
    )
    return "practice", {
        "my_wellbeing": [{"week_start": w.week_start.isoformat(), "stress": w.stress} for w in stress],
        "sessions": [
            {
                "date": a.date.isoformat(),
                "activity": a.activity_id,
                "response": a.response,
                "minutes": a.minutes,
            }
            for a in tries
        ],
    }


async def export_child(
    session: AsyncSession, household_id: uuid.UUID, user_id: uuid.UUID, is_guardian: bool
) -> tuple[str, Any]:
    member_id = await session.scalar(
        select(Member.id).where(Member.household_id == household_id, Member.user_id == user_id)
    )
    children = list(await session.scalars(select(Child).where(Child.household_id == household_id)))
    out: list[dict[str, Any]] = []
    for c in children:
        item: dict[str, Any] = {
            "nickname": c.nickname,
            "birth_year": c.birth_year,
            "birth_month": c.birth_month,
        }
        if is_guardian:
            snap = await session.scalar(
                select(ProfileSnapshot).where(ProfileSnapshot.child_id == c.id, ProfileSnapshot.is_current)
            )
            answers = await session.scalars(
                select(ProfileAnswer).where(
                    ProfileAnswer.child_id == c.id, ProfileAnswer.superseded_at.is_(None)
                )
            )
            item.update(
                {
                    "status": c.status,
                    "diagnosis_status": c.diagnosis_status,
                    "home_languages": list(c.home_languages),
                    "noor_remembers": [
                        {"kind": n.kind, "value": n.value, "removed": n.status == "removed"}
                        for n in await session.scalars(
                            select(ChildNote).where(
                                ChildNote.child_id == c.id,
                                or_(ChildNote.owner_id.is_(None), ChildNote.owner_id == member_id),
                            )
                        )
                    ],
                    "my_answers": {
                        a.question_code: a.answer.get("v") for a in answers if a.member_id == member_id
                    },
                    "snapshot": {
                        "communication_level": snap.communication_level,
                        "interest_tags": snap.interest_tags,
                        "facts": snap.facts,
                    }
                    if snap
                    else None,
                    "timeline": [
                        {
                            "scope": b.day_scope,
                            "dow": b.day_of_week,
                            "start": fmt(b.start_min),
                            "end": fmt(b.end_min),
                            "type": b.block_type,
                        }
                        for b in await session.scalars(
                            select(TimelineBlock).where(TimelineBlock.child_id == c.id)
                        )
                    ],
                    "time_preferences": [
                        {"kind": p.kind, "start": fmt(p.start_min), "end": fmt(p.end_min), "reason": p.reason}
                        for p in await session.scalars(
                            select(TimePreference).where(TimePreference.child_id == c.id)
                        )
                    ],
                    "screen_triggers": [
                        {
                            "start": t.start_min and fmt(t.start_min),
                            "end": fmt(t.end_min),
                            "context": t.context,
                        }
                        for t in await session.scalars(
                            select(ScreenTrigger).where(ScreenTrigger.child_id == c.id)
                        )
                    ],
                }
            )
        out.append(item)
    return "children", out


async def export_routine(
    session: AsyncSession, household_id: uuid.UUID, user_id: uuid.UUID, is_guardian: bool
) -> tuple[str, Any]:
    del is_guardian
    member_id = await session.scalar(
        select(Member.id).where(Member.household_id == household_id, Member.user_id == user_id)
    )
    prof = await session.get(RoutineProfile, member_id) if member_id else None
    if prof is None:
        return "my_routine", None
    windows = await session.scalars(
        select(AvailabilityWindow).where(AvailabilityWindow.member_id == member_id)
    )
    return "my_routine", {
        "employment": prof.employment,
        "wake_time": prof.wake_time.isoformat(),
        "sleep_time": prof.sleep_time.isoformat(),
        "blocks": [
            {
                "scope": w.day_scope,
                "dow": w.day_of_week,
                "start": fmt(w.start_min),
                "end": fmt(w.end_min),
                "kind": w.kind,
                "date": w.effective_from.isoformat() if w.effective_from else None,
            }
            for w in windows
        ],
    }


async def due_age(session: AsyncSession, household_id: uuid.UUID, clock: Clock) -> bool:
    household = await session.get(Household, household_id)
    if household is None or household.status == "deleted":
        return False
    return await process_age(session, household, clock.now())


def register() -> None:
    global _registered
    if _registered:
        return
    hooks.child_purge.append(purge_child)
    hooks.private_purge.extend([purge_private, purge_private_care, purge_private_chats])
    hooks.export_sections.extend([export_child, export_routine, export_care])
    hooks.consent_withdrawn.append(on_withdrawn)
    hooks.due.append(due_age)
    _registered = True
