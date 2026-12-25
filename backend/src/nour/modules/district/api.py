"""District reports: staff make and review them, a district officer only reads approved ones. Second step required."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from nour.core.auth import Actor, ActorDep
from nour.core.deps import ClockDep, SessionDep, SettingsDep
from nour.modules.district.service import DistrictService
from nour.modules.household.service import problem
from nour.modules.identity.models import OFFICER

router = APIRouter(prefix="/api/v1/district", tags=["district"])
MAKERS = ("admin", "clinical_reviewer")


async def reader(actor: ActorDep) -> Actor:
    if actor.user.platform_role not in (*MAKERS, OFFICER):
        raise problem(404, "not_found", "Not found")
    if not actor.mfa:
        raise problem(403, "mfa_required", "Two-step verification required")
    return actor


ReaderDep = Annotated[Actor, Depends(reader)]


class ReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city_code: str = Field(pattern=r"^[A-Z]{3}$")
    month: date


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=300)


def service(request: Request, s: SessionDep, settings: SettingsDep, clock: ClockDep) -> DistrictService:
    return DistrictService(s, settings, clock, request.app.state.gateway)


Svc = Annotated[DistrictService, Depends(service)]


@router.get("/reports")
async def list_reports(actor: ReaderDep, s: Svc, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "private, no-store"
    return {"role": actor.user.platform_role, "reports": await s.reports(actor.user)}


@router.post("/reports", status_code=201)
async def make_report(body: ReportIn, actor: ReaderDep, s: Svc) -> dict[str, Any]:
    if actor.user.platform_role not in MAKERS:
        raise problem(403, "staff_only", "Only Noor staff can make a report")
    return s.out(await s.create(body.city_code, body.month, actor.user))


@router.post("/reports/{rid}/review")
async def review_report(rid: uuid.UUID, body: ReviewIn, actor: ReaderDep, s: Svc) -> dict[str, Any]:
    if actor.user.platform_role != "clinical_reviewer":
        raise problem(403, "reviewer_only", "Only a reviewer can decide this")
    return s.out(await s.review(rid, actor.user, body.decision, body.note))
