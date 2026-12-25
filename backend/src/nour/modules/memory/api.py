"""What Noor learned about a child: used without asking; guardians can see it and remove it."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response

from nour.core.auth import ActorDep
from nour.core.deps import ClockDep, LimiterDep, SessionDep, SettingsDep
from nour.modules.memory.service import MemoryService

router = APIRouter(prefix="/api/v1", tags=["memory"])


def service(
    request: Request, s: SessionDep, settings: SettingsDep, clock: ClockDep, limiter: LimiterDep
) -> MemoryService:
    return MemoryService(s, settings, clock, limiter, request.app.state.gateway)


Svc = Annotated[MemoryService, Depends(service)]


@router.get("/children/{cid}/notes")
async def notes(cid: uuid.UUID, actor: ActorDep, s: Svc, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "private, no-store"
    return {"notes": await s.notes(cid, actor.user)}


@router.delete("/child-notes/{nid}", status_code=204)
async def remove(nid: uuid.UUID, actor: ActorDep, s: Svc) -> None:
    await s.remove_note(nid, actor.user)
