"""RFC 9457 problem+json errors. No stack traces outside `local`."""

from __future__ import annotations

from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

PROBLEM_JSON = "application/problem+json"
log = structlog.get_logger("nour.errors")


class ProblemError(Exception):
    """Raise from services/routers to return a problem+json response."""

    def __init__(
        self,
        status: int,
        title: str,
        *,
        code: str = "about:blank",
        detail: str | None = None,
        extra: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(title)
        self.status = status
        self.title = title
        self.code = code
        self.detail = detail
        self.extra = extra or {}
        self.headers = headers


def not_found(what: str = "Resource") -> ProblemError:
    return ProblemError(404, f"{what} not found", code="not_found")


def forbidden(detail: str | None = None) -> ProblemError:
    return ProblemError(403, "Forbidden", code="forbidden", detail=detail)


def problem_body(
    status: int,
    title: str,
    *,
    code: str = "about:blank",
    detail: str | None = None,
    instance: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "type": code if code == "about:blank" else f"https://nour.app/problems/{code}",
        "title": title,
        "status": status,
    }
    if code != "about:blank":
        body["code"] = code  # §9.1: stable machine-readable code next to the RFC 9457 type URI
    rid = structlog.contextvars.get_contextvars().get("request_id")
    if rid:
        body["request_id"] = str(rid)
    if detail:
        body["detail"] = detail
    if instance:
        body["instance"] = instance
    if extra:
        body.update(extra)
    return body


def problem_response(
    status: int, body: dict[str, Any], headers: dict[str, str] | None = None
) -> JSONResponse:
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON, headers=headers)


def install_error_handlers(app: FastAPI, *, expose_internals: bool) -> None:
    @app.exception_handler(ProblemError)
    async def _problem(request: Request, exc: ProblemError) -> JSONResponse:
        return problem_response(
            exc.status,
            problem_body(
                exc.status,
                exc.title,
                code=exc.code,
                detail=exc.detail,
                instance=request.url.path,
                extra=exc.extra,
            ),
            exc.headers,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        titles = {404: "Not found", 405: "Method not allowed", 401: "Unauthorized", 403: "Forbidden"}
        title = titles.get(exc.status_code, str(exc.detail) if exc.detail else "Error")
        return problem_response(
            exc.status_code,
            problem_body(exc.status_code, title, instance=request.url.path),
            dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {
                "loc": [str(p) for p in e.get("loc", ())],
                "msg": str(e.get("msg", "")),
                "type": str(e.get("type", "")),
            }
            for e in exc.errors()
        ]
        return problem_response(
            422,
            problem_body(
                422,
                "Validation error",
                code="validation_error",
                instance=request.url.path,
                extra={"errors": errors},
            ),
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled_error", path=request.url.path, error_type=type(exc).__name__)
        detail = f"{type(exc).__name__}: {exc}" if expose_internals else None
        return problem_response(
            500,
            problem_body(
                500, "Internal server error", code="internal_error", detail=detail, instance=request.url.path
            ),
        )
