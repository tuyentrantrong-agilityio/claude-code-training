"""Every state-changing route under /api/v1 must refuse a request without the CSRF header."""

import pytest
from httpx import AsyncClient

from tests.integration.conftest import FakeGoogle, add_member, make_org, sign_in
from tests.route_table import fill, operations

# No session exists yet when these are called, so there is nothing to protect with a token.
# The OAuth callback is a GET; it is protected by the signed state cookie instead.
EXEMPT = {("POST", "/api/v1/auth/dev-login")}


def state_changing_routes() -> list[tuple[str, str]]:
    return [(m, p) for m, p in operations() if m != "GET" and (m, p) not in EXEMPT]


def test_the_sweep_sees_the_known_routes() -> None:
    routes = state_changing_routes()
    assert ("DELETE", "/api/v1/me") in routes
    assert ("POST", "/api/v1/me/tokens") in routes
    assert ("DELETE", "/api/v1/me/tokens/{token_id}") in routes
    assert ("DELETE", "/api/v1/meetings/{meeting_id}") in routes
    assert ("POST", "/api/v1/auth/sign-out") in routes
    assert len(routes) >= 15


@pytest.mark.parametrize(("method", "path"), state_changing_routes())
async def test_route_rejects_a_request_without_the_csrf_header(
    client: AsyncClient, google: FakeGoogle, method: str, path: str
) -> None:
    org = await make_org("Acme")
    await add_member(org, "owner@example.com", "owner")  # an owner passes the owner-only routes
    await sign_in(client, google, "owner@example.com")

    response = await client.request(method, fill(path))
    assert response.status_code == 403, (method, path, response.text)
    assert response.json()["error"]["code"] == "csrf_failed"

    wrong = await client.request(method, fill(path), headers={"X-CSRF-Token": "not-the-token"})
    assert wrong.status_code == 403
    assert wrong.json()["error"]["code"] == "csrf_failed"
