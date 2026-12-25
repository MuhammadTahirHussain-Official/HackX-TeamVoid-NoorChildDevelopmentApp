"""Push and email delivery with quiet hours, a daily cap and retries (M15, §8.13). The inbox always has everything.

A push carries no content at all: the phone shows one fixed sentence and opens the app, so neither the push service
nor somebody looking at the lock screen learns anything.
"""

from __future__ import annotations

import base64
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
import jwt
import structlog
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nour.config import Settings
from nour.core.email import Email, EmailSender
from nour.modules.child_profile.models import Child
from nour.modules.household.models import Household, Member
from nour.modules.identity.models import User
from nour.modules.notifications.models import Notification, Preference, PushSubscription
from nour.modules.notifications.service import notify
from nour.modules.planner.models import Attempt, Plan, PlanSlot

log = structlog.get_logger()
ZONE = ZoneInfo("Asia/Karachi")
MAX_ATTEMPTS = 5
STALE = timedelta(hours=24)
# D-23: the first two are never dropped. The team asked for the activity reminders, so they are not counted either.
NO_CAP = frozenset({"referral_reminder", "safety_urgent", "activity_soon", "activity_due", "partner_check"})
SOON = timedelta(minutes=30)  # how long before an activity the first reminder comes
REMIND_EVERY = timedelta(minutes=10)
TELL_PARTNER = 30  # minutes without any answer; after that the reminders stop
GIVE_UP = 60
MAIL = {
    "en": ("Noor has an update for you", "Please open Noor to see it."),
    "ur": ("نور میں آپ کے لیے ایک اطلاع ہے", "دیکھنے کے لیے نور کھولیں۔"),
    "ur-Latn": ("Noor mein aap ke liye ek ittila hai", "Dekhne ke liye Noor kholein."),
}


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


@dataclass(frozen=True)
class Vapid:
    public: str
    key: ec.EllipticCurvePrivateKey


@lru_cache(maxsize=2)
def _vapid(private: str | None, local: bool) -> Vapid | None:
    if private:
        raw = base64.urlsafe_b64decode(private + "=" * (-len(private) % 4))
        key = ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())
    elif local:  # without keys a development server makes its own; subscriptions end when it restarts
        key = ec.generate_private_key(ec.SECP256R1())
    else:
        return None
    return Vapid(b64url(key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)), key)


def vapid(settings: Settings) -> Vapid | None:
    key = settings.vapid_private_key
    return _vapid(key.get_secret_value() if key else None, settings.is_dev)


async def send_push(
    endpoint: str, v: Vapid, subject: str, transport: httpx.AsyncBaseTransport | None = None
) -> int:
    url = urlsplit(endpoint)
    claims = {"aud": f"{url.scheme}://{url.netloc}", "exp": int(time.time()) + 3600, "sub": subject}
    token = jwt.encode(claims, v.key, algorithm="ES256")
    async with httpx.AsyncClient(timeout=10, transport=transport, follow_redirects=False) as c:
        r = await c.post(
            endpoint, headers={"Authorization": f"vapid t={token}, k={v.public}", "TTL": "43200"}
        )
        return r.status_code


def is_quiet(p: Preference, local: datetime) -> bool:
    now = local.strftime("%H:%M")
    if p.quiet_start <= p.quiet_end:
        return p.quiet_start <= now < p.quiet_end
    return now >= p.quiet_start or now < p.quiet_end


async def preference(session: AsyncSession, user_id: object) -> Preference:
    return await session.get(Preference, user_id) or Preference.defaults(user_id)


async def dispatch(
    session: AsyncSession, settings: Settings, now: datetime, email: EmailSender,
    push: Callable[[str, Vapid, str], Awaitable[int]] = send_push,
) -> int:  # fmt: skip
    """Every minute: hand waiting notifications to the channels this person has switched on."""
    v = vapid(settings)
    local = now.astimezone(ZONE)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    sent = 0
    rows = await session.scalars(
        select(Notification)
        .where(Notification.status == "pending", func.coalesce(Notification.scheduled_for, now) <= now)
        .order_by(Notification.created_at).limit(200).with_for_update(skip_locked=True)
    )  # fmt: skip
    for n in list(rows):
        user = await session.get(User, n.user_id)
        p = await preference(session, n.user_id)
        if user is None or n.created_at < now - STALE or not (p.push or p.email):
            n.status = "inbox_only"
            continue
        if is_quiet(p, local):
            continue  # stays waiting until the quiet hours are over
        if n.type == "activity_soon" and now - n.created_at >= SOON:
            n.status = "inbox_only"  # the activity has started; the reminder for that comes by itself
            continue
        today = await session.scalar(
            select(func.count()).where(Notification.user_id == n.user_id, Notification.sent_at >= midnight,
                                       Notification.type.not_in(NO_CAP))
        )  # fmt: skip
        if (today or 0) >= p.daily_cap and n.type not in NO_CAP:
            n.status = "inbox_only"
            continue
        ok = True
        if p.push and v is not None:
            for sub in list(
                await session.scalars(select(PushSubscription).where(PushSubscription.user_id == n.user_id))
            ):
                try:
                    code = await push(sub.endpoint, v, settings.vapid_subject)
                except httpx.HTTPError:
                    code = 0
                if code in (404, 410):
                    await session.delete(sub)
                elif not 200 <= code < 300:
                    ok = False
        repeated = n.type == "activity_due" and n.payload["params"].get("count", 1) > 1
        if p.email and not repeated and user.email and user.email_verified_at is not None:
            subject, body = MAIL.get(user.preferred_locale, MAIL["en"])
            try:
                await email.send(
                    Email(user.email, subject, f"{body}\n{settings.app_base_url}", "notification")
                )
            except Exception as e:
                log.warning("notification.email_failed", error=type(e).__name__)
                ok = False
        n.attempts += 1
        if ok:
            n.status, n.sent_at = "sent", now
            sent += 1
        elif n.attempts >= MAX_ATTEMPTS:
            n.status = "failed"
        else:
            n.scheduled_for = now + timedelta(minutes=2**n.attempts)
    await session.commit()
    return sent


