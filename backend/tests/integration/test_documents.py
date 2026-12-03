"""Documents API, the index_document job, visibility in Ask and citations."""

import uuid
from functools import partial
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text

from app.core.settings import get_settings
from app.db.models.org import Citation, Document, Job, SearchChunk, UsageEvent
from app.db.models.public import Organization
from app.db.session import get_sessionmaker, tenant_session
from app.jobs import queue
from app.jobs.handlers.index_document import INDEX_DOCUMENT_ERROR
from app.jobs.registry import JobContext, dispatch
from app.jobs.worker import Worker
from app.providers import registry
from app.providers.fakes import FakeEmbedding, FakeLlm
from app.services import ask
from app.storage import document_key, get_storage
from tests.doc_files import make_docx, make_pdf
from tests.integration.conftest import (
    FakeGoogle,
    add_member,
    csrf_headers,
    make_org,
    sign_in,
    use_session,
)
from tests.integration.test_ask import (  # noqa: F401  (helpers)
    CONVERSATIONS,
    NOT_FOUND,
    PLANNING,
    ask_question,
    make_indexed,
    new_conversation,
    parse_sse,
    use_llm,
)
from tests.integration.test_meetings import (  # noqa: F401  (autouse fixtures)
    clean_jobs,
    signed_in,
)

DOCS = "/api/v1/documents"
HANDBOOK = b"Refund policy: customers get a refund within five days.\nShipping takes a week."
ROADMAP = b"# Plans\nThe aurora project launches in spring.\n"


@pytest.fixture(autouse=True)
def docs_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path / "files"))
    return tmp_path / "files"


async def upload_doc(
    client: AsyncClient,
    headers: dict[str, str],
    data: bytes = HANDBOOK,
    name: str = "handbook.txt",
    **form: str,
):  # type: ignore[no-untyped-def]
    return await client.post(
        DOCS, files={"file": (name, data, "application/octet-stream")}, data=form, headers=headers
    )


async def run_jobs(times: int = 1) -> None:
    for _ in range(times):
        await Worker().run_once()


async def put_document(
    schema: str,
    owner_id: uuid.UUID,
    title: str,
    data: bytes,
    *,
    visibility: str = "private",
    filename: str = "doc.txt",
    status: str = "processing",
    index: bool = True,
) -> uuid.UUID:
    """A stored document; the real job handler indexes it when index is true."""
    document_id = uuid.uuid4()
    ext = filename.rsplit(".", 1)[1]
    key = document_key(schema, document_id, f"original.{ext}")
    storage = get_storage()

    async def stream():  # type: ignore[no-untyped-def]
        yield data

    await storage.save(stream(), key)
    async with tenant_session(schema) as session:
        session.add(
            Document(
                id=document_id,
                title=title,
                filename=filename,
                size_bytes=len(data),
                storage_key=key,
                owner_id=owner_id,
                visibility=visibility,
                status=status,
            )
        )
    if index:
        await run_index(schema, document_id)
    return document_id


async def run_index(schema: str, document_id: uuid.UUID) -> None:
    ctx = JobContext(
        schema_name=schema,
        job_id=uuid.uuid4(),
        meeting_id=None,
        document_id=document_id,
        session_factory=partial(tenant_session, schema),
    )
    await dispatch("index_document", ctx)


async def two_users(client: AsyncClient, google: FakeGoogle):  # type: ignore[no-untyped-def]
    """An org with Acme (first) and Bob; returns org, ids, cookies and CSRF headers."""
    org, alice_id, alice_headers = await signed_in(client, google)
    alice_cookie = client.cookies["recapz_session"]
    bob_id = await add_member(org, "bob@example.com")
    await sign_in(client, google, "bob@example.com")
    bob_cookie = client.cookies["recapz_session"]
    bob_headers = await csrf_headers(client)
    return org, (alice_id, alice_cookie, alice_headers), (bob_id, bob_cookie, bob_headers)


# ---- upload validation ----


