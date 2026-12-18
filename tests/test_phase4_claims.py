"""
Phase 4: claim extraction from generated answers.
"""

import json

import pytest

import answering
from app import app
from claims import MAX_CLAIMS, extract_claims, split_sentences
from llm import LLMResult


def texts(result):
    return [c["text"] for c in result["claims"]]


def reasons(result):
    return {s["text"]: s["reason"] for s in result["skipped"]}


# ------------------------------------------------------------
# Parsing
# ------------------------------------------------------------

def test_code_blocks_and_headings_are_not_claims():
    result = extract_claims(
        "### Binary Search\n\n"
        "Binary search requires a sorted array.\n\n"
        "```python\ndef search(items, target):\n    return -1\n```\n"
    )

    assert texts(result) == ["Binary search requires a sorted array."]
    assert result["claims"][0]["section"] == "Binary Search"


def test_table_rows_become_one_claim_per_cell():
    result = extract_claims(
        "| Feature | TCP | UDP |\n"
        "|---|:---:|---|\n"
        "| Connection | **Connection-oriented** | Connectionless |\n"
        "| Ordering | Ordered | — |\n"
    )

    assert texts(result) == [
        "TCP's connection is connection-oriented.",
        "UDP's connection is connectionless.",
        "TCP's ordering is ordered.",
    ]
    assert {c["block"] for c in result["claims"]} == {"table_row"}


def test_list_items_and_inline_markdown():
    result = extract_claims(
        "- **TCP** guarantees ordered delivery of bytes.\n"
        "1. UDP sends [datagrams](https://example.org) independently.\n"
    )

    assert texts(result) == [
        "TCP guarantees ordered delivery of bytes.",
        "UDP sends datagrams independently.",
    ]


def test_sentence_split_respects_abbreviations_and_decimals():
    assert split_sentences(
        "Protocols such as TCP, e.g. HTTP over TCP, are common. "
        "Pi is about 3.14 in value. Done."
    ) == [
        "Protocols such as TCP, e.g. HTTP over TCP, are common.",
        "Pi is about 3.14 in value.",
        "Done.",
    ]


# ------------------------------------------------------------
# What is not a claim
# ------------------------------------------------------------

@pytest.mark.parametrize("markdown, reason", [
    ("### A Quick Story\n\nMaya runs a small online bakery shop.", "illustration"),
    ("### Personalized Connection\n\nThis relates to AI systems in practice.",
        "illustration"),
    ("### Example Analogies\n\nTCP works like a postal service with receipts.",
        "illustration"),
    ("Why does a stack overflow happen here?", "question"),
    ("Let's look at how the handshake works.", "instruction or meta text"),
    ("Imagine a queue of people at a ticket counter.", "instruction or meta text"),
    ("Use a HashMap when you need fast lookups.", "instruction"),
    ("Recursion is a truly fascinating technique.", "opinion"),
    ("Very reliable.", "too short"),
    ("Here\u2019s what makes both protocols different here.", "instruction or meta text"),
    ("The main differences are the following:", "introduces a list or table"),
    ("Vehicle → Car → Wheels", "diagram"),
])
def test_non_claims_are_skipped_with_reason(markdown, reason):
    result = extract_claims(markdown)

    assert result["claims"] == []
    assert list(reasons(result).values()) == [reason]


def test_repeated_takeaways_are_deduplicated():
    result = extract_claims(
        "TCP uses a three-way handshake to connect.\n\n"
        "### Key Takeaways\n\n"
        "- TCP uses a three-way handshake to connect.\n"
        "- UDP has an eight byte header.\n"
    )

    assert texts(result) == [
        "TCP uses a three-way handshake to connect.",
        "UDP has an eight byte header.",
    ]


def test_three_word_claims_are_kept():
    assert texts(extract_claims("TCP is reliable.")) == ["TCP is reliable."]


def test_claims_differing_only_in_numbers_are_kept():
    result = extract_claims(
        "- The TCP header is 20 bytes.\n- The UDP header is 8 bytes.\n"
        "- The minimum header is 20 bytes.\n- The minimum header is 8 bytes.\n"
    )

    assert len(result["claims"]) == 4


def test_claim_count_is_capped():
    markdown = "\n".join(f"- Fact number {i} is about topic {i}." for i in range(40))

    result = extract_claims(markdown)

    assert len(result["claims"]) == MAX_CLAIMS
    assert result["truncated"] is True


# ------------------------------------------------------------
# Signals
# ------------------------------------------------------------

def signals(sentence):
    return extract_claims(sentence)["claims"][0]["signals"]


def test_absolute_and_numeric_signals():
    s = signals("Machine learning models are 100% accurate and always correct.")

    assert s["absolute_terms"] == ["100%", "always"]
    assert s["numbers"] == ["100%"]


def test_negated_absolute_is_not_flagged():
    assert signals("TCP is not always faster than UDP.")["absolute_terms"] == []


def test_hedges_are_recorded():
    assert signals("UDP usually has lower latency than TCP.")["hedges"] == ["usually"]


# ------------------------------------------------------------
# Model decomposition (guarded)
# ------------------------------------------------------------

class SplitLLM:
    name = "fake"
    model = "fake-model"

    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    def is_available(self):
        return True

    def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None):
        self.calls += 1
        text = self.payload if isinstance(self.payload, str) else json.dumps(self.payload)
        return LLMResult(text=text, model=self.model, latency_ms=1)


