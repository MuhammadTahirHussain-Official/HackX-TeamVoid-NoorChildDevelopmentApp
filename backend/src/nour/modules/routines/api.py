"""Routine routes (§9.2 M4). Other adults only ever get free/busy (D-07)."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Response, status

from nour.core.auth import ActorDep
from nour.core.deps import ClockDep, LimiterDep, SessionDep, SettingsDep
from nour.modules.child_profile.api import version
from nour.modules.routines.schemas import (
    ExceptionIn,
    ExceptionOut,
    FreeBusyOut,
    RoutineIn,
    RoutineOut,
    WeekOverrideIn,
)
from nour.modules.routines.service import RoutineService

router = APIRouter(prefix="/api/v1", tags=["routines"])
NO_STORE = {"Cache-Control": "private, no-store"}
IfMatch = Annotated[str | None, Header(alias="If-Match")]
Week = Annotated[str, Query(pattern=r"^\d{4}-W\d{2}$")]


def svc(session: SessionDep, settings: SettingsDep, clock: ClockDep, limiter: LimiterDep) -> RoutineService:
    return RoutineService(session, settings, clock, limiter)


Svc = Annotated[RoutineService, Depends(svc)]


@router.get("/me/routine")
async def get_routine(
    household_id: Annotated[uuid.UUID, Query()], actor: ActorDep, s: Svc, response: Response
) -> RoutineOut:
    response.headers.update(NO_STORE)
    out = await s.get_my_routine(household_id, actor.user)
    response.headers["ETag"] = f'"{out.row_version}"'
    return out


@router.put("/me/routine")
async def put_routine(
    household_id: Annotated[uuid.UUID, Query()],
    body: RoutineIn,
    actor: ActorDep,
    s: Svc,
    response: Response,
    if_match: IfMatch = None,
) -> RoutineOut:
    response.headers.update(NO_STORE)
    return await s.put_my_routine(household_id, actor.user, body, version(if_match))


@router.post("/me/routine/confirm")
async def confirm_routine(
    household_id: Annotated[uuid.UUID, Query()], actor: ActorDep, s: Svc, response: Response
) -> RoutineOut:
    response.headers.update(NO_STORE)
    return await s.confirm_my_routine(household_id, actor.user)


@router.put("/me/routine/weeks")
async def put_week(
    household_id: Annotated[uuid.UUID, Query()],
    week: Week,
    body: WeekOverrideIn,
    actor: ActorDep,
    s: Svc,
    response: Response,
) -> RoutineOut:
    response.headers.update(NO_STORE)
    return await s.put_week(household_id, actor.user, week, body.blocks)


@router.delete("/me/routine/weeks")
async def delete_week(
    household_id: Annotated[uuid.UUID, Query()], week: Week, actor: ActorDep, s: Svc, response: Response
) -> RoutineOut:
    response.headers.update(NO_STORE)
    return await s.delete_week(household_id, actor.user, week)


@router.get("/households/{hid}/members/{mid}/routine")
async def get_member_routine(
    hid: uuid.UUID, mid: uuid.UUID, actor: ActorDep, s: Svc, response: Response
) -> RoutineOut:
    response.headers.update(NO_STORE)
    return await s.get_member_routine(hid, mid, actor.user)


@router.put("/households/{hid}/members/{mid}/routine")
async def put_member_routine(
    hid: uuid.UUID,
    mid: uuid.UUID,
    body: RoutineIn,
    actor: ActorDep,
    s: Svc,
    response: Response,
    if_match: IfMatch = None,
) -> RoutineOut:
    response.headers.update(NO_STORE)
    return await s.put_member_routine(hid, mid, actor.user, body, version(if_match))


@router.get("/households/{hid}/free-busy")
async def free_busy(
    hid: uuid.UUID,
    actor: ActorDep,
    s: Svc,
    response: Response,
    start: Annotated[date, Query(alias="from")],
    end: Annotated[date, Query(alias="to")],
) -> FreeBusyOut:
    response.headers.update(NO_STORE)
    return await s.free_busy(hid, actor.user, start, end)


@router.get("/households/{hid}/calendar-exceptions")
async def list_exceptions(hid: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> list[ExceptionOut]:
    response.headers.update(NO_STORE)
    return await s.list_exceptions(hid, actor.user)


@router.post("/households/{hid}/calendar-exceptions", status_code=status.HTTP_201_CREATED)
async def create_exception(
    hid: uuid.UUID, body: ExceptionIn, actor: ActorDep, s: Svc, response: Response
) -> ExceptionOut:
    response.headers.update(NO_STORE)
    return await s.create_exception(hid, actor.user, body)


@router.delete("/households/{hid}/calendar-exceptions/{eid}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_exception(hid: uuid.UUID, eid: uuid.UUID, actor: ActorDep, s: Svc) -> Response:
    await s.delete_exception(hid, eid, actor.user)
    return Response(status_code=status.HTTP_204_NO_CONTENT, headers=NO_STORE)
