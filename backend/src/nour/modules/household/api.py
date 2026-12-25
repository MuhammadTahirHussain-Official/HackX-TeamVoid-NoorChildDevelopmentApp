"""Household, members, invites, consents, legal notices and data requests (§9.2 M2, M17)."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status

from nour.core.auth import ActorDep
from nour.core.deps import ClockDep, LimiterDep, SessionDep, SettingsDep
from nour.core.errors import ProblemError
from nour.core.policy import Action
from nour.modules.audit.models import DataRequest
from nour.modules.household import legal
from nour.modules.household.models import DOC_TYPES, Household, Invite, Member
from nour.modules.household.schemas import (
    AcceptIn,
    ActivityOut,
    ActivityPage,
    ConsentsIn,
    ConsentStateOut,
    DataRequestIn,
    DataRequestOut,
    HouseholdIn,
    HouseholdOut,
    HouseholdPatch,
    InviteCreatedOut,
    InviteIn,
    InviteListOut,
    InviteOut,
    InvitePreviewOut,
    LegalOut,
    MemberOut,
    MembershipOut,
    MyHouseholdsOut,
    OfflineMemberIn,
    RemovalIn,
    TransferIn,
)
from nour.modules.household.service import Ctx, HouseholdService

router = APIRouter(prefix="/api/v1", tags=["household"])
NO_STORE = {"Cache-Control": "private, no-store"}


def svc(session: SessionDep, settings: SettingsDep, clock: ClockDep, limiter: LimiterDep) -> HouseholdService:
    return HouseholdService(session, settings, clock, limiter)


Svc = Annotated[HouseholdService, Depends(svc)]


def household_out(h: Household, me: Member) -> HouseholdOut:
    return HouseholdOut(
        id=h.id,
        household_type=h.household_type,
        parent_abroad=h.parent_abroad,
        timezone=h.timezone,
        city_code=h.city_code,
        primary_locale=h.primary_locale,
        observes_ramadan=h.observes_ramadan,
        include_prayer_blocks=h.include_prayer_blocks,
        data_mode=h.data_mode,
        status=h.status,
        my_member_id=me.id,
        my_role=me.household_role,
        my_status=me.status,
    )


def member_out(m: Member, ctx: Ctx) -> MemberOut:
    pending = m.status == "removal_pending"
    return MemberOut(
        id=m.id,
        display_name=m.display_name,
        relationship=m.relationship,
        household_role=m.household_role,
        status=m.status,
        account_state=m.account_state,
        is_me=m.id == ctx.member.id,
        plan_participant=m.plan_participant,
        can_run=list(m.can_run),
        removal_effective_at=m.removal_effective_at if pending else None,
        removal_objected=m.removal_objected_at is not None,
    )


def invite_out(i: Invite, service: HouseholdService) -> InviteOut:
    return InviteOut(
        id=i.id,
        proposed_role=i.proposed_role,
        proposed_relationship=i.proposed_relationship,
        proposed_name=i.proposed_name,
        expires_at=i.expires_at,
        status=service.invite_status(i, service.now()),
    )


def request_out(r: DataRequest, ctx: Ctx) -> DataRequestOut:
    download = (
        f"/api/v1/data-requests/{r.id}/download"
        if r.kind == "export" and r.requested_by == ctx.member.id and r.status == "completed"
        else None
    )
    return DataRequestOut(
        id=r.id,
        kind=r.kind,
        status=r.status,
        requested_by_me=r.requested_by == ctx.member.id,
        scheduled_for=r.scheduled_for,
        objected=r.objected_at is not None,
        created_at=r.created_at,
        completed_at=r.completed_at,
        download_path=download,
    )


async def _ctx_for_request(
    service: HouseholdService, actor: ActorDep, request_id: uuid.UUID, action: Action
) -> Ctx:
    req = await service.s.get(DataRequest, request_id)
    if req is None or req.household_id is None:
        raise ProblemError(404, "Not found", code="not_found")
    return await service.context(req.household_id, actor.user, action)


# ---------------------------------------------------------------------- memberships
@router.get("/me/households", response_model=MyHouseholdsOut)
async def my_households(actor: ActorDep, service: Svc, response: Response) -> MyHouseholdsOut:
    response.headers.update(NO_STORE)
    rows, ended = await service.my_memberships(actor.user)
    return MyHouseholdsOut(
        items=[
            MembershipOut(
                household_id=h.id,
                member_id=m.id,
                household_role=m.household_role,
                status=m.status,
                household_type=h.household_type,
            )
            for m, h in rows
        ],
        access_ended=ended,
    )


@router.get("/me/activity", response_model=ActivityPage)
async def my_activity(actor: ActorDep, service: Svc, response: Response) -> ActivityPage:
    response.headers.update(NO_STORE)
    rows = await service.activity(actor.user)
    return ActivityPage(
        items=[
            ActivityOut(action=r.action, occurred_at=r.occurred_at, entity_type=r.entity_type) for r in rows
        ]
    )


# ---------------------------------------------------------------------- households
@router.post("/households", response_model=HouseholdOut, status_code=status.HTTP_201_CREATED)
async def create_household(body: HouseholdIn, actor: ActorDep, service: Svc) -> HouseholdOut:
    household, member = await service.create_household(actor.user, body)
    return household_out(household, member)


@router.get("/households/{hid}", response_model=HouseholdOut)
async def get_household(hid: uuid.UUID, actor: ActorDep, service: Svc, response: Response) -> HouseholdOut:
    response.headers.update(NO_STORE)
    ctx = await service.context(hid, actor.user, Action.HOUSEHOLD_READ)
    return household_out(ctx.household, ctx.member)


@router.patch("/households/{hid}", response_model=HouseholdOut)
async def patch_household(
    hid: uuid.UUID, body: HouseholdPatch, actor: ActorDep, service: Svc
) -> HouseholdOut:
    ctx = await service.context(hid, actor.user, Action.HOUSEHOLD_UPDATE)
    household = await service.update_household(ctx, body)
    return household_out(household, ctx.member)


@router.get("/households/{hid}/members", response_model=list[MemberOut])
async def list_members(hid: uuid.UUID, actor: ActorDep, service: Svc, response: Response) -> list[MemberOut]:
    response.headers.update(NO_STORE)
    ctx = await service.context(hid, actor.user, Action.MEMBER_LIST)
    return [member_out(m, ctx) for m in await service.list_members(ctx)]


@router.post(
    "/households/{hid}/members/offline", response_model=MemberOut, status_code=status.HTTP_201_CREATED
)
async def add_offline(hid: uuid.UUID, body: OfflineMemberIn, actor: ActorDep, service: Svc) -> MemberOut:
    ctx = await service.context(hid, actor.user, Action.MEMBER_ADD_OFFLINE)
    return member_out(await service.add_offline(ctx, body), ctx)


@router.post("/households/{hid}/members/{mid}/removal", response_model=MemberOut)
async def request_removal(
    hid: uuid.UUID, mid: uuid.UUID, body: RemovalIn, actor: ActorDep, service: Svc
) -> MemberOut:
    ctx = await service.context(hid, actor.user, Action.MEMBER_REMOVE)
    return member_out(await service.request_removal(ctx, mid, body), ctx)


@router.delete("/households/{hid}/members/{mid}/removal", response_model=MemberOut)
async def cancel_removal(hid: uuid.UUID, mid: uuid.UUID, actor: ActorDep, service: Svc) -> MemberOut:
    ctx = await service.context(hid, actor.user, Action.REMOVAL_CANCEL)
    return member_out(await service.cancel_removal(ctx, mid), ctx)


@router.post("/households/{hid}/members/{mid}/removal/objection", response_model=MemberOut)
async def object_removal(hid: uuid.UUID, mid: uuid.UUID, actor: ActorDep, service: Svc) -> MemberOut:
    ctx = await service.context(hid, actor.user, Action.HOUSEHOLD_READ)
    return member_out(await service.object_removal(ctx, mid), ctx)


@router.post("/households/{hid}/leave", status_code=status.HTTP_204_NO_CONTENT)
async def leave(hid: uuid.UUID, actor: ActorDep, service: Svc) -> Response:
    ctx = await service.context(hid, actor.user, Action.LEAVE)
    await service.leave(ctx)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/households/{hid}/primary-transfer", response_model=MemberOut)
async def primary_transfer(hid: uuid.UUID, body: TransferIn, actor: ActorDep, service: Svc) -> MemberOut:
    ctx = await service.context(hid, actor.user, Action.PRIMARY_TRANSFER)
    return member_out(await service.transfer_primary(ctx, body.member_id), ctx)


# ---------------------------------------------------------------------- invites
@router.post(
    "/households/{hid}/invites", response_model=InviteCreatedOut, status_code=status.HTTP_201_CREATED
)
async def create_invite(hid: uuid.UUID, body: InviteIn, actor: ActorDep, service: Svc) -> InviteCreatedOut:
    ctx = await service.context(hid, actor.user, Action.INVITE_CREATE)
    invite, code = await service.create_invite(ctx, body)
    base = invite_out(invite, service)
    return InviteCreatedOut(**base.model_dump(), code=code, link_path=f"/join?code={code}")


@router.get("/households/{hid}/invites", response_model=list[InviteListOut])
async def list_invites(
    hid: uuid.UUID, actor: ActorDep, service: Svc, response: Response
) -> list[InviteListOut]:
    response.headers.update(NO_STORE)
    ctx = await service.context(hid, actor.user, Action.INVITE_LIST)
    return [
        InviteListOut(**invite_out(i, service).model_dump(), code=service.code_of(ctx, i))
        for i in await service.list_invites(ctx)
    ]


@router.delete("/households/{hid}/invites/{iid}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_invite(hid: uuid.UUID, iid: uuid.UUID, actor: ActorDep, service: Svc) -> Response:
    ctx = await service.context(hid, actor.user, Action.INVITE_REVOKE)
    await service.revoke_invite(ctx, iid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/invites/{code}", response_model=InvitePreviewOut)
async def preview_invite(code: str, actor: ActorDep, service: Svc, response: Response) -> InvitePreviewOut:
    response.headers.update(NO_STORE)
    invite, household, inviter = await service.preview_invite(actor.user, code)
    return InvitePreviewOut(
        household_type=household.household_type,
        invited_by=inviter.display_name,
        proposed_role=invite.proposed_role,
        proposed_relationship=invite.proposed_relationship,
        expires_at=invite.expires_at,
        requires_age_attestation=invite.proposed_role == "caregiver",
    )


@router.post("/invites/{code}/accept", response_model=MembershipOut)
async def accept_invite(code: str, body: AcceptIn, actor: ActorDep, service: Svc) -> MembershipOut:
    member = await service.accept_invite(actor.user, code, body.confirm_16_plus)
    household = await service.s.get(Household, member.household_id)
    assert household is not None
    return MembershipOut(
        household_id=household.id,
        member_id=member.id,
        household_role=member.household_role,
        status=member.status,
        household_type=household.household_type,
    )


# ---------------------------------------------------------------------- legal + consents
@router.get("/legal/{doc_type}", response_model=LegalOut)
async def get_legal(
    doc_type: str,
    settings: SettingsDep,
    response: Response,
    locale: Annotated[str, Query(pattern="^(ur|ur-Latn|en)$")] = "ur",
) -> LegalOut:
    if doc_type not in DOC_TYPES:
        raise ProblemError(404, "Not found", code="not_found")
    notice = legal.load_notices(settings.content_path)[(doc_type, locale)]
    response.headers["Cache-Control"] = "public, max-age=3600, stale-while-revalidate=86400"
    return LegalOut(
        doc_type=doc_type,
        version=notice.version,
        locale=locale,
        title=notice.title,
        body_md=notice.body_md,
        sha256=notice.sha256,
        review_status=notice.review_status,
    )


@router.get("/households/{hid}/consents", response_model=list[ConsentStateOut])
async def get_consents(
    hid: uuid.UUID, actor: ActorDep, service: Svc, response: Response
) -> list[ConsentStateOut]:
    response.headers.update(NO_STORE)
    ctx = await service.context(hid, actor.user, Action.CONSENT_READ)
    return [ConsentStateOut(**row) for row in await service.consent_state(ctx)]


@router.post("/households/{hid}/consents", response_model=list[ConsentStateOut])
async def post_consents(
    hid: uuid.UUID, body: ConsentsIn, actor: ActorDep, service: Svc
) -> list[ConsentStateOut]:
    ctx = await service.context(hid, actor.user, Action.CONSENT_WRITE)
    return [ConsentStateOut(**row) for row in await service.record_consents(ctx, body.items)]


# ---------------------------------------------------------------------- data requests
@router.post(
    "/households/{hid}/data-requests", response_model=DataRequestOut, status_code=status.HTTP_201_CREATED
)
async def create_data_request(
    hid: uuid.UUID, body: DataRequestIn, actor: ActorDep, service: Svc
) -> DataRequestOut:
    ctx = await service.context(hid, actor.user, Action.EXPORT)
    return request_out(await service.create_data_request(ctx, body), ctx)


@router.get("/households/{hid}/data-requests", response_model=list[DataRequestOut])
async def list_data_requests(
    hid: uuid.UUID, actor: ActorDep, service: Svc, response: Response
) -> list[DataRequestOut]:
    response.headers.update(NO_STORE)
    ctx = await service.context(hid, actor.user, Action.DATA_REQUEST_READ)
    return [request_out(r, ctx) for r in await service.list_requests(ctx)]


@router.get("/data-requests/{rid}", response_model=DataRequestOut)
async def get_data_request(
    rid: uuid.UUID, actor: ActorDep, service: Svc, response: Response
) -> DataRequestOut:
    response.headers.update(NO_STORE)
    ctx = await _ctx_for_request(service, actor, rid, Action.DATA_REQUEST_READ)
    return request_out(await service.get_request(ctx, rid), ctx)


@router.post("/data-requests/{rid}/confirm", response_model=DataRequestOut)
async def confirm_data_request(rid: uuid.UUID, actor: ActorDep, service: Svc) -> DataRequestOut:
    ctx = await _ctx_for_request(service, actor, rid, Action.DATA_DELETE_REQUEST)
    return request_out(await service.confirm_request(ctx, rid), ctx)


@router.post("/data-requests/{rid}/object", response_model=DataRequestOut)
async def object_data_request(rid: uuid.UUID, actor: ActorDep, service: Svc) -> DataRequestOut:
    ctx = await _ctx_for_request(service, actor, rid, Action.DATA_REQUEST_OBJECT)
    return request_out(await service.object_request(ctx, rid), ctx)


@router.delete("/data-requests/{rid}", response_model=DataRequestOut)
async def cancel_data_request(rid: uuid.UUID, actor: ActorDep, service: Svc) -> DataRequestOut:
    ctx = await _ctx_for_request(service, actor, rid, Action.DATA_REQUEST_READ)
    return request_out(await service.cancel_request(ctx, rid), ctx)


@router.get("/data-requests/{rid}/download")
async def download_export(
    rid: uuid.UUID, actor: ActorDep, service: Svc, response: Response
) -> dict[str, Any]:
    ctx = await _ctx_for_request(service, actor, rid, Action.EXPORT)
    data = await service.build_export(ctx, rid)
    response.headers.update(NO_STORE)
    response.headers["Content-Disposition"] = 'attachment; filename="nour-export.json"'
    return data
