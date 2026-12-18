"""
Phase 3: document chunking, the SQLite/BM25 evidence store,
Wikipedia import, grounding of answers, and the knowledge endpoints.
"""

import bz2
import io
import json

import pytest

import answering
import evidence
from app import app
from evidence.documents import Document, chunk_document, parse_front_matter
from evidence.store import EvidenceStore
from evidence.wikipedia import clean_wikitext, iter_articles
from llm import LLMResult


@pytest.fixture
def store(tmp_path):
    return EvidenceStore(str(tmp_path / "index.db"))


@pytest.fixture
def client():
    app.config["TESTING"] = True
    return app.test_client()


def doc(title, text, path=None, origin="curated"):
    return Document(title=title, text=text, origin=origin,
                    source_label="Test notes", path=path or title)


# ------------------------------------------------------------
# Documents and chunking
# ------------------------------------------------------------

def test_front_matter_is_parsed_and_removed():
    meta, body = parse_front_matter(
        "---\ntitle: Recursion\nsource: Nexora curated notes\n---\n\n# Body"
    )

    assert meta == {"title": "Recursion", "source": "Nexora curated notes"}
    assert body.strip() == "# Body"


def test_chunks_keep_heading_path():
    chunks = chunk_document(doc("Networking", (
        "# Networking\n\n## TCP\n\nTCP is reliable.\n\n"
        "## UDP\n\nUDP is connectionless."
    )))

    assert [c.heading for c in chunks] == [
        "Networking > TCP", "Networking > UDP"
    ]


def test_long_paragraph_is_split_into_bounded_chunks():
    sentence = "Photosynthesis converts light energy into chemical energy. "
    chunks = chunk_document(doc("Long", sentence * 120))

    assert len(chunks) > 1
    assert all(c.word_count <= 300 for c in chunks)
    assert sum(c.word_count for c in chunks) == len((sentence * 120).split())


# ------------------------------------------------------------
# Store
# ------------------------------------------------------------

def test_adding_same_document_twice_is_a_no_op(store):
    document = doc("TCP", "TCP is a connection-oriented transport protocol.")

    assert store.add_document(document) is True
    assert store.add_document(document) is False
    assert store.stats()["chunks"] == 1


def test_changed_document_replaces_old_chunks(store):
    store.add_document(doc("TCP", "TCP is connection-oriented.", path="tcp.md"))
    store.add_document(doc("TCP", "TCP uses a three-way handshake.", path="tcp.md"))

    assert store.stats()["documents"] == 1
    assert store.search("handshake")
    assert not store.search("connection-oriented")


def test_remove_missing_deletes_documents_whose_files_are_gone(store):
    kept = doc("Kept", "Kept text about stacks.", path="kept.md")
    gone = doc("Gone", "Gone text about queues.", path="gone.md")
    store.add_document(kept)
    store.add_document(gone)

    with store.connect() as db:
        removed = store.remove_missing("curated", {kept.doc_id}, db)

    assert removed == 1
    assert store.stats()["documents"] == 1
    assert not store.search("queues")


# ------------------------------------------------------------
# Retrieval over the curated notes
# ------------------------------------------------------------

@pytest.mark.parametrize("question, expected_heading", [
    ("What is polymorphism in Java?", "Polymorphism"),
    ("Why does recursion sometimes consume more memory than iteration?",
        "Recursion versus iteration"),
    ("Compare TCP and UDP.", "TCP and UDP"),
    ("TCP is always faster than UDP.", "Speed comparison"),
    ("Machine learning is 100% accurate.", "not 100% accurate"),
    ("Explain the difference between supervised and unsupervised learning.",
        "Types of machine learning"),
    ("Write a Python program to implement binary search.", "Binary search"),
    ("Stack vs Queue", "Stack versus queue"),
    ("Why does overfitting happen?", "Overfitting"),
])
def test_curated_notes_answer_test_questions(question, expected_heading):
    hits = evidence.search(question, k=3)

    assert hits, question
    assert expected_heading in hits[0]["heading"]
    assert hits[0]["method"] == "bm25"
    assert hits[0]["source_label"] == "Nexora curated notes"


