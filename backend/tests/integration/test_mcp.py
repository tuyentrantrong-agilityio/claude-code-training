"""MCP endpoint: bearer auth, protocol basics, every tool and its permissions."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select, update

from app.core.security import hash_token
from app.core.settings import get_settings
from app.db.models.org import FollowUp, Meeting, RecapItem
from app.db.models.public import ApiToken, Organization
from app.db.session import get_sessionmaker, tenant_session
from app.main import app
from app.providers.fakes import FakeLlm
from app.services import tokens
from tests.integration.conftest import add_member, make_org
from tests.integration.test_ask import PLANNING, RELEASE, make_indexed, use_llm
from tests.integration.test_documents import put_document

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
HANDBOOK = b"Refund policy: customers get a refund within five days.\nShipping takes a week."


class NoLlm(FakeLlm):
    """Fails the test when a tool calls the LLM."""

    async def complete(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the LLM must not be called")

    def stream(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the LLM must not be called")


@pytest.fixture(autouse=True)
def storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path / "files"))


@pytest.fixture
async def mcp_up() -> AsyncIterator[None]:
    """Run the app lifespan in one task (anyio scopes must exit where they were entered)."""
    ready, stop = asyncio.Event(), asyncio.Event()

    async def run() -> None:
        async with app.router.lifespan_context(app):
            ready.set()
            await stop.wait()

    task = asyncio.create_task(run())
    await asyncio.wait_for(ready.wait(), timeout=10)
    yield
    stop.set()
    await task


@pytest.fixture
async def http(mcp_up: None) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def make_token(
    org: Organization,
    user_id: uuid.UUID,
    *,
    expires_in_days: int | None = None,
) -> str:
    async with get_sessionmaker()() as db:
        created = await tokens.create_token(db, user_id, org.id, "test", expires_in_days)
        await db.commit()
    return created.token


def bearer(token: str) -> dict[str, str]:
    return {**HEADERS, "Authorization": f"Bearer {token}"}


_ids = iter(range(1, 10_000))


async def rpc(
    http: AsyncClient, token: str | None, method: str, params: dict[str, Any] | None = None
) -> Response:
    headers = HEADERS if token is None else bearer(token)
    body = {"jsonrpc": "2.0", "id": next(_ids), "method": method, "params": params or {}}
    return await http.post("/mcp", json=body, headers=headers)


async def call(
    http: AsyncClient, token: str, name: str, arguments: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Call a tool and return its structured result; a tool error fails the test."""
    result = await call_raw(http, token, name, arguments)
    assert not result.get("isError"), result
    structured: dict[str, Any] = result["structuredContent"]
    assert json.loads(result["content"][0]["text"]) == structured
    return structured


async def call_raw(
    http: AsyncClient, token: str, name: str, arguments: dict[str, Any] | None = None
) -> dict[str, Any]:
    response = await rpc(http, token, "tools/call", {"name": name, "arguments": arguments or {}})
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()["result"]
    return result


async def user_in(org: Organization, email: str) -> tuple[uuid.UUID, str]:
    user_id = await add_member(org, email)
    return user_id, await make_token(org, user_id)


# ---- auth ----


async def test_missing_or_malformed_token_is_401(http: AsyncClient) -> None:
    response = await rpc(http, None, "tools/list")
    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Bearer")
    assert response.json()["error"]["code"] == "not_signed_in"
    for header in ("Basic abc", "Bearer", "Bearer    "):
        bad = await http.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={**HEADERS, "Authorization": header},
        )
        assert bad.status_code == 401


async def test_unknown_token_is_401(http: AsyncClient) -> None:
    await make_org("Acme")
    response = await rpc(http, "rcz_not-a-real-token", "tools/list")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"


