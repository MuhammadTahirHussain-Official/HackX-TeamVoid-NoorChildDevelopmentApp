"""month reviews, district reports and the choice to share

Revision ID: 0008
Revises: 0007
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

ROLES = "'parent', 'content_editor', 'clinical_reviewer', 'translator', 'admin'"
CONSENTS = (
    "'terms', 'privacy', 'child_data_processing', 'ai_assistant', 'voice_input', 'notifications_push', "
    "'notifications_email', 'research_pilot', 'caregiver_acknowledgement', 'chat_quality_review', 'youtube_embeds'"
)
DOCS = (
    "'terms', 'privacy', 'child_data_notice', 'ai_notice', 'voice_notice', 'caregiver_notice', 'research_consent', "
    "'notifications_notice', 'youtube_notice'"
)
CHECKS = (
    ("users", "ck_users_platform_role", "platform_role", ROLES, "district_officer"),
    ("consents", "ck_consents_type", "consent_type", CONSENTS, "district_insights"),
    ("legal_documents", "ck_legal_documents_doc_type", "doc_type", DOCS, "district_notice"),
)


def _checks(added: bool) -> None:
    for table, name, col, values, new in CHECKS:
        op.drop_constraint(op.f(name), table, type_="check")
        op.create_check_constraint(op.f(name), table, f"{col} IN ({values}{f', {new!r}' if added else ''})")


def upgrade() -> None:
    _checks(added=True)
    op.create_table(
        "month_reviews",
        sa.Column("number", sa.SmallInteger(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("planned", sa.SmallInteger(), nullable=False),
        sa.Column("done", sa.SmallInteger(), nullable=False),
        sa.Column("target_before", sa.SmallInteger(), nullable=False),
        sa.Column("target", sa.SmallInteger(), nullable=False),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("child_id", sa.Uuid(), nullable=False),
        sa.Column("household_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('open', 'continued', 'paused')", name=op.f("ck_month_reviews_status")),
        sa.ForeignKeyConstraint(
            ["child_id"], ["children.id"], name=op.f("fk_month_reviews_child_id_children"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["household_id"],
            ["households.id"],
            name=op.f("fk_month_reviews_household_id_households"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_month_reviews")),
        sa.UniqueConstraint("child_id", "number", name=op.f("uq_month_reviews_child_id")),
    )
    op.create_index(op.f("ix_month_reviews_child_id"), "month_reviews", ["child_id"], unique=False)
    op.create_table(
        "district_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("city_code", sa.String(length=8), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("steps", postgresql.ARRAY(sa.String(length=32)), nullable=False),
        sa.Column("reviewed_by", sa.Uuid(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('draft', 'approved', 'rejected')", name=op.f("ck_district_reports_status")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_district_reports")),
        sa.UniqueConstraint("city_code", "month", name=op.f("uq_district_reports_city_code")),
    )


def downgrade() -> None:
    op.drop_table("district_reports")
    op.drop_index(op.f("ix_month_reviews_child_id"), table_name="month_reviews")
    op.drop_table("month_reviews")
    op.execute("DELETE FROM consents WHERE consent_type = 'district_insights'")
    op.execute("DELETE FROM legal_documents WHERE doc_type = 'district_notice'")
    op.execute("UPDATE users SET platform_role = 'parent' WHERE platform_role = 'district_officer'")
    _checks(added=False)
