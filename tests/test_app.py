import asyncio
import json
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from httpx2 import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.core.config import Environment, Settings
from app.main import create_app

ORIGIN = "http://localhost:5173"


def connect(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def production(settings: Settings) -> Settings:
    return settings.model_copy(update={"environment": Environment.PRODUCTION})


async def test_root_returns_api_info(client: AsyncClient) -> None:
    response = await client.get("/")
    assert response.status_code == 200
    assert response.json()["message"] == "fastapi-starter Server"


@pytest.mark.parametrize("path", ["/health", "/ready"])
async def test_probes_return_ok(client: AsyncClient, path: str) -> None:
    response = await client.get(path)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_only_readiness_fails_without_a_database(settings: Settings) -> None:
    url = SecretStr("postgresql+psycopg://app:app@127.0.0.1:1/app")
    async with connect(create_app(settings.model_copy(update={"database_url": url}))) as client:
        assert (await client.get("/health")).status_code == 200
        response = await client.get("/ready")
    assert response.status_code == 503
    assert response.json()["error"] == "Service Unavailable"


async def test_unknown_route_returns_404_envelope(client: AsyncClient) -> None:
    response = await client.get("/does-not-exist")
    assert response.status_code == 404
    assert response.json() == {
        "success": False,
        "error": "Route not found",
        "message": "The requested endpoint does not exist",
    }


async def test_unsupported_method_returns_405_with_allow_header(client: AsyncClient) -> None:
    response = await client.put("/api/example")
    assert response.status_code == 405
    assert "allow" in response.headers
    assert response.json()["error"] == "Method Not Allowed"


async def test_security_headers_are_set(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"


async def test_request_id_is_echoed_only_when_well_formed(client: AsyncClient) -> None:
    kept = await client.get("/health", headers={"X-Request-ID": "test-id-123"})
    assert kept.headers["x-request-id"] == "test-id-123"

    replaced = await client.get("/health", headers={"X-Request-ID": "bad id {}"})
    assert len(replaced.headers["x-request-id"]) == 32


async def test_cors_allows_only_configured_origins(client: AsyncClient) -> None:
    allowed = await client.get("/health", headers={"Origin": ORIGIN})
    assert allowed.headers["access-control-allow-origin"] == ORIGIN

    denied = await client.get("/health", headers={"Origin": "http://evil.test"})
    assert "access-control-allow-origin" not in denied.headers


async def test_rate_limit_returns_429_readable_by_browsers(settings: Settings) -> None:
    app = create_app(settings.model_copy(update={"rate_limit_max": 1}))
    async with connect(app) as client:
        assert (await client.get("/")).status_code == 200
        limited = await client.get("/", headers={"Origin": ORIGIN})
        probe = await client.get("/health")
    assert limited.status_code == 429
    assert limited.json()["error"] == "Too Many Requests"
    assert int(limited.headers["retry-after"]) > 0
    assert limited.headers["access-control-allow-origin"] == ORIGIN
    assert probe.status_code == 200


async def test_oversized_body_returns_413_envelope(settings: Settings) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        for _ in range(20):
            yield b"x" * 10

    app = create_app(settings.model_copy(update={"max_body_bytes": 100}))
    async with connect(app) as client:
        declared = await client.post("/api/example", json={"name": "x" * 200})
        streamed = await client.post(
            "/api/example", content=chunks(), headers={"Content-Type": "application/json"}
        )
    for response in (declared, streamed):
        assert response.status_code == 413
        assert response.json()["success"] is False
        assert "x-request-id" in response.headers


async def test_route_can_raise_the_body_limit(settings: Settings) -> None:
    app = create_app(settings.model_copy(update={"max_body_bytes": 100}))

    @app.post("/upload", max_body_size=1000)
    async def upload(data: dict[str, str]) -> int:
        return len(data["name"])

    async with connect(app) as client:
        response = await client.post("/upload", json={"name": "x" * 200})
    assert response.json() == 200


async def test_slow_request_returns_503(settings: Settings) -> None:
    app = create_app(settings.model_copy(update={"request_timeout_seconds": 0.05}))

    @app.get("/slow")
    async def slow() -> None:
        await asyncio.sleep(5)

    async with connect(app) as client:
        response = await client.get("/slow")
    assert response.status_code == 503
    assert response.json()["message"] == "Request timed out"


async def test_timeout_does_not_cut_off_a_started_stream(settings: Settings) -> None:
    app = create_app(settings.model_copy(update={"request_timeout_seconds": 0.1}))

    async def parts() -> AsyncIterator[str]:
        yield "first,"
        await asyncio.sleep(0.3)
        yield "last"

    @app.get("/stream")
    async def stream() -> StreamingResponse:
        return StreamingResponse(parts())

    async with connect(app) as client:
        response = await client.get("/stream")
    assert response.text == "first,last"


async def test_unhandled_error_is_logged_but_hidden_in_production(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    app = create_app(production(settings))

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("kaboom")

    async with connect(app) as client:
        response = await client.get("/boom", headers={"X-Request-ID": "trace-me-1"})
    assert response.status_code == 500
    assert "kaboom" not in response.text
    assert response.headers["x-request-id"] == "trace-me-1"

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    failure = next(line for line in lines if line["event"] == "Unhandled error")
    assert failure["request_id"] == "trace-me-1"
    assert "RuntimeError: kaboom" in failure["exception"]


async def test_failure_after_the_response_starts_is_logged_with_its_request_id(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    app = create_app(production(settings))

    async def parts() -> AsyncIterator[str]:
        yield "first"
        raise RuntimeError("kaboom")

    @app.get("/stream")
    async def stream() -> StreamingResponse:
        return StreamingResponse(parts())

    async with connect(app) as client:
        with pytest.raises(RuntimeError, match="kaboom"):
            await client.get("/stream", headers={"X-Request-ID": "trace-me-2"})

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    failure = next(line for line in lines if "exception" in line)
    assert failure["request_id"] == "trace-me-2"


async def test_http_exception_with_structured_detail_keeps_its_status(settings: Settings) -> None:
    app = create_app(settings)

    @app.get("/teapot")
    async def teapot() -> None:
        raise HTTPException(418, detail={"reason": "short and stout"})

    async with connect(app) as client:
        response = await client.get("/teapot")
    assert response.status_code == 418
    assert "short and stout" in response.json()["message"]


async def test_docs_are_published_only_outside_production(
    client: AsyncClient, settings: Settings
) -> None:
    schema = (await client.get("/openapi.json")).json()
    assert {"/api/example", "/api/example/{example_id}"} <= schema["paths"].keys()
    assert (await client.get("/docs")).status_code == 200

    async with connect(create_app(production(settings))) as live:
        for path in ("/openapi.json", "/docs", "/redoc"):
            assert (await live.get(path)).status_code == 404
