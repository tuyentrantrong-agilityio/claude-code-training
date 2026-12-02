"""ASGI endpoint for /mcp: bearer-token check in front of the MCP streamable HTTP app.

The server is stateless (every request carries its own token, so a revoked token stops
working at once) and answers with plain JSON. Tokens are never logged.
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp, Receive, Scope, Send

from app.db.session import get_sessionmaker
from app.mcp_server.tools import build_server, current_principal
from app.services import tokens

MCP_PATH = "/mcp"
CHALLENGE = b'Bearer realm="recapz"'


def bearer_token(scope: Scope) -> str | None:
    for name, value in scope["headers"]:
        if name == b"authorization":
            scheme, _, rest = bytes(value).decode("latin-1").partition(" ")
            if scheme.lower() == "bearer" and rest.strip():
                return rest.strip()
    return None


async def _reply(send: Send, status: int, code: str, message: str) -> None:
    body = json.dumps({"error": {"code": code, "message": message, "details": {}}}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    if status == 401:
        headers.append((b"www-authenticate", CHALLENGE))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class McpGateway:
    """Mounted at /mcp. start() runs the MCP session manager for the life of the app."""

    def __init__(self) -> None:
        self._app: ASGIApp | None = None

    @asynccontextmanager
    async def start(self) -> AsyncIterator[None]:
        server = build_server()
        # Clients send a bearer token, not cookies, so DNS rebinding cannot borrow a login.
        security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
        self._app = server.streamable_http_app(
            streamable_http_path=MCP_PATH,
            stateless_http=True,
            json_response=True,
            transport_security=security,
        )
        try:
            async with server.session_manager.run():
                yield
        finally:
            self._app = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        plain = bearer_token(scope)
        if plain is None:
            await _reply(
                send, 401, "not_signed_in", "Send a personal access token as a Bearer token."
            )
            return
        async with get_sessionmaker()() as db:
            principal = await tokens.authenticate(db, plain)
            await db.commit()
        if principal is None:
            await _reply(send, 401, "invalid_token", "The token is invalid, expired or revoked.")
            return
        if self._app is None:
            await _reply(send, 503, "mcp_unavailable", "The MCP server is not running.")
            return
        reset = current_principal.set(principal)
        try:
            await self._app(scope, receive, send)
        finally:
            current_principal.reset(reset)