@pytest.mark.parametrize("question", [
    "What is quantum chromodynamics?",
    "Who won the 1998 football world cup?",
    "Explain",
])
def test_unrelated_questions_return_no_evidence(question):
    assert evidence.search(question) == []


@pytest.mark.parametrize("query", [
    'tcp" OR "udp',
    "recursion AND NOT iteration",
    "stack* (queue)",
    "NEAR(tcp udp)",
    "'; DROP TABLE documents; --",
])
def test_query_syntax_in_user_text_is_harmless(query):
    evidence.search(query)
    assert evidence.get_store().stats()["documents"] >= 13


def test_at_most_two_passages_per_document(store):
    for i in range(5):
        store.add_document(doc(f"Doc {i}", "\n\n".join(
            f"## Part {j}\n\nPhotosynthesis happens in chloroplasts." for j in range(4)
        )))

    hits = store.search("photosynthesis chloroplasts", k=10)
    per_doc = {}
    for hit in hits:
        per_doc[hit["doc_id"]] = per_doc.get(hit["doc_id"], 0) + 1

    assert max(per_doc.values()) <= 2


# ------------------------------------------------------------
# Wikipedia import
# ------------------------------------------------------------

def test_wikitext_cleanup():
    raw = (
        "{{Infobox thing|name=X|{{nested}}}}"
        "'''Photosynthesis''' is how [[plant]]s make [[glucose|sugar]].<ref>Book</ref>\n"
        "[[File:Leaf.jpg|thumb|A [[leaf]]]]\n"
        "== How it works ==\n"
        "* Light is absorbed.\n"
        "{| class=wikitable\n| a || b\n|}\n"
        "== References ==\n"
        "Should be dropped."
    )

    text = clean_wikitext(raw)

    assert "Photosynthesis is how plants make sugar." in text
    assert "## How it works" in text
    assert "- Light is absorbed." in text
    for dropped in ("Infobox", "Book", "Leaf.jpg", "wikitable", "Should be dropped"):
        assert dropped not in text


def write_dump(path, pages):
    body = "".join(
        f"<page><title>{title}</title><ns>{ns}</ns>"
        + ("<redirect title='x'/>" if redirect else "")
        + f"<revision><text>{text}</text></revision></page>"
        for title, ns, redirect, text in pages
    )
    xml = f"<mediawiki xmlns='http://www.mediawiki.org/xml/export-0.11/'>{body}</mediawiki>"

    with bz2.open(path, "wt", encoding="utf-8") as handle:
        handle.write(xml)


def test_dump_import_keeps_only_real_articles(tmp_path):
    long_text = "The water cycle moves water between land, sea and air. " * 10
    dump = str(tmp_path / "simplewiki.xml.bz2")

    write_dump(dump, [
        ("Water cycle", "0", False, long_text),
        ("Water", "0", True, long_text),              # redirect
        ("Talk:Water", "1", False, long_text),        # not an article
        ("Mercury", "0", False, "{{disambig}}" + long_text),
        ("Stub", "0", False, "Too short."),
    ])

    articles = list(iter_articles(dump))

    assert [a.title for a in articles] == ["Water cycle"]
    assert articles[0].url == "https://simple.wikipedia.org/wiki/Water_cycle"
    assert articles[0].license == "CC BY-SA 4.0"


# ------------------------------------------------------------
# Grounded answers
# ------------------------------------------------------------

class RecordingLLM:
    name = "fake"
    model = "fake-model"

    def __init__(self):
        self.answer_prompt = None

    def is_available(self):
        return True

    def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None):
        if json_schema is not None:
            text = json.dumps({"domain": "Computer Science", "subdomain": "Networking",
                               "subject": "TCP", "difficulty": "basic",
                               "intent": "comparison"})
        else:
            self.answer_prompt = messages[0]["content"]
            text = "TCP is reliable; UDP is not."
        return LLMResult(text=text, model=self.model, latency_ms=1,
                         metadata={"done_reason": "stop"})


