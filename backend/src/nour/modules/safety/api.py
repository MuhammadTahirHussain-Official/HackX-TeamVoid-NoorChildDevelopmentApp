"""Check-in, referral and support routes (§9.2 M5, M6)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nour.config import Settings
from nour.core import audit
from nour.core.auth import ActorDep
from nour.core.clock import Clock
from nour.core.deps import ClockDep, LimiterDep, SessionDep, SettingsDep
from nour.core.policy import Action
from nour.core.ratelimit import RateLimiter
from nour.modules.child_profile.models import Child
from nour.modules.child_profile.service import ChildService
from nour.modules.household.service import problem
from nour.modules.identity.models import User
from nour.modules.safety import service as sv
from nour.modules.safety.models import Checkin, DailyLog, ReferralEvent, ScreenEstimate, Wellbeing

router = APIRouter(prefix="/api/v1", tags=["safety"])
NO_STORE = {"Cache-Control": "private, no-store"}
Ynu = Literal["yes", "no", "not_sure"]
Locale = Literal["en", "ur", "ur-Latn"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CheckinIn(_In):
    kind: Literal["milestones", "weekly"]
    client_event_id: uuid.UUID
    answers: dict[str, str] = Field(max_length=40)


class ThreeQIn(_In):
    topic: Literal["regression", "name", "hearing", "gestures"]
    client_event_id: uuid.UUID
    stopped: Ynu
    since: Literal["under_2_weeks", "weeks_2_8", "over_2_months"]
    when: Literal["only_ill_tired", "most_times", "not_sure"]


class StatusIn(_In):
    status: Literal["seen", "acknowledged", "booked", "seen_professional", "dismissed_with_reason"]
    reason: str | None = Field(default=None, max_length=200)
    emergency_tick: bool = False

    @model_validator(mode="after")
    def reason_needed(self) -> StatusIn:
        if self.status == "dismissed_with_reason" and not (self.reason or "").strip():
            raise ValueError("a reason is needed")
        return self


class DailyLogIn(_In):
    log_date: date
    screen_minutes: Literal[0, 15, 30, 60, 90, 120, 180] | None = None
    sleep_quality: Literal["good", "ok", "poor"] | None = None
    meltdowns: Literal["0", "1", "2-3", "4+"] | None = None
    child_unwell: bool = False


class SafetyApi:
    def __init__(
        self, session: SessionDep, settings: SettingsDep, clock: ClockDep, limiter: LimiterDep
    ) -> None:
        self.s: AsyncSession = session
        self.settings: Settings = settings
        self.clock: Clock = clock
        self.limiter: RateLimiter = limiter
        self.children = ChildService(session, settings, clock, limiter)
        self.lib = sv.content(settings)

    def today(self) -> date:
        return self.clock.now().date()

    def event_cards(self, rows: list[ReferralEvent], child: Child, user: User) -> list[dict[str, Any]]:
        return [sv.event_out(self.lib, e, child, user.preferred_locale, self.today()) for e in rows]

    async def due(self, cid: uuid.UUID, user: User) -> dict[str, Any]:
        ctx, child = await self.children.child_ctx(cid, user, Action.CHILD_WRITE)
        now = self.clock.now()
        last: dict[str, datetime] = {}
        rows = await self.s.scalars(
            select(Checkin).where(Checkin.child_id == child.id).order_by(Checkin.submitted_at)
        )
        for r in rows:
            if r.kind != "weekly" or r.submitted_by == ctx.member.id:
                last[r.kind] = r.submitted_at
        today = self.children.today(ctx.household)
        monday = today - timedelta(days=today.weekday())
        months = self.children.child_out(ctx, child).age_months
        weekly = last.get("weekly")
        stones = last.get("milestones")
        return {
            "items": sv.milestone_items(self.lib, months),
            "concerns": self.lib.checkins["concerns"],
            "weekly": self.lib.checkins["weekly"],
            "confirm_first": self.lib.checkins["confirm_first"],
            "confirm": self.lib.checkins["confirm"],
            "attribution": self.lib.checkins["attribution"],
            "milestones_due": stones is None or now - stones >= timedelta(weeks=4),
            # opens Friday 18:00 (IL-04); answering earlier in the weekend counts for this week
            "weekly_due": today.weekday() >= 4
            and (weekly is None or weekly.date() < monday + timedelta(days=4)),
            "sample": True,
        }

    async def submit(self, cid: uuid.UUID, user: User, data: CheckinIn) -> dict[str, Any]:
        ctx, child = await self.children.child_ctx(cid, user, Action.CHILD_WRITE)
        months = self.children.child_out(ctx, child).age_months
        answers = dict(data.answers)
        facts: dict[str, Any] = {}
        out: dict[str, Any] = {"cards": [], "ask_three": False, "skills_now": [], "practise_next": []}
        today = self.children.today(ctx.household)
        monday = today - timedelta(days=today.weekday())
        items = sv.milestone_items(self.lib, months)
        if data.kind == "milestones":
            allowed = {i["code"]: ("yes", "not_yet", "not_sure") for i in items}
            allowed |= {c: ("yes", "no", "not_sure") for c in sv.CONCERNS}
        else:
            allowed = {q["code"]: tuple(q["options"]) for q in self.lib.checkins["weekly"]}
        if not answers or any(k not in allowed or v not in allowed[k] for k, v in answers.items()):
            raise problem(422, "bad_answer", "One of the answers is not valid")
        known = await self.s.scalar(
            select(Checkin.id).where(
                Checkin.household_id == ctx.household.id, Checkin.client_event_id == data.client_event_id
            )
        )
        if data.kind == "milestones":
            facts = sv.milestone_facts(
                items, {k: "unknown" if v == "not_sure" else v for k, v in answers.items()}
            )
            out["skills_now"] = [i["code"] for i in items if answers.get(i["code"]) == "yes"]
            for i in items:
                if answers.get(i["code"]) in ("not_yet", "not_sure"):
                    fits = [
                        a.slug
                        for a in self.lib.activities.values()
                        if i["domain"] in (a.domain, *a.also) and a.age[0] <= months <= a.age[1]
                    ]
                    out["practise_next"].append({"code": i["code"], "activities": sorted(fits)[:3]})
        else:
            if stress := answers.pop("stress", None):
                row = await self.s.scalar(
                    select(Wellbeing).where(
                        Wellbeing.member_id == ctx.member.id, Wellbeing.week_start == monday
                    )
                )
                if row is None:
                    row = Wellbeing(member_id=ctx.member.id, household_id=ctx.household.id, week_start=monday)
                    self.s.add(row)
                row.stress = int(stress)
            if minutes := answers.get("screen_minutes"):
                await self.s.merge(
                    ScreenEstimate(child_id=child.id, week_start=monday, minutes_per_day=int(minutes))
                )
            lost = answers.get("lost_skills")
            if lost in ("yes", "no"):
                facts["confirmed_regression"] = lost == "yes"
            out["ask_three"] = lost == "not_sure"
        if known is None:
            self.s.add(
                Checkin(
                    child_id=child.id, household_id=ctx.household.id, kind=data.kind, submitted_by=ctx.member.id,
                    answers=answers, facts=facts, client_event_id=data.client_event_id, submitted_at=self.clock.now(),
                )
            )  # fmt: skip
            await sv.evaluate(self.s, self.settings, child, self.clock.now(), "checkin")
        await self.s.commit()
        out["cards"] = self.event_cards(await sv.open_events(self.s, child.id), child, user)
        return out

    async def three(self, cid: uuid.UUID, user: User, data: ThreeQIn) -> dict[str, Any]:
        ctx, child = await self.children.child_ctx(cid, user, Action.CHILD_WRITE)
        answers = {"stopped": data.stopped, "since": data.since, "when": data.when}
        facts = sv.confirm_facts(data.topic, answers)
        known = await self.s.scalar(
            select(Checkin.id).where(
                Checkin.household_id == ctx.household.id, Checkin.client_event_id == data.client_event_id
            )
        )
        if known is None:
            self.s.add(
                Checkin(
                    child_id=child.id, household_id=ctx.household.id, kind="three_q", submitted_by=ctx.member.id,
                    answers={"topic": data.topic, **answers}, facts=facts or {},
                    client_event_id=data.client_event_id, submitted_at=self.clock.now(),
                )
            )  # fmt: skip
            await sv.evaluate(self.s, self.settings, child, self.clock.now(), "red_flag_3q")
        await self.s.commit()
        if facts is None:
            return {
                "cards": [sv.card(self.lib, "watch", user.preferred_locale, child.nickname, self.today())]
            }
        return {"cards": self.event_cards(await sv.open_events(self.s, child.id), child, user)}

    async def events(self, cid: uuid.UUID, user: User) -> list[dict[str, Any]]:
        _, child = await self.children.child_ctx(cid, user, Action.CHILD_WRITE)  # guardians only (§8.7)
        return self.event_cards(await sv.open_events(self.s, child.id), child, user)

    async def set_status(self, rid: uuid.UUID, user: User, data: StatusIn) -> dict[str, Any]:
        e = await self.s.scalar(select(ReferralEvent).where(ReferralEvent.id == rid).with_for_update())
        if e is None:
            raise problem(404, "not_found", "Not found")
        ctx, child = await self.children.child_ctx(e.child_id, user, Action.CHILD_WRITE)
        if data.status == "dismissed_with_reason" and e.tier == "URGENT" and not data.emergency_tick:
            raise problem(
                422, "emergency_tick_needed", "Please confirm that you contacted a doctor or decided not to"
            )
        before, e.status = e.status, data.status
        e.dismiss_reason = data.reason
        e.emergency_tick = e.emergency_tick or data.emergency_tick
        e.status_changed_by, e.status_changed_at = ctx.member.id, self.clock.now()
        audit.record(
            self.s, user.id, "referral.status", ("referral_event", e.id), {"from": before, "to": e.status},
            household_id=e.household_id, child_id=child.id,
        )  # fmt: skip
        await self.s.commit()
        return sv.event_out(self.lib, e, child, user.preferred_locale, self.today())


Svc = Annotated[SafetyApi, Depends(SafetyApi)]


@router.get("/children/{cid}/checkins/due")
async def checkins_due(cid: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> dict[str, Any]:
    response.headers.update(NO_STORE)
    return await s.due(cid, actor.user)


@router.post("/children/{cid}/checkins", status_code=201)
async def submit_checkin(cid: uuid.UUID, body: CheckinIn, actor: ActorDep, s: Svc) -> dict[str, Any]:
    return await s.submit(cid, actor.user, body)


@router.post("/children/{cid}/red-flag-3q", status_code=201)
async def three_questions(cid: uuid.UUID, body: ThreeQIn, actor: ActorDep, s: Svc) -> dict[str, Any]:
    return await s.three(cid, actor.user, body)


@router.get("/children/{cid}/referral-events")
async def referral_events(
    cid: uuid.UUID, actor: ActorDep, s: Svc, response: Response
) -> list[dict[str, Any]]:
    response.headers.update(NO_STORE)
    return await s.events(cid, actor.user)


@router.post("/referral-events/{rid}/status")
async def referral_status(rid: uuid.UUID, body: StatusIn, actor: ActorDep, s: Svc) -> dict[str, Any]:
    return await s.set_status(rid, actor.user, body)


@router.put("/children/{cid}/daily-logs")
async def save_daily_log(cid: uuid.UUID, body: DailyLogIn, actor: ActorDep, s: Svc) -> dict[str, Any]:
    ctx, child = await s.children.child_ctx(cid, actor.user, Action.CHILD_READ)
    today = s.children.today(ctx.household)
    if not today - timedelta(days=7) <= body.log_date <= today:
        raise problem(422, "bad_date", "Only the last seven days can be logged")
    row = await s.s.scalar(
        select(DailyLog).where(
            DailyLog.child_id == child.id,
            DailyLog.log_date == body.log_date,
            DailyLog.logged_by == ctx.member.id,
        )
    )
    if row is None:
        row = DailyLog(child_id=child.id, household_id=ctx.household.id, logged_by=ctx.member.id)
        s.s.add(row)
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    await s.s.commit()
    return body.model_dump(mode="json")


@router.get("/children/{cid}/daily-logs")
async def daily_logs(cid: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> list[dict[str, Any]]:
    response.headers.update(NO_STORE)
    ctx, child = await s.children.child_ctx(cid, actor.user, Action.CHILD_READ)
    since = s.children.today(ctx.household) - timedelta(days=14)
    rows = await s.s.scalars(
        select(DailyLog)
        .where(DailyLog.child_id == child.id, DailyLog.log_date >= since)
        .order_by(DailyLog.log_date)
    )
    return [DailyLogIn.model_validate(r, from_attributes=True).model_dump(mode="json") for r in rows]


@router.get("/me/wellbeing")
async def my_wellbeing(
    household_id: uuid.UUID, actor: ActorDep, s: Svc, response: Response
) -> list[dict[str, Any]]:
    """The caller's own answers; there is no way to ask for anyone else's (D-06)."""
    response.headers.update(NO_STORE)
    ctx = await s.children.hh.context(household_id, actor.user, Action.HOUSEHOLD_READ)
    rows = await s.s.scalars(
        select(Wellbeing).where(Wellbeing.member_id == ctx.member.id).order_by(Wellbeing.week_start)
    )
    return [{"week_start": r.week_start.isoformat(), "stress": r.stress} for r in rows]


@router.get("/safety/static-card")
async def static_card(s: Svc, response: Response, locale: Locale = "ur") -> dict[str, Any]:
    response.headers["Cache-Control"] = "public, max-age=3600"
    name = {"en": "your child", "ur": "آپ کا بچہ", "ur-Latn": "aap ka bacha"}[locale]
    cards = [sv.card(s.lib, k, locale, name, s.today()) for k in ("emergency", "emergency_missing")]
    return {"version": s.lib.version, "cards": cards}


@router.get("/referral-directory")
async def referral_directory(
    s: Svc, city_code: Annotated[str | None, Query(max_length=8)] = None,
    type: Annotated[str | None, Query(max_length=40)] = None,
) -> list[dict[str, Any]]:  # fmt: skip
    return sv.directory(s.lib, s.today(), city=city_code, types=(type,) if type else ())