async def test_revoked_expired_and_removed_member_tokens_are_401(http: AsyncClient) -> None:
    org = await make_org("Acme")
    user_id = await add_member(org, "a@example.com")
    revoked = await make_token(org, user_id)
    expired = await make_token(org, user_id, expires_in_days=30)
    valid = await make_token(org, user_id, expires_in_days=30)
    assert (await rpc(http, revoked, "tools/list")).status_code == 200
    async with get_sessionmaker()() as db, db.begin():
        await db.execute(
            update(ApiToken)
            .where(ApiToken.token_hash == hash_token(revoked))
            .values(revoked_at=datetime.now(UTC))
        )
        await db.execute(
            update(ApiToken)
            .where(ApiToken.token_hash == hash_token(expired))
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    assert (await rpc(http, revoked, "tools/list")).status_code == 401
    assert (await rpc(http, expired, "tools/list")).status_code == 401
    assert (await rpc(http, valid, "tools/list")).status_code == 200


async def test_last_used_at_is_set_on_use(http: AsyncClient) -> None:
    org = await make_org("Acme")
    token = await make_token(org, await add_member(org, "a@example.com"))
    async with get_sessionmaker()() as db:
        before = await db.scalar(select(ApiToken.last_used_at))
    assert before is None
    await rpc(http, token, "tools/list")
    async with get_sessionmaker()() as db:
        after = await db.scalar(select(ApiToken.last_used_at))
    assert after is not None


# ---- protocol ----


async def test_initialize_and_tools_list(http: AsyncClient) -> None:
    org = await make_org("Acme")
    token = await make_token(org, await add_member(org, "a@example.com"))
    init = await rpc(
        http,
        token,
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        },
    )
    assert init.status_code == 200
    result = init.json()["result"]
    assert result["serverInfo"]["name"] == "recapz"
    assert "tools" in result["capabilities"]

    listed = (await rpc(http, token, "tools/list")).json()["result"]["tools"]
    by_name = {t["name"]: t for t in listed}
    assert set(by_name) == {
        "search_meetings",
        "get_meeting",
        "get_transcript",
        "list_follow_ups",
        "search_knowledge",
        "ask",
        "list_documents",
    }
    for tool in listed:
        assert tool["description"]
        assert tool["inputSchema"]["type"] == "object"
        assert tool["annotations"]["readOnlyHint"] is True
    assert by_name["get_meeting"]["inputSchema"]["required"] == ["meeting_id"]
    assert by_name["search_knowledge"]["inputSchema"]["required"] == ["query"]
    assert by_name["list_follow_ups"]["inputSchema"]["properties"]["scope"]["enum"] == [
        "mine",
        "everyone",
    ]


# ---- tools ----


async def test_search_meetings_and_get_meeting(http: AsyncClient) -> None:
    org = await make_org("Acme")
    token = await make_token(org, await add_member(org, "a@example.com"))
    planning = await make_indexed(org.schema_name, "Planning sync", PLANNING)
    await make_indexed(org.schema_name, "Release review", RELEASE, status="incomplete", minutes=5)
    async with tenant_session(org.schema_name) as session:
        await session.execute(
            update(Meeting).where(Meeting.id == planning).values(summary="Offsite budget talk.")
        )
        session.add(RecapItem(meeting_id=planning, kind="key_point", seq=0, title="Budget"))
        session.add(RecapItem(meeting_id=planning, kind="chapter", seq=0, title="Intro", at_ms=0))
        session.add(FollowUp(meeting_id=planning, text="Book Lisbon", state="open"))

    found = await call(http, token, "search_meetings")
    assert [m["title"] for m in found["meetings"]] == ["Release review", "Planning sync"]
    assert set(found["meetings"][0]) == {"id", "title", "date", "language", "status"}
    assert found["meetings"][1]["date"].startswith("2026-11-01")
    ready = await call(http, token, "search_meetings", {"status": "ready", "query": "plan"})
    assert [m["id"] for m in ready["meetings"]] == [str(planning)]
    one = await call(http, token, "search_meetings", {"limit": 1})
    assert len(one["meetings"]) == 1

    detail = await call(http, token, "get_meeting", {"meeting_id": str(planning)})
    assert detail["title"] == "Planning sync"
    assert detail["summary"] == "Offsite budget talk."
    assert sorted(detail["participants"]) == ["Maya", "Noah"]
    assert [k["title"] for k in detail["key_points"]] == ["Budget"]
    assert [c["title"] for c in detail["chapters"]] == ["Intro"]
    assert [f["text"] for f in detail["follow_ups"]] == ["Book Lisbon"]


async def test_get_meeting_errors_are_tool_errors(http: AsyncClient) -> None:
    org = await make_org("Acme")
    token = await make_token(org, await add_member(org, "a@example.com"))
    missing = await call_raw(http, token, "get_meeting", {"meeting_id": str(uuid.uuid4())})
    assert missing["isError"] is True and "Meeting not found" in missing["content"][0]["text"]
    bad = await call_raw(http, token, "get_meeting", {"meeting_id": "nope"})
    assert bad["isError"] is True
    out_of_range = await call_raw(http, token, "search_meetings", {"limit": 0})
    assert out_of_range["isError"] is True


