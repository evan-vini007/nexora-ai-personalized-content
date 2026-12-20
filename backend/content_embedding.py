# ============================================================
# NEXORA - CONTENT EMBEDDING LAYER (PS4)
# ============================================================
#
# A vector per catalog resource (store.content()), local, deterministic
# and numpy-only: no model download, no embedding service.
#
#   text      TF-IDF over the resource's title (twice), its topic's name,
#             aliases, subject and outcome, its subtopic and its own
#             learning outcome; tokens from content_index (stemmed words
#             plus word pairs, so "binary search" stays a unit);
#             sublinear tf, smoothed idf, rows L2-normalised
#   LSA       truncated SVD of that small matrix (numpy.linalg.svd):
#             TEXT_DIMS = min(64, items - 1, rank) components. The catalog
#             is small (about 120 resources, a few thousand terms), so
#             the exact SVD costs milliseconds; 64 dimensions keep most
#             of the variance of the real catalog (info()
#             ["explained_variance"]) while merging terms that occur
#             together (a "loop" exercise near a "for loop" article),
#             and items - 1 is the most a matrix of n rows can hold
#   metadata  difficulty as an angle ([cos, sin] of difficulty * pi/2:
#             similarity falls with the difference, whatever the level),
#             format one-hot, duration bucket one-hot
#
# vector = L2-normalise([text_unit * W_TEXT, difficulty * W_DIFFICULTY,
#                        format * W_FORMAT, duration * W_DURATION])
# With the weights below the text block holds 1 / 1.235 = 81% of the
# squared norm: two resources are near because of what they teach, and
# among similar texts the same level, format and length come closer.
#
# text_vector(text) projects free text into the same space (the text
# block only), so a query ranks resources by their text similarity.
#
# The vectors are cached in memory under a hash of the catalog; ensure()
# rebuilds only when the content or topics change (a reload of the same
# catalog keeps the cache).

import hashlib
import json
import math
import sys
import threading
import time
from collections import Counter

import numpy as np

import learner_store as store

MAX_TEXT_DIMS = 64
W_TEXT = 1.0
W_DIFFICULTY = 0.35
W_FORMAT = 0.3
W_DURATION = 0.15
DURATION_BUCKETS = (10, 20, 45)          # <=10, <=20, <=45, longer, unknown

_lock = threading.RLock()
_state = {"key": None, "items_ref": None, "topics_ref": None, "ids": [], "index": {}, "topics": {},
          "matrix": None, "basis": None, "idf": None, "vocab": {}, "info": None}


def _tokens(text):
    import content_index          # content_index uses this module for matching
    return content_index._tokens(text)


def _document(item, topic):
    topic = topic or {}
    parts = [item.get("title") or ""] * 2 + [topic.get("name") or ""] + list(topic.get("aliases") or []) + [
        topic.get("subject") or "", topic.get("outcome") or "", item.get("subtopic") or "",
        item.get("learning_outcome") or ""]
    return " ".join(str(p) for p in parts)


def _catalog_key(items, topics):
    payload = [[c.get(k) for k in ("content_id", "title", "topic_id", "subtopic", "difficulty", "format",
                                   "duration_min", "learning_outcome")] for c in items]
    used = sorted({c["topic_id"] for c in items})
    payload.append([[t, (topics.get(t) or {}).get("name"), (topics.get(t) or {}).get("aliases"),
                     (topics.get(t) or {}).get("subject"), (topics.get(t) or {}).get("outcome")] for t in used])
    return hashlib.sha1(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def _tfidf_rows(counts, vocab, idf):
    matrix = np.zeros((len(counts), len(vocab)), dtype=np.float64)
    for row, terms in enumerate(counts):
        for term, c in terms.items():
            col = vocab.get(term)
            if col is not None:
                matrix[row, col] = (1 + math.log(c)) * idf[col]
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms > 0, norms, 1)


def _bucket(minutes):
    if not minutes:
        return len(DURATION_BUCKETS) + 1      # the "unknown" slot (last)
    for i, top in enumerate(DURATION_BUCKETS):
        if minutes <= top:
            return i
    return len(DURATION_BUCKETS)


def _unit_rows(matrix):
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms > 0, norms, 1)


