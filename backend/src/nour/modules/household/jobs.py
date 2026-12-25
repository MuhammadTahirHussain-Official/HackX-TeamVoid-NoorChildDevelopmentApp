"""Periodic job: apply due removals and deletions (the API also applies them lazily on access)."""

from __future__ import annotations

from nour.config import get_settings
from nour.core.clock import SystemClock
from nour.core.db import Database
from nour.core.ratelimit import RateLimiter
from nour.models import load_all_models
from nour.modules.household.service import HouseholdService
from nour.worker import job_app


@job_app.periodic(cron="*/15 * * * *")
@job_app.task(name="household.process_due", queueing_lock="household.process_due")
async def process_due(timestamp: int) -> int:
    load_all_models()
    settings = get_settings()
    db = Database(settings.database_url)
    clock = SystemClock()
    try:
        async with db.sessionmaker() as session:
            return await HouseholdService(session, settings, clock, RateLimiter(clock)).process_all_due()
    finally:
        await db.dispose()
