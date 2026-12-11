"""Turn source PDFs into the smallest useful piece of text for a topic.

This is where most of the saving comes from. Sending a whole PDF to the model costs tokens
on every request. Instead, text is extracted locally for free and cached by file hash, and
only the pages about the selected topic go into the prompt. A scanned PDF is transcribed
once by the model and never paid for again.
"""

import json
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import pymupdf

from backend.question_banks_cbse.pdf_sections import extract_topic_sections
from backend.question_banks_cbse.scope import is_overall_topic

logger = logging.getLogger(__name__)

CACHE_DIR = Path(__file__).resolve().parent / "cache" / "text"
# Below this many characters a page is treated as scanned or image-only.
IMAGE_PAGE_MAX_CHARS = 80
_STOP_TERMS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "lesson",
        "chapter",
        "introduction",
        "conclusion",
        "section",
        "topic",
        "unit",
        "into",
        "onto",
        "this",
        "that",
        "what",
        "which",
        "where",
        "when",
        "why",
        "how",
        "are",
        "its",
        "their",
    }
)


class SourceTextError(RuntimeError):
    """Raised when a stored PDF cannot be opened or read."""


@dataclass(frozen=True)
class SourceDocument:
    # The database's source_id, or the file hash for a PDF not yet saved as a source.
    source_id: int | str
    file_name: str
    sha256: str
    path: Path


@dataclass
class SourcePages:
    pages: list[str]
    image_pages: list[int]

    @property
    def page_count(self) -> int:
        return len(self.pages)


@dataclass
class TopicContext:
    text: str = ""
    scope: str = "none"
    chars: int = 0
    pages: list[str] = field(default_factory=list)
    source_ids: list[int | str] = field(default_factory=list)
    coverage_units: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # (source_id, page index from 0) of every page used, so figures on them can be found.
    page_refs: list[tuple[int | str, int]] = field(default_factory=list)


def _cache_path(sha256: str) -> Path:
    return CACHE_DIR / f"{sha256}.json"


def _strip_running_text(pages: list[str]) -> list[str]:
    """Remove page numbers and running headers and footers; they only waste tokens."""
    counts: Counter[str] = Counter()
    for page in pages:
        counts.update({line.strip() for line in page.splitlines() if line.strip()})
    repeated = {
        line
        for line, count in counts.items()
        if len(pages) >= 4 and count > len(pages) * 0.5 and len(line) < 90
    }
    cleaned = []
    for page in pages:
        lines = [
            line.strip()
            for line in page.splitlines()
            if line.strip()
            and line.strip() not in repeated
            and not re.fullmatch(r"[\divxlc.\-– ]{1,8}", line.strip().casefold())
        ]
        cleaned.append(re.sub(r"[ \t]+", " ", "\n".join(lines)).strip())
    return _strip_edge_repeats(cleaned)


EDGE_LINES = 3
EDGE_REPEAT_SHARE = 0.3


def _strip_edge_repeats(pages: list[str]) -> list[str]:
    """Remove lines repeated at the top or bottom of many pages.

    Books often alternate running headers, "COORDINATE GEOMETRY" on odd pages and
    "MATHEMATICS" on even ones, so each appears on only half the pages and escapes a rule that
    needs a majority. Left in, the chapter's own name looked like topic text on every odd page.
    Only lines at a page's edges are counted, so a repeated body line such as "Solution :" stays.
    """
    if len(pages) < 4:
        return pages
    counts: Counter[str] = Counter()
    for page in pages:
        lines = [line.strip() for line in page.splitlines() if line.strip()]
        counts.update(set(lines[:EDGE_LINES] + lines[-EDGE_LINES:]))
    repeated = {
        line
        for line, count in counts.items()
        if count >= 3 and count >= len(pages) * EDGE_REPEAT_SHARE and len(line) < 60
    }
    if not repeated:
        return pages
    cleaned = []
    for page in pages:
        lines = [line for line in page.splitlines() if line.strip()]
        edges = set(range(EDGE_LINES)) | set(range(len(lines) - EDGE_LINES, len(lines)))
        kept = [
            line
            for position, line in enumerate(lines)
            if not (position in edges and line.strip() in repeated)
        ]
        cleaned.append("\n".join(kept).strip())
    return cleaned


