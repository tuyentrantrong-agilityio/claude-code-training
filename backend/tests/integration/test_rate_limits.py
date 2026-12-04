"""Rate limits: sign-in per client address, uploads, Ask and token creation per user."""

from pathlib import Path

import pytest
from httpx import AsyncClient, Response

from app.core.settings import get_settings
from app.providers.fakes import FakeLlm
from tests.integration.conftest import (
    FakeGoogle,
    add_member,
    csrf_headers,
    sign_in,
    use_session,
)
from tests.integration.test_ask import (
    PLANNING,
    ask_question,
    make_indexed,
    new_conversation,
    use_llm,
)
from tests.integration.test_documents import upload_doc
from tests.integration.test_mcp import call_raw, http, make_token, mcp_up  # noqa: F401
from tests.integration.test_meetings import (  # noqa: F401  (helpers and autouse fixtures)
    UPLOADS,
    clean_jobs,
    make_wav,
    signed_in,
    storage_dir,
    upload,
)

DEV_LOGIN = "/api/v1/auth/dev-login"
CALLBACK = "/api/v1/auth/google/callback"
TOKENS = "/api/v1/me/tokens"


def assert_limited(response: Response) -> None:
    assert response.status_code == 429, response.text
    assert response.json()["error"]["code"] == "rate_limited"
    retry = int(response.headers["Retry-After"])
    assert retry >= 1
    assert response.json()["error"]["details"]["retry_after_seconds"] == retry


@pytest.fixture(autouse=True)
def docs_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path / "files"))


async def test_dev_login_is_limited_per_address(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "dev_login_enabled", True)
    for _ in range(10):  # the default: 10 a minute
        response = await client.post(DEV_LOGIN, json={"email": "nobody@example.com"})
        assert response.status_code == 403  # not invited, but not limited
    assert_limited(await client.post(DEV_LOGIN, json={"email": "nobody@example.com"}))


async def test_google_callback_and_dev_login_share_the_sign_in_limit(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "dev_login_enabled", True)
    monkeypatch.setattr(get_settings(), "rate_limit_sign_in_per_minute", 3)
    for _ in range(2):
        assert (await client.get(CALLBACK, params={"code": "x", "state": "y"})).status_code == 400
    assert (await client.post(DEV_LOGIN, json={"email": "a@example.com"})).status_code == 403
    assert_limited(await client.get(CALLBACK, params={"code": "x", "state": "y"}))
    assert_limited(await client.post(DEV_LOGIN, json={"email": "a@example.com"}))


async def test_token_creation_is_limited_per_user(client: AsyncClient, google: FakeGoogle) -> None:
    org, _, alice = await signed_in(client, google)
    alice_cookie = client.cookies["recapz_session"]
    for i in range(10):  # the default: 10 an hour
        assert (await client.post(TOKENS, json={"name": f"t{i}"}, headers=alice)).status_code == 201
    assert_limited(await client.post(TOKENS, json={"name": "one too many"}, headers=alice))
    # Revoking and listing are not limited; another user has their own budget.
    assert (await client.get(TOKENS)).status_code == 200
    await add_member(org, "bob@example.com")
    await sign_in(client, google, "bob@example.com")
    bob = await csrf_headers(client)
    assert (await client.post(TOKENS, json={"name": "bob"}, headers=bob)).status_code == 201
    use_session(client, alice_cookie)
    assert_limited(await client.post(TOKENS, json={"name": "still blocked"}, headers=alice))


async def test_requests_without_csrf_do_not_use_up_the_quota(
    client: AsyncClient, google: FakeGoogle
) -> None:
    _, _, headers = await signed_in(client, google)
    for _ in range(15):
        assert (await client.post(TOKENS, json={"name": "forged"})).status_code == 403
    assert (await client.post(TOKENS, json={"name": "real"}, headers=headers)).status_code == 201


async def test_uploads_of_meetings_and_documents_share_one_limit(
    client: AsyncClient, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "rate_limit_upload_per_hour", 3)
    _, _, headers = await signed_in(client, google)
    assert (await upload(client, headers, make_wav(1))).status_code == 201
    assert (await upload_doc(client, headers)).status_code == 201
    assert (await upload_doc(client, headers, name="b.txt")).status_code == 201
    assert_limited(await upload_doc(client, headers, name="c.txt"))
    assert_limited(await upload(client, headers, make_wav(1)))
    assert (await client.get("/api/v1/documents")).status_code == 200


async def test_the_default_upload_limit_is_twenty_an_hour(
    client: AsyncClient, google: FakeGoogle
) -> None:
    _, _, headers = await signed_in(client, google)
    for i in range(20):
        assert (await upload_doc(client, headers, name=f"{i}.txt")).status_code == 201
    assert_limited(await upload_doc(client, headers, name="21.txt"))


async def test_questions_are_limited_and_share_the_budget_with_the_mcp_ask_tool(
    client: AsyncClient,
    google: FakeGoogle,
    http: AsyncClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "rate_limit_ask_per_minute", 3)
    use_llm(monkeypatch, FakeLlm())
    org, user_id, headers = await signed_in(client, google)
    await make_indexed(org.schema_name, "Planning sync", PLANNING)
    conversation = await new_conversation(client, headers)
    assert (await ask_question(client, headers, conversation, "zebra campaign")).status_code == 200
    token = await make_token(org, user_id)
    first = await call_raw(http, token, "ask", {"question": "zebra campaign"})
    assert not first.get("isError")
    assert (await ask_question(client, headers, conversation, "zebra again")).status_code == 200
    limited = await call_raw(http, token, "ask", {"question": "zebra campaign"})
    assert limited["isError"] is True
    assert "Too many questions" in limited["content"][0]["text"]
    assert_limited(await ask_question(client, headers, conversation, "one more"))
    # Other tools are not part of the Ask budget.
    listed = await call_raw(http, token, "search_meetings", {})
    assert not listed.get("isError")
