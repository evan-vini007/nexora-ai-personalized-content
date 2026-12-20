"""PS4 content embedding layer (I-EMB): unit vectors, deterministic, similar
resources near each other, free text in the same space, a cache that is
rebuilt only when the catalog changes; and topic matching that uses it."""

import json
import os

import numpy as np
import pytest

import config
import content_embedding as emb
import content_index
import learner_store as store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_CATALOG = os.path.join(ROOT, "data", "catalog", "catalog.json")

SMALL = {
    "topics": [
        {"topic_id": "search", "name": "Searching", "subject": "Algorithms", "aliases": ["search algorithms"],
         "outcome": "find an item in a collection"},
        {"topic_id": "loops", "name": "Loops", "subject": "Java", "aliases": ["for loop", "while loop"],
         "outcome": "repeat statements in Java"},
        {"topic_id": "photo", "name": "Photosynthesis", "subject": "Biology", "aliases": ["chloroplast"],
         "outcome": "explain how plants turn light into sugar"},
    ],
    "content": [
        {"content_id": "bs", "title": "Binary search on a sorted array", "topic_id": "search", "difficulty": 0.4,
         "format": "video", "duration_min": 12, "subtopic": "binary search"},
        {"content_id": "ls", "title": "Linear search, one item at a time", "topic_id": "search",
         "difficulty": 0.2, "format": "article", "duration_min": 8, "subtopic": "linear search"},
        {"content_id": "for", "title": "The for loop in Java", "topic_id": "loops", "difficulty": 0.2,
         "format": "video", "duration_min": 10, "subtopic": "for loops"},
        {"content_id": "while", "title": "While loops and loop conditions in Java", "topic_id": "loops",
         "difficulty": 0.35, "format": "article", "duration_min": 10, "subtopic": "while loops"},
        {"content_id": "leaf", "title": "Photosynthesis in the leaf", "topic_id": "photo", "difficulty": 0.2,
         "format": "video", "duration_min": 10, "subtopic": "light reactions"},
        {"content_id": "calvin", "title": "The Calvin cycle", "topic_id": "photo", "difficulty": 0.6,
         "format": "article", "duration_min": 20, "subtopic": "dark reactions"},
    ],
}


@pytest.fixture(autouse=True)
def fresh_store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "CATALOG_PATH", str(tmp_path / "none.json"))
    store._catalog_cache.update(topics=None, content=None)
    content_index._index.update(key=None)
    emb.reset()
    yield
    store._catalog_cache.update(topics=None, content=None)
    content_index._index.update(key=None)
    emb.reset()


def load(catalog):
    store.load_catalog(catalog, replace=True)


def real():
    load(json.load(open(REAL_CATALOG, encoding="utf-8")))


def test_vectors_are_unit_float32_and_the_interface_answers():
    load(SMALL)
    emb.ensure()
    for item in SMALL["content"]:
        vec = emb.vector(item["content_id"])
        assert vec.dtype == np.float32 and vec.ndim == 1
        assert abs(float(np.linalg.norm(vec)) - 1) < 1e-5
    assert emb.vector("nope") is None
    assert emb.similarity("bs", "nope") == 0.0
    assert -1.0 <= emb.similarity("bs", "leaf") <= 1.0
    assert abs(emb.similarity("bs", "bs") - 1) < 1e-5
    assert abs(float(np.linalg.norm(emb.topic_vector("loops"))) - 1) < 1e-5
    assert emb.topic_vector("nothing") is None
    info = emb.info()
    assert set(info) >= {"method", "dims", "items", "built_in_ms", "bytes"}
    assert info["items"] == 6 and info["text_dims"] == 5 and info["bytes"] > 0
    assert info["dims"] == len(emb.vector("bs"))


def test_vectors_are_deterministic():
    load(SMALL)
    first = {c["content_id"]: emb.vector(c["content_id"]) for c in SMALL["content"]}
    emb.reset()
    store._catalog_cache.update(topics=None, content=None)
    second = {c["content_id"]: emb.vector(c["content_id"]) for c in SMALL["content"]}
    for cid in first:
        assert np.array_equal(first[cid], second[cid])
    assert emb.similar("for") == emb.similar("for")


