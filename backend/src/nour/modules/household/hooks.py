"""Extension points so later modules plug into household life-cycle events without import cycles.

- `child_purge`: hard-delete one child's data (P3+: profile, logs, plans, chat context) when a deletion executes.
- `private_purge`: remove an adult's private data (own routine detail, notes, wellbeing, chats) when they leave or
  are removed (§17.10).
- `consent_withdrawn`: side effects of withdrawing a consent (e.g. purge chats on `ai_assistant`, P8).
- `export_sections`: add sections to a data export (P3+: child profile, plans, logs).
- `due`: time-based work run by `process_due` (lazy on access + periodic job), e.g. the age-out flow (IL-19).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

ChildPurge = Callable[[AsyncSession, uuid.UUID, uuid.UUID | None], Awaitable[None]]
PrivatePurge = Callable[[AsyncSession, uuid.UUID, uuid.UUID], Awaitable[None]]
ConsentWithdrawn = Callable[[AsyncSession, uuid.UUID, uuid.UUID, str], Awaitable[None]]
ExportSection = Callable[[AsyncSession, uuid.UUID, uuid.UUID, bool], Awaitable[tuple[str, Any]]]

child_purge: list[ChildPurge] = []
private_purge: list[PrivatePurge] = []
consent_withdrawn: list[ConsentWithdrawn] = []
export_sections: list[ExportSection] = []
Due = Callable[[AsyncSession, uuid.UUID, Any], Awaitable[bool]]
due: list[Due] = []
