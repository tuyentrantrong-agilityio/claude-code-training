"""Per-meeting language change and speaker labels linked to organization members."""

import uuid
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.db.models.public import Membership, User
from app.db.session import get_sessionmaker
from app.providers.demo_script import SCRIPT
from app.providers.fakes import FakeBatchStt
from app.providers.types import Transcript, TranscriptSegment
from tests.integration.conftest import FakeGoogle, add_member, csrf_headers, make_org, sign_in
from tests.integration.test_meetings import (  # noqa: F401  (autouse fixtures)
    MEETINGS,
    clean_jobs,
    jobs,
    make_wav,
    needs_ffmpeg,
    run_worker,
    signed_in,
    storage_dir,
    upload,
)
from tests.integration.test_recap_pipeline import process, use_stt
from tests.integration.test_reliability import counts, rerun

pytestmark = needs_ffmpeg


async def add_named_member(org_id: uuid.UUID, email: str, name: str) -> uuid.UUID:
    async with get_sessionmaker()() as db, db.begin():
        user = User(email=email, name=name)
        db.add(user)
        await db.flush()
        db.add(Membership(organization_id=org_id, user_id=user.id, role="member"))
        return user.id


async def first_person(client: AsyncClient, meeting_id: str) -> dict[str, str]:
    people = (await client.get(f"{MEETINGS}/{meeting_id}/people")).json()["people"]
    return dict(people[0])


# ---- language ----


