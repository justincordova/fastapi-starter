"""Plain ASGI middleware. Starlette's BaseHTTPMiddleware is slower and breaks context variables."""

import asyncio
import math
import re
import time
import uuid

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.responses import error_response

REQUEST_ID_HEADER = "X-Request-ID"
REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{8,64}")
PROBE_PATHS = frozenset({"/health", "/ready"})

logger = structlog.stdlib.get_logger(__name__)


class RequestContextMiddleware:
    """Give each request an ID, put it on every log line, and log the request when it ends."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        sent_id = Headers(scope=scope).get(REQUEST_ID_HEADER, "")
        request_id = sent_id if REQUEST_ID_PATTERN.fullmatch(sent_id) else uuid.uuid4().hex
        started = time.perf_counter()
        status = 500

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        with structlog.contextvars.bound_contextvars(request_id=request_id):
            try:
                await self.app(scope, receive, send_with_id)
            finally:
                if status >= 500:
                    log = logger.error
                elif status >= 400:
                    log = logger.warning
                elif scope["path"] in PROBE_PATHS:
                    log = logger.debug
                else:
                    log = logger.info
                log(
                    "Request completed",
                    method=scope["method"],
                    path=scope["path"],
                    status=status,
                    duration_ms=round((time.perf_counter() - started) * 1000, 1),
                )


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, *, production: bool) -> None:
        self.app = app
        self.headers = {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
        }
        if production:
            # The interactive docs, which are off in production, need scripts this policy blocks.
            self.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
            self.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(self.headers)
            await send(message)

        await self.app(scope, receive, send_with_headers)


class RateLimitMiddleware:
    """A fixed window per client IP, kept in memory.

    Each process counts on its own, so use a shared store such as Redis when running several.
    """

    def __init__(self, app: ASGIApp, *, limit: int, window_seconds: int) -> None:
        self.app = app
        self.limit = limit
        self.window_seconds = window_seconds
        self.hits: dict[str, int] = {}
        self.window_ends = 0.0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in PROBE_PATHS:
            await self.app(scope, receive, send)
            return

        now = time.monotonic()
        if now >= self.window_ends:
            # All clients share one window, so old entries are dropped together.
            self.hits.clear()
            self.window_ends = now + self.window_seconds
        client = scope["client"][0] if scope.get("client") else "unknown"
        hits = self.hits[client] = self.hits.get(client, 0) + 1

        reset = math.ceil(self.window_ends - now)
        remaining = max(0, self.limit - hits)
        headers = {
            "RateLimit-Policy": f"{self.limit};w={self.window_seconds}",
            "RateLimit": f"limit={self.limit}, remaining={remaining}, reset={reset}",
        }

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(headers)
            await send(message)

        if hits > self.limit:
            response = error_response(
                429,
                "Too many requests, please try again later",
                headers={"Retry-After": str(reset)},
            )
            await response(scope, receive, send_with_headers)
            return
        await self.app(scope, receive, send_with_headers)


def is_plain_413(message: Message) -> bool:
    """Whether this starts the plain-text reply that FastAPI's `max_body_size` sends."""
    content_type = Headers(raw=message["headers"]).get("content-type", "")
    return message["status"] == 413 and content_type.startswith("text/plain")


class RequestGuardMiddleware:
    """Answer for requests that are too large, too slow, or that hit an unexpected error.

    This sits inside the other middleware so these responses also get CORS headers and an ID.
    """

    def __init__(self, app: ASGIApp, *, settings: Settings) -> None:
        self.app = app
        self.timeout_seconds = settings.request_timeout_seconds
        self.show_errors = not settings.is_production

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = False
        replaced = False

        async def send_guarded(message: Message) -> None:
            nonlocal started, replaced
            if message["type"] == "http.response.start":
                started = True
                # Streams and background tasks may run for longer.
                deadline.reschedule(None)
                if is_plain_413(message):
                    replaced = True
                    response = error_response(413, "Request body is too large")
                    await response(scope, receive, send)
            if not replaced:
                await send(message)

        deadline = asyncio.timeout(self.timeout_seconds)
        try:
            async with deadline:
                await self.app(scope, receive, send_guarded)
        except Exception as exc:
            if started:
                # Too late for an error response. The server closes the connection instead.
                logger.exception("Response failed partway")
                raise
            if deadline.expired():
                logger.warning("Request timed out")
                response = error_response(503, "Request timed out")
            else:
                logger.exception("Unhandled error")
                message = str(exc) if self.show_errors else "Something went wrong on our end"
                response = error_response(500, message)
            await response(scope, receive, send)


def add_middleware(app: FastAPI, settings: Settings) -> None:
    """Each call wraps the ones before it, so the last one added runs first."""
    app.add_middleware(RequestGuardMiddleware, settings=settings)
    app.add_middleware(GZipMiddleware)
    app.add_middleware(
        RateLimitMiddleware,
        limit=settings.rate_limit_max,
        window_seconds=settings.rate_limit_window_seconds,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[REQUEST_ID_HEADER, "RateLimit", "RateLimit-Policy", "Retry-After"],
    )
    app.add_middleware(SecurityHeadersMiddleware, production=settings.is_production)
    app.add_middleware(RequestContextMiddleware)
