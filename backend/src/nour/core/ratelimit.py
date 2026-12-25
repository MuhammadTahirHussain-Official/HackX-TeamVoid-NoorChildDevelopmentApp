"""In-process sliding-window rate limiter (one API instance in the MVP, §9.1). Clock is injected."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import timedelta

from nour.core.clock import Clock
from nour.core.errors import ProblemError


@dataclass(frozen=True)
class Limit:
    name: str
    max_events: int
    window: timedelta


class RateLimiter:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self._events: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def _prune(self, key: tuple[str, str], window: timedelta) -> deque[float]:
        now = self.clock.now().timestamp()
        q = self._events[key]
        while q and q[0] <= now - window.total_seconds():
            q.popleft()
        return q

    def retry_after(self, limit: Limit, subject: str) -> int:
        """Seconds until one more event is allowed; 0 when allowed now."""
        q = self._prune((limit.name, subject), limit.window)
        if len(q) < limit.max_events:
            return 0
        now = self.clock.now().timestamp()
        return max(1, int(q[0] + limit.window.total_seconds() - now + 0.999))

    def hit(self, limit: Limit, subject: str) -> None:
        """Record an event or raise 429 with Retry-After."""
        wait = self.retry_after(limit, subject)
        if wait:
            raise too_many(wait)
        self._events[(limit.name, subject)].append(self.clock.now().timestamp())

    def reset(self) -> None:
        self._events.clear()


def too_many(retry_after: int) -> ProblemError:
    return ProblemError(
        429,
        "Too many requests",
        code="rate_limited",
        detail="Please wait and try again.",
        headers={"Retry-After": str(retry_after)},
        extra={"retry_after": retry_after},
    )


LOGIN_ACCOUNT = Limit("login_account", 5, timedelta(minutes=1))
LOGIN_IP = Limit("login_ip", 20, timedelta(minutes=1))
REGISTER_IP = Limit("register_ip", 5, timedelta(hours=1))
RESET_ACCOUNT = Limit("reset_account", 3, timedelta(hours=1))
RESET_IP = Limit("reset_ip", 20, timedelta(hours=1))
OTP_REQUEST = Limit("otp_request", 5, timedelta(hours=1))
INVITE_CREATE = Limit("invite_create", 10, timedelta(days=1))  # per household
INVITE_ATTEMPT = Limit("invite_attempt", 10, timedelta(hours=1))  # per user: code lookups and accepts
EXPORT_HOUSEHOLD = Limit("export_household", 3, timedelta(days=1))  # §9.1
