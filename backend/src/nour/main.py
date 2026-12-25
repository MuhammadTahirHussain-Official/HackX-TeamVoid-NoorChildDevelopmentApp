"""FastAPI app factory."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import structlog
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from nour.ai.gateway import AIGateway, make_gateway
from nour.config import Settings, get_settings
from nour.core.clock import Clock, SystemClock
from nour.core.db import Database
from nour.core.email import EmailSender, make_email_sender
from nour.core.errors import install_error_handlers
from nour.core.ids import new_id
from nour.core.logging import configure_logging
from nour.core.ratelimit import RateLimiter

log = structlog.get_logger("nour.http")


def create_app(
    settings: Settings | None = None,
    *,
    database: Database | None = None,
    clock: Clock | None = None,
    email: EmailSender | None = None,
    gateway: AIGateway | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    clock = clock or SystemClock()
    configure_logging(json=settings.app_env != "local")
    db = database or Database(settings.database_url)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        await db.dispose()

    app = FastAPI(
        title="Noor API",
        version=settings.version,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs" if settings.is_dev else None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = db
    app.state.clock = clock
    app.state.gateway = gateway or make_gateway(settings)
    app.state.limiter = RateLimiter(clock)
    app.state.email = email or make_email_sender(settings)
    install_error_handlers(app, expose_internals=settings.app_env == "local")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "If-Match", "Idempotency-Key", "X-CSRF-Token"],
        expose_headers=["ETag", "X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        rid = request.headers.get("x-request-id") or str(new_id())
        rid = rid[:64]
        structlog.contextvars.bind_contextvars(request_id=rid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            structlog.contextvars.unbind_contextvars("request_id")
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), geolocation=(), microphone=(self)"
        response.headers["X-Frame-Options"] = "DENY"
        if not settings.is_dev:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        log.info(
            "request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            duration_ms=round((time.perf_counter() - start) * 1000, 1),
        )
        return response

    api = APIRouter(prefix="/api/v1")

    @api.get("/health", tags=["ops"])
    async def health() -> JSONResponse:
        db_ok = await db.ping()
        queue_ok = await db.queue_ok() if db_ok else False
        body = {
            "status": "ok" if db_ok else "degraded",
            "version": settings.version,
            "db": "ok" if db_ok else "down",
            "queue": "ok" if queue_ok else "down",
            "env": settings.app_env,
        }
        return JSONResponse(body, status_code=200 if db_ok else 503)

    app.include_router(api)
    from nour.api_routes import include_routes

    include_routes(app)
    return app


def app_factory() -> FastAPI:  # uvicorn --factory nour.main:app_factory
    return create_app()
