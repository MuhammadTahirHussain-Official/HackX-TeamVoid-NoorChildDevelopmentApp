"""Identity tables (§8.2)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, LargeBinary, String, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, CITEXT
from sqlalchemy.orm import Mapped, mapped_column

from nour.core.db import Base
from nour.core.ids import new_id

PLATFORM_ROLES = ("parent", "content_editor", "clinical_reviewer", "translator", "admin", "district_officer")
STAFF_ROLES = frozenset({"content_editor", "clinical_reviewer", "translator", "admin"})
# Outside partner: reads approved district reports and nothing else, so never part of STAFF_ROLES.
OFFICER = "district_officer"
USER_STATUSES = ("pending_verification", "active", "locked", "deleted")
AGE_BANDS = ("16-17", "18-24", "25-34", "35-44", "45+")
LOCALES = ("ur", "ur-Latn", "en")
GENDERS = ("female", "male", "neutral")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("email IS NOT NULL OR phone_e164 IS NOT NULL", name="email_or_phone"),
        CheckConstraint(r"phone_e164 ~ '^\+[1-9][0-9]{7,14}$'", name="phone_e164_format"),
        CheckConstraint("char_length(display_name) BETWEEN 1 AND 60", name="display_name_len"),
        CheckConstraint(_in("platform_role", PLATFORM_ROLES), name="platform_role"),
        CheckConstraint(_in("status", USER_STATUSES), name="status"),
        CheckConstraint(_in("age_band", AGE_BANDS), name="age_band"),
        CheckConstraint(_in("preferred_locale", LOCALES), name="locale"),
        CheckConstraint(_in("gender_for_grammar", GENDERS), name="gender"),
        CheckConstraint("ui_mode IN ('standard', 'simple')", name="ui_mode"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    email: Mapped[str | None] = mapped_column(CITEXT, unique=True)
    phone_e164: Mapped[str | None] = mapped_column(String(16), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(String(60))
    gender_for_grammar: Mapped[str] = mapped_column(String(8), default="neutral")
    age_band: Mapped[str] = mapped_column(String(8))
    preferred_locale: Mapped[str] = mapped_column(String(8), default="ur")
    ui_mode: Mapped[str] = mapped_column(String(8), default="standard")
    read_aloud: Mapped[bool] = mapped_column(default=False)
    platform_role: Mapped[str] = mapped_column(String(24), default="parent")
    status: Mapped[str] = mapped_column(String(24), default="pending_verification")
    email_verified_at: Mapped[datetime | None]
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None]
    last_login_at: Mapped[datetime | None]
    deleted_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    @property
    def is_staff(self) -> bool:
        return self.platform_role in STAFF_ROLES

    @property
    def needs_mfa(self) -> bool:
        """Accounts that work with the console or the district page: second step and short sessions."""
        return self.is_staff or self.platform_role == OFFICER

    @property
    def is_verified(self) -> bool:
        return self.email_verified_at is not None


class RefreshToken(Base):
    __tablename__ = "auth_refresh_tokens"
    __table_args__ = (Index("ix_auth_refresh_tokens_user_family", "user_id", "family_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    family_id: Mapped[uuid.UUID]
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    device_label: Mapped[str | None] = mapped_column(String(80))
    mfa: Mapped[bool] = mapped_column(default=False)
    expires_at: Mapped[datetime]
    last_used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    revoke_reason: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class VerificationToken(Base):
    __tablename__ = "verification_tokens"
    __table_args__ = (
        CheckConstraint("purpose IN ('email_verify', 'password_reset', 'phone_otp')", name="purpose"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    purpose: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class UserMfa(Base):
    __tablename__ = "user_mfa"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    enc_totp_secret: Mapped[bytes] = mapped_column(LargeBinary)
    enabled_at: Mapped[datetime | None]
    recovery_codes_hash: Mapped[list[str]] = mapped_column(ARRAY(String(64)), default=list)
    last_used_step: Mapped[int | None] = mapped_column(Integer)
