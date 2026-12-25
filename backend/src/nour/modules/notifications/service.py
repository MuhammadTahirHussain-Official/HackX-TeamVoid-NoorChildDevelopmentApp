"""In-app notifications. Payload carries message keys + a deep link only (generic text, T7)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from nour.modules.notifications.models import Notification


def notify(
    session: AsyncSession,
    user_id: uuid.UUID,
    type_: str,
    *,
    link: str | None = None,
    params: dict[str, Any] | None = None,
    urgent: bool = False,
) -> Notification:
    row = Notification(
        user_id=user_id,
        type=type_,
        channel="in_app",
        urgent=urgent,
        payload={"message_key": f"notify.{type_}", "link": link, "params": params or {}},
        status="pending",
    )
    session.add(row)
    return row
