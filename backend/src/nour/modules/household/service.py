"""Household use cases (M2, M17 basic): households, equal guardians, invites, offline/proxy members, consents,
separation flows (leave, 7-day notice, safety removal), data requests (export, child/household deletion).

Every state change writes an audit row (`core.audit.record`). Time-based effects (notice expiry, deletion after the
cooling-off) are applied by `process_due`, run lazily on every household access and by the periodic worker job, so
the outcome never depends on the worker being up.
"""

from __future__ import annotations

import hmac
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from nour.config import Settings
from nour.core import audit, crypto
from nour.core.clock import Clock
from nour.core.errors import ProblemError
from nour.core.ids import new_id
from nour.core.policy import Action, MemberView, Resource, can
from nour.core.ratelimit import EXPORT_HOUSEHOLD, INVITE_ATTEMPT, INVITE_CREATE, RateLimiter
from nour.modules.audit.models import AuditLog, DataRequest
from nour.modules.household import hooks, legal
from nour.modules.household.models import (
    CONSENT_DOC,
    GUARDIAN_ROLES,
    Consent,
    Household,
    Invite,
    Member,
)
from nour.modules.household.schemas import (
    ConsentItemIn,
    DataRequestIn,
    HouseholdIn,
    HouseholdPatch,
    InviteIn,
    OfflineMemberIn,
    RemovalIn,
)
from nour.modules.identity.models import RefreshToken, User
from nour.modules.notifications.service import notify

MAX_MEMBERS = 8
MAX_GUARDIANS = 2
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
CODE_LEN = 8
LIVE = ("active", "removal_pending")
EXPORT_TTL = timedelta(hours=24)

# §3.6: which consents apply to which role; P2-only items are not available in the MVP.
GUARDIAN_CONSENTS = (
    "terms",
    "privacy",
    "child_data_processing",
    "ai_assistant",
    "voice_input",
    "notifications_push",
    "notifications_email",
    "youtube_embeds",
    "district_insights",
    "chat_insights",
)
CAREGIVER_CONSENTS = (
    "terms",
    "privacy",
    "caregiver_acknowledgement",
    "ai_assistant",
    "voice_input",
    "notifications_push",
    "notifications_email",
    "youtube_embeds",
)
REQUIRED = {
    "guardian": ("terms", "privacy", "child_data_processing"),
    "caregiver": ("terms", "privacy", "caregiver_acknowledgement"),
}
NOT_AVAILABLE = ("research_pilot", "chat_quality_review")


def problem(status: int, code: str, title: str) -> ProblemError:
    return ProblemError(status, title, code=code, extra={"message_key": f"household.error.{code}"})


def normalise_code(raw: str) -> str:
    return "".join(ch for ch in raw.upper() if ch.isalnum())


