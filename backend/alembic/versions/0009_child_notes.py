"""what Noor remembers about a child, and the choice to let it read a parent's chats

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

CONSENTS = (
    "'terms', 'privacy', 'child_data_processing', 'ai_assistant', 'voice_input', 'notifications_push', "
    "'notifications_email', 'research_pilot', 'caregiver_acknowledgement', 'chat_quality_review', 'youtube_embeds', 'district_insights'"
)
DOCS = (
    "'terms', 'privacy', 'child_data_notice', 'ai_notice', 'voice_notice', 'caregiver_notice', 'research_consent', "
    "'notifications_notice', 'youtube_notice', 'district_notice'"
)
CHECKS = (
    ("consents", "ck_consents_type", "consent_type", CONSENTS, "chat_insights"),
    ("legal_documents", "ck_legal_documents_doc_type", "doc_type", DOCS, "memory_notice"),
)


def _checks(added: bool) -> None:
    for table, name, col, values, new in CHECKS:
        op.drop_constraint(op.f(name), table, type_="check")
        op.create_check_constraint(op.f(name), table, f"{col} IN ({values}{f', {new!r}' if added else ''})")


def upgrade() -> None:
    _checks(added=True)
    op.add_column("month_reviews", sa.Column("analysed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "child_notes",
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("value", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("child_id", sa.Uuid(), nullable=False),
        sa.Column("household_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("kind IN ('need', 'likes', 'time')", name=op.f("ck_child_notes_kind")),
        sa.CheckConstraint("status IN ('active', 'removed')", name=op.f("ck_child_notes_status")),
        sa.ForeignKeyConstraint(
            ["child_id"], ["children.id"], name=op.f("fk_child_notes_child_id_children"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["household_id"],
            ["households.id"],
            name=op.f("fk_child_notes_household_id_households"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["household_members.id"],
            name=op.f("fk_child_notes_owner_id_household_members"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_child_notes")),
    )
    op.create_index(op.f("ix_child_notes_child_id"), "child_notes", ["child_id"])
    op.create_index(op.f("ix_child_notes_owner_id"), "child_notes", ["owner_id"])
    op.create_index(
        "uq_child_notes_value",
        "child_notes",
        ["child_id", "kind", "value", "owner_id"],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )


def downgrade() -> None:
    op.drop_table("child_notes")
    op.drop_column("month_reviews", "analysed_at")
    op.execute("DELETE FROM consents WHERE consent_type = 'chat_insights'")
    op.execute("DELETE FROM legal_documents WHERE doc_type = 'memory_notice'")
    _checks(added=False)
