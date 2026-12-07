"""The network guard trips on every paid provider host and leaves everything else alone."""

import asyncio
import contextlib
import socket

import httpx
import pytest

from app.core.settings import get_settings
from tests.network_guard import BLOCKED_HOSTS, BlockedNetworkCall, NetworkGuard, is_blocked


def test_blocked_host_matching() -> None:
    assert BLOCKED_HOSTS == ("api.deepgram.com", "api.anthropic.com", "api.openai.com")
    for host in ("api.openai.com", "API.OpenAI.com.", b"api.anthropic.com", "eu.api.deepgram.com"):
        assert is_blocked(host)
    for host in ("localhost", "127.0.0.1", "example.com", "notapi.openai.com", None, 5):
        assert not is_blocked(host)


def test_suite_forces_fake_providers() -> None:
    settings = get_settings()
    assert (settings.provider_stt_batch, settings.provider_llm, settings.provider_embedding) == (
        "fake",
        "fake",
        "fake",
    )
    assert not (settings.deepgram_api_key or settings.anthropic_api_key or settings.openai_api_key)


@pytest.mark.parametrize("host", BLOCKED_HOSTS)
async def test_async_httpx_request_trips_guard(
    host: str, network_guard_active: NetworkGuard
) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(BlockedNetworkCall, match=host):
            await client.post(f"https://{host}/v1/anything", json={})
    assert len(network_guard_active.violations) == 1
    network_guard_active.clear()


@pytest.mark.parametrize("host", BLOCKED_HOSTS)
def test_sync_httpx_request_trips_guard(host: str, network_guard_active: NetworkGuard) -> None:
    with httpx.Client() as client, pytest.raises(BlockedNetworkCall, match=host):
        client.get(f"https://{host}/")
    assert network_guard_active.violations
    network_guard_active.clear()


def test_raw_socket_connect_trips_guard(network_guard_active: NetworkGuard) -> None:
    with pytest.raises(BlockedNetworkCall):
        socket.create_connection(("api.openai.com", 443), timeout=1)
    with socket.socket() as sock:
        with pytest.raises(BlockedNetworkCall):
            sock.connect(("api.anthropic.com", 443))
        with pytest.raises(BlockedNetworkCall):
            sock.connect_ex(("api.deepgram.com", 443))
    assert len(network_guard_active.violations) == 3
    network_guard_active.clear()


def test_dns_lookup_trips_guard(network_guard_active: NetworkGuard) -> None:
    with pytest.raises(BlockedNetworkCall):
        socket.getaddrinfo("api.deepgram.com", 443)
    network_guard_active.clear()


async def test_asyncio_connection_trips_guard(network_guard_active: NetworkGuard) -> None:
    loop = asyncio.get_running_loop()
    with pytest.raises(BlockedNetworkCall):
        await loop.create_connection(asyncio.Protocol, "api.openai.com", 443)
    assert network_guard_active.violations
    network_guard_active.clear()


def test_swallowed_error_is_still_recorded(network_guard_active: NetworkGuard) -> None:
    """Code that catches the exception cannot hide the call: teardown fails the test."""
    with contextlib.suppress(Exception):
        httpx.get("https://api.anthropic.com/v1/messages")
    assert network_guard_active.violations == [
        "blocked network call to api.anthropic.com via httpx.HTTPTransport"
    ]
    network_guard_active.clear()  # without this the fixture would fail this test


def test_other_traffic_is_allowed(network_guard_active: NetworkGuard) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"host": request.url.host})

    # A mock transport for a paid host never leaves the process, so it is fine.
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert client.get("https://api.openai.com/v1/embeddings").json() == {
            "host": "api.openai.com"
        }

    # A real connection to the local machine is not blocked.
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        with socket.create_connection(server.getsockname(), timeout=2):
            pass
    assert network_guard_active.violations == []
