"""Household, membership, invites, legal documents, consents (§8.3)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from nour.core.db import Base
from nour.core.ids import new_id
from nour.modules.identity.models import _in

HOUSEHOLD_TYPES = ("two_parent", "single_parent", "joint_family")
ROLES = ("primary_guardian", "co_guardian", "caregiver")
GUARDIAN_ROLES = frozenset({"primary_guardian", "co_guardian"})
MEMBER_STATUSES = ("invited", "active", "removal_pending", "left", "removed")
REMOVAL_MODES = ("voluntary", "notice", "safety")
RELATIONSHIPS = (
    "mother",
    "father",
    "grandmother",
    "grandfather",
    "aunt",
    "uncle",
    "older_sibling",
    "nanny_helper",
    "guardian",
    "other",
)
CAN_RUN = ("parent_ok", "caregiver_ok", "sibling16_ok")
CONSENT_TYPES = (
    "terms",
    "privacy",
    "child_data_processing",
    "ai_assistant",
    "voice_input",
    "notifications_push",
    "notifications_email",
    "research_pilot",
    "caregiver_acknowledgement",
    "chat_quality_review",
    "youtube_embeds",
    "district_insights",
    "chat_insights",
)
DOC_TYPES = (
    "terms",
    "privacy",
    "child_data_notice",
    "ai_notice",
    "voice_notice",
    "caregiver_notice",
    "research_consent",
    "notifications_notice",
    "youtube_notice",
    "district_notice",
    "memory_notice",
)
# consent_type -> legal document that explains it
CONSENT_DOC = {
    "terms": "terms",
    "privacy": "privacy",
    "child_data_processing": "child_data_notice",
    "ai_assistant": "ai_notice",
    "voice_input": "voice_notice",
    "notifications_push": "notifications_notice",
    "notifications_email": "notifications_notice",
    "research_pilot": "research_consent",
    "caregiver_acknowledgement": "caregiver_notice",
    "chat_quality_review": "ai_notice",
    "youtube_embeds": "youtube_notice",
    "district_insights": "district_notice",
    "chat_insights": "memory_notice",
}
CITY_CODES = (
    "KHI",
    "LHE",
    "ISB",
    "RWP",
    "FSD",
    "MUX",
    "PEW",
    "QTA",
    "HYD",
    "SKT",
    "GUJ",
    "SGD",
    "BHV",
    "SKZ",
    "LRK",
    "MRD",
    "ATK",
    "ABT",
    "MZJ",
    "SWT",
    "DIK",
    "JHG",
    "SHK",
    "RYK",
    "OKR",
    "KSR",
    "NWS",
    "DGK",
    "GLT",
    "MPK",
    "OTHER",
)


class Household(Base):
    __tablename__ = "households"
    __table_args__ = (
        CheckConstraint(_in("household_type", HOUSEHOLD_TYPES), name="type"),
        CheckConstraint("data_mode IN ('fictional', 'pilot_real')", name="data_mode"),
        CheckConstraint("status IN ('active', 'deletion_pending', 'deleted')", name="status"),
        CheckConstraint(_in("primary_locale", ("ur", "ur-Latn", "en")), name="locale"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    household_type: Mapped[str] = mapped_column(String(16))
    parent_abroad: Mapped[bool] = mapped_column(default=False)
    timezone: Mapped[str] = mapped_column(String(40), default="Asia/Karachi")
    city_code: Mapped[str | None] = mapped_column(String(8))
    primary_locale: Mapped[str] = mapped_column(String(8), default="ur")
    observes_ramadan: Mapped[bool] = mapped_column(default=False)
    include_prayer_blocks: Mapped[bool] = mapped_column(default=False)
    data_mode: Mapped[str] = mapped_column(String(16), default="fictional", server_default="fictional")
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    row_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class Member(Base):
    __tablename__ = "household_members"
    __table_args__ = (
        CheckConstraint(_in("household_role", ROLES), name="role"),
        CheckConstraint(_in("status", MEMBER_STATUSES), name="status"),
        CheckConstraint(_in("relationship", RELATIONSHIPS), name="relationship"),
        CheckConstraint("removal_mode IS NULL OR " + _in("removal_mode", REMOVAL_MODES), name="removal_mode"),
        Index(
            "uq_household_members_household_user",
            "household_id",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
        Index("ix_household_members_user", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    household_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    display_name: Mapped[str] = mapped_column(String(60))
    relationship: Mapped[str] = mapped_column(String(20))
    household_role: Mapped[str] = mapped_column(String(20))
    plan_participant: Mapped[bool] = mapped_column(default=True)
    can_run: Mapped[list[str]] = mapped_column(ARRAY(String(16)), default=list)
    status: Mapped[str] = mapped_column(String(20), default="active")
    removal_mode: Mapped[str | None] = mapped_column(String(10))
    removal_reason_code: Mapped[str | None] = mapped_column(String(32))
    removal_requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("household_members.id"))
    removal_requested_at: Mapped[datetime | None]
    removal_effective_at: Mapped[datetime | None]
    removal_objected_at: Mapped[datetime | None]
    joined_at: Mapped[datetime | None]
    left_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    @property
    def is_guardian(self) -> bool:
        return self.household_role in GUARDIAN_ROLES

    @property
    def account_state(self) -> str:
        if self.user_id is not None:
            return "active"
        return "proxy" if self.is_guardian else "offline"


class Invite(Base):
    __tablename__ = "household_invites"
    __table_args__ = (
        CheckConstraint("proposed_role IN ('co_guardian', 'caregiver')", name="role"),
        CheckConstraint("channel IN ('whatsapp_link', 'qr', 'copy_link', 'email')", name="channel"),
        CheckConstraint(_in("proposed_relationship", RELATIONSHIPS), name="relationship"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    household_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"))
    invited_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("household_members.id", ondelete="CASCADE"))
    channel: Mapped[str] = mapped_column(String(16), default="copy_link")
    proposed_role: Mapped[str] = mapped_column(String(16))
    proposed_relationship: Mapped[str] = mapped_column(String(20))
    proposed_name: Mapped[str | None] = mapped_column(String(60))
    # Invite that lets a proxy guardian / offline caregiver placeholder claim its member row (D-05).
    claims_member_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("household_members.id", ondelete="CASCADE")
    )
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    accepted_at: Mapped[datetime | None]
    accepted_member_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("household_members.id"))
    revoked_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LegalDocument(Base):
    __tablename__ = "legal_documents"
    __table_args__ = (
        UniqueConstraint("doc_type", "version", "locale", name="uq_legal_documents_type_version_locale"),
        CheckConstraint(_in("doc_type", DOC_TYPES), name="doc_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    doc_type: Mapped[str] = mapped_column(String(24))
    version: Mapped[int] = mapped_column(Integer)
    locale: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(200))
    body_md: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    review_status: Mapped[str] = mapped_column(String(24), default="sample_unapproved")
    published_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Consent(Base):
    """Append-only: the latest row per (user, household, consent_type) is the current decision."""

    __tablename__ = "consents"
    __table_args__ = (
        CheckConstraint(_in("consent_type", CONSENT_TYPES), name="type"),
        CheckConstraint("method IN ('tap', 'voice')", name="method"),
        Index("ix_consents_lookup", "household_id", "user_id", "consent_type", "decided_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    household_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    child_id: Mapped[uuid.UUID | None]
    consent_type: Mapped[str] = mapped_column(String(32))
    legal_document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("legal_documents.id"))
    document_version: Mapped[int | None] = mapped_column(Integer)
    granted: Mapped[bool]
    decided_at: Mapped[datetime]
    shown_locale: Mapped[str] = mapped_column(String(8))
    method: Mapped[str] = mapped_column(String(8), default="tap")
    # Tie-breaker when two decisions share `decided_at` (frozen clocks, double taps).
    recorded_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
