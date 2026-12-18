# ============================================================
# EVIDENCE - DOCUMENTS AND CHUNKING
# ============================================================
#
# A Document is one source text (a curated note, an uploaded file,
# a Wikipedia article). It is split into Chunks of a few paragraphs,
# which are the unit of retrieval and, later, of claim verification.

import hashlib
import os
import re
from dataclasses import dataclass, field


# Chunks are built from whole paragraphs up to this size, so a
# retrieved passage is short enough to show and to compare with a
# single claim, but long enough to keep its context.
TARGET_CHUNK_WORDS = 180
MAX_CHUNK_WORDS = 260

SUPPORTED_EXTENSIONS = (".md", ".markdown", ".txt")


@dataclass
class Document:
    title: str
    text: str
    origin: str                 # "curated" | "user" | "wikipedia" | ...
    source_label: str           # shown to the user, e.g. "Nexora curated notes"
    path: str = ""
    url: str = ""
    license: str = ""
    metadata: dict = field(default_factory=dict)

    @property
    def doc_id(self):
        key = f"{self.origin}:{self.path or self.title}"
        return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]

    @property
    def content_hash(self):
        return hashlib.sha1(self.text.encode("utf-8")).hexdigest()


@dataclass
class Chunk:
    position: int
    heading: str
    text: str

    @property
    def word_count(self):
        return len(self.text.split())


# ------------------------------------------------------------
# LOADING
# ------------------------------------------------------------

def parse_front_matter(raw):
    """
    Splits optional front matter of simple "key: value" lines:

        ---
        title: Recursion
        source: Nexora curated notes
        ---
    """

    match = re.match(r"^---\s*\n(.*?)\n---\s*\n", raw, re.DOTALL)

    if not match:
        return {}, raw

    meta = {}

    for line in match.group(1).splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip().lower()] = value.strip()

    return meta, raw[match.end():]


def title_from_text(text, fallback):
    heading = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
    return heading.group(1).strip() if heading else fallback


def load_document(path, origin, default_source_label):

    with open(path, encoding="utf-8", errors="replace") as handle:
        raw = handle.read()

    meta, body = parse_front_matter(raw)

    fallback_title = os.path.splitext(os.path.basename(path))[0]
    fallback_title = fallback_title.replace("-", " ").replace("_", " ").title()

    return Document(
        title=meta.get("title") or title_from_text(body, fallback_title),
        text=body.strip(),
        origin=origin,
        source_label=meta.get("source") or default_source_label,
        path=path,
        url=meta.get("url", ""),
        license=meta.get("license", ""),
        metadata=meta
    )


# ------------------------------------------------------------
# CHUNKING
# ------------------------------------------------------------

def _split_sentences(paragraph):
    return [
        s.strip()
        for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", paragraph)
        if s.strip()
    ]


def _paragraphs_with_headings(text, title):
    """Yields (heading_path, paragraph) pairs from Markdown-ish text."""

    headings = {}
    paragraph = []

    def heading_path():
        parts = [title] + [headings[level] for level in sorted(headings)]
        # Drop a top-level heading that just repeats the title.
        return " > ".join(dict.fromkeys(p for p in parts if p))

    def flush():
        if paragraph:
            joined = " ".join(paragraph).strip()
            paragraph.clear()
            if joined:
                return heading_path(), joined
        return None

    for line in text.splitlines():

        stripped = line.strip()
        heading = re.match(r"^(#{1,6})\s+(.+)$", stripped)

        if heading:
            item = flush()
            if item:
                yield item

            level = len(heading.group(1))
            headings = {k: v for k, v in headings.items() if k < level}
            headings[level] = heading.group(2).strip()
            continue

        if not stripped:
            item = flush()
            if item:
                yield item
            continue

        # Keep list items and table rows as separate lines of the
        # same paragraph so their boundaries survive.
        if re.match(r"^([-*+]|\d+\.)\s+|^\|", stripped) and paragraph:
            item = flush()
            if item:
                yield item

        paragraph.append(stripped)

    item = flush()
    if item:
        yield item


def chunk_document(document):
    """
    Groups consecutive paragraphs under the same heading into chunks
    of about TARGET_CHUNK_WORDS. A paragraph longer than
    MAX_CHUNK_WORDS is split at sentence boundaries.
    """

    chunks = []
    current_heading = None
    buffer = []
    buffer_words = 0

    def emit():
        nonlocal buffer, buffer_words
        if buffer:
            chunks.append(Chunk(
                position=len(chunks),
                heading=current_heading or document.title,
                text="\n".join(buffer)
            ))
        buffer = []
        buffer_words = 0

    for heading, paragraph in _paragraphs_with_headings(document.text, document.title):

        if heading != current_heading:
            emit()
            current_heading = heading

        pieces = [paragraph]

        if len(paragraph.split()) > MAX_CHUNK_WORDS:
            pieces = []
            piece = []
            for sentence in _split_sentences(paragraph):
                piece.append(sentence)
                if len(" ".join(piece).split()) >= TARGET_CHUNK_WORDS:
                    pieces.append(" ".join(piece))
                    piece = []
            if piece:
                pieces.append(" ".join(piece))

        for piece in pieces:
            words = len(piece.split())
            if buffer and buffer_words + words > MAX_CHUNK_WORDS:
                emit()
            buffer.append(piece)
            buffer_words += words
            if buffer_words >= TARGET_CHUNK_WORDS:
                emit()

    emit()

    return chunks
