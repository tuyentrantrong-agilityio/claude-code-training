"""Personal access tokens API: create, list, revoke, and what is stored."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import text

from app.core.security import hash_token
from app.db.session import get_sessionmaker
from tests.integration.conftest import FakeGoogle, add_member, csrf_headers, sign_in
from tests.integration.test_meetings import signed_in  # noqa: F401  (helper)

TOKENS = "/api/v1/me/tokens"


async def create(client: AsyncClient, headers: dict[str, str], **body: object):  # type: ignore[no-untyped-def]
    return await client.post(TOKENS, json={"name": "Claude Code", **body}, headers=headers)


async def test_tokens_need_sign_in_and_csrf(client: AsyncClient, google: FakeGoogle) -> None:
    assert (await client.get(TOKENS)).status_code == 401
    assert (await client.post(TOKENS, json={"name": "x"})).status_code == 401
    await signed_in(client, google)
    assert (await client.post(TOKENS, json={"name": "x"})).status_code == 403
    assert (
        await client.delete(f"{TOKENS}/00000000-0000-0000-0000-000000000000")
    ).status_code == 403


async def test_create_returns_plain_token_once_and_stores_only_the_hash(
    client: AsyncClient, google: FakeGoogle
) -> None:
    _, user_id, headers = await signed_in(client, google)
    response = await create(client, headers, expires_in_days=30)
    assert response.status_code == 201
    body = response.json()
    plain = body["token"]
    assert plain.startswith("rcz_") and len(plain) > 40
    assert (body["name"], body["status"], body["last_used_at"]) == ("Claude Code", "active", None)
    assert body["prefix"] == plain[:10]
    expires = datetime.fromisoformat(body["expires_at"])
    assert timedelta(days=29, hours=23) < expires - datetime.now(UTC) <= timedelta(days=30)

    listed = (await client.get(TOKENS)).json()["items"]
    assert len(listed) == 1 and "token" not in listed[0]
    assert plain not in (await client.get(TOKENS)).text

    async with get_sessionmaker()() as db:
        rows = (await db.execute(text("SELECT * FROM public.api_tokens"))).mappings().all()
    assert len(rows) == 1
    row = rows[0]
    assert row["token_hash"] == hash_token(plain) != plain
    assert str(row["user_id"]) == str(user_id)
    assert plain not in " ".join(str(v) for v in row.values())


async def test_create_validates_name_and_expiry(client: AsyncClient, google: FakeGoogle) -> None:
    _, _, headers = await signed_in(client, google)
    for body in ({"name": "  "}, {"name": "x" * 81}, {"name": "ok", "expires_in_days": 7}, {}):
        response = await client.post(TOKENS, json=body, headers=headers)
        assert response.status_code == 400, body
        assert response.json()["error"]["code"] == "validation_error"
    never = (await create(client, headers, name=" Padded ", expires_in_days=None)).json()
    assert (never["name"], never["expires_at"]) == ("Padded", None)
    ninety = (await create(client, headers, expires_in_days=90)).json()
    assert ninety["expires_at"] is not None


async def test_list_hides_revoked_and_marks_expired(
    client: AsyncClient, google: FakeGoogle
) -> None:
    _, _, headers = await signed_in(client, google)
    keep = (await create(client, headers, name="keep")).json()
    old = (await create(client, headers, name="old", expires_in_days=30)).json()
    gone = (await create(client, headers, name="gone")).json()
    async with get_sessionmaker()() as db, db.begin():
        await db.execute(
            text(
                "UPDATE public.api_tokens SET expires_at = now() - interval '1 minute' "
                "WHERE name = 'old'"
            )
        )
    assert (await client.delete(f"{TOKENS}/{gone['id']}", headers=headers)).status_code == 204
    items = (await client.get(TOKENS)).json()["items"]
    assert {i["name"]: i["status"] for i in items} == {"keep": "active", "old": "expired"}
    assert {i["id"] for i in items} == {keep["id"], old["id"]}


async def test_revoke_is_scoped_to_the_owner(client: AsyncClient, google: FakeGoogle) -> None:
    org, _, alice_headers = await signed_in(client, google)
    token_id = (await create(client, alice_headers)).json()["id"]

    await add_member(org, "bob@example.com")
    await sign_in(client, google, "bob@example.com")
    bob_headers = await csrf_headers(client)
    assert (await client.get(TOKENS)).json()["items"] == []
    other = await client.delete(f"{TOKENS}/{token_id}", headers=bob_headers)
    assert other.status_code == 404
    assert other.json()["error"]["code"] == "token_not_found"

    await sign_in(client, google, "acme@example.com")
    alice_headers = await csrf_headers(client)
    assert len((await client.get(TOKENS)).json()["items"]) == 1
    assert (await client.delete(f"{TOKENS}/{token_id}", headers=alice_headers)).status_code == 204
    assert (await client.delete(f"{TOKENS}/{token_id}", headers=alice_headers)).status_code == 404
    assert (await client.get(TOKENS)).json()["items"] == []
