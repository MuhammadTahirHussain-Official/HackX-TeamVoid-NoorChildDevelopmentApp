"""Authentication dependencies: bearer access JWT → active user; staff routes need the MFA claim."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from nour.core.deps import ClockDep, SessionDep, SettingsDep
from nour.core.errors import ProblemError
from nour.modules.identity.models import User
from nour.modules.identity.tokens import TokenError, verify_access


@dataclass
class Actor:
    user: User
    mfa: bool

    @property
    def id(self) -> uuid.UUID:
        return self.user.id


def _unauth(code: str) -> ProblemError:
    return ProblemError(401, "Unauthorized", code=code, headers={"WWW-Authenticate": "Bearer"})


async def current_actor(
    request: Request, session: SessionDep, settings: SettingsDep, clock: ClockDep
) -> Actor:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise _unauth("missing_token")
    try:
        claims = verify_access(settings.jwt_secret.get_secret_value(), token.strip(), now=clock.now())
    except TokenError as exc:
        raise _unauth("invalid_token") from exc
    user = await session.get(User, claims.user_id)
    if user is None or user.status in ("deleted", "locked"):
        raise _unauth("invalid_token")
    return Actor(user=user, mfa=claims.mfa)


async def staff_actor(actor: Annotated[Actor, Depends(current_actor)]) -> Actor:
    if not actor.user.is_staff:
        raise ProblemError(404, "Not found", code="not_found")
    if not actor.mfa:
        raise ProblemError(403, "Two-step verification required", code="mfa_required")
    return actor


ActorDep = Annotated[Actor, Depends(current_actor)]
StaffDep = Annotated[Actor, Depends(staff_actor)]
