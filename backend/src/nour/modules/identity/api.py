"""Auth and account endpoints (§9.2 M1)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, Request, Response, status

from nour.core.auth import ActorDep
from nour.core.crypto import constant_eq, random_token
from nour.core.deps import ClockDep, EmailDep, IpDep, LimiterDep, SessionDep, SettingsDep
from nour.core.errors import ProblemError
from nour.modules.identity.models import User
from nour.modules.identity.schemas import (
    AcceptedOut,
    ForgotIn,
    LoginIn,
    LogoutIn,
    MeOut,
    MePatch,
    MfaSetupOut,
    MfaVerifyIn,
    OtpRequestIn,
    OtpVerifyIn,
    RegisterIn,
    ResetIn,
    SessionOut,
    TokenIn,
)
from nour.modules.identity.service import IdentityService, IssuedSession

REFRESH_COOKIE = "nour_refresh"
CSRF_COOKIE = "nour_csrf"
REFRESH_PATH = "/api/v1/auth"

router = APIRouter(prefix="/api/v1", tags=["identity"])


def svc(
    session: SessionDep, settings: SettingsDep, clock: ClockDep, limiter: LimiterDep, email: EmailDep
) -> IdentityService:
    return IdentityService(session, settings, clock, limiter, email)


Svc = Annotated[IdentityService, Depends(svc)]


async def me_out(service: IdentityService, user: User) -> MeOut:
    return MeOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        preferred_locale=user.preferred_locale,
        ui_mode=user.ui_mode,
        read_aloud=user.read_aloud,
        gender_for_grammar=user.gender_for_grammar,
        age_band=user.age_band,
        platform_role=user.platform_role,
        email_verified=user.is_verified or not service.settings.email_verification,
        mfa_enabled=await service.mfa_enabled(user.id) if user.needs_mfa else False,
    )


async def _session_response(
    response: Response, service: IdentityService, issued: IssuedSession, secure: bool
) -> SessionOut:
    max_age = int((issued.refresh_expires_at - issued.access_expires_at).total_seconds()) + 15 * 60
    response.set_cookie(
        REFRESH_COOKIE,
        issued.refresh_token,
        max_age=max_age,
        path=REFRESH_PATH,
        httponly=True,
        secure=secure,
        samesite="strict",
    )
    response.set_cookie(
        CSRF_COOKIE,
        random_token(16),
        max_age=max_age,
        path="/",
        httponly=False,
        secure=secure,
        samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return SessionOut(
        access_token=issued.access_token,
        expires_at=issued.access_expires_at,
        user=await me_out(service, issued.user),
    )


def _require_csrf(csrf_cookie: str | None, csrf_header: str | None) -> None:
    if not csrf_cookie or not csrf_header or not constant_eq(csrf_cookie, csrf_header):
        raise ProblemError(403, "CSRF check failed", code="csrf_failed")


def _secure(request: Request) -> bool:
    # Browsers treat http://localhost as a secure context; keep Secure on everywhere except plain-http test hosts.
    return request.url.hostname not in ("test", "testserver")


@router.post("/auth/register", status_code=status.HTTP_202_ACCEPTED, response_model=AcceptedOut)
async def register(body: RegisterIn, service: Svc, ip: IpDep) -> AcceptedOut:
    await service.register(body, ip)
    done = "checkEmail" if service.settings.email_verification else "ready"
    return AcceptedOut(message_key=f"auth.register.{done}")


@router.post("/auth/verify", response_model=AcceptedOut)
async def verify(body: TokenIn, service: Svc) -> AcceptedOut:
    await service.verify_email(body.token)
    return AcceptedOut(message_key="auth.verify.done")


@router.post("/auth/login", response_model=SessionOut)
async def login(body: LoginIn, request: Request, response: Response, service: Svc, ip: IpDep) -> SessionOut:
    issued = await service.login(body.email, body.password, ip, body.device_label)
    return await _session_response(response, service, issued, _secure(request))


@router.post("/auth/refresh", response_model=SessionOut)
async def refresh(
    request: Request,
    response: Response,
    service: Svc,
    nour_refresh: Annotated[str | None, Cookie()] = None,
    nour_csrf: Annotated[str | None, Cookie()] = None,
    x_csrf_token: Annotated[str | None, Header()] = None,
) -> SessionOut:
    _require_csrf(nour_csrf, x_csrf_token)
    issued = await service.refresh(nour_refresh)
    return await _session_response(response, service, issued, _secure(request))


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    body: LogoutIn,
    response: Response,
    service: Svc,
    nour_refresh: Annotated[str | None, Cookie()] = None,
    nour_csrf: Annotated[str | None, Cookie()] = None,
    x_csrf_token: Annotated[str | None, Header()] = None,
) -> Response:
    _require_csrf(nour_csrf, x_csrf_token)
    await service.logout(nour_refresh, all_devices=body.all_devices)
    response.status_code = status.HTTP_204_NO_CONTENT
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_PATH)
    response.delete_cookie(CSRF_COOKIE, path="/")
    return response


@router.post("/auth/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all(actor: ActorDep, response: Response, service: Svc) -> Response:
    """Bearer-authenticated "log out on all devices" (FR-ACC-04)."""
    await service.logout(None, all_devices=True, user_id=actor.user.id)
    response.status_code = status.HTTP_204_NO_CONTENT
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_PATH)
    return response


@router.post("/auth/password/forgot", status_code=status.HTTP_202_ACCEPTED, response_model=AcceptedOut)
async def forgot(body: ForgotIn, service: Svc, ip: IpDep) -> AcceptedOut:
    await service.forgot_password(body.email, ip)
    return AcceptedOut(message_key="auth.forgot.sent")


@router.post("/auth/password/reset", response_model=AcceptedOut)
async def reset(body: ResetIn, service: Svc) -> AcceptedOut:
    await service.reset_password(body.token, body.password)
    return AcceptedOut(message_key="auth.reset.done")


@router.post("/auth/otp/request", status_code=status.HTTP_202_ACCEPTED, response_model=AcceptedOut)
async def otp_request(body: OtpRequestIn, service: Svc, ip: IpDep) -> AcceptedOut:
    await service.request_otp(body.phone, ip)
    return AcceptedOut(message_key="auth.otp.sent")


@router.post("/auth/otp/verify", response_model=SessionOut)
async def otp_verify(
    body: OtpVerifyIn, request: Request, response: Response, service: Svc, ip: IpDep
) -> SessionOut:
    issued = await service.verify_otp(body.phone, body.code, ip)
    return await _session_response(response, service, issued, _secure(request))


@router.post("/auth/mfa/setup", response_model=MfaSetupOut)
async def mfa_setup(actor: ActorDep, service: Svc) -> MfaSetupOut:
    uri, secret = await service.mfa_setup(actor.user)
    return MfaSetupOut(otpauth_uri=uri, secret=secret)


@router.post("/auth/mfa/verify", response_model=SessionOut)
async def mfa_verify(
    body: MfaVerifyIn, actor: ActorDep, request: Request, response: Response, service: Svc
) -> SessionOut:
    issued = await service.mfa_verify(actor.user, body.code)
    return await _session_response(response, service, issued, _secure(request))


@router.get("/me", response_model=MeOut)
async def get_me(actor: ActorDep, service: Svc) -> MeOut:
    return await me_out(service, actor.user)


@router.patch("/me", response_model=MeOut)
async def patch_me(body: MePatch, actor: ActorDep, service: Svc) -> MeOut:
    return await me_out(service, await service.patch_me(actor.user, body))


@router.post("/me/deletion-request", status_code=status.HTTP_202_ACCEPTED, response_model=AcceptedOut)
async def deletion_request(actor: ActorDep, service: Svc) -> AcceptedOut:
    await service.request_account_deletion(actor.user)
    return AcceptedOut(message_key="account.deletion.requested")
