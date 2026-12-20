# ============================================================
# NEXORA - CONTENT REPRESENTATION (PS4)
# ============================================================
#
# Each catalog topic is represented by a TF-IDF vector of its name,
# aliases, learning outcome and the titles of its resources (local,
# deterministic, no embedding service). Used to map free text (a
# learner's question, a quiz topic, "current_topic" in an API request)
# to catalog topics. A near miss can be confirmed by the resource-level
# content embedding (content_embedding.py; see match_topic).

import math
import re
from collections import Counter

import learner_store as store
from learning import words_of

MATCH_MIN = 0.25      # cosine similarity needed to call a text "about" a topic
RESCUE_FROM = 0.5     # a near miss from here up may be confirmed by the content embedding
RESCUE_MARGIN = 0.15  # ... when the embedding's first topic leads its second by this much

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


def _embedding_agrees(text, topic_id):
    """
    The content embedding (content_embedding.py, LSA over every resource)
    names the same topic first, clearly ahead of the next one.
    """

    try:
        import content_embedding
        ranked = content_embedding.topic_similarities(text)
    except Exception:           # the embedding is a second opinion, never a reason to fail
        return False
    if not ranked or ranked[0][0] != topic_id:
        return False
    runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
    return ranked[0][1] - runner_up >= RESCUE_MARGIN


def match_topic(text, minimum=MATCH_MIN):
    """
    (topic_id, similarity) of the catalog topic a text is about, or (None, best).

    A near miss (best TF-IDF similarity between RESCUE_FROM x minimum and
    minimum, typical of a long question in other words than the catalog's)
    is accepted only when the content embedding picks the same topic with
    a clear margin: two independent views agreeing. The similarity
    returned is still the TF-IDF one.
    """

    if not text:
        return None, 0.0
    if text in store.topics():
        return text, 1.0
    ranked = similarities(text)
    if not ranked:
        return None, 0.0
    topic_id, score = ranked[0]
    if score >= minimum:
        return topic_id, round(score, 3)
    if score >= RESCUE_FROM * minimum and _embedding_agrees(text, topic_id):
        return topic_id, round(score, 3)
    return None, round(score, 3)


def app_topic_id(name):
    """A stable id for a topic the catalog does not have."""

    slug = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:60]
    return f"app-{slug or 'topic'}"