def invite_code(key: bytes, invite_id: uuid.UUID) -> str:
    """Made from the invite's id with the server's secret key: it can be shown again, but the database never holds it."""
    n = int.from_bytes(hmac.digest(key, b"invite-code:" + invite_id.bytes, "sha256"))
    return "".join(CODE_ALPHABET[n // len(CODE_ALPHABET) ** i % len(CODE_ALPHABET)] for i in range(CODE_LEN))


@dataclass
class Ctx:
    user: User
    household: Household
    member: Member
    view: MemberView


def view_of(member: Member, consents: frozenset[str] = frozenset()) -> MemberView:
    return MemberView(
        member.id, member.household_id, member.user_id, member.household_role, member.status, consents
    )


class HouseholdService:
    def __init__(self, session: AsyncSession, settings: Settings, clock: Clock, limiter: RateLimiter) -> None:
        self.s = session
        self.settings = settings
        self.clock = clock
        self.limiter = limiter

    def now(self) -> datetime:
        return self.clock.now()

    @property
    def notice(self) -> timedelta:
        return timedelta(days=self.settings.notice_period_days)

    # ------------------------------------------------------------------ context + policy
    async def live_membership(self, user_id: uuid.UUID) -> Member | None:
        member: Member | None = await self.s.scalar(
            select(Member).where(Member.user_id == user_id, Member.status.in_(LIVE)).limit(1)
        )
        return member

    async def granted_consents(self, household_id: uuid.UUID, user_id: uuid.UUID) -> frozenset[str]:
        latest = await self._latest_consents(household_id, user_id)
        return frozenset(t for t, row in latest.items() if row.granted)

    async def context(self, household_id: uuid.UUID, user: User, action: Action) -> Ctx:
        await self.process_due(household_id)
        household = await self.s.get(Household, household_id)
        member = await self.s.scalar(
            select(Member).where(
                Member.household_id == household_id, Member.user_id == user.id, Member.status.in_(LIVE)
            )
        )
        if household is None or household.status == "deleted" or member is None:
            raise problem(404, "not_found", "Not found")
        view = view_of(member, await self.granted_consents(household_id, user.id))
        self.enforce(view, action)
        return Ctx(user, household, member, view)

    @staticmethod
    def enforce(view: MemberView | None, action: Action, resource: Resource | None = None) -> None:
        decision = can(view, action, resource)
        if not decision.allowed:
            title = "Not found" if decision.status == 404 else "Not allowed"
            raise problem(decision.status, decision.code, title)

    async def _member_in(self, household_id: uuid.UUID, member_id: uuid.UUID) -> Member:
        member = await self.s.get(Member, member_id)
        if member is None or member.household_id != household_id or member.status in ("left", "removed"):
            raise problem(404, "not_found", "Not found")
        return member

    async def _members(self, household_id: uuid.UUID, statuses: tuple[str, ...] = LIVE) -> list[Member]:
        rows = await self.s.scalars(
            select(Member)
            .where(Member.household_id == household_id, Member.status.in_(statuses))
            .order_by(Member.created_at, Member.id)
        )
        return list(rows)

    async def _other_guardians_with_account(self, ctx_member: Member) -> list[Member]:
        return [
            m
            for m in await self._members(ctx_member.household_id, ("active",))
            if m.id != ctx_member.id and m.is_guardian and m.user_id is not None
        ]

    async def _notify_guardians(
        self,
        household_id: uuid.UUID,
        type_: str,
        *,
        except_member: uuid.UUID | None = None,
        link: str | None = None,
    ) -> None:
        for m in await self._members(household_id):
            if m.is_guardian and m.user_id is not None and m.id != except_member:
                notify(self.s, m.user_id, type_, link=link)

    # ------------------------------------------------------------------ memberships
    async def my_memberships(self, user: User) -> tuple[list[tuple[Member, Household]], bool]:
        member = await self.live_membership(user.id)
        if member is not None:
            await self.process_due(member.household_id)
        rows = (
            await self.s.execute(
                select(Member, Household)
                .join(Household, Household.id == Member.household_id)
                .where(Member.user_id == user.id, Member.status.in_(LIVE), Household.status != "deleted")
            )
        ).all()
        ended = False
        if not rows:
            ended = (
                await self.s.scalar(
                    select(func.count())
                    .select_from(Member)
                    .where(Member.user_id == user.id, Member.status == "removed")
                )
                or 0
            ) > 0
        return [(m, h) for m, h in rows], ended

    # ------------------------------------------------------------------ household
    @staticmethod
    def _no_staff(user: User) -> None:
        # Staff accounts never hold household access (§15.3); staff use a separate parent account if needed.
        if user.needs_mfa:
            raise problem(403, "staff_account", "Staff accounts cannot join a family")

    def _verified(self, user: User) -> None:
        if self.settings.email_verification and not user.is_verified:  # off only in a local demo
            raise problem(403, "email_unverified", "Verify your email first")

    async def create_household(self, user: User, data: HouseholdIn) -> tuple[Household, Member]:
        self._no_staff(user)
        self._verified(user)
        if await self.live_membership(user.id) is not None:
            raise problem(409, "already_in_household", "You already belong to a family")
        household = Household(
            household_type=data.household_type,
            parent_abroad=data.parent_abroad,
            city_code=data.city_code,
            primary_locale=data.primary_locale,
            observes_ramadan=data.observes_ramadan,
            include_prayer_blocks=data.include_prayer_blocks,
            data_mode="fictional",
            created_by=user.id,
        )
        self.s.add(household)
        await self.s.flush()
        member = Member(
            household_id=household.id,
            user_id=user.id,
            display_name=user.display_name,
            relationship=data.relationship,
            household_role="primary_guardian",
            can_run=["parent_ok"],
            status="active",
            joined_at=self.now(),
        )
        self.s.add(member)
        await self.s.flush()
        audit.record(
            self.s,
            user.id,
            "household.create",
            ("household", household.id),
            {"household_type": data.household_type, "parent_abroad": data.parent_abroad},
            household_id=household.id,
        )
        await self.s.commit()
        return household, member

    async def update_household(self, ctx: Ctx, patch: HouseholdPatch) -> Household:
        changes = patch.model_dump(exclude_unset=True)
        changed: dict[str, Any] = {}
        for key, value in changes.items():
            if value is None and key != "city_code":
                continue
            if getattr(ctx.household, key) != value:
                setattr(ctx.household, key, value)
                changed[key] = value
        if changed:
            ctx.household.row_version += 1
            # Values here are coded enums/flags (non-sensitive), so they are kept in the audit row.
            audit.record(
                self.s,
                ctx.user.id,
                "household.update",
                ("household", ctx.household.id),
                changed,
                household_id=ctx.household.id,
            )
            # Re-plan on type change is wired by the planner module (P4) through the plan generation trigger.
        await self.s.commit()
        return ctx.household

    # ------------------------------------------------------------------ members
    async def list_members(self, ctx: Ctx) -> list[Member]:
        return await self._members(ctx.household.id)

    async def _check_capacity(self, household_id: uuid.UUID, *, guardian: bool) -> None:
        members = await self._members(household_id)
        if len(members) >= MAX_MEMBERS:
            raise problem(409, "member_limit", "This family already has the most members allowed")
        if guardian and sum(1 for m in members if m.is_guardian) >= MAX_GUARDIANS:
            raise problem(409, "guardian_limit", "A family can have two guardians")

    async def add_offline(self, ctx: Ctx, data: OfflineMemberIn) -> Member:
        guardian = data.role == "co_guardian"
        await self._check_capacity(ctx.household.id, guardian=guardian)
        member = Member(
            household_id=ctx.household.id,
            user_id=None,
            display_name=data.display_name,
            relationship=data.relationship,
            household_role=data.role,
            plan_participant=data.plan_participant,
            can_run=["parent_ok"] if guardian else ["caregiver_ok"],
            status="active",
            joined_at=self.now(),
        )
        self.s.add(member)
        await self.s.flush()
        audit.record(
            self.s,
            ctx.user.id,
            "member.add_offline",
            ("member", member.id),
            {"role": data.role, "relationship": data.relationship},
            household_id=ctx.household.id,
        )
        await self.s.commit()
        return member

    # ------------------------------------------------------------------ invites
    @staticmethod
    def invite_status(invite: Invite, now: datetime) -> str:
        if invite.accepted_at is not None:
            return "accepted"
        if invite.revoked_at is not None:
            return "revoked"
        if invite.expires_at <= now:
            return "expired"
        return "pending"

    async def create_invite(self, ctx: Ctx, data: InviteIn) -> tuple[Invite, str]:
        guardian = data.role == "co_guardian"
        if data.claims_member_id is not None:
            target = await self._member_in(ctx.household.id, data.claims_member_id)
            if target.user_id is not None or target.household_role != data.role:
                raise problem(422, "invalid_claim", "That member already has an account")
        else:
            await self._check_capacity(ctx.household.id, guardian=guardian)
        self.limiter.hit(INVITE_CREATE, str(ctx.household.id))
        invite_id = new_id()
        code = invite_code(crypto.data_key(self.settings), invite_id)
        invite = Invite(
            id=invite_id,
            household_id=ctx.household.id,
            invited_by=ctx.member.id,
            channel=data.channel,
            proposed_role=data.role,
            proposed_relationship=data.relationship,
            proposed_name=data.proposed_name,
            code_hash=crypto.token_hash(code),
            expires_at=self.now() + timedelta(days=self.settings.invite_ttl_days),
            claims_member_id=data.claims_member_id,
        )
        self.s.add(invite)
        await self.s.flush()
        audit.record(
            self.s,
            ctx.user.id,
            "invite.create",
            ("invite", invite.id),
            {"role": data.role, "channel": data.channel},
            household_id=ctx.household.id,
        )
        await self.s.commit()
        return invite, code

    def code_of(self, ctx: Ctx, invite: Invite) -> str | None:
        """Only for the adult who made it: a guardian who is being removed must not find a way back in (§3.6)."""
        code = invite_code(crypto.data_key(self.settings), invite.id)
        known = invite.invited_by == ctx.member.id and crypto.token_hash(code) == invite.code_hash
        return code if known else None

    async def list_invites(self, ctx: Ctx) -> list[Invite]:
        rows = await self.s.scalars(
            select(Invite)
            .where(
                Invite.household_id == ctx.household.id,
                Invite.accepted_at.is_(None),
                Invite.revoked_at.is_(None),
                Invite.expires_at > self.now(),
            )
            .order_by(Invite.created_at)
        )
        return list(rows)

    async def revoke_invite(self, ctx: Ctx, invite_id: uuid.UUID) -> None:
        invite = await self.s.get(Invite, invite_id)
        if invite is None or invite.household_id != ctx.household.id:
            raise problem(404, "not_found", "Not found")
        if invite.accepted_at is not None:
            raise problem(409, "invite_used", "This invite was already used")
        if invite.revoked_at is None:
            invite.revoked_at = self.now()
            audit.record(
                self.s, ctx.user.id, "invite.revoke", ("invite", invite.id), household_id=ctx.household.id
            )
        await self.s.commit()

    async def _usable_invite(self, user: User, raw_code: str) -> Invite:
        self.limiter.hit(INVITE_ATTEMPT, str(user.id))
        code = normalise_code(raw_code)
        invite = None
        if len(code) == CODE_LEN:
            invite = await self.s.scalar(select(Invite).where(Invite.code_hash == crypto.token_hash(code)))
        if invite is None:
            raise problem(404, "invite_not_found", "This invite code is not valid")
        await self.process_due(invite.household_id)
        state = self.invite_status(invite, self.now())
        if state != "pending":
            invite.attempts += 1
            await self.s.commit()
            raise problem(410, f"invite_{state}", "This invite can no longer be used")
        inviter = await self.s.get(Member, invite.invited_by)
        household = await self.s.get(Household, invite.household_id)
        if inviter is None or inviter.status != "active" or household is None or household.status != "active":
            raise problem(410, "invite_revoked", "This invite can no longer be used")
        return invite

    async def preview_invite(self, user: User, raw_code: str) -> tuple[Invite, Household, Member]:
        invite = await self._usable_invite(user, raw_code)
        household = await self.s.get(Household, invite.household_id)
        inviter = await self.s.get(Member, invite.invited_by)
        assert household is not None
        assert inviter is not None
        return invite, household, inviter

    async def accept_invite(self, user: User, raw_code: str, confirm_16_plus: bool) -> Member:
        self._no_staff(user)
        self._verified(user)
        invite = await self._usable_invite(user, raw_code)
        current = await self.live_membership(user.id)
        if current is not None:
            raise problem(409, "already_in_household", "You already belong to a family")
        if invite.proposed_role == "caregiver" and not confirm_16_plus:
            raise problem(422, "age_attestation_required", "Helpers must be 16 or older")
        now = self.now()
        member: Member | None = None
        if invite.claims_member_id is not None:
            member = await self.s.get(Member, invite.claims_member_id)
            if member is None or member.status not in LIVE or member.user_id is not None:
                raise problem(410, "invite_revoked", "This invite can no longer be used")
            member.user_id = user.id
            member.display_name = user.display_name
            member.joined_at = now
        else:
            await self._check_capacity(invite.household_id, guardian=invite.proposed_role == "co_guardian")
            guardian = invite.proposed_role == "co_guardian"
            member = Member(
                household_id=invite.household_id,
                user_id=user.id,
                display_name=user.display_name,
                relationship=invite.proposed_relationship,
                household_role=invite.proposed_role,  # the invitee cannot choose their own role (FR-HH-03)
                can_run=["parent_ok"] if guardian else ["caregiver_ok"],
                status="active",
                joined_at=now,
            )
            self.s.add(member)
            await self.s.flush()
        invite.accepted_at = now
        invite.accepted_member_id = member.id
        audit.record(
            self.s,
            user.id,
            "invite.accept",
            ("invite", invite.id),
            {"role": member.household_role, "age_attested": confirm_16_plus},
            household_id=invite.household_id,
        )
        await self._notify_guardians(
            invite.household_id, "member_joined", except_member=member.id, link="/family"
        )
        await self.s.commit()
        return member

    # ------------------------------------------------------------------ separation
    async def _revoke_member_access(self, member: Member, reason: str) -> None:
        now = self.now()
        await self.s.execute(
            update(Invite)
            .where(Invite.invited_by == member.id, Invite.accepted_at.is_(None), Invite.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        if member.user_id is not None:
            await self.s.execute(
                update(RefreshToken)
                .where(RefreshToken.user_id == member.user_id, RefreshToken.revoked_at.is_(None))
                .values(revoked_at=now, revoke_reason=reason)
            )
            for purge in hooks.private_purge:
                await purge(self.s, member.household_id, member.user_id)

    async def _move_primary_label(self, leaving: Member) -> None:
        if leaving.household_role != "primary_guardian":
            return
        leaving.household_role = "co_guardian"
        others = [
            m
            for m in await self._members(leaving.household_id, ("active",))
            if m.id != leaving.id and m.is_guardian
        ]
        others.sort(key=lambda m: (m.user_id is None, m.joined_at or self.now()))
        if others:
            others[0].household_role = "primary_guardian"

    async def request_removal(self, ctx: Ctx, member_id: uuid.UUID, data: RemovalIn) -> Member:
        target = await self._member_in(ctx.household.id, member_id)
        self.enforce(ctx.view, Action.MEMBER_REMOVE, Resource(member=view_of(target)))
        now = self.now()
        immediate = data.mode == "safety" or not target.is_guardian or target.user_id is None
        if not immediate:
            if target.status == "removal_pending":
                raise problem(409, "removal_already_pending", "A removal notice is already running")
            target.status = "removal_pending"
            target.removal_mode = "notice"
            target.removal_reason_code = data.reason_code
            target.removal_requested_by = ctx.member.id
            target.removal_requested_at = now
            target.removal_effective_at = now + self.notice
            target.removal_objected_at = None
            audit.record(
                self.s,
                ctx.user.id,
                "member.removal_request",
                ("member", target.id),
                {"mode": "notice"},
                household_id=ctx.household.id,
            )
            assert target.user_id is not None
            notify(self.s, target.user_id, "removal_notice", link="/family")
            await self.s.commit()
            return target
        mode = "safety" if data.mode == "safety" else "notice"
        await self._finalise_removal(
            target, mode=mode, by=ctx.member, actor_user=ctx.user.id, now=now, reason=data.reason_code
        )
        await self.s.commit()
        return target

    async def _finalise_removal(
        self,
        target: Member,
        *,
        mode: str,
        by: Member | None,
        actor_user: uuid.UUID | None,
        now: datetime,
        reason: str | None,
    ) -> None:
        target.status = "removed"
        target.removal_mode = mode
        target.removal_reason_code = reason or target.removal_reason_code
        target.removal_requested_by = by.id if by else target.removal_requested_by
        target.removal_requested_at = target.removal_requested_at or now
        target.removal_effective_at = (
            target.removal_effective_at if mode == "notice" and actor_user is None else now
        )
        target.left_at = now
        await self._move_primary_label(target)
        await self._revoke_member_access(target, "membership_removed")
        action = (
            "member.safety_removal"
            if mode == "safety"
            else ("member.removal_execute" if actor_user is None else "member.remove")
        )
        # Reason codes stay out of the audit row for safety removals (T2: neutral, no detail).
        meta = {"mode": mode, "role": target.household_role}
        audit.record(
            self.s, actor_user, action, ("member", target.id), meta, household_id=target.household_id
        )
        if target.user_id is not None:
            notify(self.s, target.user_id, "membership_ended")

    async def cancel_removal(self, ctx: Ctx, member_id: uuid.UUID) -> Member:
        target = await self._member_in(ctx.household.id, member_id)
        if target.id == ctx.member.id:
            raise problem(403, "forbidden", "Not allowed")
        if target.status != "removal_pending":
            raise problem(409, "no_pending_removal", "There is no removal notice to cancel")
        self._clear_removal(target)
        audit.record(
            self.s, ctx.user.id, "member.removal_cancel", ("member", target.id), household_id=ctx.household.id
        )
        if target.user_id is not None:
            notify(self.s, target.user_id, "removal_cancelled", link="/family")
        await self.s.commit()
        return target

    @staticmethod
    def _clear_removal(target: Member) -> None:
        target.status = "active"
        target.removal_mode = None
        target.removal_reason_code = None
        target.removal_effective_at = None

    async def object_removal(self, ctx: Ctx, member_id: uuid.UUID) -> Member:
        target = await self._member_in(ctx.household.id, member_id)
        self.enforce(ctx.view, Action.REMOVAL_OBJECT, Resource(member=view_of(target)))
        if target.status != "removal_pending":
            raise problem(409, "no_pending_removal", "There is no removal notice to object to")
        requester_id = target.removal_requested_by
        self._clear_removal(target)
        target.removal_objected_at = self.now()
        audit.record(
            self.s,
            ctx.user.id,
            "member.removal_objection",
            ("member", target.id),
            household_id=ctx.household.id,
        )
        requester = await self.s.get(Member, requester_id) if requester_id else None
        if requester is not None and requester.user_id is not None:
            notify(self.s, requester.user_id, "removal_objected", link="/family")
        notify(self.s, ctx.user.id, "removal_objection_recorded", link="/family")
        await self.s.commit()
        return target

    async def leave(self, ctx: Ctx) -> None:
        member = ctx.member
        if member.is_guardian and not await self._other_guardians_with_account(member):
            raise problem(409, "last_guardian", "The last guardian cannot leave the family")
        now = self.now()
        member.status = "left"
        member.removal_mode = "voluntary"
        member.left_at = now
        member.removal_effective_at = now
        await self._move_primary_label(member)
        await self._revoke_invites_only(member)
        if member.user_id is not None:
            for purge in hooks.private_purge:
                await purge(self.s, member.household_id, member.user_id)
        audit.record(
            self.s,
            ctx.user.id,
            "member.leave",
            ("member", member.id),
            {"role": member.household_role},
            household_id=ctx.household.id,
        )
        await self._notify_guardians(ctx.household.id, "member_left", except_member=member.id, link="/family")
        await self.s.commit()

    async def _revoke_invites_only(self, member: Member) -> None:
        await self.s.execute(
            update(Invite)
            .where(Invite.invited_by == member.id, Invite.accepted_at.is_(None), Invite.revoked_at.is_(None))
            .values(revoked_at=self.now())
        )

    async def transfer_primary(self, ctx: Ctx, member_id: uuid.UUID) -> Member:
        target = await self._member_in(ctx.household.id, member_id)
        if not target.is_guardian or target.user_id is None or target.status != "active":
            raise problem(
                422, "invalid_target", "The label can move only to another guardian with an account"
            )
        if target.household_role != "primary_guardian":
            for m in await self._members(ctx.household.id):
                if m.household_role == "primary_guardian":
                    m.household_role = "co_guardian"
            target.household_role = "primary_guardian"
            audit.record(
                self.s,
                ctx.user.id,
                "member.primary_transfer",
                ("member", target.id),
                household_id=ctx.household.id,
            )
        await self.s.commit()
        return target

    # ------------------------------------------------------------------ consents
    async def _latest_consents(self, household_id: uuid.UUID, user_id: uuid.UUID) -> dict[str, Consent]:
        rows = await self.s.scalars(
            select(Consent)
            .where(Consent.household_id == household_id, Consent.user_id == user_id)
            .order_by(Consent.consent_type, Consent.decided_at.desc(), Consent.recorded_at.desc())
            .ext(distinct_on(Consent.consent_type))
        )
        return {r.consent_type: r for r in rows}

    @staticmethod
    def applicable(role: str) -> tuple[str, ...]:
        return GUARDIAN_CONSENTS if role in GUARDIAN_ROLES else CAREGIVER_CONSENTS

    async def consent_state(self, ctx: Ctx) -> list[dict[str, Any]]:
        latest = await self._latest_consents(ctx.household.id, ctx.user.id)
        kind = "guardian" if ctx.member.is_guardian else "caregiver"
        out: list[dict[str, Any]] = []
        for ctype in (*self.applicable(ctx.member.household_role), *NOT_AVAILABLE):
            doc = CONSENT_DOC[ctype]
            current = legal.current_version(self.settings.content_path, doc)
            row = latest.get(ctype)
            available = ctype not in NOT_AVAILABLE
            out.append(
                {
                    "consent_type": ctype,
                    "granted": row.granted if row else None,
                    "document_type": doc,
                    "current_version": current,
                    "decided_version": row.document_version if row else None,
                    "decided_at": row.decided_at if row else None,
                    "needs_decision": available and (row is None or (row.document_version or 0) < current),
                    "required": ctype in REQUIRED[kind],
                    "available": available,
                }
            )
        return out

    async def record_consents(self, ctx: Ctx, items: list[ConsentItemIn]) -> list[dict[str, Any]]:
        types = [i.consent_type for i in items]
        if len(set(types)) != len(types):
            raise problem(422, "duplicate_consent", "Each consent can appear once")
        allowed = self.applicable(ctx.member.household_role)
        latest = await self._latest_consents(ctx.household.id, ctx.user.id)
        now = self.now()
        withdrawn: list[str] = []
        for item in items:
            if item.consent_type in NOT_AVAILABLE:
                raise problem(422, "consent_not_available", "This option is not available")
            if item.consent_type not in allowed:
                raise problem(422, "consent_not_applicable", "This option does not apply to your role")
            if item.consent_type in ("terms", "privacy") and not item.granted:
                raise problem(422, "use_account_deletion", "To withdraw this, delete your account")
            doc_type = CONSENT_DOC[item.consent_type]
            notices = legal.load_notices(self.settings.content_path)
            notice = notices[(doc_type, item.shown_locale)]
            if item.document_version != notice.version:
                raise problem(409, "notice_outdated", "The notice changed; please read it again")
            document = await legal.ensure_document(self.s, notice)
            previous = latest.get(item.consent_type)
            self.s.add(
                Consent(
                    household_id=ctx.household.id,
                    user_id=ctx.user.id,
                    consent_type=item.consent_type,
                    legal_document_id=document.id,
                    document_version=notice.version,
                    granted=item.granted,
                    decided_at=now,
                    shown_locale=item.shown_locale,
                    method=item.method,
                )
            )
            if previous is None or previous.granted != item.granted:
                audit.record(
                    self.s,
                    ctx.user.id,
                    "consent.change",
                    ("consent", item.consent_type),
                    {"consent_type": item.consent_type, "granted": item.granted, "version": notice.version},
                    household_id=ctx.household.id,
                )
            if not item.granted and previous is not None and previous.granted:
                withdrawn.append(item.consent_type)
        await self.s.flush()
        for ctype in withdrawn:
            await self._on_withdraw(ctx, ctype)
        await self.s.commit()
        return await self.consent_state(ctx)

    async def _on_withdraw(self, ctx: Ctx, consent_type: str) -> None:
        for hook in hooks.consent_withdrawn:
            await hook(self.s, ctx.household.id, ctx.user.id, consent_type)
        if consent_type == "caregiver_acknowledgement":
            ctx.member.status = "left"
            ctx.member.removal_mode = "voluntary"
            ctx.member.left_at = self.now()
            audit.record(
                self.s,
                ctx.user.id,
                "member.leave",
                ("member", ctx.member.id),
                {"reason": "consent_withdrawn"},
                household_id=ctx.household.id,
            )
        elif consent_type == "child_data_processing":
            others = await self._other_guardians_with_account(ctx.member)
            still = [
                m
                for m in others
                if m.user_id
                and "child_data_processing" in await self.granted_consents(ctx.household.id, m.user_id)
            ]
            if not still:
                # The only consenting guardian withdrew: child deletion workflow (§3.6, FR-HH-09).
                await self._start_deletion(ctx, "delete_child", None, confirmed=True)

    # ------------------------------------------------------------------ data requests
    async def create_data_request(self, ctx: Ctx, data: DataRequestIn) -> DataRequest:
        if data.kind == "export":
            self.limiter.hit(EXPORT_HOUSEHOLD, str(ctx.household.id))
            req = DataRequest(
                household_id=ctx.household.id,
                requested_by=ctx.member.id,
                kind="export",
                status="completed",
                completed_at=self.now(),
            )
            self.s.add(req)
            await self.s.flush()
            audit.record(
                self.s, ctx.user.id, "data.export", ("data_request", req.id), household_id=ctx.household.id
            )
            await self.s.commit()
            return req
        self.enforce(ctx.view, Action.DATA_DELETE_REQUEST)
        if data.kind == "delete_household" and await self._other_guardians_with_account(ctx.member):
            raise problem(
                409,
                "other_guardian_active",
                "Another guardian is active; ask them to leave or request child data deletion",
            )
        open_req = await self.s.scalar(
            select(DataRequest).where(
                DataRequest.household_id == ctx.household.id,
                DataRequest.kind == data.kind,
                DataRequest.status.in_(("pending_confirmation", "notice_period", "paused_objection")),
            )
        )
        if open_req is not None:
            raise problem(409, "request_open", "A request like this is already open")
        req = await self._start_deletion(ctx, data.kind, data.child_id, confirmed=False)
        await self.s.commit()
        return req

    async def _start_deletion(
        self, ctx: Ctx, kind: str, child_id: uuid.UUID | None, *, confirmed: bool
    ) -> DataRequest:
        req = DataRequest(
            household_id=ctx.household.id,
            child_id=child_id,
            requested_by=ctx.member.id,
            kind=kind,
            status="pending_confirmation",
        )
        self.s.add(req)
        await self.s.flush()
        audit.record(
            self.s,
            ctx.user.id,
            "data.delete_request",
            ("data_request", req.id),
            {"kind": kind},
            household_id=ctx.household.id,
        )
        if confirmed:
            await self._enter_notice(ctx, req)
        return req

    async def _enter_notice(self, ctx: Ctx, req: DataRequest) -> None:
        now = self.now()
        req.status = "notice_period"
        req.notify_guardians_at = now
        req.scheduled_for = now + self.notice
        await self._notify_guardians(
            ctx.household.id,
            "deletion_requested",
            except_member=ctx.member.id,
            link=f"/privacy?request={req.id}",
        )
        audit.record(
            self.s,
            ctx.user.id,
            "data.delete_confirm",
            ("data_request", req.id),
            {"kind": req.kind},
            household_id=ctx.household.id,
        )

    async def list_requests(self, ctx: Ctx) -> list[DataRequest]:
        q = select(DataRequest).where(DataRequest.household_id == ctx.household.id)
        if not ctx.member.is_guardian:
            q = q.where(DataRequest.requested_by == ctx.member.id)
        rows = await self.s.scalars(q.order_by(DataRequest.created_at.desc()).limit(50))
        return list(rows)

    async def get_request(self, ctx: Ctx, request_id: uuid.UUID) -> DataRequest:
        req = await self.s.get(DataRequest, request_id)
        if req is None or req.household_id != ctx.household.id:
            raise problem(404, "not_found", "Not found")
        if not ctx.member.is_guardian and req.requested_by != ctx.member.id:
            raise problem(404, "not_found", "Not found")
        return req

    async def confirm_request(self, ctx: Ctx, request_id: uuid.UUID) -> DataRequest:
        req = await self.get_request(ctx, request_id)
        if req.requested_by != ctx.member.id:
            raise problem(403, "not_requester", "Only the person who asked can confirm")
        if req.status != "pending_confirmation":
            raise problem(409, "invalid_state", "This request cannot be confirmed now")
        await self._enter_notice(ctx, req)
        await self.s.commit()
        return req

    async def object_request(self, ctx: Ctx, request_id: uuid.UUID) -> DataRequest:
        req = await self.get_request(ctx, request_id)
        if req.requested_by == ctx.member.id:
            raise problem(403, "own_request", "You cannot object to your own request; cancel it instead")
        if req.status != "notice_period":
            raise problem(409, "invalid_state", "This request is not in its notice period")
        req.status = "paused_objection"
        req.objection_by = ctx.member.id
        req.objected_at = self.now()
        audit.record(
            self.s,
            ctx.user.id,
            "data.delete_objection",
            ("data_request", req.id),
            household_id=ctx.household.id,
        )
        await self._notify_guardians(ctx.household.id, "deletion_paused", link=f"/privacy?request={req.id}")
        await self.s.commit()
        return req

    async def cancel_request(self, ctx: Ctx, request_id: uuid.UUID) -> DataRequest:
        req = await self.get_request(ctx, request_id)
        if req.requested_by != ctx.member.id:
            raise problem(403, "not_requester", "Only the person who asked can cancel")
        if req.status not in ("pending_confirmation", "notice_period", "paused_objection"):
            raise problem(409, "invalid_state", "This request can no longer be cancelled")
        req.status = "cancelled"
        audit.record(
            self.s, ctx.user.id, "data.delete_cancel", ("data_request", req.id), household_id=ctx.household.id
        )
        await self.s.commit()
        return req

    async def build_export(self, ctx: Ctx, request_id: uuid.UUID) -> dict[str, Any]:
        req = await self.get_request(ctx, request_id)
        if req.kind != "export" or req.requested_by != ctx.member.id:
            raise problem(404, "not_found", "Not found")
        created = req.completed_at or self.now()
        if self.now() - created > EXPORT_TTL:
            raise problem(410, "export_expired", "This download has expired; request a new export")
        members = await self._members(ctx.household.id)
        consents = await self.s.scalars(
            select(Consent)
            .where(Consent.household_id == ctx.household.id, Consent.user_id == ctx.user.id)
            .order_by(Consent.decided_at, Consent.recorded_at)
        )
        activity = await self.s.scalars(
            select(AuditLog).where(AuditLog.actor_user_id == ctx.user.id).order_by(AuditLog.id)
        )
        h = ctx.household
        data: dict[str, Any] = {
            "format": "nour-export-v1",
            "generated_at": self.now().isoformat(),
            "data_mode": h.data_mode,
            "household": {
                "household_type": h.household_type,
                "parent_abroad": h.parent_abroad,
                "timezone": h.timezone,
                "city_code": h.city_code,
                "primary_locale": h.primary_locale,
                "observes_ramadan": h.observes_ramadan,
                "include_prayer_blocks": h.include_prayer_blocks,
            },
            "members": [
                {
                    "display_name": m.display_name,
                    "relationship": m.relationship,
                    "role": m.household_role,
                    "status": m.status,
                    "account_state": m.account_state,
                }
                for m in members
            ],
            "me": {
                "display_name": ctx.user.display_name,
                "email": ctx.user.email,
                "preferred_locale": ctx.user.preferred_locale,
            },
            "my_consents": [
                {
                    "consent_type": c.consent_type,
                    "granted": c.granted,
                    "version": c.document_version,
                    "locale": c.shown_locale,
                    "decided_at": c.decided_at.isoformat(),
                    "method": c.method,
                }
                for c in consents
            ],
            "my_activity": [{"action": a.action, "occurred_at": a.occurred_at.isoformat()} for a in activity],
        }
        for section in hooks.export_sections:
            key, value = await section(self.s, ctx.household.id, ctx.user.id, ctx.member.is_guardian)
            data[key] = value
        return data

    # ------------------------------------------------------------------ time-based effects
    async def process_due(self, household_id: uuid.UUID) -> bool:
        now = self.now()
        changed = False
        due_members = await self.s.scalars(
            select(Member).where(
                Member.household_id == household_id,
                Member.status == "removal_pending",
                Member.removal_effective_at <= now,
                Member.removal_objected_at.is_(None),
            )
        )
        for target in list(due_members):
            requester = (
                await self.s.get(Member, target.removal_requested_by) if target.removal_requested_by else None
            )
            await self._finalise_removal(
                target, mode="notice", by=requester, actor_user=None, now=now, reason=None
            )
            if requester is not None and requester.user_id is not None:
                notify(self.s, requester.user_id, "removal_completed", link="/family")
            changed = True
        due_requests = await self.s.scalars(
            select(DataRequest).where(
                DataRequest.household_id == household_id,
                DataRequest.status == "notice_period",
                DataRequest.scheduled_for <= now,
            )
        )
        for req in list(due_requests):
            await self._execute_deletion(req)
            changed = True
        for hook in hooks.due:
            changed = await hook(self.s, household_id, self.clock) or changed
        if changed:
            await self.s.commit()
        return changed

    async def _execute_deletion(self, req: DataRequest) -> None:
        req.status = "processing"
        household_id = req.household_id
        assert household_id is not None
        for purge in hooks.child_purge:
            await purge(self.s, household_id, req.child_id)
        if req.kind == "delete_household":
            household = await self.s.get(Household, household_id)
            if household is not None:
                for m in await self._members(household_id):
                    m.status = "left"
                    m.left_at = self.now()
                    if m.user_id is not None:
                        for purge_private in hooks.private_purge:
                            await purge_private(self.s, household_id, m.user_id)
                household.status = "deleted"
                household.city_code = None
        req.status = "completed"
        req.completed_at = self.now()
        audit.record(
            self.s,
            None,
            "data.delete_execute",
            ("data_request", req.id),
            {"kind": req.kind},
            household_id=household_id,
        )

    async def process_all_due(self) -> int:
        now = self.now()
        ids = set(
            await self.s.scalars(
                select(Member.household_id).where(
                    Member.status == "removal_pending",
                    Member.removal_effective_at <= now,
                    Member.removal_objected_at.is_(None),
                )
            )
        )
        ids |= {
            hid
            for hid in await self.s.scalars(
                select(DataRequest.household_id).where(
                    DataRequest.status == "notice_period", DataRequest.scheduled_for <= now
                )
            )
            if hid is not None
        }
        count = 0
        for hid in ids:
            count += int(await self.process_due(hid))
        return count

    async def activity(self, user: User, limit: int = 50) -> list[AuditLog]:
        rows = await self.s.scalars(
            select(AuditLog)
            .where(AuditLog.actor_user_id == user.id)
            .order_by(AuditLog.id.desc())
            .limit(limit)
        )
        return list(rows)
