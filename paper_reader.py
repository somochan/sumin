"""Read the identifying details (DOI and title) out of an uploaded research paper PDF.

Only the first pages are read: that is where a paper prints its title and DOI.
The paper's content is not analysed or stored.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass

from pypdf import PdfReader
from pypdf.errors import PdfReadError

PAGES_TO_READ = 2

DOI_PATTERN = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>\[\]{}|\\^`]+)", re.IGNORECASE)
ARXIV_PATTERN = re.compile(r"\barXiv:\s*(\d{4}\.\d{4,5})(?:v\d+)?", re.IGNORECASE)
OPENALEX_ID_PATTERN = re.compile(r"(?:openalex\.org/)?\b(W\d{4,})\b", re.IGNORECASE)

# Titles that PDF tools write into the metadata instead of the real title.
JUNK_TITLE = re.compile(
    r"^(untitled|title|document\d*|microsoft word|slide \d+|\d+)$|\.(pdf|docx?|tex|dvi)$|^microsoft word - ",
    re.IGNORECASE,
)


class PaperReadError(ValueError):
    """The file is not a readable PDF."""


@dataclass
class PaperDetails:
    doi: str | None
    title: str | None


def clean_doi(raw: str) -> str:
    """Normalise a DOI: drop URL prefixes and trailing punctuation picked up from the text."""
    doi = raw.strip()
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", doi, flags=re.IGNORECASE)
    doi = doi.rstrip(".,;:)]}>'\"")
    # A ")" that is part of the DOI is kept only when it is balanced.
    while doi.count(")") > doi.count("(") and doi.endswith(")"):
        doi = doi[:-1]
    return doi.lower()


def find_doi(text: str) -> str | None:
    """Return the first DOI in the text, or an arXiv DOI if only an arXiv id is printed."""
    # PDF text often breaks a DOI after "doi.org/" or "doi:"; join those breaks first.
    text = re.sub(r"(doi\.org/|doi:)\s+", r"\1", text, flags=re.IGNORECASE)
    if match := DOI_PATTERN.search(text):
        return clean_doi(match.group(1))
    if match := ARXIV_PATTERN.search(text):
        return f"10.48550/arxiv.{match.group(1)}"
    return None


def find_openalex_id(text: str) -> str | None:
    match = OPENALEX_ID_PATTERN.search(text.strip())
    return match.group(1).upper() if match else None


def _plausible_title(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    title = " ".join(value.split())
    if len(title) < 8 or len(title) > 300 or JUNK_TITLE.search(title):
        return None
    if len(title.split()) < 2:
        return None
    return title


def _title_from_layout(page) -> str | None:
    """Guess the title as the largest text on the first page."""
    pieces: list[tuple[float, str]] = []

    def visit(text, cm, tm, font_dict, font_size):  # noqa: ANN001 - pypdf callback signature
        text = text.strip()
        if not text or not font_size:
            return
        # Skip rotated text such as the arXiv identifier printed up the page margin.
        if abs(tm[1]) > 0.01 or abs(tm[2]) > 0.01 or abs(cm[1]) > 0.01 or abs(cm[2]) > 0.01:
            return
        if ARXIV_PATTERN.search(text):
            return
        scale = abs(tm[3] * cm[3]) or abs(tm[0] * cm[0]) or 1
        pieces.append((round(font_size * scale, 1), text))

    try:
        page.extract_text(visitor_text=visit)
    except Exception:  # pypdf can fail on unusual fonts; fall back to plain text
        return None
    words = [p for p in pieces if any(ch.isalpha() for ch in p[1])]
    if not words:
        return None
    largest = max(size for size, _ in words)
    title = " ".join(text for size, text in words if size >= largest - 0.5)
    return _plausible_title(title)


def _title_from_text(text: str) -> str | None:
    """Fall back to the first line that reads like a sentence-length title."""
    for line in text.splitlines()[:15]:
        line = " ".join(line.split())
        if 4 <= len(line.split()) <= 30 and not DOI_PATTERN.search(line) and "@" not in line:
            if title := _plausible_title(line):
                return title
    return None


def read_paper(data: bytes) -> PaperDetails:
    """Extract the DOI and title from the first pages of a PDF file."""
    if not data.startswith(b"%PDF"):
        raise PaperReadError("The file is not a PDF.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            reader.decrypt("")
        pages = reader.pages[:PAGES_TO_READ]
        text = "\n".join(page.extract_text() or "" for page in pages)
        metadata = reader.metadata or {}
    except (PdfReadError, ValueError, KeyError, TypeError, OSError) as exc:
        raise PaperReadError(f"The PDF could not be read: {exc}") from exc

    doi = None
    for key in ("/doi", "/DOI", "/prism:doi"):
        if isinstance(metadata.get(key), str) and (doi := find_doi(metadata[key])):
            break
    doi = doi or find_doi(text)

    title = _plausible_title(metadata.get("/Title"))
    if not title and pages:
        title = _title_from_layout(pages[0]) or _title_from_text(text)
    return PaperDetails(doi=doi, title=title)
