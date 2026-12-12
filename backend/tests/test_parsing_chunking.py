from pathlib import Path

import docx
import pytest

from app.services.chunker_service import chunk_document, estimate_tokens
from app.services.parser_service import (
    DocumentParseError,
    ParsedDocument,
    ParsedPage,
    parse_document,
)


def _build_minimal_pdf(page_texts: list[str]) -> bytes:
    """Construct a valid minimal multi-page PDF with embedded text streams."""
    objects: list[bytes] = []
    # 1: Catalog, 2: Pages, 3: Helvetica Font
    page_obj_nums: list[int] = []
    next_num = 4
    page_entries: list[tuple[int, int, str]] = []
    for text in page_texts:
        page_num = next_num
        content_num = next_num + 1
        next_num += 2
        page_obj_nums.append(page_num)
        page_entries.append((page_num, content_num, text))

    kids = " ".join(f"{num} 0 R" for num in page_obj_nums)
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_nums)} >>\nendobj\n".encode(
            "ascii"
        )
    )
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    for page_num, content_num, text in page_entries:
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT\n/F1 12 Tf\n72 720 Td\n({escaped}) Tj\nET\n".encode("latin-1")
        objects.append(
            (
                f"{page_num} 0 obj\n"
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_num} 0 R >>\n"
                f"endobj\n"
            ).encode("ascii")
        )
        objects.append(
            f"{content_num} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"endstream\nendobj\n"
        )

    chunks = [b"%PDF-1.4\n"]
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(sum(len(c) for c in chunks))
        chunks.append(obj)

    xref_pos = sum(len(c) for c in chunks)
    xref_lines = [f"xref\n0 {len(offsets)}\n", "0000000000 65535 f \n"]
    for off in offsets[1:]:
        xref_lines.append(f"{off:010d} 00000 n \n")
    trailer = f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    chunks.append("".join(xref_lines).encode("ascii") + trailer.encode("ascii"))
    return b"".join(chunks)


def test_parse_txt_and_md_cleans_whitespace_and_rejects_empty(tmp_path: Path) -> None:
    txt_file = tmp_path / "policy.txt"
    txt_file.write_text("Line 1\r\n\r\n\r\n\r\nLine 2\twith\x00tab   \n", encoding="utf-8")

    parsed_txt = parse_document(txt_file, "txt")
    assert parsed_txt.page_count is None
    assert len(parsed_txt.pages) == 1
    assert parsed_txt.pages[0].page_number is None
    assert parsed_txt.pages[0].text == "Line 1\n\nLine 2 withtab"

    md_file = tmp_path / "notes.md"
    md_file.write_text("# Heading\n\nParagraph text.", encoding="utf-8")
    parsed_md = parse_document(md_file, "md")
    assert parsed_md.pages[0].text == "# Heading\n\nParagraph text."

    empty_file = tmp_path / "blank.txt"
    empty_file.write_text("   \n\n  ", encoding="utf-8")
    with pytest.raises(DocumentParseError, match="no readable text"):
        parse_document(empty_file, "txt")


def test_parse_pdf_extracts_pages_and_handles_blank_or_corrupt_files(tmp_path: Path) -> None:
    pdf_file = tmp_path / "handbook.pdf"
    pdf_file.write_bytes(
        _build_minimal_pdf(["Page one vacation policy.", "Page two equipment stipend."])
    )

    parsed = parse_document(pdf_file, "pdf")
    assert parsed.page_count == 2
    assert len(parsed.pages) == 2
    assert parsed.pages[0].page_number == 1
    assert "vacation policy" in parsed.pages[0].text
    assert parsed.pages[1].page_number == 2
    assert "equipment stipend" in parsed.pages[1].text

    blank_pdf = tmp_path / "scanned.pdf"
    blank_pdf.write_bytes(_build_minimal_pdf(["   "]))
    with pytest.raises(DocumentParseError, match="no extractable text"):
        parse_document(blank_pdf, "pdf")

    corrupt_pdf = tmp_path / "corrupt.pdf"
    corrupt_pdf.write_bytes(b"%PDF-1.4\ncorrupted-bytes")
    with pytest.raises(DocumentParseError, match="Could not parse PDF"):
        parse_document(corrupt_pdf, "pdf")