def test_two_java_loop_resources_are_closer_than_java_and_biology():
    load(SMALL)
    assert emb.similarity("for", "while") > emb.similarity("for", "leaf")
    assert emb.similar("for", k=1) == [("while", pytest.approx(emb.similarity("for", "while"), abs=1e-4))]
    real()
    assert emb.similarity("java-loops-1", "java-loops-2") > emb.similarity("java-loops-1", "bio-photosynthesis-1")


def test_free_text_lands_next_to_the_matching_resource():
    load(SMALL)
    vec = emb.text_vector("binary search")
    assert abs(float(np.linalg.norm(vec)) - 1) < 1e-5
    assert emb.similar("binary search", k=1)[0][0] == "bs"
    assert emb.similar("binary search", k=3, exclude=("bs",))[0][0] != "bs"
    assert emb.text_vector("medieval castle architecture") is None
    assert emb.similar("medieval castle architecture") == []
    real()
    best = emb.similar("binary search", k=1)[0][0]
    assert store.content()[[c["content_id"] for c in store.content()].index(best)]["topic_id"] == "algo-searching"


def test_metadata_brings_the_same_format_and_level_closer():
    # two resources with the same text: the one with the same format and difficulty is nearer
    twin = {"topics": SMALL["topics"], "content": SMALL["content"] + [
        {"content_id": "bs-video", "title": "Binary search on a sorted array", "topic_id": "search",
         "difficulty": 0.4, "format": "video", "duration_min": 12, "subtopic": "binary search"},
        {"content_id": "bs-project", "title": "Binary search on a sorted array", "topic_id": "search",
         "difficulty": 0.9, "format": "project", "duration_min": 90, "subtopic": "binary search"}]}
    load(twin)
    assert emb.similarity("bs", "bs-video") > emb.similarity("bs", "bs-project")


def test_the_cache_is_rebuilt_only_when_the_catalog_changes(monkeypatch):
    load(SMALL)
    builds = []
    real_build = emb._build
    monkeypatch.setattr(emb, "_build", lambda *a: (builds.append(1), real_build(*a)))
    emb.ensure()
    emb.ensure()
    emb.vector("bs")
    assert len(builds) == 1
    load(SMALL)                       # the same catalog loaded again: same hash, no rebuild
    emb.ensure()
    assert len(builds) == 1
    changed = {"topics": SMALL["topics"], "content": SMALL["content"] + [
        {"content_id": "bubble", "title": "Bubble sort", "topic_id": "search", "difficulty": 0.3,
         "format": "video", "duration_min": 9}]}
    load(changed)
    emb.ensure()
    assert len(builds) == 2 and emb.info()["items"] == 7 and emb.vector("bubble") is not None
    edited = json.loads(json.dumps(changed))
    edited["content"][0]["title"] = "Binary search trees"
    load(edited)
    emb.ensure()
    assert len(builds) == 3


def test_an_empty_catalog_has_no_vectors():
    emb.ensure()
    assert emb.info()["items"] == 0
    assert emb.vector("x") is None and emb.similar("binary search") == [] and emb.text_vector("loops") is None


def test_real_catalog_build_is_small_and_fast():
    real()
    info = emb.info()
    assert info["items"] == 119 and info["text_dims"] == 64
    assert info["bytes"] < 2_000_000 and info["built_in_ms"] < 5000


def test_topic_matching_accepts_a_near_miss_only_when_the_embedding_agrees():
    real()
    # TF-IDF alone is below MATCH_MIN for these paraphrases; the embedding agrees with a clear margin
    for text, topic in (("how do plants make food from sunlight and water", "bio-photosynthesis"),
                        ("how does a child class reuse code from a parent class", "java-inheritance")):
        tfidf_best = content_index.similarities(text)[0]
        assert tfidf_best[0] == topic and tfidf_best[1] < content_index.MATCH_MIN
        assert content_index.match_topic(text)[0] == topic
    # unrelated text still matches nothing; a disagreement stays unmatched
    assert content_index.match_topic("Medieval castle architecture") == (None, 0.0)
    assert content_index.match_topic("what is the price of a good when many people want it")[0] is None
    # a confident TF-IDF match is unchanged
    assert content_index.match_topic("binary search")[0] == "algo-searching"
