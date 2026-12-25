"""Request/response models (extra=forbid, bounded strings)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Locale = Literal["ur", "ur-Latn", "en"]
AgeBand = Literal["16-17", "18-24", "25-34", "35-44", "45+"]
Gender = Literal["female", "male", "neutral"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=2000)


class RegisterIn(Strict):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)
    display_name: str = Field(min_length=1, max_length=120)
    locale: Locale = "ur"
    age_band: AgeBand
    phone: str | None = Field(default=None, max_length=32)
    gender_for_grammar: Gender = "neutral"


class AcceptedOut(BaseModel):
    status: Literal["accepted"] = "accepted"
    message_key: str


class TokenIn(Strict):
    token: str = Field(min_length=10, max_length=200)


class LoginIn(Strict):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)
    device_label: str | None = Field(default=None, max_length=80)


class OtpRequestIn(Strict):
    phone: str = Field(min_length=6, max_length=32)


class OtpVerifyIn(Strict):
    phone: str = Field(min_length=6, max_length=32)
    code: str = Field(min_length=4, max_length=10)


class SessionOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - OAuth token type, not a secret
    expires_at: datetime
    user: MeOut


class LogoutIn(Strict):
    all_devices: bool = False


class ForgotIn(Strict):
    email: str = Field(min_length=3, max_length=320)


class ResetIn(Strict):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=1, max_length=1024)


class MfaSetupOut(BaseModel):
    otpauth_uri: str
    secret: str


class MfaVerifyIn(Strict):
    code: str = Field(min_length=6, max_length=8)


class MeOut(BaseModel):
    id: uuid.UUID
    email: str | None
    display_name: str
    preferred_locale: Locale
    ui_mode: Literal["standard", "simple"]
    read_aloud: bool
    gender_for_grammar: Gender
    age_band: AgeBand
    platform_role: str
    email_verified: bool
    mfa_enabled: bool = False


class MePatch(Strict):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    preferred_locale: Locale | None = None
    ui_mode: Literal["standard", "simple"] | None = None
    read_aloud: bool | None = None
    gender_for_grammar: Gender | None = None


SessionOut.model_rebuild()
