from dataclasses import dataclass

from app.services.parser_service import ParsedDocument

# Average English token length (~4 characters) used for consistent, dependency-free sizing.
CHARS_PER_TOKEN = 4
_SEPARATORS: tuple[str, ...] = ("\n\n", "\n", ". ", "? ", "! ", " ")
_PUNCTUATION_SEPARATORS = frozenset({". ", "? ", "! "})


@dataclass(frozen=True)
class TextChunk:
    chunk_index: int
    content: str
    page_number: int | None
    char_start: int
    char_end: int
    token_estimate: int


def estimate_tokens(text: str) -> int:
    """Estimate token count cleanly using a deterministic character ratio."""
    stripped = text.strip()
    if not stripped:
        return 0
    return max(1, (len(stripped) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN)


def _trim_span(text: str, start: int, end: int) -> tuple[int, int] | None:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    if start >= end:
        return None
    return (start, end)


def _split_into_spans(
    text: str,
    start: int,
    end: int,
    max_chars: int,
    sep_index: int = 0,
) -> list[tuple[int, int]]:
    trimmed = _trim_span(text, start, end)
    if trimmed is None:
        return []
    span_start, span_end = trimmed

    if span_end - span_start <= max_chars:
        return [(span_start, span_end)]

    if sep_index >= len(_SEPARATORS):
        return [
            (pos, min(pos + max_chars, span_end)) for pos in range(span_start, span_end, max_chars)
        ]

    sep = _SEPARATORS[sep_index]
    keep_punct = 1 if sep in _PUNCTUATION_SEPARATORS else 0
    parts: list[tuple[int, int]] = []
    cursor = span_start

    while cursor < span_end:
        found = text.find(sep, cursor, span_end)
        if found == -1:
            parts.extend(_split_into_spans(text, cursor, span_end, max_chars, sep_index + 1))
            break

        piece_end = found + keep_punct
        parts.extend(_split_into_spans(text, cursor, piece_end, max_chars, sep_index + 1))
        cursor = found + len(sep)

    return parts


def _snap_to_word_start(text: str, pos: int, limit: int) -> int:
    """Advance pos to the start of the next word so overlap never cuts mid-word."""
    while pos < limit and not text[pos - 1].isspace():
        pos += 1
    while pos < limit and text[pos].isspace():
        pos += 1
    return pos


def _merge_spans_with_overlap(
    text: str,
    spans: list[tuple[int, int]],
    max_chars: int,
    overlap_chars: int,
) -> list[tuple[int, int]]:
    if not spans:
        return []

    chunks: list[tuple[int, int]] = []
    start_idx = 0
    prefix_start: int | None = None

    while start_idx < len(spans):
        chunk_start = prefix_start if prefix_start is not None else spans[start_idx][0]
        prefix_start = None
        end_idx = start_idx + 1

        while end_idx < len(spans) and spans[end_idx][1] - chunk_start <= max_chars:
            end_idx += 1

        chunk_end = spans[end_idx - 1][1]
        chunks.append((chunk_start, chunk_end))

        if end_idx >= len(spans):
            break

        # Walk back whole spans within overlap_chars while strictly advancing past start_idx.
        next_start = end_idx
        while (
            overlap_chars > 0
            and next_start - 1 > start_idx
            and chunk_end - spans[next_start - 1][0] <= overlap_chars
        ):
            next_start -= 1

        if next_start == end_idx and overlap_chars > 0:
            candidate = _snap_to_word_start(
                text,
                max(chunk_start + 1, chunk_end - overlap_chars),
                chunk_end,
            )
            if candidate < chunk_end and spans[end_idx][1] - candidate <= max_chars:
                prefix_start = candidate

        start_idx = next_start

    return chunks


def chunk_document(
    parsed: ParsedDocument,
    *,
    chunk_size_tokens: int = 600,
    chunk_overlap_tokens: int = 80,
) -> list[TextChunk]:
    """Split a parsed document into overlapping chunks with exact offsets and page numbers."""
    if chunk_size_tokens <= 0:
        raise ValueError("chunk_size_tokens must be positive.")
    if chunk_overlap_tokens < 0 or chunk_overlap_tokens >= chunk_size_tokens:
        raise ValueError("chunk_overlap_tokens must be >= 0 and < chunk_size_tokens.")

    max_chars = chunk_size_tokens * CHARS_PER_TOKEN
    overlap_chars = chunk_overlap_tokens * CHARS_PER_TOKEN

    result: list[TextChunk] = []
    chunk_index = 0

    for page in parsed.pages:
        spans = _split_into_spans(page.text, 0, len(page.text), max_chars)
        merged = _merge_spans_with_overlap(page.text, spans, max_chars, overlap_chars)
        for char_start, char_end in merged:
            content = page.text[char_start:char_end].strip()
            if not content:
                continue
            result.append(
                TextChunk(
                    chunk_index=chunk_index,
                    content=content,
                    page_number=page.page_number,
                    char_start=char_start,
                    char_end=char_end,
                    token_estimate=estimate_tokens(content),
                )
            )
            chunk_index += 1

    return result
