"""The MCP tools. Each one runs in the tenant session of the token owner and calls the same
service functions as the REST API, so visibility rules are the same."""

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ratelimit
from app.core.errors import AppError
from app.db.session import tenant_session
from app.providers.base import ProviderError
from app.services import documents as documents_svc
from app.services import knowledge, reports
from app.services import meetings as meetings_svc
from app.services.tokens import TokenPrincipal

# Set by the gateway for the request that is being served.
current_principal: ContextVar[TokenPrincipal | None] = ContextVar("mcp_principal", default=None)

INSTRUCTIONS = (
    "Read-only access to the signed-in user's Recapz meetings, transcripts, follow-ups and "
    "documents. Use search_meetings to find a meeting id, then get_meeting or get_transcript. "
    "Use search_knowledge for passages with citations, or ask for a written answer."
)
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
MAX_SEGMENTS = 500
UNAVAILABLE = "The assistant is unavailable right now. Try again."

Limit10 = Annotated[int, Field(ge=1, le=50, description="Maximum number of results.")]


def _principal() -> TokenPrincipal:
    principal = current_principal.get()
    if principal is None:  # the gateway always sets it
        raise ToolError("Not authenticated.")
    return principal


@asynccontextmanager
async def _session() -> AsyncIterator[tuple[AsyncSession, TokenPrincipal]]:
    """Tenant session of the token owner; app errors become tool errors."""
    principal = _principal()
    try:
        async with tenant_session(principal.schema_name) as session:
            yield session, principal
    except AppError as exc:
        raise ToolError(exc.message) from exc


