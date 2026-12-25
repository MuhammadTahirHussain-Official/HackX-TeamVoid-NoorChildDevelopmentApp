"""Inbox, preferences and push subscriptions (§9.2 M15). Everybody only ever sees their own."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import any_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from nour.core.auth import ActorDep
from nour.core.deps import ClockDep, SessionDep, SettingsDep
from nour.modules.household.models import Member
from nour.modules.notifications.delivery import REMIND_EVERY, due_key, preference, vapid
from nour.modules.notifications.models import Notification, Preference, PushSubscription
from nour.modules.planner.models import PlanSlot

router = APIRouter(prefix="/api/v1/me", tags=["notifications"])
TIME = r"^([01]\d|2[0-3]):[0-5]\d$"
# Only the push services of real browsers: the address comes from the client, so it must not reach anything else.
PUSH_HOSTS = r"^https://([a-z0-9-]+\.)*(googleapis\.com|mozilla\.com|windows\.com|apple\.com)/\S{1,900}$"


class PreferenceIO(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    push: bool
    email: bool
    activity_reminders: bool
    nudges: bool
    quiet_start: str = Field(pattern=TIME)
    quiet_end: str = Field(pattern=TIME)
    daily_cap: int = Field(ge=1, le=8)


class ReadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID | None = None
    slot_id: uuid.UUID | None = None


class SubscriptionIn(BaseModel):
    endpoint: str = Field(pattern=PUSH_HOSTS, max_length=1000)


@router.get("/notifications")
async def inbox(actor: ActorDep, s: SessionDep) -> dict[str, Any]:
    rows = await s.scalars(
        select(Notification).where(Notification.user_id == actor.id).order_by(Notification.created_at.desc()).limit(50)
    )  # fmt: skip
    unread = await s.scalar(
        select(func.count()).where(Notification.user_id == actor.id, Notification.read_at.is_(None))
    )
    return {
        "unread": unread or 0,
        "items": [
            {
                "id": str(n.id), "type": n.type, "urgent": n.urgent, "link": n.payload.get("link"),
                "created_at": n.created_at.isoformat(), "read": n.read_at is not None,
                "time": n.payload.get("params", {}).get("time"),
            }
            for n in rows
        ],
    }  # fmt: skip


@router.post("/notifications/read", status_code=204)
async def mark_read(actor: ActorDep, s: SessionDep, clock: ClockDep, body: ReadIn | None = None) -> None:
    """Everything, one notification, or "I have started this activity", which also stops reminders still to come."""
    body = body or ReadIn()
    unread = update(Notification).where(Notification.user_id == actor.id, Notification.read_at.is_(None))
    if body.slot_id:
        found = await s.execute(
            select(PlanSlot, Member.id)
            .join(Member, Member.id == any_(PlanSlot.member_ids))
            .where(PlanSlot.id == body.slot_id, Member.user_id == actor.id, Member.status == "active")
        )
        for slot, member_id in found.all():
            stmt = insert(Notification).values(
                id=uuid.uuid4(), user_id=actor.id, type="activity_due", channel="in_app", status="inbox_only",
                payload={"message_key": "notify.activity_due", "link": "/today", "params": {}},
                dedupe_key=due_key(slot, member_id), read_at=clock.now(), created_at=clock.now(),
            )  # fmt: skip
            await s.execute(
                stmt.on_conflict_do_update(index_elements=["dedupe_key"], set_={"read_at": clock.now()})
            )
    else:
        if body.id:
            unread = unread.where(Notification.id == body.id)
        else:  # looking at the list is no answer to a play time that is waiting now
            unread = unread.where(
                or_(
                    Notification.type != "activity_due", Notification.created_at <= clock.now() - REMIND_EVERY
                )
            )
        await s.execute(unread.values(read_at=clock.now()))
    await s.commit()


@router.get("/notification-preferences")
async def get_preferences(actor: ActorDep, s: SessionDep, settings: SettingsDep) -> dict[str, Any]:
    v = vapid(settings)
    p = PreferenceIO.model_validate(await preference(s, actor.id))
    return p.model_dump() | {"push_key": v.public if v else None}


@router.put("/notification-preferences")
async def put_preferences(body: PreferenceIO, actor: ActorDep, s: SessionDep) -> PreferenceIO:
    await s.merge(Preference(user_id=actor.id, **body.model_dump()))
    await s.commit()
    return body


@router.post("/push-subscriptions", status_code=204)
async def subscribe(body: SubscriptionIn, actor: ActorDep, s: SessionDep) -> None:
    """A phone belongs to whoever signed in last."""
    stmt = insert(PushSubscription).values(id=uuid.uuid4(), user_id=actor.id, endpoint=body.endpoint)
    await s.execute(stmt.on_conflict_do_update(index_elements=["endpoint"], set_={"user_id": actor.id}))
    await s.commit()


@router.delete("/push-subscriptions", status_code=204)
async def unsubscribe(actor: ActorDep, s: SessionDep) -> None:
    await s.execute(delete(PushSubscription).where(PushSubscription.user_id == actor.id))
    await s.commit()
