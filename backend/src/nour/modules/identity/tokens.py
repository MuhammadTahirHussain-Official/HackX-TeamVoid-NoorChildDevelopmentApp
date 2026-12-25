"""Access JWT (HS256, 15 min) issue/verify with strict alg/iss/aud/exp/iat checks."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import jwt

ISSUER = "nour"
AUDIENCE = "nour-api"
ALGORITHM = "HS256"


class TokenError(Exception):
    pass


@dataclass(frozen=True)
class AccessClaims:
    user_id: uuid.UUID
    role: str
    mfa: bool
    issued_at: datetime
    expires_at: datetime


def issue_access(
    secret: str, user_id: uuid.UUID, role: str, *, mfa: bool, now: datetime, minutes: int = 15
) -> tuple[str, datetime]:
    exp = now + timedelta(minutes=minutes)
    payload = {
        "sub": str(user_id),
        "role": role,
        "mfa": mfa,
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, secret, algorithm=ALGORITHM), exp


def verify_access(secret: str, token: str, *, now: datetime) -> AccessClaims:
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != ALGORITHM:
            raise TokenError("bad_alg")
        data = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            audience=AUDIENCE,
            issuer=ISSUER,
            options={
                "require": ["exp", "iat", "sub", "iss", "aud"],
                "verify_exp": False,
                "verify_iat": False,
                "verify_nbf": False,
            },
        )
    except jwt.PyJWTError as exc:
        raise TokenError("invalid") from exc
    ts = now.timestamp()
    if int(data["exp"]) <= ts or int(data["iat"]) > ts + 30:
        raise TokenError("expired")
    try:
        uid = uuid.UUID(str(data["sub"]))
    except ValueError as exc:
        raise TokenError("bad_sub") from exc
    return AccessClaims(
        user_id=uid,
        role=str(data.get("role", "parent")),
        mfa=bool(data.get("mfa", False)),
        issued_at=datetime.fromtimestamp(int(data["iat"]), tz=now.tzinfo),
        expires_at=datetime.fromtimestamp(int(data["exp"]), tz=now.tzinfo),
    )
