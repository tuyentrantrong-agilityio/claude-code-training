"""Network guard: no test may open a connection to a paid AI provider.

The guard is installed around every test by the autouse fixture in tests/conftest.py. It
watches three levels, so a new HTTP client or a raw socket cannot slip past:

- httpx transports (the real ones; httpx.MockTransport is not touched);
- socket.create_connection and socket.socket.connect / connect_ex;
- DNS lookups (socket.getaddrinfo), which asyncio and anyio use before they connect.

A blocked call raises BlockedNetworkCall and is also recorded, so a test that catches the
exception still fails at teardown. Connections to localhost and other hosts are untouched.
"""

import socket
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx
import pytest

BLOCKED_HOSTS = ("api.deepgram.com", "api.anthropic.com", "api.openai.com")


class BlockedNetworkCall(RuntimeError):
    """A test tried to reach a paid AI provider."""


def is_blocked(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if not isinstance(host, str):
        return False
    name = host.strip().rstrip(".").lower()
    return any(name == blocked or name.endswith("." + blocked) for blocked in BLOCKED_HOSTS)


class NetworkGuard:
    def __init__(self) -> None:
        self.violations: list[str] = []

    def check(self, host: object, via: str) -> None:
        if is_blocked(host):
            message = f"blocked network call to {host} via {via}"
            self.violations.append(message)
            raise BlockedNetworkCall(
                f"{message}: tests must use the fake providers or httpx.MockTransport"
            )

    def clear(self) -> None:
        """For the guard's own tests, after they have checked the recorded violations."""
        self.violations.clear()


def _address_host(address: object) -> object:
    if isinstance(address, tuple) and address:
        return address[0]
    return None


@contextmanager
def installed(monkeypatch: pytest.MonkeyPatch) -> Iterator[NetworkGuard]:
    guard = NetworkGuard()

    real_getaddrinfo = socket.getaddrinfo
    real_create_connection = socket.create_connection
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_handle = httpx.HTTPTransport.handle_request
    real_async_handle = httpx.AsyncHTTPTransport.handle_async_request

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        guard.check(host, "socket.getaddrinfo")
        return real_getaddrinfo(host, *args, **kwargs)

    def create_connection(address: Any, *args: Any, **kwargs: Any) -> Any:
        guard.check(_address_host(address), "socket.create_connection")
        return real_create_connection(address, *args, **kwargs)

    def connect(self: socket.socket, address: Any) -> Any:
        guard.check(_address_host(address), "socket.connect")
        return real_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> Any:
        guard.check(_address_host(address), "socket.connect_ex")
        return real_connect_ex(self, address)

    def handle_request(self: httpx.HTTPTransport, request: httpx.Request) -> Any:
        guard.check(request.url.host, "httpx.HTTPTransport")
        return real_handle(self, request)

    async def handle_async_request(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> Any:
        guard.check(request.url.host, "httpx.AsyncHTTPTransport")
        return await real_async_handle(self, request)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket, "create_connection", create_connection)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle_async_request)
    yield guard
