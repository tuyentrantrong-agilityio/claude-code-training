import logging
import mimetypes
import uuid
from collections.abc import AsyncIterator
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, field_validator

from app.api.deps import CsrfSession, Current, limit_by_user
from app.core.errors import AppError
from app.core.settings import get_settings
from app.db.models.org import Document
from app.db.session import tenant_session
from app.jobs import queue
from app.services import documents as svc
from app.storage import document_key, get_storage, iter_file

router = APIRouter(prefix="/documents", tags=["documents"])
logger = logging.getLogger(__name__)

READ_CHUNK = 1024 * 1024
MAX_TITLE_LENGTH = 200
SNIFF_BYTES = 4096
PDF_MAGIC = b"%PDF"
ZIP_MAGIC = b"PK\x03\x04"

Visibility = Literal["private", "org"]


async def _limited(upload: UploadFile, max_bytes: int) -> AsyncIterator[bytes]:
    total = 0
    while chunk := await upload.read(READ_CHUNK):
        total += len(chunk)
        if total > max_bytes:
            raise AppError(
                "file_too_large",
                "The file is too large.",
                status_code=413,
                details={"max_upload_bytes": max_bytes},
            )
        yield chunk


def _check_content(head: bytes, ext: str) -> None:
    """Cheap check that the bytes look like the type the extension claims."""
    if ext == "pdf" and not head.startswith(PDF_MAGIC):
        raise AppError("invalid_file", "This is not a valid PDF file.")
    if ext == "docx" and not head.startswith(ZIP_MAGIC):
        raise AppError("invalid_file", "This is not a valid Word document.")
    if ext in ("txt", "md") and b"\x00" in head:
        raise AppError("invalid_file", "This is not a text file.")


@router.post("", status_code=201, dependencies=[Depends(limit_by_user("upload"))])
async def upload_document(
    current: CsrfSession,
    file: Annotated[UploadFile, File()],
    title: Annotated[str | None, Form()] = None,
    visibility: Annotated[Visibility, Form()] = "private",
) -> svc.DocumentOut:
    settings = get_settings()
    filename = PurePosixPath((file.filename or "").replace("\\", "/")).name
    stem, ext = PurePosixPath(filename).stem, svc.extension_of(filename)
    if ext not in settings.document_extensions:
        raise AppError(
            "unsupported_file_type",
            "This file type is not supported.",
            details={"allowed": sorted(settings.document_extensions)},
        )
    document_id = uuid.uuid4()
    key = document_key(current.schema_name, document_id, f"original.{ext}")
    storage = get_storage()
    size = await storage.save(_limited(file, int(settings.max_document_mb * 1024 * 1024)), key)
    try:
        if size == 0:
            raise AppError("empty_file", "The file is empty.")
        with storage.open(key).open("rb") as handle:
            _check_content(handle.read(SNIFF_BYTES), ext)
        # The type comes from the extension, not from what the client claims.
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        async with tenant_session(current.schema_name) as session:
            doc = Document(
                id=document_id,
                title=(title or "").strip()[:MAX_TITLE_LENGTH] or stem or "Untitled document",
                filename=filename,
                mime_type=mime,
                size_bytes=size,
                storage_key=key,
                owner_id=current.user.id,
                visibility=visibility,
                status="processing",
            )
            session.add(doc)
            await session.flush()
            await session.refresh(doc)
            await queue.enqueue(session, "index_document", document_id=document_id)
            return svc.to_out(doc, current.user.name, current.user.id)
    except BaseException:
        await storage.delete(key)
        raise


@router.get("")
async def list_documents(
    current: Current,
    scope: Literal["all", "mine", "shared"] = "all",
    status: Literal["processing", "ready", "failed"] | None = None,
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: str | None = None,
) -> dict[str, Any]:
    async with tenant_session(current.schema_name) as session:
        page = await svc.list_documents(
            session, current.user.id, scope=scope, status=status, q=q, limit=limit, cursor=cursor
        )
    return {
        "items": [item.model_dump(mode="json") for item in page["items"]],
        "next_cursor": page["next_cursor"],
        "meta": page["meta"],
    }


@router.get("/{document_id}")
async def get_document(document_id: uuid.UUID, current: Current) -> svc.DocumentDetailOut:
    async with tenant_session(current.schema_name) as session:
        return await svc.get_detail(session, current.user.id, document_id)


@router.get("/{document_id}/sections")
async def get_document_sections(
    document_id: uuid.UUID,
    current: Current,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> svc.SectionPageOut:
    async with tenant_session(current.schema_name) as session:
        return await svc.list_sections(
            session, current.user.id, document_id, limit=limit, cursor=cursor
        )


class DocumentPatch(BaseModel):
    title: str | None = None
    visibility: Visibility | None = None

    @field_validator("title")
    @classmethod
    def _title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value or len(value) > MAX_TITLE_LENGTH:
            raise ValueError(f"title must be 1 to {MAX_TITLE_LENGTH} characters")
        return value


@router.patch("/{document_id}")
async def patch_document(
    document_id: uuid.UUID, body: DocumentPatch, current: CsrfSession
) -> svc.DocumentOut:
    if not body.model_fields_set:
        raise AppError("validation_error", "Nothing to update", status_code=400)
    async with tenant_session(current.schema_name) as session:
        return await svc.update_document(
            session, current.user.id, document_id, body.title, body.visibility
        )


@router.delete("/{document_id}", status_code=204)
async def delete_document(document_id: uuid.UUID, current: CsrfSession) -> Response:
    async with tenant_session(current.schema_name) as session:
        key = await svc.delete_document(session, current.user.id, document_id)
    await get_storage().delete(key)  # after the commit, so a failed delete keeps the file
    return Response(status_code=204)


def _content_disposition(filename: str) -> str:
    ascii_name = filename.encode("ascii", "replace").decode().replace('"', "'")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


@router.get("/{document_id}/download")
async def download_document(document_id: uuid.UUID, current: Current) -> StreamingResponse:
    async with tenant_session(current.schema_name) as session:
        doc = await svc.get_visible(session, current.user.id, document_id)
        key, filename, mime, size = doc.storage_key, doc.filename, doc.mime_type, doc.size_bytes
    storage = get_storage()
    if not await storage.exists(key):
        raise svc.document_not_found()
    return StreamingResponse(
        iter_file(storage.open(key)),
        media_type=mime or "application/octet-stream",
        headers={
            "Content-Disposition": _content_disposition(filename),
            "Content-Length": str(size),
            "X-Content-Type-Options": "nosniff",
        },
    )