async def test_get_transcript_range_and_cap(http: AsyncClient) -> None:
    org = await make_org("Acme")
    token = await make_token(org, await add_member(org, "a@example.com"))
    lines = [("Maya", f"Line number {i}.") for i in range(6)]
    meeting = str(await make_indexed(org.schema_name, "Long", lines))  # segments at 0..5 s

    full = await call(http, token, "get_transcript", {"meeting_id": meeting})
    assert [s["start_ms"] for s in full["segments"]] == [0, 1000, 2000, 3000, 4000, 5000]
    assert full["segments"][0] == {"speaker": "Maya", "start_ms": 0, "text": "Line number 0."}
    assert full["truncated"] is False

    capped = await call(http, token, "get_transcript", {"meeting_id": meeting, "max_segments": 2})
    assert len(capped["segments"]) == 2 and capped["truncated"] is True

    window = await call(
        http, token, "get_transcript", {"meeting_id": meeting, "start_ms": 2000, "end_ms": 3000}
    )
    assert [s["start_ms"] for s in window["segments"]] == [2000, 3000]


async def test_list_follow_ups_scope_and_done(http: AsyncClient) -> None:
    org = await make_org("Acme")
    alice_id, alice = await user_in(org, "alice@example.com")
    meeting = await make_indexed(org.schema_name, "Planning", PLANNING)
    async with tenant_session(org.schema_name) as session:
        session.add_all(
            [
                FollowUp(meeting_id=meeting, text="Mine open", owner_user_id=alice_id),
                FollowUp(meeting_id=meeting, text="Theirs open", owner_name="Sam"),
                FollowUp(
                    meeting_id=meeting, text="Mine done", owner_user_id=alice_id, state="done"
                ),
            ]
        )
    mine = await call(http, alice, "list_follow_ups")
    assert [f["text"] for f in mine["follow_ups"]] == ["Mine open"]
    assert mine["follow_ups"][0]["meeting_title"] == "Planning"
    everyone = await call(http, alice, "list_follow_ups", {"scope": "everyone"})
    assert {f["text"] for f in everyone["follow_ups"]} == {"Mine open", "Theirs open"}
    done = await call(http, alice, "list_follow_ups", {"done": True})
    assert [f["text"] for f in done["follow_ups"]] == ["Mine done"]
    limited = await call(http, alice, "list_follow_ups", {"scope": "everyone", "limit": 1})
    assert len(limited["follow_ups"]) == 1


async def test_list_documents_scopes_and_privacy(http: AsyncClient) -> None:
    org = await make_org("Acme")
    alice_id, alice = await user_in(org, "alice@example.com")
    bob_id, bob = await user_in(org, "bob@example.com")
    schema = org.schema_name
    await put_document(schema, alice_id, "Alice private", HANDBOOK, index=False)
    await put_document(schema, alice_id, "Alice shared", HANDBOOK, visibility="org", index=False)
    await put_document(schema, bob_id, "Bob private", HANDBOOK, index=False)

    def titles(result: dict[str, Any]) -> set[str]:
        return {d["title"] for d in result["documents"]}

    assert titles(await call(http, alice, "list_documents")) == {"Alice private", "Alice shared"}
    assert titles(await call(http, alice, "list_documents", {"scope": "mine"})) == {
        "Alice private",
        "Alice shared",
    }
    assert titles(await call(http, alice, "list_documents", {"scope": "shared"})) == set()
    assert titles(await call(http, bob, "list_documents")) == {"Bob private", "Alice shared"}
    assert titles(await call(http, bob, "list_documents", {"scope": "shared"})) == {"Alice shared"}
    first = (await call(http, bob, "list_documents"))["documents"][0]
    assert set(first) == {"id", "title", "filename", "visibility", "status", "owner", "is_owner"}


