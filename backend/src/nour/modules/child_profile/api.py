"""Child profile routes (§9.2 M3). No upload route exists for child images anywhere (FR-CHD-02)."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Response, status

from nour.core.auth import ActorDep
from nour.core.deps import ClockDep, LimiterDep, SessionDep, SettingsDep
from nour.modules.child_profile.schemas import (
    AnswersIn,
    AnswersOut,
    ChildIn,
    ChildOut,
    ChildPatch,
    DecisionIn,
    HistoryItem,
    IntakeStatusOut,
    ProfileOut,
    ScreenTriggerOut,
    ScreenTriggersIn,
    SuggestionIn,
    SuggestionOut,
    TimelineIn,
    TimelineOut,
    TimePrefOut,
    TimePrefsIn,
)
from nour.modules.child_profile.service import ChildService
from nour.modules.household.service import problem

router = APIRouter(prefix="/api/v1", tags=["child"])
NO_STORE = {"Cache-Control": "private, no-store"}


def svc(session: SessionDep, settings: SettingsDep, clock: ClockDep, limiter: LimiterDep) -> ChildService:
    return ChildService(session, settings, clock, limiter)


Svc = Annotated[ChildService, Depends(svc)]
IfMatch = Annotated[str | None, Header(alias="If-Match")]


def version(if_match: str | None) -> int | None:
    if if_match is None:
        return None
    try:
        return int(if_match.strip().strip("W/").strip('"'))
    except ValueError as exc:
        raise problem(400, "bad_if_match", "If-Match must be a version number") from exc


def no_store(response: Response) -> None:
    response.headers.update(NO_STORE)


@router.get("/intake-questionnaires/current")
async def questionnaire(s: Svc, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "public, max-age=3600"
    return s.q.raw


@router.get("/households/{hid}/children")
async def list_children(hid: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> list[ChildOut]:
    no_store(response)
    return await s.list_children(hid, actor.user)


@router.post("/households/{hid}/children", status_code=status.HTTP_201_CREATED)
async def create_child(
    hid: uuid.UUID, body: ChildIn, actor: ActorDep, s: Svc, response: Response
) -> ChildOut:
    no_store(response)
    return await s.create_child(hid, actor.user, body)


@router.get("/children/{cid}")
async def get_child(cid: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> ChildOut:
    no_store(response)
    out = await s.get_child(cid, actor.user)
    response.headers["ETag"] = f'"{out.row_version}"'
    return out


@router.patch("/children/{cid}")
async def patch_child(
    cid: uuid.UUID, body: ChildPatch, actor: ActorDep, s: Svc, response: Response, if_match: IfMatch = None
) -> ChildOut:
    no_store(response)
    return await s.patch_child(cid, actor.user, body, version(if_match))


@router.get("/children/{cid}/intake")
async def intake_status(cid: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> IntakeStatusOut:
    no_store(response)
    return await s.intake_status(cid, actor.user)


@router.get("/children/{cid}/answers/{section}")
async def get_answers(
    cid: uuid.UUID, section: str, actor: ActorDep, s: Svc, response: Response
) -> AnswersOut:
    no_store(response)
    return AnswersOut(section=section, answers=await s.get_answers(cid, section, actor.user))


@router.put("/children/{cid}/answers/{section}")
async def put_answers(
    cid: uuid.UUID, section: str, body: AnswersIn, actor: ActorDep, s: Svc, response: Response
) -> AnswersOut:
    no_store(response)
    answers, updated = await s.put_answers(cid, section, actor.user, body.answers)
    return AnswersOut(section=section, answers=answers, updated=updated)


@router.get("/children/{cid}/answers-history/{code}")
async def answer_history(
    cid: uuid.UUID, code: str, actor: ActorDep, s: Svc, response: Response
) -> list[HistoryItem]:
    no_store(response)
    return await s.history(cid, actor.user, code)


@router.post("/children/{cid}/intake/submit")
async def submit(cid: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> ProfileOut:
    no_store(response)
    return await s.submit(cid, actor.user)


@router.get("/children/{cid}/profile")
async def profile(cid: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> ProfileOut:
    no_store(response)
    return await s.profile(cid, actor.user)


@router.get("/children/{cid}/timeline")
async def get_timeline(cid: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> TimelineOut:
    no_store(response)
    out = await s.get_timeline(cid, actor.user)
    response.headers["ETag"] = f'"{out.row_version}"'
    return out


@router.put("/children/{cid}/timeline")
async def put_timeline(
    cid: uuid.UUID, body: TimelineIn, actor: ActorDep, s: Svc, response: Response, if_match: IfMatch = None
) -> TimelineOut:
    no_store(response)
    out = await s.put_timeline(cid, actor.user, body, version(if_match))
    response.headers["ETag"] = f'"{out.row_version}"'
    return out


@router.get("/children/{cid}/time-preferences")
async def get_prefs(cid: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> list[TimePrefOut]:
    no_store(response)
    return await s.get_time_prefs(cid, actor.user)


@router.put("/children/{cid}/time-preferences")
async def put_prefs(
    cid: uuid.UUID, body: TimePrefsIn, actor: ActorDep, s: Svc, response: Response
) -> list[TimePrefOut]:
    no_store(response)
    return await s.put_time_prefs(cid, actor.user, body)


@router.get("/children/{cid}/screen-triggers")
async def get_triggers(cid: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> list[ScreenTriggerOut]:
    no_store(response)
    return await s.get_triggers(cid, actor.user)


@router.put("/children/{cid}/screen-triggers")
async def put_triggers(
    cid: uuid.UUID, body: ScreenTriggersIn, actor: ActorDep, s: Svc, response: Response
) -> list[ScreenTriggerOut]:
    no_store(response)
    return await s.put_triggers(cid, actor.user, body)


@router.post("/children/{cid}/edit-suggestions", status_code=status.HTTP_201_CREATED)
async def suggest(
    cid: uuid.UUID, body: SuggestionIn, actor: ActorDep, s: Svc, response: Response
) -> SuggestionOut:
    no_store(response)
    return await s.suggest(cid, actor.user, body)


@router.get("/children/{cid}/edit-suggestions")
async def list_suggestions(
    cid: uuid.UUID, actor: ActorDep, s: Svc, response: Response
) -> list[SuggestionOut]:
    no_store(response)
    return await s.list_suggestions(cid, actor.user)


@router.post("/edit-suggestions/{sid}/decision")
async def decide(
    sid: uuid.UUID, body: DecisionIn, actor: ActorDep, s: Svc, response: Response
) -> SuggestionOut:
    no_store(response)
    return await s.decide(sid, actor.user, body)
