"""Text extraction, chunking and prompt labels for reference documents."""

import io
import uuid
import zipfile
from pathlib import Path

import pytest

from app.services import ask
from app.services.extraction import ExtractionError, Section, extract, locator_kind
from app.services.indexing import (
    DOC_CHUNK_TOKENS,
    build_document_chunks,
    estimate_tokens,
)
from tests.doc_files import make_docx, make_pdf


def write(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


# ---- extraction ----


def test_txt_is_one_section_and_form_feed_splits_pages(tmp_path: Path) -> None:
    one = extract(write(tmp_path, "a.txt", b"Hello\nworld\n"), "txt")
    assert one == [Section(1, "Hello\nworld")]
    paged = extract(write(tmp_path, "b.txt", b"first\x0csecond\x0c\x0cthird"), "txt")
    assert [(s.number, s.text) for s in paged] == [(1, "first"), (2, "second"), (3, "third")]


def test_txt_decodes_utf8_with_bom_and_vietnamese(tmp_path: Path) -> None:
    raw = b"\xef\xbb\xbfXin ch\xc3\xa0o c\xe1\xba\xa3 nh\xc3\xb3m"
    expected = "Xin ch\u00e0o c\u1ea3 nh\u00f3m"
    assert extract(write(tmp_path, "v.txt", raw), "txt")[0].text == expected


def test_markdown_splits_at_headings(tmp_path: Path) -> None:
    md = "Intro line\n\n# One\nalpha\n\n## Two\nbeta\n#Not a heading\n"
    sections = extract(write(tmp_path, "n.md", md.encode()), "md")
    assert [s.number for s in sections] == [1, 2, 3]
    assert sections[0].text == "Intro line"
    assert sections[1].text.startswith("# One") and "alpha" in sections[1].text
    assert "#Not a heading" in sections[2].text


def test_docx_text_and_heading_sections(tmp_path: Path) -> None:
    data = make_docx(
        [
            ("Heading1", "Budget"),
            (None, "We approved the offsite."),
            (None, "Travel is included."),
            ("Heading1", "Risks"),
            (None, "Venue is small & noisy."),
        ]
    )
    sections = extract(write(tmp_path, "d.docx", data), "docx")
    assert [s.number for s in sections] == [1, 2]
    assert "Budget" in sections[0].text and "Travel is included." in sections[0].text
    assert "Venue is small & noisy." in sections[1].text


def test_pdf_has_one_section_per_page_and_skips_empty_pages(tmp_path: Path) -> None:
    data = make_pdf(["Quarterly numbers look good", "", "Hiring plan for spring"])
    sections = extract(write(tmp_path, "p.pdf", data), "pdf")
    assert [(s.number, s.text) for s in sections] == [
        (1, "Quarterly numbers look good"),
        (3, "Hiring plan for spring"),
    ]


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("empty.txt", b"  \n ", "No text found"),
        ("bin.txt", b"abc\x00def", "not a text file"),
        ("bad.pdf", b"%PDF-1.4 garbage", "Could not read this PDF"),
        ("blank.pdf", make_pdf([""]), "No text found"),
        ("bad.docx", b"PK\x03\x04 not really", "not a valid Word document"),
    ],
)
def test_unreadable_files_raise_a_short_reason(
    tmp_path: Path, name: str, data: bytes, message: str
) -> None:
    with pytest.raises(ExtractionError, match=message):
        extract(write(tmp_path, name, data), name.rsplit(".", 1)[1])


def test_docx_without_document_xml_is_rejected(tmp_path: Path) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("readme.txt", "hi")
    with pytest.raises(ExtractionError, match="not a valid Word document"):
        extract(write(tmp_path, "x.docx", buf.getvalue()), "docx")


def test_unknown_extension_and_locator_kind(tmp_path: Path) -> None:
    with pytest.raises(ExtractionError):
        extract(write(tmp_path, "a.exe", b"x"), "exe")
    assert locator_kind("pdf") == "page" and locator_kind(".PDF") == "page"
    assert locator_kind("docx") == "section" and locator_kind("txt") == "section"


# ---- chunking ----


def words(count: int, prefix: str = "w") -> str:
    return " ".join(f"{prefix}{i}" for i in range(count))


def test_short_section_is_one_chunk_with_its_page() -> None:
    chunks = build_document_chunks([Section(4, "A short note.")])
    assert [(c.seq, c.page, c.text) for c in chunks] == [(0, 4, "A short note.")]


def test_long_section_splits_into_about_800_token_chunks_with_overlap() -> None:
    text = words(3000)  # about 17k characters, about 4300 tokens
    chunks = build_document_chunks([Section(1, text)])
    assert len(chunks) > 4
    assert [c.seq for c in chunks] == list(range(len(chunks)))
    for chunk in chunks:
        assert estimate_tokens(chunk.text) <= DOC_CHUNK_TOKENS
    assert estimate_tokens(chunks[0].text) > DOC_CHUNK_TOKENS - 20  # filled up to the limit
    for first, second in zip(chunks, chunks[1:], strict=False):
        tail = first.text.split()[-5:]
        assert tail[-1] in second.text.split()  # neighbours share words
        assert second.text.split()[0] != first.text.split()[0]
    # every word is covered
    assert {w for c in chunks for w in c.text.split()} == set(text.split())


def test_chunks_never_cross_sections_and_numbers_continue() -> None:
    chunks = build_document_chunks([Section(1, words(1500, "a")), Section(7, words(1500, "b"))])
    pages = [c.page for c in chunks]
    assert pages == sorted(pages) and set(pages) == {1, 7}
    assert all(c.text.split()[0].startswith("a" if c.page == 1 else "b") for c in chunks)
    assert [c.seq for c in chunks] == list(range(len(chunks)))


def test_one_endless_word_is_cut_into_slices() -> None:
    chunks = build_document_chunks([Section(1, "x" * 10_000)], max_tokens=100, overlap_tokens=10)
    assert len(chunks) == 25 and all(len(c.text) <= 400 for c in chunks)


def test_tiny_limits_still_make_progress() -> None:
    chunks = build_document_chunks([Section(1, words(50))], max_tokens=2, overlap_tokens=50)
    assert len(chunks) >= 10 and {w for c in chunks for w in c.text.split()} == set(
        words(50).split()
    )


def test_empty_sections_give_no_chunks() -> None:
    assert build_document_chunks([]) == []
    assert build_document_chunks([Section(1, "   ")]) == []


# ---- prompt labels ----


def test_prompt_labels_documents_with_title_and_page() -> None:
    doc = ask.RetrievedChunk(
        uuid.uuid4(),
        None,
        None,
        None,
        "Refunds take five days.",
        document_id=uuid.uuid4(),
        document_title="Policy\nHandbook",
        page=3,
        locator_kind="page",
    )
    section = ask.RetrievedChunk(
        uuid.uuid4(), None, None, None, "x", document_id=uuid.uuid4(), document_title="Notes",
        page=2, locator_kind="section",
    )  # fmt: skip
    user = ask.build_messages("How long?", [doc, section])[1].content
    assert "[c1] Policy Handbook, page 3\nRefunds take five days." in user
    assert "[c2] Notes, section 2\nx" in user