def test_parse_docx_extracts_paragraphs_and_tables(tmp_path: Path) -> None:
    docx_file = tmp_path / "runbook.docx"
    document = docx.Document()
    document.add_heading("On-Call Runbook", level=1)
    document.add_paragraph("Escalate database alerts to the primary on-call engineer.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Severity"
    table.cell(0, 1).text = "SLA"
    table.cell(1, 0).text = "SEV-1"
    table.cell(1, 1).text = "15 minutes"
    document.save(str(docx_file))

    parsed = parse_document(docx_file, "docx")
    assert parsed.page_count is None
    assert len(parsed.pages) == 1
    text = parsed.pages[0].text
    assert "On-Call Runbook" in text
    assert "Escalate database alerts" in text
    assert "SEV-1 | 15 minutes" in text

    corrupt_docx = tmp_path / "bad.docx"
    corrupt_docx.write_bytes(b"PK\x03\x04not-a-real-docx")
    with pytest.raises(DocumentParseError, match="Could not parse DOCX"):
        parse_document(corrupt_docx, "docx")


def test_chunk_document_preserves_offsets_overlap_and_page_numbers() -> None:
    page1_text = "\n\n".join(
        [
            "Paragraph one explains employee onboarding and laptop setup procedures.",
            "Paragraph two explains expense reimbursement limits for travel and meals.",
            "Paragraph three explains security training deadlines for new hires.",
        ]
    )
    page2_text = "Page two covers annual performance reviews and promotion cycles."
    parsed = ParsedDocument(
        pages=[
            ParsedPage(page_number=1, text=page1_text),
            ParsedPage(page_number=2, text=page2_text),
        ],
        page_count=2,
    )

    chunks = chunk_document(parsed, chunk_size_tokens=38, chunk_overlap_tokens=20)

    assert len(chunks) >= 3
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert chunks[0].page_number == 1
    assert chunks[-1].page_number == 2

    for chunk in chunks:
        page_text = page1_text if chunk.page_number == 1 else page2_text
        assert page_text[chunk.char_start : chunk.char_end] == chunk.content
        assert chunk.token_estimate == estimate_tokens(chunk.content)
        assert len(chunk.content) <= 38 * 4

    # Verify consecutive chunks on page 1 overlap on paragraph boundaries.
    assert "Paragraph two" in chunks[0].content
    assert "Paragraph two" in chunks[1].content


def test_chunk_document_word_snaps_overlap_between_large_paragraphs() -> None:
    para_a = "Alpha section ends with critical reimbursement approval rule here."
    para_b = "Beta section starts with laptop return instructions."
    text = f"{para_a}\n\n{para_b}"
    parsed = ParsedDocument(pages=[ParsedPage(page_number=1, text=text)], page_count=1)

    chunks = chunk_document(parsed, chunk_size_tokens=25, chunk_overlap_tokens=8)
    assert len(chunks) == 2
    assert chunks[0].content == para_a
    assert "rule here." in chunks[1].content
    assert para_b in chunks[1].content
    for chunk in chunks:
        assert text[chunk.char_start : chunk.char_end] == chunk.content


def test_chunk_document_handles_long_unbroken_token_and_validates_config() -> None:
    parsed = ParsedDocument(
        pages=[ParsedPage(page_number=None, text="X" * 250)],
        page_count=None,
    )
    chunks = chunk_document(parsed, chunk_size_tokens=20, chunk_overlap_tokens=5)
    assert len(chunks) >= 3
    assert all(len(c.content) <= 80 for c in chunks)

    with pytest.raises(ValueError, match="positive"):
        chunk_document(parsed, chunk_size_tokens=0, chunk_overlap_tokens=0)

    with pytest.raises(ValueError, match="chunk_overlap_tokens"):
        chunk_document(parsed, chunk_size_tokens=20, chunk_overlap_tokens=20)