def _meeting_id(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise ToolError("meeting_id must be a meeting id from search_meetings.") from exc


def _dump(model: Any) -> dict[str, Any]:
    result: dict[str, Any] = model.model_dump(mode="json")
    return result


def build_server() -> MCPServer[Any]:
    """A new MCP server with the Recapz tools (one per application run)."""
    server = MCPServer("recapz", title="Recapz", instructions=INSTRUCTIONS)

    def tool(fn: Callable[..., Awaitable[dict[str, Any]]]) -> None:
        server.add_tool(fn, annotations=READ_ONLY)

    async def search_meetings(
        query: Annotated[str | None, Field(description="Words in the meeting title.")] = None,
        status: Annotated[
            Literal["processing", "ready", "incomplete"] | None,
            Field(description="Only meetings in this state. Most useful: ready."),
        ] = None,
        limit: Limit10 = 10,
    ) -> dict[str, Any]:
        """Find meetings by title, newest first. Returns id, title, date, language and status."""
        async with _session() as (session, _):
            page = await meetings_svc.list_meetings(session, status, query, limit, None)
        return {
            "meetings": [
                {
                    "id": m.id,
                    "title": m.title,
                    "date": m.started_at.isoformat() if m.started_at else None,
                    "language": m.language,
                    "status": m.status,
                }
                for m in page["items"]
            ]
        }

    async def get_meeting(
        meeting_id: Annotated[str, Field(description="Meeting id from search_meetings.")],
    ) -> dict[str, Any]:
        """Get one meeting: summary, participants, key points, chapters and follow-ups."""
        mid = _meeting_id(meeting_id)
        async with _session() as (session, _):
            meeting = await meetings_svc.get_meeting(session, mid)
            people = (await meetings_svc.participants_for(session, [mid]))[mid]
            recap = await reports.get_recap(session, meeting)
        return {
            "id": str(meeting.id),
            "title": meeting.title,
            "date": meeting.started_at.isoformat() if meeting.started_at else None,
            "language": meeting.language,
            "status": meeting.status,
            "participants": [p.display_name for p in people],
            "summary": recap.summary,
            "key_points": [_dump(k) for k in recap.key_points],
            "chapters": [_dump(c) for c in recap.chapters],
            "follow_ups": [_dump(f) for f in recap.follow_ups],
        }

    async def get_transcript(
        meeting_id: Annotated[str, Field(description="Meeting id from search_meetings.")],
        start_ms: Annotated[
            int | None, Field(ge=0, description="Only segments that end at or after this time.")
        ] = None,
        end_ms: Annotated[
            int | None, Field(ge=0, description="Only segments that start at or before this time.")
        ] = None,
        max_segments: Annotated[
            int, Field(ge=1, le=MAX_SEGMENTS, description="Maximum number of segments.")
        ] = 200,
    ) -> dict[str, Any]:
        """Get transcript segments of a meeting in order (speaker, start_ms, text)."""
        mid = _meeting_id(meeting_id)
        async with _session() as (session, _):
            await meetings_svc.get_meeting(session, mid)
            found = await reports.get_transcript(
                session, mid, None, start_ms=start_ms, end_ms=end_ms, limit=max_segments + 1
            )
        segments = found.segments[:max_segments]
        return {
            "segments": [
                {"speaker": s.speaker, "start_ms": s.start_ms, "text": s.text} for s in segments
            ],
            "truncated": len(found.segments) > max_segments,
        }

    async def list_follow_ups(
        scope: Annotated[
            Literal["mine", "everyone"],
            Field(description="mine: assigned to the user. everyone: the whole organization."),
        ] = "mine",
        done: Annotated[
            bool, Field(description="false: open items. true: finished items.")
        ] = False,
        limit: Annotated[int, Field(ge=1, le=100, description="Maximum number of items.")] = 20,
    ) -> dict[str, Any]:
        """List follow-ups (action items) from ready meetings, with the meeting they came from."""
        async with _session() as (session, principal):
            found = await reports.list_follow_ups(
                session,
                principal.user_id,
                "me" if scope == "mine" else "all",
                "done" if done else "open",
                limit,
            )
        return {"follow_ups": [_dump(item) for item in found.items]}

    async def search_knowledge(
        query: Annotated[str, Field(min_length=1, max_length=2000, description="What to find.")],
        limit: Annotated[int, Field(ge=1, le=20, description="Maximum number of hits.")] = 8,
    ) -> dict[str, Any]:
        """Search meetings and documents the user can see. Returns passages with citation info."""
        async with _session() as (session, principal):
            hits = await knowledge.search_hits(session, principal.user_id, query.strip(), limit)
        return {"hits": [_dump(h) for h in hits]}

    async def ask(
        question: Annotated[str, Field(min_length=1, max_length=2000, description="Question.")],
    ) -> dict[str, Any]:
        """Answer a question from the user's meetings and documents, with citations."""
        try:
            ratelimit.check("ask", str(_principal().user_id))  # same budget as Ask in the app
        except AppError as exc:
            raise ToolError(exc.message) from exc
        async with _session() as (session, principal):
            try:
                answer = await knowledge.answer_question(
                    session, principal.user_id, question.strip()
                )
            except ProviderError as exc:
                raise ToolError(UNAVAILABLE) from exc
        return _dump(answer)

    async def list_documents(
        scope: Annotated[
            Literal["all", "mine", "shared"],
            Field(description="mine: uploaded by the user. shared: shared by others."),
        ] = "all",
        limit: Annotated[int, Field(ge=1, le=100, description="Maximum number of items.")] = 20,
    ) -> dict[str, Any]:
        """List documents the user can see (their own and those shared with the organization)."""
        async with _session() as (session, principal):
            page = await documents_svc.list_documents(
                session,
                principal.user_id,
                scope=scope,
                status=None,
                q=None,
                limit=limit,
                cursor=None,
            )
        return {
            "documents": [
                {
                    "id": d.id,
                    "title": d.title,
                    "filename": d.filename,
                    "visibility": d.visibility,
                    "status": d.status,
                    "owner": d.owner_name,
                    "is_owner": d.is_owner,
                }
                for d in page["items"]
            ]
        }

    for fn in (
        search_meetings,
        get_meeting,
        get_transcript,
        list_follow_ups,
        search_knowledge,
        ask,
        list_documents,
    ):
        tool(fn)
    return server
