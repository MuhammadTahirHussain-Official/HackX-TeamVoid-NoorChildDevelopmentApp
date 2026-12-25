"""Household API schemas (§9.2 M2, M17)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

HouseholdType = Literal["two_parent", "single_parent", "joint_family"]
Relationship = Literal[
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
]
Locale = Literal["ur", "ur-Latn", "en"]
ConsentType = Literal[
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
]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
CityCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$|^OTHER$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HouseholdIn(Strict):
    household_type: HouseholdType
    parent_abroad: bool = False
    relationship: Relationship = "guardian"
    city_code: CityCode | None = None
    primary_locale: Locale = "ur"
    observes_ramadan: bool = False
    include_prayer_blocks: bool = False


class HouseholdPatch(Strict):
    household_type: HouseholdType | None = None
    parent_abroad: bool | None = None
    city_code: CityCode | None = None
    primary_locale: Locale | None = None
    observes_ramadan: bool | None = None
    include_prayer_blocks: bool | None = None


class HouseholdOut(BaseModel):
    id: uuid.UUID
    household_type: str
    parent_abroad: bool
    timezone: str
    city_code: str | None
    primary_locale: str
    observes_ramadan: bool
    include_prayer_blocks: bool
    data_mode: str
    status: str
    my_member_id: uuid.UUID
    my_role: str
    my_status: str


class MemberOut(BaseModel):
    id: uuid.UUID
    display_name: str
    relationship: str
    household_role: str
    status: str
    account_state: str
    is_me: bool
    plan_participant: bool
    can_run: list[str]
    removal_effective_at: datetime | None = None
    removal_objected: bool = False


class OfflineMemberIn(Strict):
    display_name: Name
    relationship: Relationship
    role: Literal["co_guardian", "caregiver"]
    plan_participant: bool = True


class InviteIn(Strict):
    role: Literal["co_guardian", "caregiver"]
    relationship: Relationship
    channel: Literal["whatsapp_link", "qr", "copy_link", "email"] = "copy_link"
    proposed_name: Name | None = None
    claims_member_id: uuid.UUID | None = None


class InviteOut(BaseModel):
    id: uuid.UUID
    proposed_role: str
    proposed_relationship: str
    proposed_name: str | None
    expires_at: datetime
    status: str


class InviteListOut(InviteOut):
    code: str | None  # only for the adult who made the invite


class InviteCreatedOut(InviteOut):
    code: str
    link_path: str


class InvitePreviewOut(BaseModel):
    household_type: str
    invited_by: str
    proposed_role: str
    proposed_relationship: str
    expires_at: datetime
    requires_age_attestation: bool


class AcceptIn(Strict):
    confirm_16_plus: bool = False


class RemovalIn(Strict):
    mode: Literal["notice", "safety"]
    reason_code: Literal["separation", "safety_concern", "no_longer_helping", "other"] = "other"


class TransferIn(Strict):
    member_id: uuid.UUID


class ConsentItemIn(Strict):
    consent_type: ConsentType
    granted: bool
    document_version: int = Field(ge=1)
    shown_locale: Locale
    method: Literal["tap", "voice"] = "tap"


class ConsentsIn(Strict):
    items: list[ConsentItemIn] = Field(min_length=1, max_length=12)


class ConsentStateOut(BaseModel):
    consent_type: str
    granted: bool | None
    document_type: str
    current_version: int
    decided_version: int | None
    decided_at: datetime | None
    needs_decision: bool
    required: bool
    available: bool


class LegalOut(BaseModel):
    doc_type: str
    version: int
    locale: str
    title: str
    body_md: str
    sha256: str
    review_status: str


class MembershipOut(BaseModel):
    household_id: uuid.UUID
    member_id: uuid.UUID
    household_role: str
    status: str
    household_type: str


class MyHouseholdsOut(BaseModel):
    items: list[MembershipOut]
    access_ended: bool


class DataRequestIn(Strict):
    kind: Literal["export", "delete_child", "delete_household"]
    child_id: uuid.UUID | None = None


class DataRequestOut(BaseModel):
    id: uuid.UUID
    kind: str
    status: str
    requested_by_me: bool
    scheduled_for: datetime | None
    objected: bool
    created_at: datetime
    completed_at: datetime | None
    download_path: str | None = None


class ActivityOut(BaseModel):
    action: str
    occurred_at: datetime
    entity_type: str | None


class ActivityPage(BaseModel):
    items: list[ActivityOut]
