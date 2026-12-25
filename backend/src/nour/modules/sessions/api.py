"""Plan, Today, session, progress and content routes (§9.2 M7–M12)."""

from __future__ import annotations

import uuid
from datetime import date as date_
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from nour.core.auth import ActorDep
from nour.core.deps import ClockDep, LimiterDep, SessionDep, SettingsDep
from nour.modules.child_profile.api import IfMatch, version
from nour.modules.planner import jobs
from nour.modules.planner.models import PlanRun
from nour.modules.sessions.schemas import SessionIn, SyncIn
from nour.modules.sessions.service import SessionService

router = APIRouter(prefix="/api/v1", tags=["plan"])
NO_STORE = {"Cache-Control": "private, no-store"}
Locale = Literal["en", "ur", "ur-Latn"]


def svc(session: SessionDep, settings: SettingsDep, clock: ClockDep, limiter: LimiterDep) -> SessionService:
    return SessionService(session, settings, clock, limiter)


Svc = Annotated[SessionService, Depends(svc)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GenerateIn(_In):
    light: bool | None = None
    next_week: bool = False


class PauseIn(_In):
    reason: Literal["illness", "travel", "family_event", "break", "other"] | None = None
    resume_on: date_ | None = None


class SlotEditIn(_In):
    action: Literal["move", "swap", "skip"]
    date: date_ | None = None
    start: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):(00|15|30|45)$")
    activity_id: str | None = Field(default=None, max_length=60)
    skip_reason: (
        Literal["no_time", "child_unwell", "child_not_in_mood", "guests", "forgot", "i_was_tired", "other"]
        | None
    ) = None


class DecisionIn(_In):
    accept: bool


async def started(s: SessionService, run: PlanRun) -> dict[str, Any]:
    if run.status == "queued":
        await jobs.defer_run(run.id)
    return s.run_out(run)


# -------------------------------------------------------------------- plans
@router.post("/children/{cid}/plan-generations", status_code=202)
async def generate(cid: uuid.UUID, body: GenerateIn, actor: ActorDep, s: Svc) -> dict[str, Any]:
    return await started(s, await s.generate(cid, actor.user, body.light, body.next_week))


@router.get("/plan-generations/{run_id}")
async def run_status(run_id: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> dict[str, Any]:
    response.headers.update(NO_STORE)
    return s.run_out(await s.run_status(run_id, actor.user))


@router.get("/children/{cid}/plans/current")
async def current_plans(cid: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> dict[str, Any]:
    response.headers.update(NO_STORE)
    return await s.plans_for(cid, actor.user)


@router.post("/plans/{pid}/accept")
async def accept_plan(pid: uuid.UUID, actor: ActorDep, s: Svc) -> dict[str, Any]:
    return await s.accept(pid, actor.user)


@router.post("/plans/{pid}/pause")
async def pause_plan(pid: uuid.UUID, body: PauseIn, actor: ActorDep, s: Svc) -> dict[str, Any]:
    return await s.pause(pid, actor.user, body.reason, body.resume_on)


@router.patch("/plan-slots/{slot_id}")
async def edit_slot(
    slot_id: uuid.UUID, body: SlotEditIn, actor: ActorDep, s: Svc, if_match: IfMatch = None
) -> dict[str, Any]:
    return await s.edit_slot(
        slot_id, actor.user, version(if_match), action=body.action, day=body.date, start=body.start,
        activity_id=body.activity_id, skip_reason=body.skip_reason,
    )  # fmt: skip


@router.post("/shortfall-suggestions/{sid}/decision")
async def decide_suggestion(
    sid: uuid.UUID, body: DecisionIn, actor: ActorDep, s: Svc
) -> dict[str, Any] | None:
    run = await s.decide_suggestion(sid, actor.user, body.accept)
    return await started(s, run) if run else None


@router.post("/proposals/{pid}/decision")
async def decide_proposal(pid: uuid.UUID, body: DecisionIn, actor: ActorDep, s: Svc) -> dict[str, Any]:
    return await s.decide_proposal(pid, actor.user, body.accept)


class MonthIn(_In):
    go_on: bool


@router.post("/month-reviews/{rid}/decision")
async def decide_month(rid: uuid.UUID, body: MonthIn, actor: ActorDep, s: Svc) -> dict[str, Any] | None:
    run = await s.decide_month(rid, actor.user, body.go_on)
    return await started(s, run) if run else None


# -------------------------------------------------------------------- today and logging
@router.get("/me/today")
async def my_today(
    child_id: uuid.UUID,
    actor: ActorDep,
    s: Svc,
    response: Response,
    days: Annotated[int, Query(ge=1, le=2)] = 2,
) -> dict[str, Any]:
    response.headers.update(NO_STORE)
    return await s.today_view(child_id, actor.user, days)


@router.post("/children/{cid}/sessions", status_code=201)
async def log_session(cid: uuid.UUID, body: SessionIn, actor: ActorDep, s: Svc) -> dict[str, Any]:
    return await s.log(cid, actor.user, body)


@router.post("/children/{cid}/sync")
async def sync(cid: uuid.UUID, body: SyncIn, actor: ActorDep, s: Svc) -> list[dict[str, Any]]:
    return await s.sync(cid, actor.user, body.items)


# -------------------------------------------------------------------- progress and print
@router.get("/children/{cid}/progress")
async def progress(cid: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> dict[str, Any]:
    response.headers.update(NO_STORE)
    return await s.progress(cid, actor.user)


@router.get("/children/{cid}/doctor-report", response_class=HTMLResponse)
async def doctor_report(cid: uuid.UUID, actor: ActorDep, s: Svc, locale: Locale = "ur") -> HTMLResponse:
    return HTMLResponse(await s.doctor_report(cid, actor.user, locale), headers=NO_STORE)


@router.get("/plans/{pid}/week-sheet", response_class=HTMLResponse)
async def week_sheet(pid: uuid.UUID, actor: ActorDep, s: Svc, locale: Locale = "ur") -> HTMLResponse:
    return HTMLResponse(await s.week_sheet(pid, actor.user, locale), headers=NO_STORE)


# -------------------------------------------------------------------- content (public)
@router.get("/content/activities")
async def activities(s: Svc, response: Response, locale: Locale = "ur") -> dict[str, Any]:
    response.headers["Cache-Control"] = "public, max-age=300"
    off = await s.disabled()
    return {
        "version": s.lib.version,
        "items": [s.activity_out(a, locale) for a in s.lib.activities if a not in off],
        "not_responding": [
            {"code": b.code, "label": t[0], "tips": t[1:]} for b in s.lib.tree for t in [b.get(locale)]
        ],
    }


@router.get("/attribution")
async def attribution(s: Svc) -> dict[str, Any]:
    return {"milestones": s.lib.checkins["attribution"]}
