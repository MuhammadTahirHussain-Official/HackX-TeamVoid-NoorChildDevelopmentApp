"""Helpers for Alembic migrations."""

from __future__ import annotations

from alembic import op
from sqlalchemy.util import await_only


def execute_script(sql: str) -> None:
    """Run a multi-statement SQL script via asyncpg's simple-query protocol (no prepared statement)."""
    driver = op.get_bind().connection.dbapi_connection
    raw = driver.driver_connection  # type: ignore[union-attr]
    await_only(raw.execute(sql))
