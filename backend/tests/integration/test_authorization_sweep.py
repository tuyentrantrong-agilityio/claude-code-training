"""Another organization never sees a resource: GET routes with an id in the path, built from
the route table so a new route is covered without an edit."""

from pathlib import Path

import pytest
from httpx import AsyncClient

from app.core.settings import get_settings
from tests.integration.conftest import (
    FakeGoogle,
    add_member,
    csrf_headers,
    make_org,
    sign_in,
    use_session,
)
from tests.integration.test_ask import PLANNING, make_indexed, new_conversation
from tests.integration.test_documents import put_document
from tests.route_table import fill, operations, path_params

# Path parameter name -> the kind of resource it names and the error code a miss returns.
RESOURCES = {
    "meeting_id": "meeting_not_found",
    "document_id": "document_not_found",
    "conversation_id": "conversation_not_found",
}
# GET routes that cannot be generated, with the reason. Empty today: every GET route with a
# path parameter uses one of the names above. Add a route here only with a reason and a test.
NOT_GENERATED: dict[str, str] = {}
NOT_FOUND_CODES = set(RESOURCES.values())


def id_routes() -> list[str]:
    return [p for m, p in operations() if m == "GET" and path_params(p)]


@pytest.fixture(autouse=True)
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path / "files"))
    monkeypatch.setattr(get_settings(), "sse_poll_interval_seconds", 0.05)


def test_every_id_route_can_be_generated() -> None:
    routes = id_routes()
    assert len(routes) >= 10  # meetings, reports, documents and conversations
    unknown = {
        p: [n for n in path_params(p) if n not in RESOURCES]
        for p in routes
        if p not in NOT_GENERATED and any(n not in RESOURCES for n in path_params(p))
    }
    assert not unknown, f"add the parameter to RESOURCES or the route to NOT_GENERATED: {unknown}"
    assert all(p in routes for p in NOT_GENERATED), "stale NOT_GENERATED entry"


async def test_users_of_another_organization_get_404_on_every_id_route(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org_a = await make_org("Org A")
    org_b = await make_org("Org B")
    alice = await add_member(org_a, "alice@a.example", "owner")
    await add_member(org_b, "bob@b.example", "owner")
    meeting = await make_indexed(org_a.schema_name, "Planning sync", PLANNING)
    document = await put_document(
        org_a.schema_name, alice, "Handbook", b"Refund policy five days.", visibility="org"
    )
    await sign_in(client, google, "alice@a.example")
    conversation = await new_conversation(client, await csrf_headers(client))
    alice_cookie = client.cookies["recapz_session"]
    await sign_in(client, google, "bob@b.example")
    bob_cookie = client.cookies["recapz_session"]
    ids = {"meeting_id": meeting, "document_id": document, "conversation_id": conversation}

    checked = 0
    for template in id_routes():
        if template in NOT_GENERATED:
            continue
        path = fill(template, ids)
        use_session(client, alice_cookie)
        own = await client.get(path)
        assert not (own.status_code == 404 and own.json()["error"]["code"] in NOT_FOUND_CODES), (
            f"the fixture id does not work for its owner: GET {template}"
        )

        use_session(client, bob_cookie)
        other = await client.get(path)
        assert other.status_code == 404, f"GET {template} gave {other.status_code} to org B"
        assert other.json()["error"]["code"] in NOT_FOUND_CODES, template
        assert str(meeting) not in other.text and "Planning" not in other.text
        random = await client.get(fill(template))
        assert random.status_code == 404, template  # unknown ids look the same
        checked += 1
    assert checked == len(id_routes())


async def test_lists_of_another_organization_do_not_include_foreign_items(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org_a = await make_org("Org A")
    org_b = await make_org("Org B")
    alice = await add_member(org_a, "alice@a.example", "owner")
    await add_member(org_b, "bob@b.example", "owner")
    await make_indexed(org_a.schema_name, "Planning sync", PLANNING)
    await put_document(org_a.schema_name, alice, "Handbook", b"Refund policy.", visibility="org")
    await sign_in(client, google, "bob@b.example")
    for path in ("/api/v1/meetings", "/api/v1/documents", "/api/v1/conversations"):
        assert (await client.get(path)).json()["items"] == [], path
    assert (await client.get("/api/v1/follow-ups")).json()["items"] == []


async def test_private_documents_of_a_colleague_are_404_on_every_document_route(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org = await make_org("Org A")
    alice = await add_member(org, "alice@a.example", "owner")
    await add_member(org, "carol@a.example", "member")
    document = await put_document(org.schema_name, alice, "Private notes", b"secret plans here")
    await sign_in(client, google, "carol@a.example")
    paths = [p for p in id_routes() if "{document_id}" in p]
    assert paths
    for template in paths:
        response = await client.get(fill(template, {"document_id": document}))
        assert response.status_code == 404, template
        assert response.json()["error"]["code"] == "document_not_found"