def read_pdf_pages(document: SourceDocument) -> SourcePages:
    """Read a PDF's text with no model call, using the cached copy when there is one."""
    cache_path = _cache_path(document.sha256)
    if cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            return SourcePages(
                pages=_strip_edge_repeats(cached["pages"]), image_pages=cached["image_pages"]
            )
        except (ValueError, KeyError, OSError):
            logger.warning("Ignoring an unreadable text cache for %s", document.file_name)

    try:
        with pymupdf.open(document.path) as pdf:
            raw_pages = [page.get_text() for page in pdf]
    except Exception as exc:  # PyMuPDF raises several unrelated error types.
        raise SourceTextError(f"{document.file_name} could not be read as a PDF.") from exc

    pages = _strip_running_text(raw_pages)
    image_pages = [index for index, text in enumerate(pages) if len(text) < IMAGE_PAGE_MAX_CHARS]
    result = SourcePages(pages=pages, image_pages=image_pages)
    save_pages(document.sha256, result)
    return result


def save_pages(sha256: str, source_pages: SourcePages) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _cache_path(sha256).write_text(
        json.dumps(
            {"pages": source_pages.pages, "image_pages": source_pages.image_pages},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def remove_cached_pages(sha256: str) -> None:
    _cache_path(sha256).unlink(missing_ok=True)
    _topic_sections_cached.cache_clear()


def _topic_terms(value: str) -> list[str]:
    return [
        term for term in re.findall(r"[a-zA-Z]{3,}", value.casefold()) if term not in _STOP_TERMS
    ]


_SUFFIXES = ("ities", "ity", "ations", "ation", "ness", "ing", "ed", "es", "s")


def _stem(term: str) -> str:
    """ "collinearity" and "collinear" share "collinear"; "figures" and "figure" share "figure"."""
    for suffix in _SUFFIXES:
        if term.endswith(suffix) and len(term) - len(suffix) >= 5:
            return term[: -len(suffix)]
    return term


# Words a topic name uses for things a book names individually. "Identification of
# Geometrical Figures" is taught through triangles, squares and parallelograms, and the
# chapter never says "figures" at all.
_TERM_ALTERNATIVES = {
    "figur": (
        "triangle", "square", "rectangle", "rhombus", "parallelogram", "quadrilateral",
        "polygon", "vertices", "vertex",
    ),
    "shape": (
        "triangle", "square", "rectangle", "rhombus", "parallelogram", "quadrilateral",
        "polygon", "circle",
    ),
}  # fmt: skip


def _term_pattern(term: str) -> str:
    stem = _stem(term)
    words = (stem, *_TERM_ALTERNATIVES.get(stem, ()))
    return rf"\b(?:{'|'.join(re.escape(word) for word in words)})\w*"


def _searchable(text: str) -> str:
    # "mid-point" and "midpoint", "y-axis" and "yaxis" are the same word to a reader.
    return re.sub(r"(?<=\w)-(?=\w)", "", text.casefold())


def _score_page(text: str, topic_terms: list[str], chapter_terms: list[str]) -> int:
    lowered = _searchable(text)
    score = 0
    for term in topic_terms:
        occurrences = len(re.findall(_term_pattern(term), lowered))
        if occurrences:
            score += 10 + min(occurrences, 5)
    for size in range(min(4, len(topic_terms)), 1, -1):
        for start in range(len(topic_terms) - size + 1):
            if " ".join(topic_terms[start : start + size]) in lowered:
                score += 25
    if score:
        score += sum(2 for term in chapter_terms if term in lowered)
    return score


@lru_cache(maxsize=128)
def _topic_sections_cached(path: str, sha256: str, topic_name: str) -> tuple[tuple[int, str], ...]:
    # sha256 is in the cache key so that a replaced file can never return a stale result.
    del sha256
    page_text, _ = extract_topic_sections(path, topic_name)
    return tuple(sorted(page_text.items()))


def _best_keyword_pages(
    source_pages: SourcePages,
    chapter_name: str,
    topic_name: str,
    char_budget: int,
) -> list[tuple[int, str]]:
    """Take the most relevant pages until the budget is full, then return them in page order.

    Ranking matters because a common word can appear on every page of a chapter. Spreading
    the budget across all of those pages would dilute the part that is really about the topic.
    """
    chapter_terms = _topic_terms(chapter_name)
    # The chapter's own name is on most of its pages, so it says nothing about a topic.
    # "Basics of Coordinate Geometry" is then searched for "basics" alone.
    topic_terms = [
        term for term in _topic_terms(_searchable(topic_name)) if term not in chapter_terms
    ] or _topic_terms(_searchable(topic_name))
    scored = sorted(
        (
            (_score_page(text, topic_terms, chapter_terms), index)
            for index, text in enumerate(source_pages.pages)
        ),
        key=lambda item: (-item[0], item[1]),
    )
    best = scored[0][0] if scored else 0
    chosen: list[int] = []
    used = 0
    for score, index in scored:
        if not best or score < best * 0.4 or (chosen and used >= char_budget):
            break
        chosen.append(index)
        used += len(source_pages.pages[index])
    return [(index, source_pages.pages[index]) for index in sorted(chosen)]


def _pages_for_topic(
    document: SourceDocument,
    source_pages: SourcePages,
    chapter_name: str,
    topic_name: str,
    char_budget: int,
) -> tuple[str, list[tuple[int, str]]]:
    """Find a topic in one PDF: by its printed heading, then by keywords, then a sample."""
    try:
        sections = _topic_sections_cached(str(document.path), document.sha256, topic_name)
    except Exception:  # A heading scan that fails should not stop the keyword search.
        logger.warning("Heading scan failed for %s", document.file_name, exc_info=True)
        sections = ()
    # A heading with almost nothing under it is a false match, such as a contents-page entry.
    if sum(len(text) for _, text in sections) >= 300:
        return "topic_section", list(sections)

    keyword_pages = _best_keyword_pages(source_pages, chapter_name, topic_name, char_budget)
    if keyword_pages:
        return "keyword_pages", keyword_pages
    return "chapter_sample", [
        (index, text) for index, text in enumerate(source_pages.pages) if text
    ]


def _fit_to_budget(pages: list[tuple[int, str]], char_budget: int) -> list[tuple[int, str]]:
    """Trim to the budget while keeping every page represented, not only the first few."""
    total = sum(len(text) for _, text in pages)
    if total <= char_budget:
        return pages
    fitted = []
    for index, text in pages:
        allowance = max(200, int(len(text) / total * char_budget))
        if len(text) > allowance:
            cut = text.rfind(". ", 0, allowance)
            text = text[: cut + 1] if cut > allowance // 2 else text[:allowance]
        fitted.append((index, text))
    return fitted


_SCOPE_RANK = {"topic_section": 0, "keyword_pages": 1, "chapter_sample": 2}


def _build_overall_context(
    documents: list[SourceDocument],
    pages_by_document: dict[int | str, SourcePages],
    char_budget: int,
) -> TopicContext:
    """Represent every readable page across all chapter PDFs within the model budget."""
    readable: list[tuple[SourceDocument, list[tuple[int, str]]]] = []
    for document in documents:
        pages = [
            (index, text)
            for index, text in enumerate(pages_by_document[document.source_id].pages)
            if text
        ]
        if pages:
            readable.append((document, pages))
    if not readable:
        return TopicContext(warnings=["No readable text was found in this chapter's source PDFs."])

    total_chars = sum(len(text) for _, pages in readable for _, text in pages)
    blocks: list[str] = []
    page_labels: list[str] = []
    coverage_units: list[str] = []
    # Every page of every PDF, readable or not: a page that is all figure has little text.
    page_refs = [
        (document.source_id, index)
        for document in documents
        for index in range(pages_by_document[document.source_id].page_count)
    ]
    for document, pages in readable:
        document_chars = sum(len(text) for _, text in pages)
        document_budget = max(1, int(char_budget * document_chars / total_chars))
        fitted = _fit_to_budget(pages, document_budget)
        blocks.extend(f"[{document.file_name} p.{index + 1}]\n{text}" for index, text in fitted)
        page_labels.append(_page_label(document.file_name, [index for index, _ in fitted]))
        coverage_units.extend(f"{document.file_name} p.{index + 1}" for index, _ in fitted)

    text = "\n\n".join(blocks)
    warnings = []
    if total_chars > char_budget:
        warnings.append(
            "The chapter is larger than the model context limit, so every readable page is "
            "represented by a proportional excerpt."
        )
    return TopicContext(
        text=text,
        scope="whole_pdf",
        chars=len(text),
        pages=page_labels,
        source_ids=[document.source_id for document, _ in readable],
        coverage_units=coverage_units,
        warnings=warnings,
        page_refs=page_refs,
    )


def build_topic_context(
    documents: list[SourceDocument],
    pages_by_document: dict[int | str, SourcePages],
    chapter_name: str,
    topic_name: str,
    char_budget: int,
) -> TopicContext:
    """Collect the text about a topic from a chapter's sources, within a character budget."""
    if is_overall_topic(topic_name):
        return _build_overall_context(documents, pages_by_document, char_budget)

    located = []
    for document in documents:
        scope, pages = _pages_for_topic(
            document, pages_by_document[document.source_id], chapter_name, topic_name, char_budget
        )
        if pages:
            located.append((document, scope, pages))
    if not located:
        return TopicContext(warnings=["No readable text was found in this chapter's source PDFs."])

    # A heading match in one PDF beats a loose keyword match in another.
    best_scope = min((scope for _, scope, _ in located), key=_SCOPE_RANK.__getitem__)
    chosen = [item for item in located if item[1] == best_scope]
    share = sum(len(text) for _, _, pages in chosen for _, text in pages) or 1

    blocks: list[str] = []
    page_labels: list[str] = []
    page_refs: list[tuple[int | str, int]] = []
    for document, _, pages in chosen:
        doc_chars = sum(len(text) for _, text in pages)
        fitted = _fit_to_budget(pages, max(500, int(char_budget * doc_chars / share)))
        for index, text in fitted:
            blocks.append(f"[p.{index + 1}]\n{text}")
            page_refs.append((document.source_id, index))
        page_labels.append(_page_label(document.file_name, [index for index, _ in fitted]))

    text = "\n\n".join(blocks)
    warnings = []
    if best_scope == "chapter_sample":
        warnings.append(
            f'"{topic_name}" was not found in the source PDF, so questions would be based on a '
            "sample of the whole file. Check that this PDF covers the topic."
        )
    return TopicContext(
        text=text,
        scope=best_scope,
        chars=len(text),
        pages=page_labels,
        source_ids=[document.source_id for document, _, _ in chosen],
        warnings=warnings,
        page_refs=page_refs,
    )


def _page_label(file_name: str, indexes: list[int]) -> str:
    numbers = sorted(index + 1 for index in indexes)
    if not numbers:
        return file_name
    ranges: list[str] = []
    start = previous = numbers[0]
    for number in numbers[1:] + [None]:
        if number is not None and number == previous + 1:
            previous = number
            continue
        ranges.append(str(start) if start == previous else f"{start}-{previous}")
        if number is not None:
            start = previous = number
    return f"{file_name} (p. {', '.join(ranges)})"
