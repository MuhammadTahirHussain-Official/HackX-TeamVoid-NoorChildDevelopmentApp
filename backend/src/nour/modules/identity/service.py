"""Identity use cases (M1): register, verify, login, refresh rotation with reuse detection, logout,
password reset, dev OTP, staff TOTP, profile, account deletion request."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from urllib.parse import quote

import pyotp
import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from nour.config import Settings
from nour.core import audit, crypto
from nour.core.clock import Clock
from nour.core.email import Email, EmailSender
from nour.core.errors import ProblemError
from nour.core.ids import new_id
from nour.core.ratelimit import (
    LOGIN_ACCOUNT,
    LOGIN_IP,
    OTP_REQUEST,
    REGISTER_IP,
    RESET_ACCOUNT,
    RESET_IP,
    RateLimiter,
    too_many,
)
from nour.modules.identity import passwords
from nour.modules.identity.domain import clean_display_name, normalise_email, normalise_phone
from nour.modules.identity.models import RefreshToken, User, UserMfa, VerificationToken
from nour.modules.identity.schemas import MePatch, RegisterIn
from nour.modules.identity.tokens import issue_access

log = structlog.get_logger("nour.identity")

MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15
VERIFY_HOURS = 48
RESET_MINUTES = 30
OTP_MINUTES = 5
OTP_MAX_ATTEMPTS = 5

GENERIC_LOGIN = ProblemError(
    401, "Invalid email or password", code="invalid_credentials", extra={"message_key": "auth.error.invalid"}
)


def unauthorized(code: str = "unauthorized") -> ProblemError:
    return ProblemError(401, "Unauthorized", code=code, headers={"WWW-Authenticate": "Bearer"})


@dataclass
class IssuedSession:
    user: User
    access_token: str
    access_expires_at: datetime
    refresh_token: str
    refresh_expires_at: datetime
    mfa: bool


class IdentityService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        clock: Clock,
        limiter: RateLimiter,
        email: EmailSender,
    ) -> None:
        self.s = session
        self.settings = settings
        self.clock = clock
        self.limiter = limiter
        self.email = email

    # ------------------------------------------------------------------ helpers
    def _now(self) -> datetime:
        return self.clock.now()

    async def _user_by_email(self, email: str) -> User | None:
        return (await self.s.execute(select(User).where(User.email == email))).scalar_one_or_none()

    async def get_user(self, user_id: uuid.UUID) -> User | None:
        return await self.s.get(User, user_id)

    async def _new_token(self, user: User, purpose: str, ttl: timedelta) -> str:
        raw = crypto.random_token()
        self.s.add(
            VerificationToken(
                user_id=user.id,
                purpose=purpose,
                token_hash=crypto.token_hash(raw),
                expires_at=self._now() + ttl,
            )
        )
        return raw

    async def _consume_token(self, raw: str, purpose: str) -> VerificationToken:
        tok = (
            await self.s.execute(
                select(VerificationToken)
                .where(VerificationToken.token_hash == crypto.token_hash(raw))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if tok is None or tok.purpose != purpose or tok.used_at is not None or tok.expires_at <= self._now():
            raise ProblemError(
                400,
                "Invalid or expired link",
                code="invalid_token",
                extra={"message_key": "auth.error.invalidLink"},
            )
        tok.used_at = self._now()
        return tok

    def _link(self, path: str, token: str) -> str:
        return f"{self.settings.app_base_url}{path}?token={quote(token)}"

    # ------------------------------------------------------------------ registration
    async def register(self, data: RegisterIn, ip: str) -> None:
        self.limiter.hit(replace(REGISTER_IP, max_events=self.settings.register_limit_per_hour), ip)
        try:
            email = normalise_email(data.email)
            name = clean_display_name(data.display_name)
            phone = normalise_phone(data.phone) if data.phone else None
        except ValueError as exc:
            raise ProblemError(
                422,
                "Validation error",
                code="validation_error",
                extra={"errors": [{"loc": ["body"], "msg": str(exc), "message_key": str(exc)}]},
            ) from exc
        try:
            pw = passwords.check_policy(data.password)
        except passwords.PasswordPolicyError as exc:
            raise ProblemError(
                422, "Password not accepted", code=exc.code, extra={"message_key": f"auth.error.{exc.code}"}
            ) from exc
        existing = await self._user_by_email(email)
        if existing is not None and not self.settings.email_verification:
            # Local demo only: no email would arrive, and signing in shows the same thing anyway.
            raise ProblemError(409, "This email already has an account", code="email_exists")
        if existing is not None:
            passwords.hash_password(pw)  # same work as a real registration (no timing oracle)
            await self.email.send(
                Email(
                    email,
                    "Noor: sign-in help",
                    "Someone tried to create a Noor account with this email. If it was you, "
                    f"sign in or reset your password: {self.settings.app_base_url}/forgot",
                    tag="register_existing",
                )
            )
            return
        if phone and (await self.s.execute(select(User.id).where(User.phone_e164 == phone))).first():
            phone = None  # never reveal that a phone is registered
        user = User(
            email=email,
            phone_e164=phone,
            password_hash=passwords.hash_password(pw),
            display_name=name,
            age_band=data.age_band,
            preferred_locale=data.locale,
            gender_for_grammar=data.gender_for_grammar,
        )
        self.s.add(user)
        await self.s.flush()
        if not self.settings.email_verification:
            await self.s.commit()
            return
        raw = await self._new_token(user, "email_verify", timedelta(hours=VERIFY_HOURS))
        await self.s.commit()
        await self.email.send(
            Email(
                email,
                "Noor: confirm your email",
                f"Welcome to Noor. Confirm your email: {self._link('/verify', raw)}",
                tag="email_verify",
            )
        )

    async def verify_email(self, raw: str) -> None:
        tok = await self._consume_token(raw, "email_verify")
        user = await self.s.get(User, tok.user_id)
        if user is None or user.status == "deleted":
            raise ProblemError(400, "Invalid or expired link", code="invalid_token")
        user.email_verified_at = user.email_verified_at or self._now()
        if user.status == "pending_verification":
            user.status = "active"
        await self.s.commit()

    # ------------------------------------------------------------------ sessions
    async def _issue(
        self, user: User, *, mfa: bool, family: uuid.UUID | None = None, device: str | None = None
    ) -> IssuedSession:
        now = self._now()
        access, exp = issue_access(
            self.settings.jwt_secret.get_secret_value(),
            user.id,
            user.platform_role,
            mfa=mfa,
            now=now,
            minutes=self.settings.access_token_minutes,
        )
        raw = crypto.random_token()
        ttl = (
            timedelta(hours=self.settings.staff_session_hours)
            if user.needs_mfa
            else timedelta(days=self.settings.refresh_token_days)
        )
        self.s.add(
            RefreshToken(
                user_id=user.id,
                family_id=family or uuid.uuid4(),
                token_hash=crypto.token_hash(raw),
                device_label=device,
                mfa=mfa,
                expires_at=now + ttl,
            )
        )
        return IssuedSession(user, access, exp, raw, now + ttl, mfa)

    async def login(self, email_raw: str, password: str, ip: str, device: str | None = None) -> IssuedSession:
        self.limiter.hit(LOGIN_IP, ip)
        try:
            email = normalise_email(email_raw)
        except ValueError:
            passwords.dummy_verify()
            raise GENERIC_LOGIN from None
        wait = self.limiter.retry_after(LOGIN_ACCOUNT, email)
        user = await self._user_by_email(email)
        now = self._now()
        if user is not None and user.locked_until is not None and user.locked_until > now:
            raise too_many(max(1, int((user.locked_until - now).total_seconds())))
        if wait:
            raise too_many(wait)
        self.limiter.hit(LOGIN_ACCOUNT, email)
        if user is None or user.status in ("deleted", "locked"):
            passwords.dummy_verify()
            raise GENERIC_LOGIN
        if not passwords.verify_password(user.password_hash, password):
            user.failed_login_count += 1
            if user.failed_login_count >= MAX_FAILED_LOGINS:
                user.locked_until = now + timedelta(minutes=LOCK_MINUTES)
                user.failed_login_count = 0
            await self.s.commit()
            raise GENERIC_LOGIN
        if passwords.needs_rehash(user.password_hash):
            user.password_hash = passwords.hash_password(password)
        user.failed_login_count = 0
        user.locked_until = None
        user.last_login_at = now
        issued = await self._issue(user, mfa=False, device=device)
        audit.record(self.s, user.id, "auth.login", ("user", user.id))
        await self.s.commit()
        return issued

    async def refresh(self, raw: str | None) -> IssuedSession:
        if not raw:
            raise unauthorized("no_refresh_token")
        tok = (
            await self.s.execute(
                select(RefreshToken)
                .where(RefreshToken.token_hash == crypto.token_hash(raw))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if tok is None:
            raise unauthorized("invalid_refresh_token")
        now = self._now()
        if tok.revoked_at is not None:
            # Reuse of a rotated/revoked token: assume theft, revoke every session of this user.
            await self._revoke_all(tok.user_id, "reuse_detected")
            await self.s.commit()
            log.warning("refresh_reuse_detected")
            raise unauthorized("refresh_reuse")
        if tok.expires_at <= now:
            raise unauthorized("refresh_expired")
        user = await self.s.get(User, tok.user_id)
        if user is None or user.status in ("deleted", "locked"):
            raise unauthorized("invalid_refresh_token")
        tok.revoked_at = now
        tok.revoke_reason = "rotated"
        tok.last_used_at = now
        issued = await self._issue(user, mfa=tok.mfa, family=tok.family_id, device=tok.device_label)
        await self.s.commit()
        return issued

    async def _revoke_all(self, user_id: uuid.UUID, reason: str) -> None:
        await self.s.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=self._now(), revoke_reason=reason)
        )

    async def revoke_all_sessions(self, user_id: uuid.UUID, reason: str) -> None:
        """Public: used by logout-all, password reset, safety removal (P2), account deletion."""
        await self._revoke_all(user_id, reason)

    async def logout(self, raw: str | None, *, all_devices: bool, user_id: uuid.UUID | None = None) -> None:
        tok = None
        if raw:
            tok = (
                await self.s.execute(
                    select(RefreshToken).where(RefreshToken.token_hash == crypto.token_hash(raw))
                )
            ).scalar_one_or_none()
        target = user_id or (tok.user_id if tok else None)
        if all_devices and target is not None:
            await self._revoke_all(target, "logout_all")
        elif tok is not None and tok.revoked_at is None:
            tok.revoked_at = self._now()
            tok.revoke_reason = "logout"
        await self.s.commit()

    # ------------------------------------------------------------------ password reset
    async def forgot_password(self, email_raw: str, ip: str) -> None:
        self.limiter.hit(RESET_IP, ip)
        try:
            email = normalise_email(email_raw)
        except ValueError:
            return
        if self.limiter.retry_after(RESET_ACCOUNT, email):
            return  # silently drop (generic 202) - no enumeration, no mail bombing
        self.limiter.hit(RESET_ACCOUNT, email)
        user = await self._user_by_email(email)
        if user is None or user.status == "deleted":
            return
        raw = await self._new_token(user, "password_reset", timedelta(minutes=RESET_MINUTES))
        await self.s.commit()
        await self.email.send(
            Email(
                email,
                "Noor: reset your password",
                f"Reset your Noor password (valid 30 minutes): {self._link('/reset', raw)}",
                tag="password_reset",
            )
        )

    async def reset_password(self, raw: str, new_password: str) -> None:
        try:
            pw = passwords.check_policy(new_password)
        except passwords.PasswordPolicyError as exc:
            raise ProblemError(
                422, "Password not accepted", code=exc.code, extra={"message_key": f"auth.error.{exc.code}"}
            ) from exc
        tok = await self._consume_token(raw, "password_reset")
        user = await self.s.get(User, tok.user_id)
        if user is None or user.status == "deleted":
            raise ProblemError(400, "Invalid or expired link", code="invalid_token")
        user.password_hash = passwords.hash_password(pw)
        user.failed_login_count = 0
        user.locked_until = None
        await self._revoke_all(user.id, "password_reset")
        await self.s.commit()

    # ------------------------------------------------------------------ dev phone OTP (FR-ACC-02)
    def _otp_enabled(self) -> None:
        if not self.settings.is_dev:
            raise ProblemError(404, "Not found", code="not_found")

    async def request_otp(self, phone_raw: str, ip: str) -> None:
        self._otp_enabled()
        self.limiter.hit(OTP_REQUEST, ip)
        try:
            phone = normalise_phone(phone_raw)
        except ValueError:
            return
        user = (await self.s.execute(select(User).where(User.phone_e164 == phone))).scalar_one_or_none()
        if user is None or user.status == "deleted":
            return
        await self.s.execute(
            update(VerificationToken)
            .where(
                VerificationToken.user_id == user.id,
                VerificationToken.purpose == "phone_otp",
                VerificationToken.used_at.is_(None),
            )
            .values(used_at=self._now())
        )
        tok_id = new_id()
        self.s.add(
            VerificationToken(
                id=tok_id,
                user_id=user.id,
                purpose="phone_otp",
                token_hash=crypto.token_hash(f"{tok_id}:{self.settings.dev_otp_code}"),
                expires_at=self._now() + timedelta(minutes=OTP_MINUTES),
            )
        )
        await self.s.commit()

    async def verify_otp(self, phone_raw: str, code: str, ip: str) -> IssuedSession:
        self._otp_enabled()
        self.limiter.hit(LOGIN_IP, ip)
        try:
            phone = normalise_phone(phone_raw)
        except ValueError:
            raise GENERIC_LOGIN from None
        user = (await self.s.execute(select(User).where(User.phone_e164 == phone))).scalar_one_or_none()
        now = self._now()
        if user is None or user.status in ("deleted", "locked"):
            raise GENERIC_LOGIN
        if user.locked_until is not None and user.locked_until > now:
            raise too_many(int((user.locked_until - now).total_seconds()) or 1)
        tok = (
            await self.s.execute(
                select(VerificationToken)
                .where(
                    VerificationToken.user_id == user.id,
                    VerificationToken.purpose == "phone_otp",
                    VerificationToken.used_at.is_(None),
                    VerificationToken.expires_at > now,
                )
                .order_by(VerificationToken.created_at.desc())
                .limit(1)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if tok is None:
            raise GENERIC_LOGIN
        if not crypto.constant_eq(tok.token_hash, crypto.token_hash(f"{tok.id}:{code}")):
            tok.attempts += 1
            if tok.attempts >= OTP_MAX_ATTEMPTS:
                tok.used_at = now
                user.locked_until = now + timedelta(minutes=LOCK_MINUTES)
            await self.s.commit()
            raise GENERIC_LOGIN
        tok.used_at = now
        user.last_login_at = now
        issued = await self._issue(user, mfa=False)
        await self.s.commit()
        return issued

    # ------------------------------------------------------------------ staff TOTP
    async def mfa_setup(self, user: User) -> tuple[str, str]:
        if not user.needs_mfa:
            raise ProblemError(403, "Forbidden", code="forbidden")
        mfa = await self.s.get(UserMfa, user.id)
        if mfa is not None and mfa.enabled_at is not None:
            raise ProblemError(409, "MFA already enabled", code="mfa_already_enabled")
        secret = pyotp.random_base32()
        enc = crypto.encrypt(crypto.data_key(self.settings), secret.encode(), f"user_mfa:{user.id}")
        if mfa is None:
            self.s.add(UserMfa(user_id=user.id, enc_totp_secret=enc))
        else:
            mfa.enc_totp_secret = enc
        await self.s.commit()
        uri = pyotp.TOTP(secret).provisioning_uri(name=user.email or str(user.id), issuer_name="Noor Staff")
        return uri, secret

    async def mfa_verify(self, user: User, code: str, device: str | None = None) -> IssuedSession:
        mfa = await self.s.get(UserMfa, user.id)
        if mfa is None or not user.needs_mfa:
            raise ProblemError(400, "MFA not set up", code="mfa_not_setup")
        secret = crypto.decrypt(
            crypto.data_key(self.settings), mfa.enc_totp_secret, f"user_mfa:{user.id}"
        ).decode()
        totp = pyotp.TOTP(secret)
        now = self._now()
        step = int(now.timestamp()) // 30
        ok_step = None
        for delta in (-1, 0, 1):
            if crypto.constant_eq(totp.at(now + timedelta(seconds=30 * delta)), code):
                ok_step = step + delta
        if ok_step is None or (mfa.last_used_step is not None and ok_step <= mfa.last_used_step):
            raise ProblemError(401, "Invalid code", code="invalid_mfa_code")
        mfa.last_used_step = ok_step
        mfa.enabled_at = mfa.enabled_at or now
        issued = await self._issue(user, mfa=True, device=device)
        await self.s.commit()
        return issued

    async def mfa_enabled(self, user_id: uuid.UUID) -> bool:
        mfa = await self.s.get(UserMfa, user_id)
        return mfa is not None and mfa.enabled_at is not None

    # ------------------------------------------------------------------ profile
    async def patch_me(self, user: User, patch: MePatch) -> User:
        if patch.display_name is not None:
            try:
                user.display_name = clean_display_name(patch.display_name)
            except ValueError as exc:
                raise ProblemError(422, "Validation error", code="validation_error") from exc
        for field in ("preferred_locale", "ui_mode", "read_aloud", "gender_for_grammar"):
            value = getattr(patch, field)
            if value is not None:
                setattr(user, field, value)
        await self.s.commit()
        return user

    async def request_account_deletion(self, user: User) -> None:
        """FR-ACC-08 (stub until M17 data_requests in P2): hide immediately, revoke sessions."""
        now = self._now()
        user.status = "deleted"
        user.deleted_at = now
        audit.record(self.s, user.id, "account.deletion_request", ("user", user.id))
        await self._revoke_all(user.id, "account_deleted")
        await self.s.commit()
