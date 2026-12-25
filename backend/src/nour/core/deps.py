"""Shared FastAPI dependencies (session, clock, settings, limiter, email, client IP)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from nour.config import Settings
from nour.core.clock import Clock
from nour.core.email import EmailSender
from nour.core.ratelimit import RateLimiter


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.db.sessionmaker() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_clock_dep(request: Request) -> Clock:
    clock: Clock = request.app.state.clock
    return clock


def get_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter = request.app.state.limiter
    return limiter


def get_email(request: Request) -> EmailSender:
    sender: EmailSender = request.app.state.email
    return sender


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
ClockDep = Annotated[Clock, Depends(get_clock_dep)]
LimiterDep = Annotated[RateLimiter, Depends(get_limiter)]
EmailDep = Annotated[EmailSender, Depends(get_email)]
IpDep = Annotated[str, Depends(client_ip)]
