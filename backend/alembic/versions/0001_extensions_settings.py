"""Extensions, app_settings (data_mode gate) and the procrastinate job schema.

Revision ID: 0001
Revises:
"""

from collections.abc import Sequence

import procrastinate.schema
from alembic import op

from nour.core.migration_utils import execute_script

revision: str = "0001"
down_revision: str | None = None
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    for ext in ("vector", "pg_trgm", "citext", "btree_gist"):
        op.execute(f"CREATE EXTENSION IF NOT EXISTS {ext}")
    op.execute(
        """
        CREATE TABLE app_settings (
            id smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
            data_mode text NOT NULL DEFAULT 'fictional' CHECK (data_mode IN ('fictional', 'pilot_real')),
            ethics_approval_ref text,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("INSERT INTO app_settings (id) VALUES (1)")
    # AR-07: pilot_real is impossible until an ethics approval reference is recorded (pilot gate §15.7).
    op.execute(
        "ALTER TABLE app_settings ADD CONSTRAINT ck_app_settings_pilot_needs_ethics "
        "CHECK (data_mode = 'fictional' OR ethics_approval_ref IS NOT NULL)"
    )
    execute_script(procrastinate.schema.SchemaManager.get_schema())


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS app_settings")
