"""Reference documents: visibility rules, queries and serialization for the documents routes.

A document is private to its owner or shared with the whole organization. Everyone in the
organization can read an org document; only the owner can rename, share or delete it.
"""

import uuid
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any

from pydantic import BaseModel
from sqlalchemy import ColumnElement, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.models.org import Document, SearchChunk
from app.db.models.public import User
from app.services.extraction import locator_kind
from app.services.meetings import decode_cursor, encode_cursor

STATUSES = ("processing", "ready", "failed")
VISIBILITIES = ("private", "org")
PREVIEW_LENGTH = 600
MIN_OVERLAP = 8  # shorter shared text is treated as a coincidence


class DocumentOut(BaseModel):
    id: str
    title: str
    filename: str
    mime_type: str | None
    size_bytes: int
    visibility: str
    status: str
    error: str | None
    owner_id: str
    owner_name: str | None
    is_owner: bool
    locator_kind: str
    created_at: datetime
    updated_at: datetime


class DocumentDetailOut(DocumentOut):
    chunk_count: int
    preview: str | None


class SectionOut(BaseModel):
    number: int  # page for a PDF, block number otherwise (the `page` of a citation)
    text: str


class SectionPageOut(BaseModel):
    items: list[SectionOut]
    next_cursor: str | None


def document_not_found() -> AppError:
    return AppError("document_not_found", "Document not found.", status_code=404)


def not_document_owner() -> AppError:
    return AppError(
        "not_document_owner",
        "Only the owner can change or delete this document.",
        status_code=403,
    )


def extension_of(filename: str) -> str:
    return PurePosixPath(filename).suffix.lstrip(".").lower()


def visible_to(user_id: uuid.UUID) -> ColumnElement[bool]:
    """Documents the user may see: their own and the ones shared with the organization."""
    return or_(Document.owner_id == user_id, Document.visibility == "org")


def to_out(doc: Document, owner_name: str | None, user_id: uuid.UUID) -> DocumentOut:
    return DocumentOut(**_fields(doc, owner_name, user_id))


def _fields(doc: Document, owner_name: str | None, user_id: uuid.UUID) -> dict[str, Any]:
    return {
        "id": str(doc.id),
        "title": doc.title,
        "filename": doc.filename,
        "mime_type": doc.mime_type,
        "size_bytes": doc.size_bytes,
        "visibility": doc.visibility,
        "status": doc.status,
        "error": doc.error,
        "owner_id": str(doc.owner_id),
        "owner_name": owner_name,
        "is_owner": doc.owner_id == user_id,
        "locator_kind": locator_kind(extension_of(doc.filename)),
        "created_at": doc.created_at,
        "updated_at": doc.updated_at,
    }


async def _owner_name(session: AsyncSession, owner_id: uuid.UUID) -> str | None:
    return await session.scalar(select(User.name).where(User.id == owner_id))


async def get_visible(
    session: AsyncSession, user_id: uuid.UUID, document_id: uuid.UUID
) -> Document:
    """The document, or 404 when it does not exist or is another user's private document."""
    doc = await session.scalar(
        select(Document).where(Document.id == document_id, visible_to(user_id))
    )
    if doc is None:
        raise document_not_found()
    return doc


async def get_owned(session: AsyncSession, user_id: uuid.UUID, document_id: uuid.UUID) -> Document:
    doc = await get_visible(session, user_id, document_id)
    if doc.owner_id != user_id:
        raise not_document_owner()
    return doc


async def get_detail(
    session: AsyncSession, user_id: uuid.UUID, document_id: uuid.UUID
) -> DocumentDetailOut:
    doc = await get_visible(session, user_id, document_id)
    count = await session.scalar(
        select(func.count()).select_from(SearchChunk).where(SearchChunk.document_id == doc.id)
    )
    first = await session.scalar(
        select(SearchChunk.text)
        .where(SearchChunk.document_id == doc.id)
        .order_by(SearchChunk.seq)
        .limit(1)
    )
    preview = None
    if first:
        preview = first if len(first) <= PREVIEW_LENGTH else first[:PREVIEW_LENGTH] + "..."
    return DocumentDetailOut(
        **_fields(doc, await _owner_name(session, doc.owner_id), user_id),
        chunk_count=count or 0,
        preview=preview,
    )


