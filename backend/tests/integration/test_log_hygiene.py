"""Logs never hold tokens, cookies, Authorization values, transcript text or document text."""

import logging
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.core.settings import get_settings
from app.providers.fakes import FakeLlm
from tests.integration.conftest import FakeGoogle, add_member, csrf_headers, make_org, sign_in
from tests.integration.test_ask import (
    PLANNING,
    ask_question,
    make_indexed,
    new_conversation,
    use_llm,
)
from tests.integration.test_documents import put_document
from tests.integration.test_mcp import (  # noqa: F401  (fixtures)
    call_raw,
    http,
    make_token,
    mcp_up,
    rpc,
)

DEV_LOGIN = "/api/v1/auth/dev-login"


@pytest.fixture(autouse=True)
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path / "files"))


def log_text(caplog: pytest.LogCaptureFixture) -> str:
    """Every record, formatted with its arguments and traceback."""
    return "\n".join(f"{r.name} {r.getMessage()} {r.exc_text or ''}" for r in caplog.records)


async def test_sign_in_and_mcp_calls_leave_no_secrets_or_content_in_the_logs(
    client: AsyncClient,
    google: FakeGoogle,
    http: AsyncClient,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(get_settings(), "dev_login_enabled", True)
    org = await make_org("Acme")
    user_id = await add_member(org, "owner@example.com", "owner")
    await make_indexed(org.schema_name, "Planning sync", PLANNING)
    await put_document(
        org.schema_name, user_id, "Handbook", b"Refund policy: five days.", visibility="org"
    )
    token = await make_token(org, user_id)
    bad_token = "rcz_" + "x" * 43

    # Sign in with Google and with dev-login, then use the session.
    response = await sign_in(client, google, "owner@example.com")
    state_cookie = response.request.headers["cookie"].split("=", 1)[1]
    session = client.cookies["recapz_session"]
    csrf = (await csrf_headers(client))["X-CSRF-Token"]
    assert (await client.post(DEV_LOGIN, json={"email": "owner@example.com"})).status_code == 204
    dev_session = client.cookies["recapz_session"]
    await client.post(DEV_LOGIN, json={"email": "stranger@example.com"})

    # Ask over REST, once working and once with a failing provider.
    use_llm(monkeypatch, FakeLlm())
    headers = await csrf_headers(client)
    conversation = await new_conversation(client, headers)
    await ask_question(client, headers, conversation, "What about the zebra campaign?")
    use_llm(monkeypatch, FakeLlm(fail_times=5, retryable=False))
    await ask_question(client, headers, conversation, "quarterly offsite in Lisbon?")

    use_llm(monkeypatch, FakeLlm())
    # MCP calls: tools that read text, a bad token and a missing one.
    await call_raw(http, token, "get_transcript", {"meeting_id": "not-a-uuid"})
    await call_raw(http, token, "search_knowledge", {"query": "zebra campaign"})
    await call_raw(http, token, "ask", {"question": "Refund policy five days?"})
    await rpc(http, bad_token, "tools/list")
    await rpc(http, None, "tools/list")
    await http.post("/mcp", content=b"{not json", headers={"Authorization": f"Bearer {token}"})

    text = log_text(caplog)
    assert caplog.records  # the capture works
    secrets = {
        "bearer token": token,
        "bad bearer token": bad_token,
        "session cookie": session,
        "dev-login session cookie": dev_session,
        "oauth state cookie": state_cookie,
        "csrf token": csrf,
        "authorization value": f"Bearer {token}",
    }
    for label, value in secrets.items():
        assert value not in text, f"{label} was logged"
    for phrase in (
        "zebra campaign",
        "quarterly offsite",
        "Marketing wants",
        "Refund policy",
        "five days",
    ):
        assert phrase not in text, f"content was logged: {phrase}"
