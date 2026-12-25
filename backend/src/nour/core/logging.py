"""structlog JSON logging with a redaction processor (SECURITY_RULES §6, P0).

Redacts values of sensitive keys (password, token, authorization, cookie, email, phone, name, note,
message text…)
at any depth, and scrubs email/phone-like patterns from free strings.
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Mapping, MutableMapping
from typing import Any

import structlog

REDACTED = "[REDACTED]"

SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "email",
    "phone",
    "name",
    "nickname",
    "note",
    "message",
    "text",
    "content",
    "answer",
    "transcript",
    "totp",
    "otp",
    "csrf",
    "set-cookie",
    "x-api-key",
    "reason",
)
SAFE_KEYS = frozenset(
    {
        "event",
        "level",
        "timestamp",
        "logger",
        "request_id",
        "path",
        "method",
        "status",
        "duration_ms",
        "error_type",
        "logger_name",
        "route_name",
        "job_name",
        "provider",
    }
)

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE_RE = re.compile(r"(?:\+92|0092|92|0)3\d{2}[-\s]?\d{7}|\+\d[\d\s-]{8,}\d")
BEARER_RE = re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+")


def _is_sensitive(key: str) -> bool:
    k = key.lower()
    if k in SAFE_KEYS:
        return False
    return any(part in k for part in SENSITIVE_KEY_PARTS)


def _scrub_str(value: str) -> str:
    value = BEARER_RE.sub("Bearer " + REDACTED, value)
    value = EMAIL_RE.sub(REDACTED, value)
    return PHONE_RE.sub(REDACTED, value)


def redact(value: Any, key: str | None = None) -> Any:
    if key is not None and key.lower() in SAFE_KEYS:
        return value
    if key is not None and _is_sensitive(key):
        return REDACTED
    if isinstance(value, Mapping):
        return {k: redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return _scrub_str(value)
    return value


def redaction_processor(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for key in list(event_dict.keys()):
        if key == "event":
            if isinstance(event_dict[key], str):
                event_dict[key] = _scrub_str(event_dict[key])
            continue
        event_dict[key] = redact(event_dict[key], key)
    return event_dict


def configure_logging(level: str = "INFO", *, json: bool = True) -> None:
    renderer: Any = structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            redaction_processor,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level)),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=False,
    )
