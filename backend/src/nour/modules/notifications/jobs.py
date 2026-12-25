"""Delivery every minute, plan nudges every five, and the daily clean-up of old chats."""

from __future__ import annotations

from nour.config import get_settings
from nour.core.clock import SystemClock
from nour.core.db import Database
from nour.core.email import make_email_sender
from nour.models import load_all_models
from nour.modules.assistant.service import purge_old
from nour.modules.notifications.delivery import dispatch, plan_nudges
from nour.worker import job_app


@job_app.periodic(cron="* * * * *")
@job_app.task(name="notifications.tick", queueing_lock="notifications.tick")
async def tick(timestamp: int) -> None:
    load_all_models()
    settings, now = get_settings(), SystemClock().now()
    db = Database(settings.database_url)
    try:
        async with db.sessionmaker() as s:
            if now.minute % 5 == 0:
                await plan_nudges(s, now)
            if (now.hour, now.minute) == (22, 10):  # 03:10 in Karachi
                await purge_old(s, now)
            await dispatch(s, settings, now, make_email_sender(settings))
    finally:
        await db.dispose()
