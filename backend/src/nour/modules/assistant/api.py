"""Assistant routes (§9.2 M13). Replies are complete and checked; nothing is streamed (D-24)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from nour.core.auth import ActorDep
from nour.core.deps import ClockDep, LimiterDep, SessionDep, SettingsDep
from nour.core.ratelimit import Limit
from nour.modules.assistant.day_adjust import DayAdjustService
from nour.modules.assistant.service import AssistantService
from nour.modules.household.service import problem

router = APIRouter(prefix="/api/v1", tags=["assistant"])
SEND = Limit("chat_send", 12, timedelta(minutes=1))
SPEAK = Limit("stt", 10, timedelta(minutes=10))
AUDIO_TYPES = {"audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav", "audio/x-wav"}
MAX_AUDIO = 2_000_000  # about 60 seconds at the bit rate the app records with


class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=1000)
    client_message_id: uuid.UUID
    input_mode: Literal["text", "voice_transcript"] = "text"
    chip: str | None = Field(default=None, pattern=r"^(stuck(:[a-z_]{3,20})?|easier|today|distress)$")


class DayIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=3, max_length=500)


class RatingIn(BaseModel):
    rating: Literal["up", "down"]


def get_service(
    request: Request, session: SessionDep, settings: SettingsDep, clock: ClockDep, limiter: LimiterDep
) -> AssistantService:
    return AssistantService(session, settings, clock, limiter, request.app.state.gateway)


Svc = Annotated[AssistantService, Depends(get_service)]


def get_day_service(
    request: Request, session: SessionDep, settings: SettingsDep, clock: ClockDep, limiter: LimiterDep
) -> DayAdjustService:
    return DayAdjustService(session, settings, clock, limiter, request.app.state.gateway)


def private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


@router.post("/children/{cid}/conversations", status_code=201)
async def start_conversation(cid: uuid.UUID, actor: ActorDep, s: Svc) -> dict[str, str]:
    return {"id": str((await s.start(cid, actor.user)).id)}


@router.get("/me/conversations", dependencies=[Depends(private)])
async def my_conversations(child_id: uuid.UUID, actor: ActorDep, s: Svc) -> list[dict[str, Any]]:
    return await s.mine(child_id, actor.user)


@router.get("/conversations/{conv}/messages", dependencies=[Depends(private)])
async def read_messages(conv: uuid.UUID, actor: ActorDep, s: Svc) -> list[dict[str, Any]]:
    return await s.history(conv, actor.user)


@router.post("/conversations/{conv}/messages")
async def send_message(conv: uuid.UUID, body: MessageIn, actor: ActorDep, s: Svc) -> dict[str, Any]:
    s.limiter.hit(SEND, str(actor.id))
    return await s.send(conv, actor.user, body.text, body.client_message_id, body.chip)


@router.post("/children/{cid}/day-adjust", dependencies=[Depends(private)])
async def adjust_day(
    cid: uuid.UUID, body: DayIn, actor: ActorDep, s: Annotated[DayAdjustService, Depends(get_day_service)]
) -> dict[str, Any]:
    """Only a suggestion: it is applied through `/proposals/{id}/decision` when the adult agrees."""
    return await s.suggest_day(cid, actor.user, body.text)


@router.delete("/conversations/{conv}", status_code=204)
async def delete_conversation(conv: uuid.UUID, actor: ActorDep, s: Svc) -> None:
    await s.remove(conv, actor.user)


@router.post("/messages/{mid}/feedback", status_code=204)
async def rate_message(mid: uuid.UUID, body: RatingIn, actor: ActorDep, s: Svc) -> None:
    await s.rate(mid, actor.user, body.rating)


@router.post("/stt/transcribe")
async def transcribe(request: Request, child_id: uuid.UUID, actor: ActorDep, s: Svc) -> dict[str, str]:
    """The raw audio is the request body: it stays in memory for this request and is never written anywhere."""
    mime = request.headers.get("content-type", "").split(";")[0].strip()
    if mime not in AUDIO_TYPES:
        raise problem(415, "wrong_audio_type", "This kind of audio is not supported")
    s.limiter.hit(SPEAK, str(actor.id))
    audio = bytearray()
    async for part in request.stream():
        audio += part
        if len(audio) > MAX_AUDIO:
            raise problem(413, "audio_too_long", "Please speak for less than a minute")
    if not audio:
        raise problem(422, "nothing_heard", "No speech was heard")
    return await s.transcribe(child_id, actor.user, bytes(audio), mime)
