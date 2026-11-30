"""Index a reference document: extract the text, chunk it, embed it and mark it ready.

Chunks are replaced in one transaction, so a retried job never duplicates rows. A file that
cannot be read fails at once with a short reason; provider errors are retried.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import select, update

from app.db.models.org import Document
from app.jobs.registry import JobContext, NonRetryableJobError, handler
from app.providers.base import ProviderError
from app.providers.metering import MeteredEmbedding
from app.providers.registry import get_embedding
from app.services.documents import extension_of
from app.services.extraction import ExtractionError, extract
from app.services.indexing import build_document_chunks, replace_document_chunks
from app.storage import get_storage

logger = logging.getLogger(__name__)

INDEX_DOCUMENT_ERROR = "Could not index the document for search."
FILE_MISSING = "The stored file is missing."
BATCH_SIZE = 64


async def mark_failed(ctx: JobContext, document_id: uuid.UUID, message: str) -> None:
    async with ctx.session_factory() as session:
        await session.execute(
            update(Document)
            .where(Document.id == document_id)
            .values(status="failed", error=message)
        )


@asynccontextmanager
async def fail_document_on_error(ctx: JobContext, document_id: uuid.UUID) -> AsyncIterator[None]:
    """Mark the document failed when the job cannot succeed any more (see the meeting jobs)."""
    try:
        yield
    except NonRetryableJobError:
        raise
    except ExtractionError as exc:
        await mark_failed(ctx, document_id, str(exc))
        raise NonRetryableJobError(str(exc)) from exc
    except ProviderError as exc:
        if not exc.retryable:
            await mark_failed(ctx, document_id, INDEX_DOCUMENT_ERROR)
            raise NonRetryableJobError(str(exc)) from exc
        if ctx.is_last_attempt:
            await mark_failed(ctx, document_id, INDEX_DOCUMENT_ERROR)
        raise
    except Exception:
        if ctx.is_last_attempt:
            await mark_failed(ctx, document_id, INDEX_DOCUMENT_ERROR)
        raise


@handler("index_document")
async def index_document(ctx: JobContext) -> None:
    document_id = ctx.document_id
    if document_id is None:
        raise NonRetryableJobError("index_document job without a document")
    async with fail_document_on_error(ctx, document_id), ctx.session_factory() as session:
        doc = await session.scalar(select(Document).where(Document.id == document_id))
        if doc is None:
            logger.warning("index_document: document %s not found (deleted?)", document_id)
            return
        storage = get_storage()
        if not await storage.exists(doc.storage_key):
            raise ExtractionError(FILE_MISSING)
        path = storage.open(doc.storage_key)
        sections = await asyncio.to_thread(extract, path, extension_of(doc.filename))
        chunks = build_document_chunks(sections)
        embedder = MeteredEmbedding(get_embedding(), session, None)
        vectors: list[list[float]] = []
        for i in range(0, len(chunks), BATCH_SIZE):
            batch = chunks[i : i + BATCH_SIZE]
            vectors.extend((await embedder.embed([c.text for c in batch])).vectors)
        await replace_document_chunks(session, document_id, chunks, vectors)
        doc.status, doc.error = "ready", None
        await session.flush()
