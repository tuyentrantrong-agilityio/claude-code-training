"""Text extraction for reference documents: txt, md, pdf and docx.

A document becomes a list of numbered sections. For a PDF a section is a page; for the
other types it is a block that starts at a heading (txt: one block, or one per form feed).
"""

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from pypdf import PdfReader
from pypdf.errors import PyPdfError

MAX_TEXT_CHARS = 5_000_000
MAX_DOCX_XML_BYTES = 50 * 1024 * 1024
PDF_EXTENSIONS = frozenset({"pdf"})
_MD_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s")
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

NO_TEXT = "No text found in this file."
TOO_LONG = "The text in this file is too long."


class ExtractionError(Exception):
    """The file cannot be read; the message is a short reason for the user."""


@dataclass(frozen=True)
class Section:
    number: int  # page for a PDF, block number otherwise; starts at 1
    text: str


def locator_kind(extension: str) -> str:
    return "page" if extension.lower().lstrip(".") in PDF_EXTENSIONS else "section"


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8-sig", errors="replace")


def _number(blocks: list[str]) -> list[Section]:
    return [Section(i, t) for i, t in enumerate((b.strip() for b in blocks if b.strip()), 1)]


def _split_headings(lines: list[tuple[bool, str]]) -> list[str]:
    """Group (is_heading, text) lines; a heading starts a new block."""
    blocks: list[list[str]] = [[]]
    for is_heading, line in lines:
        if is_heading and any(part.strip() for part in blocks[-1]):
            blocks.append([])
        blocks[-1].append(line)
    return ["\n".join(b) for b in blocks]


def extract_text_file(raw: bytes, extension: str) -> list[Section]:
    text = _decode(raw)
    if "\x00" in text:
        raise ExtractionError("This file is not a text file.")
    if extension == "md":
        lines = [(bool(_MD_HEADING_RE.match(line)), line) for line in text.splitlines()]
        return _number(_split_headings(lines))
    return _number(text.split("\f"))


def _paragraph_text(paragraph: ElementTree.Element) -> str:
    parts: list[str] = []
    for node in paragraph.iter():
        if node.tag == f"{_W}t" and node.text:
            parts.append(node.text)
        elif node.tag in (f"{_W}tab", f"{_W}br"):
            parts.append(" ")
    return "".join(parts)


def _is_heading(paragraph: ElementTree.Element) -> bool:
    style = paragraph.find(f"{_W}pPr/{_W}pStyle")
    value = "" if style is None else style.get(f"{_W}val", "")
    return value.lower().startswith(("heading", "title"))


def extract_docx(path: Path) -> list[Section]:
    try:
        with zipfile.ZipFile(path) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > MAX_DOCX_XML_BYTES:
                raise ExtractionError(TOO_LONG)
            root = ElementTree.fromstring(archive.read(info))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
        raise ExtractionError("This is not a valid Word document.") from exc
    lines = [(_is_heading(p), _paragraph_text(p)) for p in root.iter(f"{_W}p")]
    return _number(_split_headings(lines))


def extract_pdf(path: Path) -> list[Section]:
    try:
        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ExtractionError("The PDF is password protected.")
        pages = [(i, page.extract_text() or "") for i, page in enumerate(reader.pages, 1)]
    except ExtractionError:
        raise
    except (PyPdfError, ValueError, KeyError, OSError, RecursionError) as exc:
        raise ExtractionError("Could not read this PDF.") from exc
    return [Section(i, text.strip()) for i, text in pages if text.strip()]


def extract(path: Path, extension: str) -> list[Section]:
    """Sections of the file at path, or ExtractionError with a short reason."""
    extension = extension.lower().lstrip(".")
    if extension == "pdf":
        sections = extract_pdf(path)
    elif extension == "docx":
        sections = extract_docx(path)
    elif extension in ("txt", "md"):
        sections = extract_text_file(path.read_bytes(), extension)
    else:
        raise ExtractionError("This file type is not supported.")
    if sum(len(s.text) for s in sections) > MAX_TEXT_CHARS:
        raise ExtractionError(TOO_LONG)
    if not sections:
        raise ExtractionError(NO_TEXT)
    return sections
