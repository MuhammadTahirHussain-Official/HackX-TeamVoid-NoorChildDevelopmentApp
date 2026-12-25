"""procrastinate worker app (D-33: the only job queue)."""

from __future__ import annotations

import procrastinate

from nour.config import get_settings


def _conninfo() -> str:
    url = get_settings().database_url
    return url.replace("postgresql+asyncpg://", "postgresql://")


job_app = procrastinate.App(
    connector=procrastinate.PsycopgConnector(conninfo=_conninfo()), import_paths=["nour.tasks"]
)
