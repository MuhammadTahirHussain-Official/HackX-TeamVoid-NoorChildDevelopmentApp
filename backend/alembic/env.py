"""Async Alembic environment. URL from NOUR_MIGRATE_URL or settings.database_url."""

from __future__ import annotations

import asyncio
import os

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from nour.config import get_settings
from nour.core.db import Base
from nour.models import load_all_models

load_all_models()
target_metadata = Base.metadata


def _url() -> str:
    return os.environ.get("NOUR_MIGRATE_URL") or get_settings().database_url


def include_object(obj: object, name: str | None, type_: str, reflected: bool, compare_to: object) -> bool:
    """Ignore objects that are not modelled in SQLAlchemy (procrastinate tables, app_settings, raw SQL)."""
    return not (reflected and compare_to is None)


def _run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


async def _main() -> None:
    engine = create_async_engine(_url())
    async with engine.connect() as conn:
        await conn.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(_main())
