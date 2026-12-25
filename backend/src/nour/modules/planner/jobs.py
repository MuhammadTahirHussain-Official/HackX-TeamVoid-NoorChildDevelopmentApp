"""Background jobs for plans and reminders (D-33: procrastinate is the only queue)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from sqlalchemy import or_, select

from nour.config import get_settings
from nour.core.clock import SystemClock
from nour.core.db import Database
from nour.core.ratelimit import RateLimiter
from nour.models import load_all_models
from nour.modules.planner.models import PlanRun
from nour.modules.planner.service import STALE, PlanService
from nour.modules.safety.service import remind
from nour.worker import job_app

log = structlog.get_logger()


@asynccontextmanager
async def _service() -> AsyncIterator[PlanService]:
    load_all_models()
    settings, clock = get_settings(), SystemClock()
    db = Database(settings.database_url)
    try:
        async with db.sessionmaker() as session:
            yield PlanService(session, settings, clock, RateLimiter(clock))
    finally:
        await db.dispose()


@job_app.task(name="planner.run")
async def run_plan(run_id: str) -> None:
    async with _service() as s:
        await s.execute(uuid.UUID(run_id))


@job_app.periodic(cron="* * * * *")
@job_app.task(name="planner.sweep", queueing_lock="planner.sweep")
async def sweep(timestamp: int) -> None:
    """Runs that were queued inside another change, or whose worker stopped half-way."""
    async with _service() as s:
        old = s.clock.now() - STALE
        ids = list(
            await s.s.scalars(
                select(PlanRun.id).where(
                    or_(
                        PlanRun.status == "queued", (PlanRun.status == "running") & (PlanRun.started_at < old)
                    )
                )
            )
        )
        for run_id in ids:
            await s.execute(run_id)


@job_app.periodic(cron="5 * * * *")
@job_app.task(name="planner.weekly_cycle", queueing_lock="planner.weekly_cycle")
async def weekly_cycle(timestamp: int) -> None:
    async with _service() as s:
        await s.cycle()
        await remind(s.s, s.clock.now())
        await s.s.commit()


async def defer_run(run_id: uuid.UUID) -> None:
    """Start at once; if the queue cannot be reached the minute sweep picks the run up."""
    try:
        async with job_app.open_async():
            await run_plan.defer_async(run_id=str(run_id))
    except Exception:
        log.warning("planner.defer_failed", run_id=str(run_id))