async def test_search_knowledge_returns_cited_hits_without_llm(
    http: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = await make_org("Acme")
    alice_id, alice = await user_in(org, "alice@example.com")
    use_llm(monkeypatch, NoLlm())
    meeting = await make_indexed(org.schema_name, "Planning sync", PLANNING)
    document = await put_document(
        org.schema_name, alice_id, "Handbook", HANDBOOK, visibility="org", status="ready"
    )
    found = await call(http, alice, "search_knowledge", {"query": "zebra campaign"})
    hit = found["hits"][0]
    assert (hit["type"], hit["meeting_id"], hit["meeting_title"]) == (
        "meeting",
        str(meeting),
        "Planning sync",
    )
    assert hit["at_ms"] == 0 and "zebra" in hit["snippet"]
    docs = await call(http, alice, "search_knowledge", {"query": "refund policy", "limit": 3})
    doc_hit = next(h for h in docs["hits"] if h["type"] == "document")
    assert doc_hit["document_id"] == str(document)
    assert doc_hit["document_title"] == "Handbook"
    assert doc_hit["locator"] and len(docs["hits"]) <= 3


async def test_ask_returns_answer_and_citations(
    http: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = await make_org("Acme")
    _, alice = await user_in(org, "alice@example.com")
    use_llm(monkeypatch, FakeLlm())
    meeting = await make_indexed(org.schema_name, "Planning sync", PLANNING)
    answer = await call(http, alice, "ask", {"question": "zebra campaign"})
    assert answer["answer"].startswith("According to the meeting,")
    assert "[c" not in answer["answer"]
    assert answer["citations"]
    cite = answer["citations"][0]
    assert (cite["type"], cite["meeting_id"], cite["meeting_title"]) == (
        "meeting",
        str(meeting),
        "Planning sync",
    )


async def test_ask_without_matches_and_provider_failure(
    http: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = await make_org("Acme")
    _, alice = await user_in(org, "alice@example.com")
    use_llm(monkeypatch, FakeLlm())
    nothing = await call(http, alice, "ask", {"question": "anything at all"})
    assert nothing["citations"] == [] and nothing["answer"].startswith("I could not find")
    await make_indexed(org.schema_name, "Planning sync", PLANNING)
    use_llm(monkeypatch, FakeLlm(fail_times=5, retryable=False))
    failed = await call_raw(http, alice, "ask", {"question": "zebra campaign"})
    assert failed["isError"] is True
    assert "unavailable" in failed["content"][0]["text"]


# ---- permissions ----


async def test_private_documents_of_others_are_never_returned(
    http: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = await make_org("Acme")
    alice_id, alice = await user_in(org, "alice@example.com")
    _, bob = await user_in(org, "bob@example.com")
    use_llm(monkeypatch, FakeLlm())
    await put_document(
        org.schema_name, alice_id, "Secret plan", b"The kraken launches at dawn.", status="ready"
    )
    assert (await call(http, alice, "search_knowledge", {"query": "kraken"}))["hits"]
    assert (await call(http, bob, "search_knowledge", {"query": "kraken dawn"}))["hits"] == []
    bobs_answer = await call(http, bob, "ask", {"question": "kraken dawn"})
    assert bobs_answer["citations"] == []
    assert "Secret plan" not in json.dumps(bobs_answer)
    listing = await call(http, bob, "list_documents")
    assert "Secret plan" not in json.dumps(listing)


async def test_another_org_is_never_visible(
    http: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_llm(monkeypatch, FakeLlm())
    org_a, org_b = await make_org("Org A"), await make_org("Org B")
    a_id, token_a = await user_in(org_a, "a@example.com")
    _, token_b = await user_in(org_b, "b@example.com")
    meeting_a = await make_indexed(org_a.schema_name, "Alpha only", PLANNING)
    await put_document(
        org_a.schema_name, a_id, "Alpha doc", HANDBOOK, visibility="org", status="ready"
    )
    async with tenant_session(org_a.schema_name) as session:
        session.add(FollowUp(meeting_id=meeting_a, text="Alpha task", owner_name="Sam"))

    assert (await call(http, token_b, "search_meetings"))["meetings"] == []
    assert (await call(http, token_b, "list_documents"))["documents"] == []
    assert (await call(http, token_b, "list_follow_ups", {"scope": "everyone"}))["follow_ups"] == []
    assert (await call(http, token_b, "search_knowledge", {"query": "zebra refund"}))["hits"] == []
    for name in ("get_meeting", "get_transcript"):
        result = await call_raw(http, token_b, name, {"meeting_id": str(meeting_a)})
        assert result["isError"] is True and "Meeting not found" in result["content"][0]["text"]
    assert (await call(http, token_a, "search_meetings"))["meetings"]


async def test_token_cannot_reach_the_rest_api(http: AsyncClient) -> None:
    org = await make_org("Acme")
    token = await make_token(org, await add_member(org, "a@example.com"))
    response = await http.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
