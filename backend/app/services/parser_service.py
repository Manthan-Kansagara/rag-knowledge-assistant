import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import docx
from pypdf import PdfReader


class DocumentParseError(Exception):
    """Raised when a document cannot be parsed or yields no extractable text."""


@dataclass(frozen=True)
class ParsedPage:
    page_number: int | None
    text: str


@dataclass(frozen=True)
class ParsedDocument:
    pages: list[ParsedPage]
    page_count: int | None


_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


def clean_text(raw_text: str) -> str:
    """Normalize line endings, drop control characters, and collapse extra blank lines."""
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    cleaned = _CONTROL_CHARS_RE.sub("", normalized)
    lines = [line.rstrip() for line in cleaned.split("\n")]
    joined = "\n".join(lines)
    return _MULTI_NEWLINE_RE.sub("\n\n", joined).strip()


def _parse_text_file(file_path: Path) -> ParsedDocument:
    try:
        raw = file_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise DocumentParseError("Could not read text file as UTF-8.") from exc

    cleaned = clean_text(raw)
    if not cleaned:
        raise DocumentParseError("Document contains no readable text.")

    return ParsedDocument(
        pages=[ParsedPage(page_number=None, text=cleaned)],
        page_count=None,
    )


def _parse_pdf_file(file_path: Path) -> ParsedDocument:
    try:
        reader = PdfReader(str(file_path))
        total_pages = len(reader.pages)
        pages: list[ParsedPage] = []
        for idx, page in enumerate(reader.pages, start=1):
            text = clean_text(page.extract_text() or "")
            if text:
                pages.append(ParsedPage(page_number=idx, text=text))
    except Exception as exc:
        raise DocumentParseError("Could not parse PDF file.") from exc

    if not pages:
        raise DocumentParseError(
            "PDF contains no extractable text (it may be scanned or image-only)."
        )

    return ParsedDocument(pages=pages, page_count=total_pages)


def _parse_docx_file(file_path: Path) -> ParsedDocument:
    try:
        document = docx.Document(str(file_path))
        blocks: list[str] = []
        for paragraph in document.paragraphs:
            text = paragraph.text.strip()
            if text:
                blocks.append(text)
        for table in document.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    blocks.append(" | ".join(cells))
    except Exception as exc:
        raise DocumentParseError("Could not parse DOCX file.") from exc

    cleaned = clean_text("\n\n".join(blocks))
    if not cleaned:
        raise DocumentParseError("DOCX contains no readable text.")

    return ParsedDocument(
        pages=[ParsedPage(page_number=None, text=cleaned)],
        page_count=None,
    )


PARSERS: dict[str, Callable[[Path], ParsedDocument]] = {
    "txt": _parse_text_file,
    "md": _parse_text_file,
    "pdf": _parse_pdf_file,
    "docx": _parse_docx_file,
}


def parse_document(file_path: Path, file_type: str) -> ParsedDocument:
    """Extract cleaned text and page metadata from a supported document file."""
    parser = PARSERS.get(file_type.lower())
    if parser is None:
        raise DocumentParseError(f"Unsupported document type: {file_type}")
    return parser(file_path)