async def test_change_language_reruns_the_pipeline_without_duplicates(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org, _, headers = await signed_in(client, google)
    schema = org.schema_name
    meeting_id = await process(client, headers)
    base = f"{MEETINGS}/{meeting_id}"
    detail = (await client.get(base)).json()
    assert (detail["language"], detail["can_change_language"]) == ("en", True)
    person = await first_person(client, meeting_id)
    await client.patch(
        f"{base}/participants/{person['participant_id']}",
        json={"display_name": "Maya Chen"},
        headers=headers,
    )

    assert (await client.patch(base, json={"language": "vi"})).status_code == 403  # no CSRF
    changed = await client.patch(base, json={"language": "vi"}, headers=headers)
    assert changed.status_code == 200
    body = changed.json()
    assert (body["language"], body["status"], body["stage"], body["error"]) == (
        "vi",
        "processing",
        "transcribing",
        None,
    )
    # A second change while it runs is refused.
    busy = await client.patch(base, json={"language": "en"}, headers=headers)
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "stage_already_running"

    await run_worker(3)  # transcribe, recap, index
    detail = (await client.get(base)).json()
    assert (detail["status"], detail["stage"], detail["language"]) == ("ready", None, "vi")
    after = await counts(schema, meeting_id)
    assert (after["TranscriptSegment"], after["MeetingParticipant"]) == (8, 3)
    assert after["RecapItem"] > 0 and after["SearchChunk"] > 0
    texts = [f["text"] for f in (await client.get(f"{base}/recap")).json()["follow_ups"]]
    assert len(texts) == after["FollowUp"] and len(set(texts)) == len(texts)  # no duplicates
    segments = (await client.get(f"{base}/transcript")).json()["segments"]
    assert segments[0]["text"].startswith(SCRIPT["vi"][0].split("{stem}")[0])
    assert segments[0]["speaker"] == "Maya Chen"  # the rename survived the new transcript
    kinds = [k for k, _ in await jobs(schema)]
    assert kinds == [
        "decode",
        "transcribe",
        "recap",
        "index",
        "transcribe",
        "recap",
        "index",
    ]


async def test_same_language_and_title_only_patch_start_nothing(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org, _, headers = await signed_in(client, google)
    meeting_id = await process(client, headers)
    base = f"{MEETINGS}/{meeting_id}"
    same = await client.patch(base, json={"language": "en", "title": "Renamed"}, headers=headers)
    assert same.status_code == 200
    assert (same.json()["status"], same.json()["title"]) == ("ready", "Renamed")
    assert len(await jobs(org.schema_name)) == 4  # nothing was queued
    for bad in ({"language": "fr"}, {"language": ""}):
        response = await client.patch(base, json=bad, headers=headers)
        assert response.status_code in (400, 422)
    assert (await client.get(base)).json()["language"] == "en"


async def test_only_the_meeting_owner_or_an_org_owner_changes_the_language(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org, _, headers = await signed_in(client, google)
    meeting_id = await process(client, headers)
    base = f"{MEETINGS}/{meeting_id}"

    await add_member(org, "colleague@example.com", "member")
    await sign_in(client, google, "colleague@example.com")
    other = await csrf_headers(client)
    assert (await client.get(base)).json()["can_change_language"] is False
    denied = await client.patch(base, json={"language": "vi"}, headers=other)
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "owner_only"
    assert (await client.get(base)).json()["language"] == "en"

    await add_member(org, "boss@example.com", "owner")
    await sign_in(client, google, "boss@example.com")
    boss = await csrf_headers(client)
    assert (await client.get(base)).json()["can_change_language"] is True
    assert (await client.patch(base, json={"language": "vi"}, headers=boss)).status_code == 200


async def test_language_change_needs_decoded_audio(client: AsyncClient, google: FakeGoogle) -> None:
    org, _, headers = await signed_in(client, google)
    meeting_id = (await upload(client, headers)).json()["id"]  # not decoded yet
    first = await client.patch(f"{MEETINGS}/{meeting_id}", json={"language": "vi"}, headers=headers)
    assert first.status_code == 409 and first.json()["error"]["code"] == "stage_already_running"
    await run_worker(4)
    ready = await client.patch(f"{MEETINGS}/{meeting_id}", json={"language": "vi"}, headers=headers)
    assert ready.status_code == 200
    assert len(await jobs(org.schema_name)) == 5  # decode, 3 stages, transcribe again


# ---- speaker labels ----


async def test_unnamed_labels_show_as_speaker_numbers(
    client: AsyncClient, google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Diarized(FakeBatchStt):
        async def transcribe(self, audio_path: Path, language: str) -> Transcript:
            return Transcript(
                language=language,
                duration_ms=3000,
                segments=[
                    TranscriptSegment(0, 900, "speaker_7", "Hello there."),
                    TranscriptSegment(1000, 1900, "speaker_2", "Hi."),
                    TranscriptSegment(2000, 2900, "speaker_7", "Shall we start?"),
                ],
            )

    use_stt(monkeypatch, Diarized)
    _, _, headers = await signed_in(client, google)
    meeting_id = await process(client, headers, 3)
    base = f"{MEETINGS}/{meeting_id}"
    people = (await client.get(f"{base}/people")).json()["people"]
    assert {(p["display_name"], p["speaker_label"]) for p in people} == {
        ("Speaker 1", "speaker_7"),
        ("Speaker 2", "speaker_2"),
    }
    speakers = [s["speaker"] for s in (await client.get(f"{base}/transcript")).json()["segments"]]
    assert speakers == ["Speaker 1", "Speaker 2", "Speaker 1"]
    export = (await client.get(f"{base}/export/transcript.txt")).text
    assert export.splitlines()[1] == "[00:01] Speaker 2: Hi."


async def test_renamed_speaker_matching_a_member_becomes_the_follow_up_owner(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org, _, headers = await signed_in(client, google)
    maya = await add_named_member(org.id, "maya@example.com", "Maya Chen")
    meeting_id = await process(client, headers)
    base = f"{MEETINGS}/{meeting_id}"
    before = (await client.get(f"{base}/recap")).json()["follow_ups"]
    assert {f["owner_name"] for f in before} == {"Speaker 1", "Speaker 2", "Speaker 3"}
    assert all(f["owner_user_id"] is None for f in before)
    speaker3 = next(
        p
        for p in (await client.get(f"{base}/people")).json()["people"]
        if p["speaker_label"] == "Speaker 3"
    )
    path = f"{base}/participants/{speaker3['participant_id']}"

    renamed = await client.patch(path, json={"display_name": "maya chen"}, headers=headers)
    assert renamed.status_code == 200
    assert renamed.json() == {
        "participant_id": speaker3["participant_id"],
        "display_name": "maya chen",
        "speaker_label": "Speaker 3",
        "user_id": str(maya),
        "member_name": "Maya Chen",
    }
    person = next(
        p
        for p in (await client.get(f"{base}/people")).json()["people"]
        if p["participant_id"] == speaker3["participant_id"]
    )
    assert (person["user_id"], person["member_name"]) == (str(maya), "Maya Chen")
    after = (await client.get(f"{base}/recap")).json()["follow_ups"]
    expected = [f["text"] for f in before if f["owner_name"] == "Speaker 3"]
    assert len(expected) == 2
    mine = [f for f in after if f["owner_user_id"] == str(maya)]
    assert [f["text"] for f in mine] == expected
    assert {f["owner_name"] for f in mine} == {"maya chen"}
    assert all(f["owner_user_id"] is None for f in after if f not in mine)
    follow_ups = (await client.get("/api/v1/follow-ups", params={"owner": "all"})).json()["items"]
    assert len(follow_ups) == len(after)

    # A name that matches nobody removes the automatic link and the owner link with it.
    plain = await client.patch(path, json={"display_name": "Visitor"}, headers=headers)
    assert (plain.json()["user_id"], plain.json()["member_name"]) == (None, None)
    after = (await client.get(f"{base}/recap")).json()["follow_ups"]
    assert all(f["owner_user_id"] is None for f in after)

    # Running the recap again keeps the link: the speaker's name resolves to the member.
    await client.patch(path, json={"display_name": "Maya Chen"}, headers=headers)
    await rerun(org.schema_name, meeting_id, "recap", "summarizing")
    await run_worker(2)
    again = (await client.get(f"{base}/recap")).json()["follow_ups"]
    assert [f["text"] for f in again if f["owner_user_id"] == str(maya)] == expected
    assert {f["owner_name"] for f in again if f["owner_user_id"] == str(maya)} == {"Maya Chen"}

    # The link also survives a new transcript (language change).
    await client.patch(base, json={"language": "vi"}, headers=headers)
    await run_worker(3)
    person = next(
        p
        for p in (await client.get(f"{base}/people")).json()["people"]
        if p["speaker_label"] == "Speaker 3"
    )
    assert (person["display_name"], person["user_id"]) == ("Maya Chen", str(maya))
    assert len((await client.get(f"{base}/people")).json()["people"]) == 3


async def test_link_a_speaker_to_a_member_by_id(client: AsyncClient, google: FakeGoogle) -> None:
    org, user_id, headers = await signed_in(client, google)
    maya = await add_named_member(org.id, "maya@example.com", "Maya Chen")
    outsider_org = await make_org("Elsewhere")
    stranger = await add_named_member(outsider_org.id, "x@example.com", "Stranger")
    meeting_id = await process(client, headers)
    base = f"{MEETINGS}/{meeting_id}"
    person = await first_person(client, meeting_id)
    path = f"{base}/participants/{person['participant_id']}"

    linked = await client.patch(
        path, json={"display_name": "Pat", "user_id": str(maya)}, headers=headers
    )
    assert (linked.json()["user_id"], linked.json()["member_name"]) == (str(maya), "Maya Chen")
    follow_ups = (await client.get(f"{base}/recap")).json()["follow_ups"]
    assert {f["owner_user_id"] for f in follow_ups if f["owner_name"] == "Pat"} == {str(maya)}

    # The same name again keeps a manual link; null removes it.
    kept = await client.patch(path, json={"display_name": "Pat"}, headers=headers)
    assert kept.json()["user_id"] == str(maya)
    cleared = await client.patch(
        path, json={"display_name": "Pat", "user_id": None}, headers=headers
    )
    assert cleared.json()["user_id"] is None
    follow_ups = (await client.get(f"{base}/recap")).json()["follow_ups"]
    assert all(f["owner_user_id"] is None for f in follow_ups)

    for bad in (str(stranger), str(uuid.uuid4())):
        response = await client.patch(
            path, json={"display_name": "Pat", "user_id": bad}, headers=headers
        )
        assert (
            response.status_code == 400 and response.json()["error"]["code"] == "validation_error"
        )
    me = await client.patch(
        path, json={"display_name": "Me", "user_id": str(user_id)}, headers=headers
    )
    assert me.json()["user_id"] == str(user_id)


async def test_members_list_is_for_the_signed_in_org_only(
    client: AsyncClient, google: FakeGoogle
) -> None:
    assert (await client.get("/api/v1/members")).status_code == 401
    org, user_id, _ = await signed_in(client, google)
    maya = await add_named_member(org.id, "maya@example.com", "Maya Chen")
    other = await make_org("Elsewhere")
    await add_named_member(other.id, "x@example.com", "Stranger")
    response = await client.get("/api/v1/members")
    assert response.status_code == 200
    body = response.json()
    assert {m["user_id"] for m in body} == {str(user_id), str(maya)}
    assert all(set(m) == {"user_id", "name"} for m in body)  # no email addresses
