from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient, Response
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from app.core.errors import AppError
from app.core.security_headers import SecurityHeadersMiddleware
from app.core.settings import get_settings
from app.main import create_app
from tests.unit.prod_settings import PRODUCTION_ENV


async def _ok(_request: Request) -> Response:
    return JSONResponse({"ok": True})


async def _own_nosniff(_request: Request) -> Response:
    return JSONResponse({}, headers={"X-Content-Type-Options": "nosniff"})


async def _ranged(_request: Request) -> Response:
    async def body() -> AsyncIterator[bytes]:
        yield b"abc"

    return StreamingResponse(
        body(),
        status_code=206,
        media_type="audio/wav",
        headers={"Content-Range": "bytes 0-2/10", "Content-Length": "3"},
    )


def _client(hsts: bool = False) -> AsyncClient:
    app = Starlette(
        routes=[
            Route("/api/v1/x", _ok),
            Route("/mcp", _ok, methods=["POST"]),
            Route("/docs", _ok),
            Route("/api/v1/own", _own_nosniff),
            Route("/api/v1/audio", _ranged),
        ]
    )
    app.add_middleware(SecurityHeadersMiddleware, hsts=hsts)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_api_and_mcp_get_every_header() -> None:
    async with _client() as client:
        responses = [await client.get("/api/v1/x"), await client.post("/mcp")]
    for response in responses:
        h = response.headers
        assert h["x-content-type-options"] == "nosniff"
        assert h["referrer-policy"] == "strict-origin-when-cross-origin"
        assert h["x-frame-options"] == "DENY"
        assert h["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
        assert h["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
        assert "strict-transport-security" not in h


async def test_other_paths_only_forbid_framing_in_the_csp() -> None:
    async with _client() as client:
        response = await client.get("/docs")
    assert response.headers["content-security-policy"] == "frame-ancestors 'none'"


async def test_hsts_only_when_enabled() -> None:
    async with _client(hsts=True) as client:
        response = await client.get("/api/v1/x")
    assert response.headers["strict-transport-security"].startswith("max-age=")


async def test_a_header_set_by_the_route_is_not_repeated() -> None:
    async with _client() as client:
        response = await client.get("/api/v1/own")
    assert response.headers.get_list("x-content-type-options") == ["nosniff"]


async def test_range_responses_keep_status_body_and_headers() -> None:
    async with _client() as client:
        response = await client.get("/api/v1/audio", headers={"Range": "bytes=0-2"})
    assert response.status_code == 206 and response.content == b"abc"
    assert response.headers["content-range"] == "bytes 0-2/10"
    assert response.headers["content-length"] == "3"
    assert response.headers["x-content-type-options"] == "nosniff"


async def test_the_real_app_adds_headers_to_errors_and_hsts_follows_app_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def get(env: str) -> Response:
        monkeypatch.setenv("APP_ENV", env)
        monkeypatch.setenv("SECRET_KEY", "test-secret-key")
        if env == "production":
            for name, value in PRODUCTION_ENV.items():
                monkeypatch.setenv(name, value)
        get_settings.cache_clear()
        app = create_app()

        @app.get("/api/v1/missing-thing")
        async def missing() -> None:
            raise AppError("thing_not_found", "Nope", status_code=404)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            return await client.get("/api/v1/missing-thing")

    try:
        dev = await get("development")
        prod = await get("production")
    finally:
        get_settings.cache_clear()
    assert dev.status_code == prod.status_code == 404
    assert dev.headers["x-frame-options"] == "DENY"
    assert "strict-transport-security" not in dev.headers
    assert prod.headers["strict-transport-security"].startswith("max-age=")


async def test_unhandled_errors_are_a_json_500_with_headers() -> None:
    app = create_app()

    @app.get("/api/v1/boom")
    async def boom() -> None:
        raise RuntimeError("secret detail")

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/boom")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "secret detail" not in response.text
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["content-security-policy"].startswith("default-src 'none'")
