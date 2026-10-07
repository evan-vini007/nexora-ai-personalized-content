# ============================================================
# NEXORA - CONTENT REPRESENTATION (PS4)
# ============================================================
#
# Each catalog topic is represented by a TF-IDF vector of its name,
# aliases, learning outcome and the titles of its resources (local,
# deterministic, no embedding service). Used to map free text (a
# learner's question, a quiz topic, "current_topic" in an API request)
# to catalog topics.

import math
import re
from collections import Counter

import learner_store as store
from learning import words_of

MATCH_MIN = 0.25      # cosine similarity needed to call a text "about" a topic

_index = {"key": None, "vectors": None, "idf": None}


def _tokens(text):
    words = words_of(text)
    # pairs keep "binary search" apart from "search" alone
    return words + [f"{a}_{b}" for a, b in zip(words, words[1:])]


def _documents():
    docs = {}
    titles = {}
    for item in store.content():
        titles.setdefault(item["topic_id"], []).append(item["title"])
    for topic_id, topic in store.topics().items():
        # name and aliases count three times: they say what the topic is
        text = " ".join([topic["name"]] * 3 + topic["aliases"] * 3 +
                        [topic.get("outcome") or "", topic.get("subject") or ""] + titles.get(topic_id, []))
        docs[topic_id] = Counter(_tokens(text))
    return docs


def _build():
    key = (len(store.topics()), len(store.content()))
    if _index["key"] == key:
        return
    docs = _documents()
    df = Counter(term for counts in docs.values() for term in counts)
    n = len(docs) or 1
    idf = {term: math.log((1 + n) / (1 + count)) + 1 for term, count in df.items()}
    vectors = {}
    for topic_id, counts in docs.items():
        vector = {t: (1 + math.log(c)) * idf[t] for t, c in counts.items()}
        norm = math.sqrt(sum(v * v for v in vector.values())) or 1
        vectors[topic_id] = {t: v / norm for t, v in vector.items()}
    _index.update(key=key, vectors=vectors, idf=idf)


def _vector(text):
    counts = Counter(_tokens(text))
    idf = _index["idf"]
    vector = {t: (1 + math.log(c)) * idf[t] for t, c in counts.items() if t in idf}
    norm = math.sqrt(sum(v * v for v in vector.values())) or 1
    return {t: v / norm for t, v in vector.items()}


def similarities(text):
    """[(topic_id, cosine)] best first."""

    _build()
    query = _vector(text)
    if not query:
        return []
    scores = [(tid, sum(w * vec.get(t, 0) for t, w in query.items()))
              for tid, vec in _index["vectors"].items()]
    return sorted((s for s in scores if s[1] > 0), key=lambda s: -s[1])


def match_topic(text, minimum=MATCH_MIN):
    """(topic_id, similarity) of the catalog topic a text is about, or (None, best)."""

    if not text:
        return None, 0.0
    if text in store.topics():
        return text, 1.0
    ranked = similarities(text)
    if not ranked:
        return None, 0.0
    topic_id, score = ranked[0]
    return (topic_id if score >= minimum else None), round(score, 3)


def app_topic_id(name):
    """A stable id for a topic the catalog does not have."""

    slug = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:60]
    return f"app-{slug or 'topic'}"
