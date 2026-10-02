# ============================================================
# EVIDENCE - SQLITE STORE AND BM25 RETRIEVAL
# ============================================================
#
# Documents and their chunks live in one SQLite file. Chunks are
# indexed with FTS5 (Porter stemming, BM25 ranking), which needs no
# extra packages and scales to a full Wikipedia dump.
#
# Retrieval is lexical: it finds passages that share words with the
# query. It does not understand paraphrases. Every result says which
# method found it, so the UI never implies semantic matching that
# did not happen.

import math
import os
import re
import sqlite3
import time
from contextlib import contextmanager

from evidence.documents import chunk_document
from evidence.text import query_terms, simple_stem, tokenize


SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id        TEXT PRIMARY KEY,
    title         TEXT NOT NULL,
    origin        TEXT NOT NULL,
    source_label  TEXT NOT NULL,
    url           TEXT,
    license       TEXT,
    path          TEXT,
    content_hash  TEXT NOT NULL,
    chunk_count   INTEGER NOT NULL,
    added_at      REAL NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(
    doc_id UNINDEXED,
    position UNINDEXED,
    title,
    heading,
    text,
    tokenize = 'porter unicode61 remove_diacritics 2'
);
"""

# BM25 column weights, in column order: a match in the title or
# heading says more about relevance than one in the body text.
BM25_WEIGHTS = (0.0, 0.0, 3.0, 2.0, 1.0)

# A passage is returned only if it contains a clear majority of the
# query's content words (IDF-weighted). Without this, BM25 still ranks
# *something* first even for unrelated queries, and passages sharing
# only incidental words ("always faster") slip in.
MIN_TERM_COVERAGE = 0.6

CANDIDATES = 40

# Only the most distinctive words of a long query go into the full-text
# match; relevance is still scored on all of them. A 10-word claim ORs
# together common words ("money", "supply", "price") that match a large
# part of the Wikipedia index: 0.55 s per search instead of ~0.05 s.
MAX_MATCH_TERMS = 6


class EvidenceStore:

    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

        # Corpus statistics for term weighting. They only change when
        # documents are written, so they are cached between searches
        # (counting 460,000 chunks took 1.7 s per search).
        self._total_chunks = None
        self._df_cache = {}

        with self.connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        # One short-lived connection per operation: Flask serves
        # requests on several threads.
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        finally:
            db.close()

    # --------------------------------------------------------
    # WRITE
    # --------------------------------------------------------

    def add_document(self, document, db=None):
        """
        Inserts or replaces a document and its chunks.
        Returns False when an identical version is already stored.
        """

        if db is None:
            with self.connect() as db:
                return self.add_document(document, db)

        existing = db.execute(
            "SELECT content_hash FROM documents WHERE doc_id = ?",
            (document.doc_id,)
        ).fetchone()

        if existing and existing["content_hash"] == document.content_hash:
            return False

        self._invalidate()

        if existing:
            db.execute("DELETE FROM chunks WHERE doc_id = ?", (document.doc_id,))

        chunks = chunk_document(document)

        db.executemany(
            "INSERT INTO chunks (doc_id, position, title, heading, text) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (document.doc_id, c.position, document.title, c.heading, c.text)
                for c in chunks
            ]
        )

        db.execute(
            "INSERT OR REPLACE INTO documents VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                document.doc_id, document.title, document.origin,
                document.source_label, document.url, document.license,
                document.path, document.content_hash, len(chunks), time.time()
            )
        )

        return True

    def remove_missing(self, origin, keep_doc_ids, db):
        """Deletes documents of an origin whose files no longer exist."""

        rows = db.execute(
            "SELECT doc_id FROM documents WHERE origin = ?", (origin,)
        ).fetchall()

        removed = 0

        for row in rows:
            if row["doc_id"] not in keep_doc_ids:
                self._invalidate()
                db.execute("DELETE FROM chunks WHERE doc_id = ?", (row["doc_id"],))
                db.execute("DELETE FROM documents WHERE doc_id = ?", (row["doc_id"],))
                removed += 1

        return removed

    # --------------------------------------------------------
    # READ
    # --------------------------------------------------------

    def stats(self):

        with self.connect() as db:
            by_origin = db.execute(
                "SELECT origin, source_label, COUNT(*) AS documents, "
                "SUM(chunk_count) AS chunks FROM documents "
                "GROUP BY origin, source_label ORDER BY origin"
            ).fetchall()

        return {
            "documents": sum(r["documents"] for r in by_origin),
            "chunks": sum(r["chunks"] or 0 for r in by_origin),
            "sources": [dict(r) for r in by_origin]
        }

    def search(self, query, k=5, min_coverage=MIN_TERM_COVERAGE):
        """
        Returns up to k passages for the query, best first:

        {
          "chunk_id", "doc_id", "title", "heading", "text",
          "source_label", "origin", "url", "license",
          "bm25", "term_coverage", "matched_terms", "method": "bm25"
        }
        """

        terms = query_terms(query)

        if not terms:
            return []

        with self.connect() as db:

            weights = self._term_weights(db, terms)

            match_terms = sorted(terms, key=lambda t: weights[t], reverse=True)
            match_terms = match_terms[:MAX_MATCH_TERMS]

            # Each term is quoted so user text can never be read as
            # FTS5 query syntax.
            match = " OR ".join('"' + t.replace('"', "") + '"' for t in match_terms)

            # Rank inside FTS5 first and join only the top candidates:
            # joining every match before sorting took 1.8 s on the
            # Wikipedia index, this takes 0.2 s for the same rows.
            rows = db.execute(
                f"""
                SELECT c.chunk_id, c.doc_id, c.title, c.heading, c.text, c.bm25,
                       documents.source_label, documents.origin,
                       documents.url, documents.license
                FROM (
                    SELECT rowid AS chunk_id, doc_id, title, heading, text,
                           bm25(chunks, {", ".join(map(str, BM25_WEIGHTS))}) AS bm25
                    FROM chunks
                    WHERE chunks MATCH ?
                    ORDER BY bm25
                    LIMIT ?
                ) AS c
                JOIN documents ON documents.doc_id = c.doc_id
                ORDER BY c.bm25
                """,
                (match, CANDIDATES)
            ).fetchall()

        results = []

        for row in rows:
            searchable = f"{row['title']} {row['heading']} {row['text']}"
            stems = {simple_stem(t) for t in tokenize(searchable)}
            matched = [t for t in terms if simple_stem(t) in stems]

            # IDF-weighted share of the query found in the passage:
            # matching "tcp" and "udp" counts for more than matching
            # common words such as "always" or "faster".
            coverage = (
                sum(weights[t] for t in matched) / sum(weights.values())
            )

            if coverage < min_coverage:
                continue

            item = dict(row)
            # SQLite's bm25() is negative; flip it so larger is better.
            item["bm25"] = round(-item["bm25"], 4)
            item["term_coverage"] = round(coverage, 3)
            item["matched_terms"] = matched
            item["query_terms"] = terms
            item["method"] = "bm25"
            results.append(item)

        # Coverage first (does the passage talk about everything the
        # question asks?), then whether the article is the sense the
        # question means, then BM25 (how strongly?). "Inflation
        # (cosmology)" should not outrank "Inflation" for a question
        # that never mentions cosmology.
        query_stems = {simple_stem(t) for t in tokenize(query)}

        def fits_sense(item):
            qualifier = re.search(r"\(([^)]*)\)\s*$", item["title"] or "")
            if not qualifier:
                return True
            return bool({simple_stem(t) for t in tokenize(qualifier.group(1))} & query_stems)

        # Curated notes and the user's own documents are this
        # deployment's trusted references: on an equal match they rank
        # above encyclopedia passages (which otherwise crowded out the
        # curated note that answered "find the largest number in an
        # array" word for word).
        def trusted(item):
            return item.get("origin") in ("curated", "user")

        results.sort(
            key=lambda r: (r["term_coverage"], fits_sense(r), trusted(r), r["bm25"]),
            reverse=True
        )

        # At most two passages per document, so one long article
        # cannot crowd out every other source.
        per_doc = {}
        selected = []

        for item in results:
            if per_doc.get(item["doc_id"], 0) >= 2:
                continue
            per_doc[item["doc_id"]] = per_doc.get(item["doc_id"], 0) + 1
            selected.append(item)
            if len(selected) == k:
                break

        return selected

    def _invalidate(self):
        self._total_chunks = None
        self._df_cache = {}

    def _term_weights(self, db, terms):
        """Inverse document frequency of each term over all chunks."""

        if self._total_chunks is None:
            self._total_chunks = db.execute(
                "SELECT COALESCE(SUM(chunk_count), 0) FROM documents"
            ).fetchone()[0]

        total = self._total_chunks
        weights = {}

        for term in terms:
            df = self._df_cache.get(term)
            if df is None:
                df = db.execute(
                    "SELECT COUNT(*) FROM chunks WHERE chunks MATCH ?",
                    ('"' + term.replace('"', "") + '"',)
                ).fetchone()[0]
                self._df_cache[term] = df
            # A term found nowhere cannot tell passages apart, so it
            # weighs no more than a term found in a single chunk.
            df = max(df, 1)
            weights[term] = math.log((total + 1) / (df + 0.5)) + 1.0

        return weights
