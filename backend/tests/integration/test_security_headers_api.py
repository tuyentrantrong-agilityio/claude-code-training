"""Security headers on real responses, including ranged audio and file downloads."""

from pathlib import Path

import pytest
from httpx import AsyncClient, Response

from app.core.settings import get_settings
from tests.integration.conftest import FakeGoogle, add_member, make_org, sign_in
from tests.integration.test_documents import put_document
from tests.integration.test_mcp import http, mcp_up  # noqa: F401  (fixtures)
from tests.integration.test_meetings import (  # noqa: F401  (helpers and autouse fixtures)
    MEETINGS,
    clean_jobs,
    make_wav,
    needs_ffmpeg,
    run_worker,
    signed_in,
    storage_dir,
    upload,
)

API_CSP = "default-src 'none'; frame-ancestors 'none'"


def assert_secure(response: Response) -> None:
    h = response.headers
    assert h.get_list("x-content-type-options") == ["nosniff"]
    assert h["referrer-policy"] == "strict-origin-when-cross-origin"
    assert h["x-frame-options"] == "DENY"
    assert h["content-security-policy"] == API_CSP
    assert h["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
    assert "strict-transport-security" not in h  # development


async def test_json_errors_health_and_preflight_have_the_headers(client: AsyncClient) -> None:
    assert_secure(await client.get("/api/v1/health"))
    assert_secure(await client.get("/api/v1/me"))  # 401
    assert_secure(await client.get("/api/v1/does-not-exist"))  # 404
    origin = get_settings().cors_origins[0]
    preflight = await client.options(
        "/api/v1/me/tokens",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
    )
    assert preflight.status_code == 200
    assert_secure(preflight)


async def test_mcp_responses_have_the_headers(http: AsyncClient) -> None:  # noqa: F811
    response = await http.post("/mcp", json={})
    assert response.status_code == 401
    assert_secure(response)


async def test_document_download_keeps_its_headers_and_gets_the_rest(
    client: AsyncClient, google: FakeGoogle, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path / "files"))
    org = await make_org("Acme")
    owner = await add_member(org, "owner@example.com", "owner")
    document = await put_document(org.schema_name, owner, "Notes", b"hello there", filename="n.txt")
    await sign_in(client, google, "owner@example.com")
    response = await client.get(f"/api/v1/documents/{document}/download")
    assert response.status_code == 200 and response.content == b"hello there"
    assert response.headers["content-disposition"].startswith("attachment;")
    assert response.headers["content-length"] == "11"
    assert_secure(response)


@needs_ffmpeg
async def test_audio_range_responses_still_work_with_the_headers(
    client: AsyncClient,
    google: FakeGoogle,
    storage_dir: Path,  # noqa: F811
) -> None:
    org, _, headers = await signed_in(client, google)
    meeting_id = (await upload(client, headers)).json()["id"]
    await run_worker()
    on_disk = (storage_dir / org.schema_name / meeting_id / "audio.wav").read_bytes()
    full = await client.get(f"{MEETINGS}/{meeting_id}/audio")
    assert full.status_code == 200 and full.content == on_disk
    assert_secure(full)
    part = await client.get(f"{MEETINGS}/{meeting_id}/audio", headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and part.content == on_disk[100:200]
    assert part.headers["content-range"] == f"bytes 100-199/{len(on_disk)}"
    assert part.headers["accept-ranges"] == "bytes"
    assert_secure(part)
    past = await client.get(
        f"{MEETINGS}/{meeting_id}/audio", headers={"Range": f"bytes={len(on_disk)}-"}
    )
    assert past.status_code == 416
    assert_secure(past)