ANSWER = (
    "TCP is connection-oriented and uses a three-way handshake. "
    "It retransmits lost segments."
)


def test_model_splits_and_resolves_pronouns():
    llm = SplitLLM({"items": [
        {"id": 1, "claims": ["TCP is connection-oriented.",
                             "TCP uses a three-way handshake."]},
        {"id": 2, "claims": ["TCP retransmits lost segments."]},
    ]})

    result = extract_claims(ANSWER, subject="TCP", llm=llm)

    assert texts(result) == [
        "TCP is connection-oriented.",
        "TCP uses a three-way handshake.",
        "TCP retransmits lost segments.",
    ]
    assert result["method"] == "rules+model"
    assert {c["extraction"] for c in result["claims"]} == {"model"}


def test_model_claims_with_new_content_are_rejected():
    llm = SplitLLM({"items": [
        {"id": 1, "claims": ["TCP was invented by Vint Cerf and Bob Kahn in 1974."]},
        {"id": 2, "claims": ["TCP retransmits lost segments."]},
    ]})

    result = extract_claims(ANSWER, subject="TCP", llm=llm)

    assert texts(result) == [
        "TCP is connection-oriented and uses a three-way handshake.",
        "TCP retransmits lost segments.",
    ]
    assert result["claims"][0]["extraction"] == "rules"


def test_simple_sentences_are_not_sent_to_the_model():
    llm = SplitLLM({"items": []})

    result = extract_claims(
        "UDP has an eight byte header. DNS usually runs over UDP.",
        subject="UDP", llm=llm)

    assert llm.calls == 0
    assert len(result["claims"]) == 2


@pytest.mark.parametrize("sentence", [
    "It retransmits lost segments.",
    "TCP is reliable; UDP is not.",
    "TCP is connection-oriented and uses a three-way handshake.",
    "TCP establishes a connection, meaning both sides agree first.",
])
def test_compound_or_referring_sentences_are_sent(sentence):
    llm = SplitLLM({"items": []})

    extract_claims(sentence, subject="TCP", llm=llm)

    assert llm.calls == 1


def test_invalid_model_output_falls_back_to_rules():
    result = extract_claims(ANSWER, subject="TCP", llm=SplitLLM("not json"))

    assert result["method"] == "rules"
    assert "invalid" in result["model_error"]
    assert len(result["claims"]) == 2


def test_misnumbered_model_output_is_matched_by_content():
    # Real qwen2.5:3b behaviour: claims filed under the wrong ids.
    llm = SplitLLM({"items": [
        {"id": 1, "claims": ["TCP retransmits lost segments."]},
        {"id": 2, "claims": ["TCP is connection-oriented.",
                             "TCP uses a three-way handshake."]},
    ]})

    result = extract_claims(ANSWER, subject="TCP", llm=llm)

    assert texts(result) == [
        "TCP is connection-oriented.",
        "TCP uses a three-way handshake.",
        "TCP retransmits lost segments.",
    ]


def test_split_that_drops_content_keeps_original_sentence():
    llm = SplitLLM({"items": [{"id": 1, "claims": ["TCP is connection-oriented."]}]})

    result = extract_claims(ANSWER, subject="TCP", llm=llm)

    assert texts(result)[0] == (
        "TCP is connection-oriented and uses a three-way handshake."
    )
    assert result["method"] == "rules"


# ------------------------------------------------------------
# Pipeline integration
# ------------------------------------------------------------

@pytest.fixture(autouse=True)
def empty_cache():
    answering.clear_cache()
    yield
    answering.clear_cache()


def test_fallback_answers_get_rule_based_claims():
    result = answering.answer_question("What is inheritance in Java?", {})

    assert result["generator"]["backend"] == "rules"
    assert result["claims"]["method"] == "rules"
    assert result["claims"]["claims"]


def test_generate_endpoint_returns_claims():
    app.config["TESTING"] = True
    data = app.test_client().post(
        "/generate", json={"topic": "What is polymorphism in Java?"}
    ).get_json()

    claims = data["claims"]["claims"]

    assert claims
    # Text claims are unchecked without the NLI model; only the exact
    # code/maths checks (method "deterministic") carry a verdict.
    assert all(c["status"] == "NOT_VERIFIED" for c in claims if c.get("method") != "deterministic")
    assert all(c["id"].startswith("c") for c in claims)


def test_table_cells_become_sentences():
    result = extract_claims(
        "| Feature | TCP (Postal Service) | UDP (Noisy Room) |\n"
        "|---|---|---|\n"
        "| Setup | Establishes a connection first | Sends immediately |\n"
        "| Security | Not encrypted by itself | Not encrypted by itself |\n"
    )

    assert texts(result) == [
        "TCP establishes a connection first.",
        "UDP sends immediately.",
        "TCP's security is not encrypted by itself.",
        "UDP's security is not encrypted by itself.",
    ]



def test_at_most_five_sentences_are_sent_to_the_model():
    sentences = " ".join(
        f"Protocol {i} sends data in order and it checks every packet carefully." for i in range(12)
    )
    sent = []

    class CountingLLM(SplitLLM):
        def chat(self, messages, **kwargs):
            sent.append(messages[-1]["content"].count("\n") + 1)
            return super().chat(messages, **kwargs)

    extract_claims(sentences, subject="protocols", llm=CountingLLM({"items": []}))

    assert sent == [5]
