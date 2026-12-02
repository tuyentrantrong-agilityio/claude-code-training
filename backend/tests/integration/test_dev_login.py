from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.core.settings import get_settings
from app.db.models.public import Invite, Membership, User
from app.db.models.public import Session as SessionRow
from app.db.session import get_sessionmaker
from tests.integration.conftest import add_invite, add_member, csrf_headers, make_org, use_session

DEV_LOGIN = "/api/v1/auth/dev-login"
CONFIG = "/api/v1/auth/config"


@pytest.fixture
def dev_login_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "dev_login_enabled", True)


async def count(model: type) -> int:
    async with get_sessionmaker()() as db:
        return int(await db.scalar(select(func.count()).select_from(model)) or 0)


async def test_config_reports_dev_login_off_by_default(client: AsyncClient) -> None:
    response = await client.get(CONFIG)
    assert response.status_code == 200
    assert response.json() == {"dev_login_enabled": False}


@pytest.mark.usefixtures("dev_login_on")
async def test_config_reports_dev_login_on(client: AsyncClient) -> None:
    assert (await client.get(CONFIG)).json() == {"dev_login_enabled": True}


async def test_dev_login_is_404_when_disabled(client: AsyncClient) -> None:
    org = await make_org()
    await add_member(org, "a@example.com", "owner")
    response = await client.post(DEV_LOGIN, json={"email": "a@example.com"})
    assert response.status_code == 404
    assert "recapz_session" not in client.cookies
    assert await count(SessionRow) == 0


@pytest.mark.usefixtures("dev_login_on")
async def test_active_user_gets_a_session_with_csrf(client: AsyncClient) -> None:
    org = await make_org()
    await add_member(org, "owner@example.com", "owner")
    response = await client.post(DEV_LOGIN, json={"email": " Owner@Example.com "})
    assert response.status_code == 204
    cookie = response.headers["set-cookie"]
    assert "recapz_session=" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
    me = (await client.get("/api/v1/me")).json()
    assert me["user"]["email"] == "owner@example.com"
    assert me["organization"]["name"] == "Acme" and me["role"] == "owner"
    assert me["csrf_token"]
    async with get_sessionmaker()() as db:
        user = await db.scalar(select(User))
        assert user is not None and user.last_sign_in_at is not None
    # The session works for state-changing calls with its CSRF token, like a Google session.
    token = client.cookies["recapz_session"]
    assert (await client.post("/api/v1/auth/sign-out")).status_code == 403
    assert (
        await client.post("/api/v1/auth/sign-out", headers=await csrf_headers(client))
    ).status_code == 204
    use_session(client, token)
    assert (await client.get("/api/v1/me")).status_code == 401


@pytest.mark.usefixtures("dev_login_on")
async def test_pending_invite_is_accepted(client: AsyncClient) -> None:
    org = await make_org()
    await add_invite(org, "new@example.com", "member")
    response = await client.post(DEV_LOGIN, json={"email": "new@example.com"})
    assert response.status_code == 204
    me = (await client.get("/api/v1/me")).json()
    assert me["user"]["email"] == "new@example.com" and me["user"]["name"] == "new"
    assert me["role"] == "member"
    async with get_sessionmaker()() as db:
        invite = await db.scalar(select(Invite))
        assert invite is not None and invite.accepted_at is not None
        assert await db.scalar(select(func.count()).select_from(Membership)) == 1
    # Signing in again uses the membership; no second invite or membership appears.
    client.cookies.clear()
    assert (await client.post(DEV_LOGIN, json={"email": "new@example.com"})).status_code == 204
    assert await count(Membership) == 1 and await count(User) == 1


@pytest.mark.usefixtures("dev_login_on")
async def test_unknown_email_gets_the_not_invited_error(client: AsyncClient) -> None:
    await make_org()
    response = await client.post(DEV_LOGIN, json={"email": "stranger@example.com"})
    assert response.status_code == 403
    body = response.json()
    assert body["error"]["code"] == "not_invited"
    assert set(body["error"]) == {"code", "message", "details"}
    assert "recapz_session" not in client.cookies
    assert await count(User) == 0
    assert await count(Membership) == 0
    assert await count(SessionRow) == 0


@pytest.mark.usefixtures("dev_login_on")
async def test_expired_or_revoked_invites_are_rejected(client: AsyncClient) -> None:
    org = await make_org()
    await add_invite(org, "late@example.com", expires_in_days=-1)
    revoked = await add_invite(org, "gone@example.com")
    async with get_sessionmaker()() as db, db.begin():
        invite = await db.get(Invite, revoked)
        assert invite is not None
        invite.revoked_at = datetime.now(UTC)
    for email in ("late@example.com", "gone@example.com"):
        response = await client.post(DEV_LOGIN, json={"email": email})
        assert response.status_code == 403
    assert await count(User) == 0


@pytest.mark.usefixtures("dev_login_on")
async def test_bad_body_is_a_validation_error(client: AsyncClient) -> None:
    assert (await client.post(DEV_LOGIN, json={})).status_code == 400
    assert (await client.post(DEV_LOGIN, json={"email": ""})).status_code == 400