async def test_upload_requires_sign_in_and_csrf(client: AsyncClient, google: FakeGoogle) -> None:
    files = {"file": ("a.txt", b"hello", "text/plain")}
    assert (await client.post(DOCS, files=files)).status_code == 401
    await signed_in(client, google)
    response = await client.post(DOCS, files=files)
    assert (response.status_code, response.json()["error"]["code"]) == (403, "csrf_failed")


@pytest.mark.parametrize(
    ("name", "data", "status", "code"),
    [
        ("tool.exe", b"MZ", 400, "unsupported_file_type"),
        ("noext", b"hello", 400, "unsupported_file_type"),
        ("empty.txt", b"", 400, "empty_file"),
        ("fake.pdf", b"just text", 400, "invalid_file"),
        ("fake.docx", b"just text", 400, "invalid_file"),
        ("binary.md", b"abc\x00def", 400, "invalid_file"),
    ],
)
async def test_upload_rejects_bad_files_and_keeps_nothing(
    client: AsyncClient,
    google: FakeGoogle,
    docs_dir: Path,
    name: str,
    data: bytes,
    status: int,
    code: str,
) -> None:
    org, _, headers = await signed_in(client, google)
    response = await upload_doc(client, headers, data, name)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert not [p for p in docs_dir.rglob("*") if p.is_file()]
    async with tenant_session(org.schema_name) as session:
        assert await session.scalar(select(func.count()).select_from(Document)) == 0
        assert await session.scalar(select(func.count()).select_from(Job)) == 0


async def test_upload_over_the_size_limit_is_413(
    client: AsyncClient, google: FakeGoogle, docs_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "max_document_mb", 0.001)  # about 1 KB
    _, _, headers = await signed_in(client, google)
    response = await upload_doc(client, headers, b"x" * 5000)
    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "file_too_large" and error["details"]["max_upload_bytes"] == 1048
    assert not [p for p in docs_dir.rglob("*") if p.is_file()]
    assert (await upload_doc(client, headers, b"x" * 500)).status_code == 201


async def test_bad_visibility_is_a_validation_error(
    client: AsyncClient, google: FakeGoogle
) -> None:
    _, _, headers = await signed_in(client, google)
    response = await upload_doc(client, headers, visibility="everyone")
    assert (response.status_code, response.json()["error"]["code"]) == (400, "validation_error")


# ---- upload, indexing and status ----


async def test_upload_creates_processing_document_and_job_then_ready(
    client: AsyncClient, google: FakeGoogle, docs_dir: Path
) -> None:
    org, user_id, headers = await signed_in(client, google)
    response = await upload_doc(client, headers)
    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "handbook" and body["filename"] == "handbook.txt"
    assert (body["status"], body["visibility"], body["error"]) == ("processing", "private", None)
    assert body["is_owner"] is True and body["owner_id"] == str(user_id)
    assert body["owner_name"] == "Test User"
    assert body["size_bytes"] == len(HANDBOOK) and body["locator_kind"] == "section"
    document_id = uuid.UUID(body["id"])
    stored = docs_dir / org.schema_name / str(document_id) / "original.txt"
    assert stored.read_bytes() == HANDBOOK
    async with tenant_session(org.schema_name) as session:
        jobs = (await session.execute(select(Job.kind, Job.state, Job.document_id))).all()
    assert jobs == [("index_document", "queued", document_id)]

    await run_jobs()
    detail = (await client.get(f"{DOCS}/{document_id}")).json()
    assert (detail["status"], detail["error"], detail["chunk_count"]) == ("ready", None, 1)
    assert detail["preview"].startswith("Refund policy")
    async with tenant_session(org.schema_name) as session:
        row = (
            await session.execute(
                text(
                    "SELECT source_type, meeting_id, document_id, page, start_ms, "
                    "tsv IS NOT NULL, vector_dims(embedding) FROM search_chunks"
                )
            )
        ).one()
        embedded = await session.scalar(
            select(func.count()).select_from(UsageEvent).where(UsageEvent.function == "embedding")
        )
    assert tuple(row) == ("document", None, document_id, 1, None, True, 8)
    assert embedded == 1