async def list_sections(
    session: AsyncSession,
    user_id: uuid.UUID,
    document_id: uuid.UUID,
    *,
    limit: int,
    cursor: str | None,
) -> SectionPageOut:
    """Extracted sections in order, rebuilt from the indexed chunks (overlap removed).

    The cursor is the number of the last section of the previous page.
    """
    doc = await get_visible(session, user_id, document_id)
    after = 0
    if cursor:
        try:
            after = int(cursor)
        except ValueError:
            raise AppError("invalid_cursor", "Invalid cursor.", status_code=400) from None
    rows = (
        await session.execute(
            select(SearchChunk.page, SearchChunk.text)
            .where(
                SearchChunk.document_id == doc.id,
                SearchChunk.page.is_not(None),
                SearchChunk.page > after,
            )
            .order_by(SearchChunk.page, SearchChunk.seq)
        )
    ).all()
    grouped: dict[int, list[str]] = {}
    for page, chunk_text in rows:
        if page is not None:
            grouped.setdefault(page, []).append(chunk_text)
    numbers = list(grouped)
    page_numbers = numbers[:limit]
    items = [SectionOut(number=n, text=join_chunks(grouped[n])) for n in page_numbers]
    more = len(numbers) > limit
    return SectionPageOut(items=items, next_cursor=str(page_numbers[-1]) if more else None)


def join_chunks(chunks: list[str]) -> str:
    """Join the chunks of one section. Neighbouring chunks share a little text; drop it."""
    text = chunks[0]
    for nxt in chunks[1:]:
        overlap = _overlap(text, nxt)
        text = text + nxt[overlap:] if overlap else f"{text}\n{nxt}"
    return text


def _overlap(left: str, right: str) -> int:
    """Length of the longest suffix of left that starts right (at most half of right)."""
    for size in range(min(len(left), len(right) // 2 + 1), 0, -1):
        if left.endswith(right[:size]) and size >= MIN_OVERLAP:
            return size
    return 0


async def list_documents(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    scope: str,
    status: str | None,
    q: str | None,
    limit: int,
    cursor: str | None,
) -> dict[str, Any]:
    base: list[ColumnElement[bool]] = [visible_to(user_id)]
    if scope == "mine":
        base.append(Document.owner_id == user_id)
    elif scope == "shared":
        base.append(Document.owner_id != user_id)
    if q:
        base.append(Document.title.icontains(q, autoescape=True))
    counts = dict.fromkeys(STATUSES, 0)
    count_rows = await session.execute(
        select(Document.status, func.count()).where(*base).group_by(Document.status)
    )
    for name, total in count_rows:
        counts[name] = total
    stmt = select(Document, User.name).join(User, User.id == Document.owner_id, isouter=True)
    stmt = stmt.where(*base)
    if status:
        stmt = stmt.where(Document.status == status)
    if cursor:
        when, last_id = decode_cursor(cursor)
        stmt = stmt.where(tuple_(Document.created_at, Document.id) < tuple_(when, last_id))
    stmt = stmt.order_by(Document.created_at.desc(), Document.id.desc()).limit(limit + 1)
    rows = list((await session.execute(stmt)).all())
    page = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        last = page[-1][0]
        next_cursor = encode_cursor(last.created_at, last.id)
    return {
        "items": [to_out(doc, name, user_id) for doc, name in page],
        "next_cursor": next_cursor,
        "meta": {"counts": counts},
    }


async def update_document(
    session: AsyncSession,
    user_id: uuid.UUID,
    document_id: uuid.UUID,
    title: str | None,
    visibility: str | None,
) -> DocumentOut:
    doc = await get_owned(session, user_id, document_id)
    if title is not None:
        doc.title = title
    if visibility is not None:
        doc.visibility = visibility
    await session.flush()
    await session.refresh(doc)
    return to_out(doc, await _owner_name(session, doc.owner_id), user_id)


async def delete_document(session: AsyncSession, user_id: uuid.UUID, document_id: uuid.UUID) -> str:
    """Delete the row (chunks, citations and jobs go with it); returns the storage key."""
    doc = await get_owned(session, user_id, document_id)
    key = doc.storage_key
    await session.delete(doc)
    await session.flush()
    return key
