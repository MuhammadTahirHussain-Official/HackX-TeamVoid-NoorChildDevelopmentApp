"""Early on the 2nd of each month: last month's district reports, as drafts."""

from __future__ import annotations

from nour.ai.gateway import make_gateway
from nour.config import get_settings
from nour.core.clock import SystemClock
from nour.core.db import Database
from nour.models import load_all_models
from nour.modules.district.service import DistrictService
from nour.worker import job_app


@job_app.periodic(cron="0 3 2 * *")
@job_app.task(name="district.monthly", queueing_lock="district.monthly")
async def monthly(timestamp: int) -> int:
    load_all_models()
    settings = get_settings()
    db = Database(settings.database_url)
    try:
        async with db.sessionmaker() as session:
            return await DistrictService(session, settings, SystemClock(), make_gateway(settings)).monthly()
    finally:
        await db.dispose()
