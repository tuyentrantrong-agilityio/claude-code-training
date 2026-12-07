"""Whole pipeline on a generated sample recording, with fake providers and no network.

upload -> decode (real ffmpeg) -> transcribe -> recap -> index -> ready, driven through the
API and the worker in the same process. The audio is a deterministic WAV made in the test:
a 440 Hz tone followed by silence, repeated. The fake speech-to-text provider ignores what
is in the audio and returns a scripted conversation sized to the file duration, so the
assertions check the pipeline and the data it produces, not speech recognition.
"""

import hashlib
import io
import math
import struct
import wave

from httpx import AsyncClient
from sqlalchemy import func, select, text

from app.core.settings import get_settings
from app.db.models.org import SearchChunk, UsageEvent
from app.db.session import tenant_session
from app.jobs.worker import Worker
from tests.integration.conftest import FakeGoogle
from tests.integration.test_meetings import (  # noqa: F401  (autouse fixtures)
    MEETINGS,
    clean_jobs,
    jobs,
    needs_ffmpeg,
    signed_in,
    storage_dir,
    upload,
)
from tests.network_guard import NetworkGuard

pytestmark = needs_ffmpeg

RATE = 16_000
TONE_HZ = 440
BURSTS = 4
TONE_MS = 1000
SILENCE_MS = 500
DURATION_MS = BURSTS * (TONE_MS + SILENCE_MS)


def make_tone_wav() -> bytes:
    """6 s of mono 16-bit audio: 1 s of a 440 Hz tone, 0.5 s of silence, four times."""
    tone = b"".join(
        struct.pack("<h", round(8000 * math.sin(2 * math.pi * TONE_HZ * i / RATE)))
        for i in range(RATE * TONE_MS // 1000)
    )
    silence = b"\x00\x00" * (RATE * SILENCE_MS // 1000)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes((tone + silence) * BURSTS)
    return buf.getvalue()


def test_sample_audio_is_deterministic() -> None:
    first, second = make_tone_wav(), make_tone_wav()
    assert first == second
    assert hashlib.sha256(first).hexdigest() == hashlib.sha256(second).hexdigest()
    with wave.open(io.BytesIO(first), "rb") as wav:
        assert (wav.getnchannels(), wav.getframerate(), wav.getnframes()) == (
            1,
            RATE,
            RATE * DURATION_MS // 1000,
        )


async def drain_worker(limit: int = 12) -> int:
    """Run the worker in-process until no job is left; return how many jobs it ran."""
    worker = Worker()
    ran = 0
    for _ in range(limit):
        done = await worker.run_once()
        if not done:
            return ran
        ran += done
    raise AssertionError("the worker still had jobs after the limit")


async def test_upload_to_ready_with_fake_providers(
    client: AsyncClient, google: FakeGoogle, network_guard_active: NetworkGuard
) -> None:
    settings = get_settings()
    assert (settings.provider_stt_batch, settings.provider_llm, settings.provider_embedding) == (
        "fake",
        "fake",
        "fake",
    )
    org, _, headers = await signed_in(client, google)

    created = await upload(client, headers, make_tone_wav(), name="sample tone.wav")
    assert created.status_code == 201
    meeting_id = created.json()["id"]
    assert (created.json()["status"], created.json()["stage"]) == ("processing", "uploading")

    assert await drain_worker() == 4  # decode, transcribe, recap, index
    assert await jobs(org.schema_name) == [
        ("decode", "succeeded"),
        ("transcribe", "succeeded"),
        ("recap", "succeeded"),
        ("index", "succeeded"),
    ]

    # ready, with the duration measured from the decoded audio
    base = f"{MEETINGS}/{meeting_id}"
    detail = (await client.get(base)).json()
    assert (detail["status"], detail["stage"], detail["error"]) == ("ready", None, None)
    assert abs(detail["duration_ms"] - DURATION_MS) <= 100
    assert detail["summary"] and detail["participants"]
    assert (await client.get(f"{base}/audio")).status_code == 200

    # transcript: timestamped, ordered, inside the recording, with speakers
    segments = (await client.get(f"{base}/transcript")).json()["segments"]
    assert len(segments) >= 2
    assert [s["seq"] for s in segments] == list(range(len(segments)))
    assert all(s["text"].strip() and s["speaker"] for s in segments)
    assert all(0 <= s["start_ms"] < s["end_ms"] <= DURATION_MS + 100 for s in segments)
    starts = [s["start_ms"] for s in segments]
    assert starts == sorted(starts) and len(set(starts)) == len(starts)
    assert len({s["speaker"] for s in segments}) >= 2

    # recap: summary, key points, chapters, and follow-ups that point into the transcript
    recap = (await client.get(f"{base}/recap")).json()
    assert recap["summary"] == detail["summary"]
    assert recap["key_points"] and recap["chapters"]
    assert recap["follow_ups"]
    assert {item["at_ms"] for item in recap["follow_ups"]} <= set(starts)
    assert all(item["state"] == "open" and item["text"] for item in recap["follow_ups"])

    # the same follow-ups show up in the cross-meeting list
    listed = (await client.get("/api/v1/follow-ups", params={"owner": "all"})).json()["items"]
    assert {i["id"] for i in listed} == {f["id"] for f in recap["follow_ups"]}
    assert {i["meeting_id"] for i in listed} == {meeting_id}

    # search index: every chunk has text, a time range and an embedding; together they
    # contain the whole transcript
    async with tenant_session(org.schema_name) as session:
        chunks = list((await session.scalars(select(SearchChunk).order_by(SearchChunk.seq))).all())
        embedded = await session.scalar(
            text("SELECT count(*) FROM search_chunks WHERE embedding IS NOT NULL")
        )
        events = await session.scalar(select(func.count()).select_from(UsageEvent))
    assert chunks and embedded == len(chunks)
    assert all(c.source_type == "meeting" and str(c.meeting_id) == meeting_id for c in chunks)
    ranges = [(c.start_ms, c.end_ms) for c in chunks]
    for start, end in ranges:
        assert start is not None and end is not None
        assert 0 <= start <= end <= DURATION_MS + 100
    indexed_text = " ".join(c.text for c in chunks)
    assert all(s["text"] in indexed_text for s in segments)

    # provider calls were metered, and none of them left the process
    assert events and events > 0
    assert network_guard_active.violations == []


async def test_decode_rejects_audio_that_is_not_audio(
    client: AsyncClient, google: FakeGoogle
) -> None:
    org, _, headers = await signed_in(client, google)
    created = await upload(client, headers, b"not a wav file", name="noise.wav")
    assert created.status_code == 201
    await drain_worker()
    detail = (await client.get(f"{MEETINGS}/{created.json()['id']}")).json()
    assert detail["status"] == "incomplete" and detail["error"]
    assert await jobs(org.schema_name) == [("decode", "failed")]


async def test_same_audio_gives_same_pipeline_output(
    client: AsyncClient, google: FakeGoogle
) -> None:
    """The fakes are deterministic: two uploads of the same file give the same transcript."""
    _, _, headers = await signed_in(client, google)
    texts = []
    for _ in range(2):
        created = await upload(client, headers, make_tone_wav(), name="tone.wav")
        await drain_worker()
        segments = (await client.get(f"{MEETINGS}/{created.json()['id']}/transcript")).json()
        texts.append([(s["start_ms"], s["end_ms"], s["text"]) for s in segments["segments"]])
    assert texts[0] == texts[1] and texts[0]
