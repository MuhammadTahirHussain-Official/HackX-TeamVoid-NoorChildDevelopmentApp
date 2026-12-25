"""Authorisation policy (§3.3, §15.3): the single `can(actor, action, resource) -> Decision`.

Rules of thumb (§9.1): a resource of another household, or another adult's private data → 404 (existence is not
revealed); a forbidden action on a visible resource → 403. Guardians are equal (D-03): primary and co-guardian
have identical rights. Staff roles never grant household access.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import StrEnum


class Action(StrEnum):
    HOUSEHOLD_READ = "household.read"
    HOUSEHOLD_UPDATE = "household.update"
    MEMBER_LIST = "member.list"
    MEMBER_ADD_OFFLINE = "member.add_offline"
    MEMBER_REMOVE = "member.remove"
    REMOVAL_CANCEL = "member.removal_cancel"
    REMOVAL_OBJECT = "member.removal_object"
    LEAVE = "member.leave"
    PRIMARY_TRANSFER = "member.primary_transfer"
    INVITE_CREATE = "invite.create"
    INVITE_LIST = "invite.list"
    INVITE_REVOKE = "invite.revoke"
    CONSENT_READ = "consent.read"
    CONSENT_WRITE = "consent.write"
    EXPORT = "data.export"
    DATA_DELETE_REQUEST = "data.delete_request"
    DATA_REQUEST_READ = "data.request_read"
    DATA_REQUEST_OBJECT = "data.request_object"
    DATA_REQUEST_CANCEL = "data.request_cancel"
    CHILD_READ = "child.read"
    CHILD_WRITE = "child.write"
    PLAN_MANAGE = "plan.manage"
    ASSISTANT_USE = "assistant.use"
    PRIVATE_READ = "private.read"
    CHILD_SUGGEST = "child.suggest"
    ROUTINE_OWN = "routine.own"
    ROUTINE_ESTIMATE = "routine.estimate"
    FREE_BUSY_READ = "routine.free_busy"
    CALENDAR_WRITE = "calendar.write"


GUARDIAN_ONLY = frozenset(
    {
        Action.HOUSEHOLD_UPDATE,
        Action.MEMBER_ADD_OFFLINE,
        Action.MEMBER_REMOVE,
        Action.REMOVAL_CANCEL,
        Action.PRIMARY_TRANSFER,
        Action.INVITE_CREATE,
        Action.INVITE_LIST,
        Action.INVITE_REVOKE,
        Action.DATA_DELETE_REQUEST,
        Action.DATA_REQUEST_OBJECT,
        Action.CHILD_WRITE,
        Action.PLAN_MANAGE,
        Action.ROUTINE_ESTIMATE,
    }
)
# What a guardian under a 7-day removal notice may still do: see, export, object, leave (§17.10).
DURING_NOTICE = frozenset(
    {
        Action.HOUSEHOLD_READ,
        Action.MEMBER_LIST,
        Action.CONSENT_READ,
        Action.CONSENT_WRITE,
        Action.EXPORT,
        Action.REMOVAL_OBJECT,
        Action.LEAVE,
        Action.DATA_REQUEST_READ,
        Action.PRIVATE_READ,
    }
)
CONSENT_NEEDED = {
    Action.ASSISTANT_USE: "ai_assistant",
}
GUARDIAN_ROLES = frozenset({"primary_guardian", "co_guardian"})
VISIBLE_STATUSES = frozenset({"active", "removal_pending"})


@dataclass(frozen=True)
class MemberView:
    member_id: uuid.UUID
    household_id: uuid.UUID
    user_id: uuid.UUID | None
    role: str
    status: str
    consents: frozenset[str] = field(default_factory=frozenset)

    @property
    def is_guardian(self) -> bool:
        return self.role in GUARDIAN_ROLES


@dataclass(frozen=True)
class Resource:
    household_id: uuid.UUID | None = None
    owner_user_id: uuid.UUID | None = None  # private data (chats, routine detail, wellbeing)
    member: MemberView | None = None  # target member (removal, objection, transfer)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    status: int = 200
    code: str = "ok"

    def __bool__(self) -> bool:
        return self.allowed


ALLOW = Decision(True)
HIDDEN = Decision(False, 404, "not_found")


def forbid(code: str = "forbidden") -> Decision:
    return Decision(False, 403, code)


def can(actor: MemberView | None, action: Action, resource: Resource | None = None) -> Decision:
    res = resource or Resource()
    if actor is None or actor.status not in VISIBLE_STATUSES:
        return HIDDEN
    if res.household_id is not None and res.household_id != actor.household_id:
        return HIDDEN
    if res.member is not None and res.member.household_id != actor.household_id:
        return HIDDEN
    if action is Action.PRIVATE_READ:
        return ALLOW if res.owner_user_id is not None and res.owner_user_id == actor.user_id else HIDDEN
    if actor.status == "removal_pending" and action not in DURING_NOTICE:
        return forbid("removal_pending")
    if action in GUARDIAN_ONLY and not actor.is_guardian:
        return forbid("guardian_only")
    if action is Action.REMOVAL_OBJECT:
        return ALLOW if res.member is not None and res.member.member_id == actor.member_id else forbid()
    if action is Action.MEMBER_REMOVE and res.member is not None and res.member.member_id == actor.member_id:
        return forbid("use_leave")
    if action in (Action.CHILD_READ, Action.CHILD_WRITE, Action.CHILD_SUGGEST):
        needed = "child_data_processing" if actor.is_guardian else "caregiver_acknowledgement"
        return ALLOW if needed in actor.consents else forbid("consent_required")
    needed_consent = CONSENT_NEEDED.get(action)
    if needed_consent is not None and needed_consent not in actor.consents:
        return forbid("consent_required")
    return ALLOW