async def test_title_and_visibility_can_be_given_at_upload(
    client: AsyncClient, google: FakeGoogle
) -> None:
    _, _, headers = await signed_in(client, google)
    body = (await upload_doc(client, headers, title="  Team handbook ", visibility="org")).json()
    assert (body["title"], body["visibility"]) == ("Team handbook", "org")


async def test_docx_and_pdf_are_indexed_with_sections_and_pages(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org, _, headers = await signed_in(client, google)
    docx = make_docx([("Heading1", "Budget"), (None, "Offsite approved."), ("Heading1", "Risks")])
    pdf = make_pdf(["First page about pricing", "Second page about hiring"])
    pdf_id = (await upload_doc(client, headers, pdf, "plan.pdf")).json()["id"]
    docx_id = (await upload_doc(client, headers, docx, "notes.docx")).json()["id"]
    await run_jobs(1)  # one job per organization per run
    await run_jobs(1)
    for document_id in (pdf_id, docx_id):
        assert (await client.get(f"{DOCS}/{document_id}")).json()["status"] == "ready"
    assert (await client.get(f"{DOCS}/{pdf_id}")).json()["locator_kind"] == "page"
    async with tenant_session(org.schema_name) as session:
        rows = (
            await session.execute(
                select(SearchChunk.document_id, SearchChunk.page, SearchChunk.text).order_by(
                    SearchChunk.document_id, SearchChunk.seq
                )
            )
        ).all()
    by_doc = {d: [(p, t) for dd, p, t in rows if dd == uuid.UUID(d)] for d in (pdf_id, docx_id)}
    assert [p for p, _ in by_doc[pdf_id]] == [1, 2]
    assert "hiring" in by_doc[pdf_id][1][1]
    assert [p for p, _ in by_doc[docx_id]] == [1, 2]


async def test_unreadable_file_fails_with_a_short_reason(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org, _, headers = await signed_in(client, google)
    document_id = (await upload_doc(client, headers, b"%PDF-1.4 broken", "bad.pdf")).json()["id"]
    await run_jobs()
    detail = (await client.get(f"{DOCS}/{document_id}")).json()
    assert (detail["status"], detail["error"]) == ("failed", "Could not read this PDF.")
    async with tenant_session(org.schema_name) as session:
        job = (await session.execute(select(Job.state, Job.attempts))).one()
        chunks = await session.scalar(select(func.count()).select_from(SearchChunk))
    assert tuple(job) == ("failed", 1) and chunks == 0  # not retried


async def test_text_without_words_and_missing_file_fail(
    client: AsyncClient, google: FakeGoogle, docs_dir: Path
) -> None:
    org, _, headers = await signed_in(client, google)
    blank = (await upload_doc(client, headers, b"  \n  ", "blank.txt")).json()["id"]
    gone = (await upload_doc(client, headers, HANDBOOK, "gone.txt")).json()["id"]
    next(docs_dir.rglob(f"{gone}/original.txt")).unlink()
    await run_jobs(2)
    assert (await client.get(f"{DOCS}/{blank}")).json()["error"] == "No text found in this file."
    assert (await client.get(f"{DOCS}/{gone}")).json()["error"] == "The stored file is missing."


async def test_provider_failure_retries_then_fails_on_the_last_attempt(
    client: AsyncClient, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = FakeEmbedding(fail_times=100, retryable=True)
    monkeypatch.setitem(registry._FACTORIES["embedding"], "broken", lambda: broken)
    monkeypatch.setattr(get_settings(), "provider_embedding", "broken")
    monkeypatch.setattr(get_settings(), "provider_max_retries", 0)
    org, _, headers = await signed_in(client, google)
    document_id = (await upload_doc(client, headers)).json()["id"]
    await Worker(max_attempts=2).run_once()  # attempt 1: stays processing, job is retried
    assert (await client.get(f"{DOCS}/{document_id}")).json()["status"] == "processing"
    async with tenant_session(org.schema_name) as session:
        job = await session.scalar(select(Job))
        assert job is not None and (job.state, job.attempts) == ("queued", 1)
        await session.execute(text("UPDATE jobs SET run_after = now()"))
    await Worker(max_attempts=2).run_once()  # attempt 2 is the last
    detail = (await client.get(f"{DOCS}/{document_id}")).json()
    assert (detail["status"], detail["error"]) == ("failed", INDEX_DOCUMENT_ERROR)


async def test_indexing_twice_does_not_duplicate_chunks() -> None:
    org = await make_org("Twice")
    owner = uuid.uuid4()
    long_text = " ".join(f"word{i}" for i in range(2500)).encode()
    document_id = await put_document(org.schema_name, owner, "Long", long_text)
    await run_index(org.schema_name, document_id)
    async with tenant_session(org.schema_name) as session:
        rows = (
            await session.execute(
                select(SearchChunk.seq, SearchChunk.page).order_by(SearchChunk.seq)
            )
        ).all()
    assert len(rows) > 3 and [r[0] for r in rows] == list(range(len(rows)))


async def test_job_for_a_deleted_document_does_nothing(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org, _, headers = await signed_in(client, google)
    document_id = (await upload_doc(client, headers)).json()["id"]
    assert (await client.delete(f"{DOCS}/{document_id}", headers=headers)).status_code == 204
    await run_jobs()  # the job went with the document
    async with tenant_session(org.schema_name) as session:
        assert await session.scalar(select(func.count()).select_from(Job)) == 0
    await run_index(org.schema_name, uuid.UUID(document_id))  # no error, nothing indexed


async def test_enqueue_deduplicates_active_document_jobs() -> None:
    org = await make_org("Dedup")
    document_id = await put_document(org.schema_name, uuid.uuid4(), "D", HANDBOOK)
    async with tenant_session(org.schema_name) as session:
        first = await queue.enqueue(session, "index_document", document_id=document_id)
        second = await queue.enqueue(session, "index_document", document_id=document_id)
        assert first == second


# ---- list, detail, update, delete, download ----


async def test_list_filters_counts_and_cursor_pagination(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org, (alice, a_cookie, a_headers), (bob, b_cookie, b_headers) = await two_users(client, google)
    use_session(client, a_cookie)
    for title in ("Alpha", "Beta", "Gamma"):
        await upload_doc(client, a_headers, title=title, visibility="org")
    await upload_doc(client, a_headers, title="Secret", visibility="private")
    await run_jobs(4)
    use_session(client, b_cookie)
    await upload_doc(client, b_headers, title="Bobs", visibility="private")

    page = (await client.get(DOCS, params={"limit": 2})).json()
    assert [i["title"] for i in page["items"]] == ["Bobs", "Gamma"]  # newest first
    assert page["meta"]["counts"] == {"processing": 1, "ready": 3, "failed": 0}
    rest = (await client.get(DOCS, params={"limit": 2, "cursor": page["next_cursor"]})).json()
    assert [i["title"] for i in rest["items"]] == ["Beta", "Alpha"]
    assert rest["next_cursor"] is None  # Bob never sees Secret

    shared = (await client.get(DOCS, params={"scope": "shared"})).json()["items"]
    assert [i["title"] for i in shared] == ["Gamma", "Beta", "Alpha"]
    assert all(i["is_owner"] is False and i["owner_name"] for i in shared)
    mine = (await client.get(DOCS, params={"scope": "mine"})).json()["items"]
    assert [i["title"] for i in mine] == ["Bobs"]
    ready = (await client.get(DOCS, params={"status": "ready", "q": "ALP"})).json()["items"]
    assert [i["title"] for i in ready] == ["Alpha"]
    bad = await client.get(DOCS, params={"cursor": "not-a-cursor"})
    assert (bad.status_code, bad.json()["error"]["code"]) == (400, "validation_error")
    assert (await client.get(DOCS, params={"limit": 0})).status_code == 400

    use_session(client, a_cookie)
    own = (await client.get(DOCS)).json()["items"]
    assert [i["title"] for i in own] == ["Secret", "Gamma", "Beta", "Alpha"]  # not Bobs


async def test_private_documents_are_hidden_org_documents_readable(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org, (alice, a_cookie, a_headers), (bob, b_cookie, b_headers) = await two_users(client, google)
    use_session(client, a_cookie)
    private = (await upload_doc(client, a_headers, title="Mine")).json()["id"]
    shared = (await upload_doc(client, a_headers, HANDBOOK, "s.txt", visibility="org")).json()["id"]
    use_session(client, b_cookie)
    for path in (f"{DOCS}/{private}", f"{DOCS}/{private}/download", f"{DOCS}/{private}/sections"):
        response = await client.get(path)
        assert (response.status_code, response.json()["error"]["code"]) == (
            404,
            "document_not_found",
        )
    for method, extra in (("PATCH", {"json": {"title": "x"}}), ("DELETE", {})):
        response = await client.request(method, f"{DOCS}/{private}", headers=b_headers, **extra)
        assert response.status_code == 404  # existence is not revealed
    detail = await client.get(f"{DOCS}/{shared}")
    assert detail.status_code == 200 and detail.json()["is_owner"] is False
    download = await client.get(f"{DOCS}/{shared}/download")
    assert download.status_code == 200 and download.content == HANDBOOK
    assert "attachment" in download.headers["content-disposition"]
    assert "s.txt" in download.headers["content-disposition"]
    assert download.headers["x-content-type-options"] == "nosniff"


async def test_only_the_owner_can_change_or_delete(
    client: AsyncClient, google: FakeGoogle, docs_dir: Path
) -> None:
    org, (alice, a_cookie, a_headers), (bob, b_cookie, b_headers) = await two_users(client, google)
    use_session(client, a_cookie)
    document_id = (await upload_doc(client, a_headers, visibility="org")).json()["id"]
    use_session(client, b_cookie)
    for kwargs in ({"json": {"visibility": "private"}}, {"json": {"title": "Hijack"}}):
        response = await client.patch(f"{DOCS}/{document_id}", headers=b_headers, **kwargs)
        assert (response.status_code, response.json()["error"]["code"]) == (
            403,
            "not_document_owner",
        )
    response = await client.delete(f"{DOCS}/{document_id}", headers=b_headers)
    assert (response.status_code, response.json()["error"]["code"]) == (403, "not_document_owner")
    assert (await client.get(f"{DOCS}/{document_id}")).json()["title"] == "handbook"
    assert [p for p in docs_dir.rglob("original.txt")]  # file still there

    use_session(client, a_cookie)
    patched = await client.patch(
        f"{DOCS}/{document_id}",
        headers=a_headers,
        json={"title": " Renamed ", "visibility": "private"},
    )
    assert patched.status_code == 200
    assert (patched.json()["title"], patched.json()["visibility"]) == ("Renamed", "private")
    for bad in ({}, {"title": "  "}, {"title": "x" * 201}, {"visibility": "public"}):
        response = await client.patch(f"{DOCS}/{document_id}", headers=a_headers, json=bad)
        assert (response.status_code, response.json()["error"]["code"]) == (
            400,
            "validation_error",
        )
    use_session(client, b_cookie)
    assert (await client.get(f"{DOCS}/{document_id}")).status_code == 404  # private again


async def test_other_organizations_never_see_documents(
    client: AsyncClient, google: FakeGoogle
) -> None:
    _, _, headers = await signed_in(client, google, "Acme")
    document_id = (await upload_doc(client, headers, visibility="org")).json()["id"]
    client.cookies.clear()
    await signed_in(client, google, "Globex")
    assert (await client.get(DOCS)).json()["items"] == []
    assert (await client.get(f"{DOCS}/{document_id}")).status_code == 404
    assert (await client.get(f"{DOCS}/{document_id}/download")).status_code == 404
    assert (await client.get(f"{DOCS}/{document_id}/sections")).status_code == 404


async def test_delete_removes_chunks_file_citations_and_jobs(
    client: AsyncClient, google: FakeGoogle, docs_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_llm(monkeypatch, FakeLlm())
    org, _, headers = await signed_in(client, google)
    document_id = (await upload_doc(client, headers, ROADMAP, "road.md")).json()["id"]
    await run_jobs()
    conversation = await new_conversation(client, headers)
    events = parse_sse(await ask_question(client, headers, conversation, "aurora project spring"))
    assert events[-2][1]["items"][0]["document_id"] == document_id
    await upload_doc(client, headers, HANDBOOK, "queued.txt")  # a second doc with a queued job

    response = await client.delete(f"{DOCS}/{document_id}", headers=headers)
    assert response.status_code == 204
    assert (await client.get(f"{DOCS}/{document_id}")).status_code == 404
    assert not list(docs_dir.rglob(f"{document_id}"))  # file and its folder are gone
    async with tenant_session(org.schema_name) as session:
        chunks = await session.scalar(
            select(func.count())
            .select_from(SearchChunk)
            .where(SearchChunk.document_id == uuid.UUID(document_id))
        )
        cites = await session.scalar(select(func.count()).select_from(Citation))
        left = (await session.execute(select(Document.title))).scalars().all()
    assert (chunks, cites, left) == (0, 0, ["queued"])
    detail = (await client.get(f"{CONVERSATIONS}/{conversation}")).json()
    assert detail["messages"][1]["citations"] == []  # the answer stays, the citation goes
    assert (await client.delete(f"{DOCS}/{document_id}", headers=headers)).status_code == 404


# ---- retrieval visibility ----


async def test_search_returns_only_documents_the_user_may_see() -> None:
    acme, globex = await make_org("Acme"), await make_org("Globex")
    alice, bob = uuid.uuid4(), uuid.uuid4()
    s = acme.schema_name
    mine = await put_document(s, alice, "Alice private", b"zebra alpha secret")
    shared = await put_document(s, alice, "Alice shared", b"zebra beta shared", visibility="org")
    theirs = await put_document(s, bob, "Bob private", b"zebra gamma bob")
    await put_document(s, bob, "Still processing", b"zebra delta", index=False)
    await put_document(
        s, bob, "Failed", b"zebra epsilon", visibility="org", status="failed", index=False
    )
    await put_document(globex.schema_name, alice, "Foreign", b"zebra zeta", visibility="org")

    async def titles(schema: str, user: uuid.UUID, scope: uuid.UUID | None = None) -> set[str]:
        async with tenant_session(schema) as session:
            found = await ask.search(session, "zebra", user, scope_meeting_id=scope)
        return {c.document_title or "" for c in found}

    assert await titles(s, alice) == {"Alice private", "Alice shared"}
    assert await titles(s, bob) == {"Alice shared", "Bob private"}
    assert await titles(s, uuid.uuid4()) == {"Alice shared"}  # a third member
    assert await titles(globex.schema_name, bob) == {"Foreign"}
    assert {mine, shared, theirs}  # ids used above only through titles


async def test_visibility_change_takes_effect_for_the_next_question(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org, (alice, a_cookie, a_headers), (bob, b_cookie, b_headers) = await two_users(client, google)
    use_session(client, a_cookie)
    document_id = (
        await upload_doc(client, a_headers, b"The quokka budget is approved.", "q.txt")
    ).json()["id"]
    await run_jobs()

    async def found_by_bob() -> int:
        async with tenant_session(org.schema_name) as session:
            return len(await ask.search(session, "quokka budget", bob))

    assert await found_by_bob() == 0
    await client.patch(f"{DOCS}/{document_id}", headers=a_headers, json={"visibility": "org"})
    assert await found_by_bob() == 1
    await client.patch(f"{DOCS}/{document_id}", headers=a_headers, json={"visibility": "private"})
    assert await found_by_bob() == 0


async def test_search_merges_meeting_and_document_chunks_and_scope_excludes_documents() -> None:
    org = await make_org("Mixed")
    s = org.schema_name
    user = uuid.uuid4()
    meeting = await make_indexed(s, "Planning", PLANNING, minutes=1)
    document = await put_document(s, user, "Offsite guide", b"The Lisbon offsite budget.")
    async with tenant_session(s) as session:
        found = await ask.search(session, "Lisbon offsite budget", user)
        kinds = {("document" if c.is_document else "meeting") for c in found}
        assert kinds == {"meeting", "document"}
        doc_chunk = next(c for c in found if c.is_document)
        assert (doc_chunk.document_id, doc_chunk.page, doc_chunk.locator_kind) == (
            document,
            1,
            "section",
        )
        assert doc_chunk.meeting_id is None and doc_chunk.start_ms is None
        scoped = await ask.search(session, "Lisbon offsite budget", user, scope_meeting_id=meeting)
        assert scoped and not any(c.is_document for c in scoped)
        assert {c.meeting_id for c in scoped} == {meeting}


# ---- Ask end to end ----


async def test_answer_cites_a_document_with_title_and_page_and_history_follows_visibility(
    client: AsyncClient, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_llm(monkeypatch, FakeLlm())
    org, (alice, a_cookie, a_headers), (bob, b_cookie, b_headers) = await two_users(client, google)
    use_session(client, a_cookie)
    pdf = make_pdf(["Welcome and overview", "The platypus refund window is thirty days"])
    document_id = (
        await upload_doc(
            client, a_headers, pdf, "Policy.pdf", title="Refund policy", visibility="org"
        )
    ).json()["id"]
    await run_jobs()

    use_session(client, b_cookie)
    conversation = await new_conversation(client, b_headers)
    response = await ask_question(client, b_headers, conversation, "platypus refund window")
    events = parse_sse(response)
    assert [n for n, _ in events][-2:] == ["citations", "done"]
    citations = events[-2][1]["items"]
    assert citations[0] == {
        "type": "document",
        "meeting_id": None,
        "meeting_title": None,
        "at_ms": None,
        "document_id": document_id,
        "document_title": "Refund policy",
        "page": 2,
        "locator": "Page 2",
    }
    detail = (await client.get(f"{CONVERSATIONS}/{conversation}")).json()
    assert detail["messages"][1]["citations"] == citations
    async with tenant_session(org.schema_name) as session:
        stored = await session.scalar(select(Citation).where(Citation.document_id.is_not(None)))
    assert stored is not None and stored.meeting_id is None and stored.page == 2

    # The owner makes it private: Bob's old citation is hidden and new questions find nothing.
    use_session(client, a_cookie)
    await client.patch(f"{DOCS}/{document_id}", headers=a_headers, json={"visibility": "private"})
    use_session(client, b_cookie)
    assert (await client.get(f"{CONVERSATIONS}/{conversation}")).json()["messages"][1][
        "citations"
    ] == []
    events = parse_sse(
        await ask_question(client, b_headers, conversation, "platypus refund window")
    )
    assert events[0][1]["text"] == NOT_FOUND
    use_session(client, a_cookie)  # the owner still gets the document
    owner_chat = await new_conversation(client, a_headers)
    events = parse_sse(await ask_question(client, a_headers, owner_chat, "platypus refund window"))
    assert events[-2][1]["items"][0]["document_id"] == document_id


async def test_scoped_chat_does_not_use_documents(
    client: AsyncClient, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_llm(monkeypatch, FakeLlm())
    org, _, headers = await signed_in(client, google)
    meeting = await make_indexed(org.schema_name, "Planning", PLANNING)
    await upload_doc(client, headers, b"The narwhal plan lives here.", "n.txt")
    await run_jobs()
    scoped = await new_conversation(client, headers, str(meeting))
    events = parse_sse(await ask_question(client, headers, scoped, "narwhal plan"))
    answer = "".join(str(d["text"]) for n, d in events if n == "token")
    assert "narwhal" not in answer  # the document text never reaches the prompt
    items = events[-2][1]["items"]
    assert items and {i["type"] for i in items} == {"meeting"}
    everywhere = await new_conversation(client, headers)
    events = parse_sse(await ask_question(client, headers, everywhere, "narwhal plan"))
    assert events[-2][1]["items"][0]["type"] == "document"


async def test_meeting_and_document_citations_can_share_an_answer(
    client: AsyncClient, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_llm(monkeypatch, FakeLlm())
    org, _, headers = await signed_in(client, google)
    meeting = await make_indexed(
        org.schema_name, "Planning", [("Maya", "The lighthouse launch is in May.")]
    )
    await upload_doc(client, headers, b"The lighthouse launch checklist.", "l.txt")
    await run_jobs()
    conversation = await new_conversation(client, headers)
    events = parse_sse(await ask_question(client, headers, conversation, "lighthouse launch"))
    items = events[-2][1]["items"]
    assert {i["type"] for i in items} == {"meeting", "document"}
    meeting_item = next(i for i in items if i["type"] == "meeting")
    assert meeting_item["meeting_id"] == str(meeting) and meeting_item["document_id"] is None
    ids = (await client.get(f"{CONVERSATIONS}/{conversation}")).json()["messages"][1]["citations"]
    assert ids == items
    async with get_sessionmaker()() as session:
        assert await session.scalar(select(func.count()).select_from(Organization)) == 1


async def test_migration_downgrades_and_upgrades_again() -> None:
    import asyncio

    from alembic import command

    from app.db.migrate import make_config, upgrade_org

    org = await make_org("Migrate")
    await put_document(org.schema_name, uuid.uuid4(), "Doc", HANDBOOK)
    cfg = make_config("org", org.schema_name)
    await asyncio.to_thread(command.downgrade, cfg, "0003_reliability_retention")
    async with tenant_session(org.schema_name) as session:
        tables = set(
            await session.scalars(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = :s"
                ).bindparams(s=org.schema_name)
            )
        )
        version = await session.scalar(text("SELECT version_num FROM alembic_version"))
    assert "documents" not in tables and version == "0003_reliability_retention"
    await asyncio.to_thread(upgrade_org, org.schema_name)
    async with tenant_session(org.schema_name) as session:
        assert await session.scalar(select(func.count()).select_from(Document)) == 0


# ---- sections ----

SECTIONED = b"# Checklist\n\n## Before\n- Freeze the scope.\n\n## After\n- Watch the dashboard.\n"


async def test_sections_return_every_extracted_section_in_order(
    client: AsyncClient, google: FakeGoogle, docs_dir: Path
) -> None:
    _, _, headers = await signed_in(client, google)
    document_id = (await upload_doc(client, headers, SECTIONED, "list.md")).json()["id"]
    await run_jobs()
    body = (await client.get(f"{DOCS}/{document_id}/sections")).json()
    assert body["next_cursor"] is None
    assert [(i["number"], i["text"].splitlines()[0]) for i in body["items"]] == [
        (1, "# Checklist"),
        (2, "## Before"),
        (3, "## After"),
    ]
    assert "Freeze the scope." in body["items"][1]["text"]


async def test_sections_are_paged_and_long_sections_are_joined_without_overlap(
    client: AsyncClient, google: FakeGoogle, docs_dir: Path
) -> None:
    _, _, headers = await signed_in(client, google)
    words = " ".join(f"word{i}" for i in range(1500))  # several chunks in one section
    data = f"# One\n{words}\n\n## Two\nsecond\n\n## Three\nthird\n".encode()
    document_id = (await upload_doc(client, headers, data, "big.md")).json()["id"]
    await run_jobs()
    first = (await client.get(f"{DOCS}/{document_id}/sections", params={"limit": 1})).json()
    assert [i["number"] for i in first["items"]] == [1] and first["next_cursor"] == "1"
    assert first["items"][0]["text"] == f"# One\n{words}"  # chunks rebuilt, overlap dropped
    rest = (
        await client.get(
            f"{DOCS}/{document_id}/sections", params={"limit": 5, "cursor": first["next_cursor"]}
        )
    ).json()
    assert [i["number"] for i in rest["items"]] == [2, 3] and rest["next_cursor"] is None
    bad = await client.get(f"{DOCS}/{document_id}/sections", params={"cursor": "x"})
    assert bad.status_code == 400