def _build(items, topics, key):
    started = time.perf_counter()
    ids = [c["content_id"] for c in items]
    counts = [Counter(_tokens(_document(c, topics.get(c["topic_id"])))) for c in items]
    df = Counter(term for terms in counts for term in terms)
    vocab = {term: i for i, term in enumerate(sorted(df))}
    n = len(items)
    idf = np.array([math.log((1 + n) / (1 + df[t])) + 1 for t in sorted(df)], dtype=np.float64)
    tfidf = _tfidf_rows(counts, vocab, idf)

    if n and len(vocab):
        _, s, vt = np.linalg.svd(tfidf, full_matrices=False)
        rank = int(np.sum(s > 1e-10 * s[0])) if s.size and s[0] > 0 else 0
        dims = max(1, min(MAX_TEXT_DIMS, n - 1, rank))
        vt = vt[:dims]
        # a fixed sign per component (the largest loading positive): same input, same vectors
        signs = np.sign(vt[np.arange(dims), np.abs(vt).argmax(axis=1)])
        vt = vt * np.where(signs == 0, 1, signs)[:, None]
        basis = vt.T.astype(np.float32)                         # terms x dims
        text = _unit_rows(tfidf @ vt.T)
        explained = float(np.sum(s[:dims] ** 2) / np.sum(s ** 2)) if np.sum(s ** 2) > 0 else 0.0
    else:
        dims, basis, text, explained = 0, np.zeros((len(vocab), 0), np.float32), np.zeros((n, 0)), 0.0

    formats = sorted({c.get("format") or "unknown" for c in items})
    fmt_index = {f: i for i, f in enumerate(formats)}
    meta = np.zeros((n, 2 + len(formats) + len(DURATION_BUCKETS) + 2), dtype=np.float64)
    for row, c in enumerate(items):
        angle = float(c.get("difficulty") or 0.0) * math.pi / 2
        meta[row, 0:2] = [W_DIFFICULTY * math.cos(angle), W_DIFFICULTY * math.sin(angle)]
        meta[row, 2 + fmt_index[c.get("format") or "unknown"]] = W_FORMAT
        meta[row, 2 + len(formats) + _bucket(c.get("duration_min"))] = W_DURATION
    matrix = _unit_rows(np.hstack([W_TEXT * text, meta])).astype(np.float32)

    by_topic = {}
    for row, c in enumerate(items):
        by_topic.setdefault(c["topic_id"], []).append(row)

    vocab_bytes = sys.getsizeof(vocab) + sum(sys.getsizeof(t) for t in vocab)
    array_bytes = int(matrix.nbytes + basis.nbytes + idf.nbytes)
    _state.update(key=key, ids=ids, index={cid: i for i, cid in enumerate(ids)}, topics=by_topic,
                  matrix=matrix, basis=basis, idf=idf, vocab=vocab, text_dims=dims, formats=formats)
    _state["info"] = {
        "method": "tfidf-lsa+metadata",
        "dims": int(matrix.shape[1]), "text_dims": int(dims), "items": n, "vocabulary": len(vocab),
        "explained_variance": round(explained, 4),
        "built_in_ms": round((time.perf_counter() - started) * 1000, 2),
        "bytes": array_bytes + vocab_bytes, "array_bytes": array_bytes, "vocabulary_bytes": vocab_bytes,
        "weights": {"text": W_TEXT, "difficulty": W_DIFFICULTY, "format": W_FORMAT, "duration": W_DURATION},
        "catalog_key": key[:12],
    }


def ensure():
    """Builds the vectors for store.content(), or keeps them if the catalog is unchanged."""

    items, topics = store.content(), store.topics()
    with _lock:
        if _state["items_ref"] is items and _state["topics_ref"] is topics and _state["info"] is not None:
            return
        key = _catalog_key(items, topics)
        if key != _state["key"] or _state["info"] is None:
            _build(items, topics, key)
        _state.update(items_ref=items, topics_ref=topics)


def reset():
    """Forgets the cache (tests that swap databases)."""

    with _lock:
        _state.update(key=None, items_ref=None, topics_ref=None, info=None)


def vector(content_id):
    """The resource's unit vector (float32), or None for an unknown id."""

    ensure()
    row = _state["index"].get(content_id)
    return None if row is None else _state["matrix"][row].copy()


def text_vector(text):
    """
    A unit vector for free text in the same space (text block only), or
    None when the text shares no term with the catalog.
    """

    ensure()
    terms = Counter(_tokens(text))
    if not terms or not _state["vocab"] or not _state["text_dims"]:
        return None
    query = _tfidf_rows([terms], _state["vocab"], _state["idf"])[0]
    if not query.any():
        return None
    projected = query @ _state["basis"].astype(np.float64)
    norm = np.linalg.norm(projected)
    if norm == 0:
        return None
    full = np.zeros(_state["matrix"].shape[1], dtype=np.float64)
    full[:projected.size] = projected / norm
    return full.astype(np.float32)


def similarity(a_id, b_id):
    """Cosine of two resources, in [-1, 1]; 0.0 if either is unknown."""

    a, b = vector(a_id), vector(b_id)
    if a is None or b is None:
        return 0.0
    return float(max(-1.0, min(1.0, np.dot(a, b))))


def similar(content_id_or_text, k=5, exclude=()):
    """[(content_id, similarity)] nearest first, for a resource id or a free text."""

    ensure()
    skip = set(exclude)
    if content_id_or_text in _state["index"]:
        base = _state["matrix"][_state["index"][content_id_or_text]]
        skip.add(content_id_or_text)
    else:
        base = text_vector(content_id_or_text)
    if base is None or _state["matrix"] is None or not len(_state["ids"]):
        return []
    sims = _state["matrix"] @ base
    ranked = sorted(((float(s), cid) for cid, s in zip(_state["ids"], sims) if cid not in skip),
                    key=lambda p: (-p[0], p[1]))
    return [(cid, round(s, 4)) for s, cid in ranked[:max(0, int(k))]]


def topic_vector(topic_id):
    """The unit mean of a topic's resource vectors, or None if it has none."""

    ensure()
    rows = _state["topics"].get(topic_id)
    if not rows:
        return None
    mean = _state["matrix"][rows].astype(np.float64).mean(axis=0)
    norm = np.linalg.norm(mean)
    return None if norm == 0 else (mean / norm).astype(np.float32)


def topic_similarities(text):
    """[(topic_id, cosine of the text with the topic vector)] best first ([] if the text is unknown)."""

    query = text_vector(text)
    if query is None:
        return []
    scores = []
    for topic_id in _state["topics"]:
        vec = topic_vector(topic_id)
        if vec is not None:
            scores.append((topic_id, float(np.dot(query, vec))))
    return sorted(scores, key=lambda s: (-s[1], s[0]))


def info():
    """{"method", "dims", "items", "built_in_ms", "bytes", ...} of the current vectors."""

    ensure()
    return dict(_state["info"])