async def _once(
    session: AsyncSession,
    member: Member,
    kind: str,
    link: str,
    key: str,
    params: dict[str, Any] | None = None,
) -> None:
    if member.user_id is None or await session.scalar(
        select(Notification.id).where(Notification.dedupe_key == key)
    ):
        return
    notify(session, member.user_id, kind, link=link, params=params).dedupe_key = key


def due_key(slot: PlanSlot, member_id: object) -> str:
    """One reminder per adult and start time: moving the activity to later starts again."""
    return f"due:{slot.id}:{slot.start}:{member_id}"


async def _remind(session: AsyncSession, now: datetime, plan: Plan, members: dict[uuid.UUID, Member]) -> None:
    """From the start time: the same reminder every ten minutes until the adult acts (starts, says "not now", changes the
    plan or tells how it went); only reading it is no answer. After half an hour the other parent gets one kind note. No reason and no routine detail is shared (D-07)."""
    local = now.astimezone(ZONE)
    slots = await session.scalars(
        select(PlanSlot).where(PlanSlot.plan_id == plan.id, PlanSlot.date == local.date(), PlanSlot.status == "planned",
                               PlanSlot.slot_kind != "routine_moment", PlanSlot.start <= local.strftime("%H:%M"))
    )  # fmt: skip
    for s in slots:
        late = local.hour * 60 + local.minute - int(s.start[:2]) * 60 - int(s.start[3:])
        if late >= GIVE_UP:
            continue
        for m in [members[i] for i in s.member_ids if i in members and members[i].user_id]:
            p = await preference(session, m.user_id)
            key = due_key(s, m.id)
            row = await session.scalar(select(Notification).where(Notification.dedupe_key == key))
            if not p.activity_reminders or (row and row.read_at):
                continue
            if late < TELL_PARTNER:
                if is_quiet(p, local):
                    continue
                if row is None:
                    row = notify(session, m.user_id, "activity_due", link="/today", params={"count": 1})  # type: ignore[arg-type]
                    row.dedupe_key, row.created_at = key, now
                elif now - row.created_at >= REMIND_EVERY - timedelta(seconds=30):
                    count = row.payload["params"].get("count", 1) + 1
                    row.payload = row.payload | {"params": {"count": count}}
                    row.status, row.attempts, row.scheduled_for, row.created_at = "pending", 0, None, now
            elif row is not None and m.is_guardian:
                for other in members.values():
                    if other.is_guardian and other.user_id and other.id not in s.member_ids:
                        q = await preference(session, other.user_id)
                        if q.activity_reminders and not is_quiet(q, local):
                            await _once(session, other, "partner_check", "/today", f"partner:{key}")


async def plan_nudges(session: AsyncSession, now: datetime) -> None:
    """Every few minutes: a reminder before an activity, a gentle word after 3 quiet days, a check-in after 7 (D-23)."""
    local = now.astimezone(ZONE)
    today, clock = local.date(), local.strftime("%H:%M")
    ahead = local + SOON
    soon = ahead.strftime("%H:%M") if ahead.date() == today else "23:59"
    rows = await session.execute(
        select(Plan, Child)
        .join(Child, Child.id == Plan.child_id).join(Household, Household.id == Child.household_id)
        .where(Plan.status == "active", Child.status == "active", Household.status == "active",
               Plan.week_start <= today, Plan.week_start > today - timedelta(days=7))
    )  # fmt: skip
    for plan, child in rows.all():
        members = {
            m.id: m
            for m in await session.scalars(
                select(Member).where(Member.household_id == child.household_id, Member.status == "active")
            )
        }
        if plan.paused_at is None:
            slots = await session.scalars(
                select(PlanSlot).where(PlanSlot.plan_id == plan.id, PlanSlot.date == today, PlanSlot.status == "planned",
                                       PlanSlot.start > clock, PlanSlot.start <= soon)
            )  # fmt: skip
            for s in slots:
                for mid in s.member_ids:
                    if (
                        mid in members
                        and (await preference(session, members[mid].user_id)).activity_reminders
                    ):
                        key = f"soon:{s.id}:{s.start}:{mid}"  # moving the activity gives a new reminder
                        await _once(session, members[mid], "activity_soon", "/today", key, {"time": s.start})
            await _remind(session, now, plan, members)
        if local.hour < 10 or local.hour > 20:
            continue
        last = await session.scalar(select(func.max(Attempt.date)).where(Attempt.child_id == child.id))
        since = max(last or plan.week_start, plan.accepted_at.date() if plan.accepted_at else plan.week_start)
        since = last if last and last > since else since
        days = (today - since).days
        kind = "nudge_7" if days >= 7 else "nudge_3" if days >= 3 else None
        for m in members.values():
            if kind and m.is_guardian and (await preference(session, m.user_id)).nudges:
                link = "/checkin?kind=weekly" if kind == "nudge_7" else "/today"
                await _once(session, m, kind, link, f"{kind}:{child.id}:{since}:{m.id}")
    await session.commit()
