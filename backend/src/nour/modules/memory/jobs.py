"""Looks for finished months in the background: a local model may need a few minutes."""

from __future__ import annotations

from nour.ai.gateway import make_gateway
from nour.config import get_settings
from nour.core.clock import SystemClock
from nour.core.db import Database
from nour.core.ratelimit import RateLimiter
from nour.models import load_all_models
from nour.modules.memory.service import MemoryService
from nour.worker import job_app


@job_app.periodic(cron="*/5 * * * *")
@job_app.task(name="memory.month", queueing_lock="memory.month", lock="memory.month")
async def month(timestamp: int) -> int:
    load_all_models()
    settings, clock = get_settings(), SystemClock()
    db = Database(settings.database_url)
    try:
        async with db.sessionmaker() as session:
            s = MemoryService(session, settings, clock, RateLimiter(clock), make_gateway(settings))
            return sum([await s.analyse(rid) for rid in await s.due()])
    finally:
        await db.dispose()
