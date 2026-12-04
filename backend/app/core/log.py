"""Structured logging: JSON lines with request, meeting and job context.

Context lives in a ContextVar so every log line written while handling a request or a
job carries the same ids. Log only ids, kinds, counts and timings: never secrets, tokens,
cookies, transcript text or document text. Exception messages are dropped on purpose
(they can echo input); the exception type and the traceback frames are kept.
"""

import json
import logging
import re
import sys
import time
import traceback
import uuid
from collections.abc import Iterator, MutableMapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from fastapi import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = "X-Request-ID"
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
CONTEXT_KEYS = ("request_id", "meeting_id", "job_id", "org")

_context: ContextVar[dict[str, str]] = ContextVar("log_context", default={})  # noqa: B039
access_logger = logging.getLogger("app.access")
logger = logging.getLogger(__name__)


def get_context() -> dict[str, str]:
    return dict(_context.get())


@contextmanager
def bind(**values: object) -> Iterator[None]:
    """Add ids to the log context for the duration of the block (None values are skipped)."""
    merged = {**_context.get(), **{k: str(v) for k, v in values.items() if v is not None}}
    token = _context.set(merged)
    try:
        yield
    finally:
        _context.reset(token)


def bind_here(**values: object) -> None:
    """Add ids for the rest of the current task (used where a with-block does not fit)."""
    _context.set({**_context.get(), **{k: str(v) for k, v in values.items() if v is not None}})


async def bind_path_ids(request: Request) -> None:
    """App-wide dependency: put the meeting id of the URL into the log context."""
    bind_here(meeting_id=request.path_params.get("meeting_id"))


def exception_summary(exc_info: Any) -> str:
    """Exception type plus traceback frames, never the message."""
    exc_type, _exc, tb = exc_info
    frames = "".join(traceback.format_tb(tb)) if tb is not None else ""
    return f"{exc_type.__name__ if exc_type else 'Error'}\n{frames}".rstrip()


class ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        for key, value in _context.get().items():
            if not hasattr(record, key):
                setattr(record, key, value)
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in CONTEXT_KEYS:
            value = getattr(record, key, None)
            if value is not None:
                data[key] = value
        extra = getattr(record, "fields", None)
        if isinstance(extra, dict):
            data.update(extra)
        if record.exc_info:
            data["exception"] = exception_summary(record.exc_info)
        return json.dumps(data, default=str)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        ids = " ".join(
            f"{k}={getattr(record, k)}" for k in CONTEXT_KEYS if getattr(record, k, None)
        )
        line = (
            f"{self.formatTime(record)} {record.levelname} {record.name} "
            f"{record.getMessage()}{' ' + ids if ids else ''}"
        )
        if record.exc_info:
            line += "\n" + exception_summary(record.exc_info)
        return line


def configure_logging(level: str = "INFO", fmt: str = "json") -> None:
    """Idempotent: replaces the root handlers with one stderr handler."""
    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(ContextFilter())
    handler.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter())
    root = logging.getLogger()
    for old in list(root.handlers):
        if getattr(old, "_recapz", False):
            root.removeHandler(old)
    handler._recapz = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(level.upper())


def log_fields(**fields: object) -> dict[str, dict[str, object]]:
    """Use as logger.info("msg", extra=log_fields(kind="decode", attempts=2))."""
    return {"fields": fields}


def new_request_id(supplied: str | None) -> str:
    if supplied and _VALID_REQUEST_ID.match(supplied):
        return supplied
    return uuid.uuid4().hex


class RequestLogMiddleware:
    """Assigns a request id, echoes it in X-Request-ID, logs one line per request and
    captures unhandled errors as a 500 in the standard error format."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        request_id = new_request_id(headers.get(REQUEST_ID_HEADER.lower()))
        started = time.perf_counter()
        status = 500
        sent_start = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status, sent_start
            if message["type"] == "http.response.start":
                status = message["status"]
                sent_start = True
                out: MutableMapping[str, Any] = message
                out["headers"] = [
                    *message.get("headers", []),
                    (REQUEST_ID_HEADER.lower().encode(), request_id.encode()),
                ]
            await send(message)

        with bind(request_id=request_id):
            try:
                await self.app(scope, receive, send_wrapper)
            except Exception as exc:
                logger.error(
                    "unhandled error: %s",
                    type(exc).__name__,
                    exc_info=sys.exc_info(),
                    extra=log_fields(**_route_fields(scope)),
                )
                if not sent_start:
                    await _send_500(send_wrapper, request_id)
            finally:
                access_logger.info(
                    "%s %s %s",
                    scope["method"],
                    _route_fields(scope)["route"],
                    status,
                    extra=log_fields(
                        method=scope["method"],
                        status=status,
                        duration_ms=round((time.perf_counter() - started) * 1000, 1),
                        **_route_fields(scope),
                    ),
                )


def _route_fields(scope: Scope) -> dict[str, str]:
    """Route template (never the raw path or query: they can hold tokens) and meeting id."""
    route = scope.get("route")
    fields = {"route": getattr(route, "path", None) or "unmatched"}
    meeting_id = (scope.get("path_params") or {}).get("meeting_id")
    if meeting_id:
        fields["meeting_id"] = str(meeting_id)
    return fields


async def _send_500(send: Send, request_id: str) -> None:
    body = json.dumps(
        {
            "error": {
                "code": "internal_error",
                "message": "Something went wrong",
                "details": {"request_id": request_id},
            }
        }
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 500,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
