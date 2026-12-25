"""Audit helper: `record(...)` is called by every state-changing service function (§15.6).

Rows are append-only (DB trigger + revoked privileges). `changes` holds field names, and values only when they are
not sensitive (no names, no free text, no reasons for safety removal).
"""

from __future__ import annotations

import uuid
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from nour.modules.audit.models import AuditLog


def _request_id() -> str | None:
    rid = structlog.contextvars.get_contextvars().get("request_id")
    return str(rid) if rid else None


def record(
    session: AsyncSession,
    actor: uuid.UUID | None,
    action: str,
    target: tuple[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
    *,
    household_id: uuid.UUID | None = None,
    child_id: uuid.UUID | None = None,
    actor_kind: str | None = None,
) -> AuditLog:
    row = AuditLog(
        actor_user_id=actor,
        actor_kind=actor_kind or ("user" if actor else "system"),
        household_id=household_id,
        child_id=child_id,
        action=action,
        entity_type=target[0] if target else None,
        entity_id=str(target[1]) if target else None,
        request_id=_request_id(),
        changes=meta or {},
    )
    session.add(row)
    return row
