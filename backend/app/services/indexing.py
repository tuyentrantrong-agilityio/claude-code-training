"""Search index: turn transcript lines into chunks and store them with their embeddings."""

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.org import SearchChunk
from app.services.extraction import Section

CHUNK_MAX_MS = 60_000
CHUNK_MAX_CHARS = 800
DOC_CHUNK_TOKENS = 800
DOC_OVERLAP_TOKENS = 100
CHARS_PER_TOKEN = 4  # rough estimate, good enough for sizing chunks
_PIECE_RE = re.compile(r"\S+\s*")


@dataclass(frozen=True)
class IndexLine:
    """One transcript segment with its speaker name."""

    start_ms: int
    end_ms: int
    speaker: str
    text: str


@dataclass(frozen=True)
class Chunk:
    seq: int
    start_ms: int
    end_ms: int
    text: str


def build_chunks(
    lines: list[IndexLine], max_ms: int = CHUNK_MAX_MS, max_chars: int = CHUNK_MAX_CHARS
) -> list[Chunk]:
    """Group consecutive lines until a chunk would pass max_ms or max_chars.

    A chunk spans from its first line start to its last line end and holds one
    "Speaker: text" line per segment. A segment is never split, so a single long segment
    can make a chunk longer than max_chars.
    """
    chunks: list[Chunk] = []
    texts: list[str] = []
    start = end = size = 0

    def flush() -> None:
        if texts:
            chunks.append(Chunk(len(chunks), start, end, "\n".join(texts)))
            texts.clear()

    for line in lines:
        rendered = f"{line.speaker}: {line.text}"
        if texts and (
            line.end_ms - start > max_ms or size + 1 + len(rendered) > max_chars  # +1: newline
        ):
            flush()
        if not texts:
            start, size = line.start_ms, 0
        else:
            size += 1
        texts.append(rendered)
        size += len(rendered)
        end = max(line.end_ms, line.start_ms)
    flush()
    return chunks


def vector_literal(vector: list[float]) -> str:
    """pgvector text form, for example "[0.1,0.2]"."""
    return "[" + ",".join(repr(float(v)) for v in vector) + "]"


async def delete_chunks(session: AsyncSession, meeting_id: uuid.UUID) -> None:
    await session.execute(delete(SearchChunk).where(SearchChunk.meeting_id == meeting_id))


async def replace_chunks(
    session: AsyncSession, meeting_id: uuid.UUID, chunks: list[Chunk], vectors: list[list[float]]
) -> None:
    """Replace the meeting's chunks in the caller's transaction."""
    if len(chunks) != len(vectors):
        raise ValueError("one embedding is needed for each chunk")
    await delete_chunks(session, meeting_id)
    if not chunks:
        return
    # The vector goes in as text and is cast on the server (no vector codec needed).
    await session.execute(
        text(
            "INSERT INTO search_chunks (meeting_id, seq, start_ms, end_ms, text, embedding) "
            "VALUES (:meeting_id, :seq, :start_ms, :end_ms, :text, "
            "CAST(CAST(:embedding AS text) AS vector))"
        ),
        [
            {
                "meeting_id": meeting_id,
                "seq": c.seq,
                "start_ms": c.start_ms,
                "end_ms": c.end_ms,
                "text": c.text,
                "embedding": vector_literal(v),
            }
            for c, v in zip(chunks, vectors, strict=True)
        ],
    )


@dataclass(frozen=True)
class DocChunk:
    seq: int
    page: int  # page or section number the chunk comes from
    text: str


def estimate_tokens(text: str) -> int:
    return -(-len(text) // CHARS_PER_TOKEN)


def _pieces(text: str, max_chars: int) -> list[str]:
    """Words with their trailing whitespace; an overlong word is cut into slices."""
    out: list[str] = []
    for piece in _PIECE_RE.findall(text):
        out.extend(piece[i : i + max_chars] for i in range(0, len(piece), max_chars))
    return out


def build_document_chunks(
    sections: list[Section],
    max_tokens: int = DOC_CHUNK_TOKENS,
    overlap_tokens: int = DOC_OVERLAP_TOKENS,
) -> list[DocChunk]:
    """Split each section into chunks of about max_tokens; neighbours share overlap_tokens.

    A chunk never crosses a section, so its page number is exact.
    """
    max_chars = max_tokens * CHARS_PER_TOKEN
    overlap_chars = min(overlap_tokens * CHARS_PER_TOKEN, max_chars // 2)
    chunks: list[DocChunk] = []
    for section in sections:
        pieces = _pieces(section.text, max_chars)
        start = 0
        while start < len(pieces):
            end, size = start, 0
            while end < len(pieces) and (end == start or size + len(pieces[end]) <= max_chars):
                size += len(pieces[end])
                end += 1
            chunks.append(DocChunk(len(chunks), section.number, "".join(pieces[start:end]).strip()))
            if end >= len(pieces):
                break
            step_back, nxt = 0, end
            while nxt > start + 1 and step_back + len(pieces[nxt - 1]) <= overlap_chars:
                nxt -= 1
                step_back += len(pieces[nxt])
            start = nxt
    return [c for c in chunks if c.text]


async def delete_document_chunks(session: AsyncSession, document_id: uuid.UUID) -> None:
    await session.execute(delete(SearchChunk).where(SearchChunk.document_id == document_id))


async def replace_document_chunks(
    session: AsyncSession,
    document_id: uuid.UUID,
    chunks: list[DocChunk],
    vectors: list[list[float]],
) -> None:
    """Replace the document's chunks in the caller's transaction."""
    if len(chunks) != len(vectors):
        raise ValueError("one embedding is needed for each chunk")
    await delete_document_chunks(session, document_id)
    if not chunks:
        return
    await session.execute(
        text(
            "INSERT INTO search_chunks (source_type, document_id, seq, page, text, embedding) "
            "VALUES ('document', :document_id, :seq, :page, :text, "
            "CAST(CAST(:embedding AS text) AS vector))"
        ),
        [
            {
                "document_id": document_id,
                "seq": i,
                "page": c.page,
                "text": c.text,
                "embedding": vector_literal(v),
            }
            for i, (c, v) in enumerate(zip(chunks, vectors, strict=True))
        ],
    )