@pytest.fixture(autouse=True)
def empty_cache():
    answering.clear_cache()
    yield
    answering.clear_cache()


def test_evidence_is_given_to_the_model_and_returned():
    llm = RecordingLLM()

    result = answering.answer_question(
        "Compare TCP and UDP.", {"level": "beginner"}, llm=llm)

    assert result["evidence"]
    assert "Reference passages" in llm.answer_prompt
    for passage in result["evidence"]:
        assert passage["text"].split()[0] in llm.answer_prompt
        assert passage["heading"] in llm.answer_prompt
    assert result["generator"]["evidence_in_prompt"] == len(result["evidence"])


def test_no_evidence_means_no_reference_block():
    llm = RecordingLLM()

    result = answering.answer_question(
        "Who won the 1998 football world cup?", {}, llm=llm)

    assert result["evidence"] == []
    assert "Reference passages" not in llm.answer_prompt


def test_broken_index_does_not_break_answers(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(evidence, "search", broken)

    result = answering.answer_question(
        "What is inheritance in Java?", {}, llm=RecordingLLM())

    assert result["evidence"] == []
    assert "disk on fire" in result["evidence_error"]
    assert result["content"]


# ------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------

def test_generate_response_includes_evidence(client):
    data = client.post("/generate", json={"topic": "What is polymorphism?"}).get_json()

    assert data["evidence"]
    assert data["evidence"][0]["source_label"] == "Nexora curated notes"


def test_evidence_search_endpoint(client):
    data = client.get("/evidence/search?q=stack%20vs%20queue&k=2").get_json()

    assert data["status"] == "success"
    assert 1 <= len(data["results"]) <= 2


def test_evidence_search_requires_query(client):
    assert client.get("/evidence/search").status_code == 400


def test_upload_makes_document_searchable(client):
    text = ("# Quokkas\n\nThe quokka is a small marsupial found on Rottnest "
            "Island in Western Australia. Quokkas are mostly nocturnal and eat "
            "grasses, leaves and other plants.")

    response = client.post("/knowledge/upload", data={
        "file": (io.BytesIO(text.encode("utf-8")), "quokka notes.md")
    }, content_type="multipart/form-data")

    data = response.get_json()

    assert response.status_code == 200, data
    assert data["filename"] == "quokka_notes.md"

    # Keyword retrieval: the question must share words with the
    # document ("Where do quokkas live?" would not match "found on").
    hits = evidence.search("What does a quokka eat?")
    assert hits and hits[0]["source_label"] == "Your documents"


@pytest.mark.parametrize("filename, content, message", [
    ("notes.pdf", b"%PDF-1.4 something long enough to pass the length check " * 3, "supported"),
    ("short.txt", b"Too short.", "too short"),
    ("binary.txt", b"\xff\xfe\x00\x00" * 40, "UTF-8"),
])
def test_upload_rejects_bad_files(client, filename, content, message):
    response = client.post("/knowledge/upload", data={
        "file": (io.BytesIO(content), filename)
    }, content_type="multipart/form-data")

    assert response.status_code == 400
    assert message in response.get_json()["message"]


# ------------------------------------------------------------
# Large-index behaviour
# ------------------------------------------------------------

def test_term_statistics_are_refreshed_after_writes(store):
    store.add_document(doc("A", "Quasars are distant galaxies.", path="a.md"))
    assert store.search("quasars galaxies")

    store.add_document(doc("B", "Quasars emit enormous energy.", path="b.md"))

    hits = store.search("quasars energy")
    assert hits and hits[0]["title"] == "B"


def test_article_for_another_sense_ranks_lower(store):
    store.add_document(doc("Inflation (cosmology)",
                           "Inflation was a rapid expansion of the early universe.",
                           path="cosmology.md", origin="wikipedia"))
    store.add_document(doc("Inflation",
                           "Inflation is a rise in the general price level.",
                           path="economics.md", origin="wikipedia"))

    assert store.search("Why does inflation occur?")[0]["title"] == "Inflation"
    assert store.search("cosmic inflation in cosmology")[0]["title"] == "Inflation (cosmology)"
