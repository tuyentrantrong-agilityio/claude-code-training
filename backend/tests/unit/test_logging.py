import json
import logging

from httpx import ASGITransport, AsyncClient

from app.core.log import (
    ContextFilter,
    JsonFormatter,
    bind,
    log_fields,
    new_request_id,
)
from app.main import create_app


def _record(msg: str, **kw: object) -> logging.LogRecord:
    logger = logging.getLogger("t")
    return logger.makeRecord("t", logging.INFO, "f", 1, msg, (), kw.pop("exc_info", None), extra=kw)  # type: ignore[arg-type]


def test_json_line_has_context_and_fields() -> None:
    with bind(request_id="r1234567", meeting_id="m1"):
        record = _record("hello", fields={"kind": "decode"})
        ContextFilter().filter(record)
    data = json.loads(JsonFormatter().format(record))
    assert data["message"] == "hello"
    assert data["request_id"] == "r1234567"
    assert data["meeting_id"] == "m1"
    assert data["kind"] == "decode"


def test_exception_message_is_not_logged() -> None:
    try:
        text = "secret transcript words"
        raise ValueError(text)
    except ValueError:
        import sys

        record = _record("failed", exc_info=sys.exc_info())
    out = JsonFormatter().format(record)
    assert "ValueError" in out
    assert "secret transcript words" not in out


def test_request_id_validation() -> None:
    assert new_request_id("abc-12345678") == "abc-12345678"
    assert new_request_id("bad id\nx") != "bad id\nx"
    assert len(new_request_id(None)) == 32


async def test_request_id_header_access_log_and_500(caplog) -> None:  # type: ignore[no-untyped-def]
    app = create_app()

    @app.get("/boom")
    async def boom() -> None:
        text = "private words"
        raise RuntimeError(text)

    @app.get("/meetings/{meeting_id}/x")
    async def ok(meeting_id: str) -> dict[str, str]:
        return {"ok": "1"}

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        with caplog.at_level(logging.INFO):
            good = await client.get(
                "/meetings/abc/x?token=SECRET", headers={"X-Request-ID": "req-12345678"}
            )
            bad = await client.get("/boom")
    assert good.headers["x-request-id"] == "req-12345678"
    assert bad.status_code == 500
    body = bad.json()["error"]
    assert body["code"] == "internal_error"
    assert body["details"]["request_id"] == bad.headers["x-request-id"]
    access = [r for r in caplog.records if r.name == "app.access"]
    assert access[0].fields["meeting_id"] == "abc"  # type: ignore[attr-defined]
    assert access[0].fields["route"] == "/meetings/{meeting_id}/x"  # type: ignore[attr-defined]
    ours = "\n".join(r.getMessage() + str(vars(r)) for r in caplog.records if r.name != "httpx")
    assert "SECRET" not in ours
    assert "private words" not in JsonFormatter().format(
        next(r for r in caplog.records if r.getMessage().startswith("unhandled error"))
    )
    assert access[1].fields["status"] == 500  # type: ignore[attr-defined]


def test_log_fields_shape() -> None:
    assert log_fields(a=1) == {"fields": {"a": 1}}
