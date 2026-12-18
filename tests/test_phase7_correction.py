"""
Phase 7: self-correction of contradicted, self-contradictory and
unsupported absolute sentences.
"""

import json

import pytest

from correction import find_problems, replace_sentence, self_correct
from llm import LLMResult

from test_phase5_verification import FakeNLI, P, passage


AVAILABLE = {"available": True, "counts": {}}


class RewriteLLM:
    """Returns scripted rewrites in order."""

    name = "fake"
    model = "fake-model"

    def __init__(self, *rewrites):
        self.rewrites = list(rewrites)
        self.prompts = []

    def is_available(self):
        return True

    def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None):
        self.prompts.append(messages[-1]["content"])
        text = self.rewrites.pop(0) if self.rewrites else ""
        return LLMResult(text=json.dumps({"sentence": text}), model=self.model, latency_ms=1)


def no_search(query, k=3, **kwargs):
    return []


def claim(cid, text, status, support=0.0, contradiction=0.0, evidence=None,
          absolute=None, sentence=None, block="paragraph"):
    return {
        "id": cid, "text": text, "source_sentence": sentence or text,
        "section": "", "block": block, "status": status,
        "support_score": support, "contradiction_score": contradiction,
        "confidence": max(support, contradiction),
        "evidence": {"text": evidence} if evidence else None,
        "signals": {"absolute_terms": absolute or [], "hedges": [], "numbers": []},
    }


def result_with(markdown, claims, conflicts=None):
    return {
        "content": markdown,
        "claims": {"claims": claims},
        "verification": dict(AVAILABLE),
        "consistency": conflicts or [],
    }


EVIDENCE = [passage("TCP is not always faster than UDP. UDP usually has lower latency.")]

NLI = FakeNLI([
    ("not always faster", "always faster than UDP", P(0.02, 0.97)),
    ("lower latency", "lower latency", P(0.95, 0.01)),
])


# ------------------------------------------------------------
# Locating and editing sentences
# ------------------------------------------------------------

def test_replace_plain_sentence():
    md = "Intro. TCP is always faster than UDP. Outro."

    assert replace_sentence(md, "TCP is always faster than UDP.", "UDP is faster.") == \
        "Intro. UDP is faster. Outro."


def test_replace_inside_formatted_list_item():
    md = "- **TCP** is always faster than UDP.\n- UDP is connectionless."

    out = replace_sentence(md, "TCP is always faster than UDP.", "TCP is reliable.")

    assert out == "- TCP is reliable.\n- UDP is connectionless."


def test_removing_the_only_sentence_of_a_list_item_drops_the_line():
    md = "- TCP is always faster than UDP.\n- UDP is connectionless."

    assert replace_sentence(md, "TCP is always faster than UDP.", "") == "- UDP is connectionless."


def test_code_blocks_are_never_edited():
    md = "```python\nx = 1  # TCP is always faster than UDP.\n```"

    assert replace_sentence(md, "TCP is always faster than UDP.", "") is None


# ------------------------------------------------------------
# What gets corrected
# ------------------------------------------------------------

def test_only_risky_claims_are_selected():
    claims = [
        claim("c1", "TCP is always faster than UDP.", "CONTRADICTED", contradiction=0.97,
              evidence="TCP is not always faster than UDP."),
        claim("c2", "UDP never loses packets in practice.", "UNCERTAIN", absolute=["never"]),
        claim("c3", "UDP is used for DNS.", "UNCERTAIN"),
        claim("c4", "TCP is reliable.", "SUPPORTED", support=0.95, absolute=["always"]),
    ]

    problems = find_problems(claims, [])

    assert set(problems) == {"TCP is always faster than UDP.", "UDP never loses packets in practice."}


def test_self_contradictions_are_reported_not_rewritten():
    claims = [
        claim("c1", "Overriding has no runtime cost.", "UNCERTAIN", support=0.1),
        claim("c2", "Dynamic dispatch has a small runtime cost.", "SUPPORTED", support=0.9),
    ]

    assert find_problems(claims, [{"a": "c1", "b": "c2", "contradiction": 0.9}]) == {}


# ------------------------------------------------------------
# Correcting
# ------------------------------------------------------------

def test_contradicted_sentence_is_rewritten_from_evidence():
    md = "TCP is always faster than UDP. TCP is reliable."
    claims = [
        claim("c1", "TCP is always faster than UDP.", "CONTRADICTED", contradiction=0.97,
              evidence="TCP is not always faster than UDP. UDP usually has lower latency."),
        claim("c2", "TCP is reliable.", "SUPPORTED", support=0.95),
    ]
    result = result_with(md, claims)
    llm = RewriteLLM("UDP usually has lower latency than TCP.")

    log = self_correct(result, "TCP vs UDP", EVIDENCE, llm, NLI, search=no_search)

    assert log["applied"] is True
    assert result["content"] == "UDP usually has lower latency than TCP. TCP is reliable."
    assert log["edits"][0]["action"] == "rewritten"
    assert "Evidence:" in llm.prompts[0] and "not always faster" in llm.prompts[0]
    assert log["after"]["reliability_score"] > log["before"]["reliability_score"]
    assert "CONTRADICTED" not in {c["status"] for c in result["claims"]["claims"]}
    assert log["original_content"] == md


def test_rewrite_that_is_still_contradicted_leads_to_removal():
    md = "TCP is always faster than UDP. TCP is reliable."
    claims = [
        claim("c1", "TCP is always faster than UDP.", "CONTRADICTED", contradiction=0.97,
              evidence="TCP is not always faster than UDP."),
        claim("c2", "TCP is reliable.", "SUPPORTED", support=0.95),
    ]
    result = result_with(md, claims)

    log = self_correct(result, "TCP", EVIDENCE,
                       RewriteLLM("TCP is always faster than UDP in networks."), NLI,
                       search=no_search)

    assert log["edits"][0]["action"] == "removed"
    assert "still contradicted" in log["edits"][0]["note"]
    assert result["content"] == "TCP is reliable."


def test_rewrite_with_invented_content_is_rejected():
    md = "TCP is always faster than UDP."
    claims = [claim("c1", "TCP is always faster than UDP.", "CONTRADICTED", contradiction=0.97,
                    evidence="TCP is not always faster than UDP.")]
    result = result_with(md, claims)

    log = self_correct(result, "TCP", EVIDENCE,
                       RewriteLLM("TCP was designed by Vint Cerf and Bob Kahn in 1974."),
                       NLI, search=no_search)

    assert "added content" in log["edits"][0]["note"]
    assert log["edits"][0]["action"] == "removed"


def test_unsupported_absolute_is_qualified():
    md = "UDP never loses packets in practice."
    claims = [claim("c1", md, "UNCERTAIN", absolute=["never"])]
    result = result_with(md, claims)

    log = self_correct(result, "UDP", [], RewriteLLM("UDP can lose packets in practice."),
                       NLI, search=no_search)

    assert result["content"] == "UDP can lose packets in practice."
    assert log["edits"][0]["action"] == "rewritten"


def test_absolute_rewrite_that_stays_absolute_is_kept_and_flagged():
    md = "UDP never loses packets in practice."
    claims = [claim("c1", md, "UNCERTAIN", absolute=["never"])]
    result = result_with(md, claims)

    log = self_correct(result, "UDP", [], RewriteLLM("UDP never ever loses packets."),
                       NLI, search=no_search)

    assert result["content"] == md
    assert log["edits"][0]["action"] == "kept"
    assert "absolute wording" in log["edits"][0]["note"]
    assert log["applied"] is False


def test_without_a_model_contradicted_sentences_are_removed():
    md = "TCP is always faster than UDP. UDP never loses packets in practice."
    claims = [
        claim("c1", "TCP is always faster than UDP.", "CONTRADICTED", contradiction=0.97,
              evidence="TCP is not always faster than UDP."),
        claim("c2", "UDP never loses packets in practice.", "UNCERTAIN", absolute=["never"]),
    ]
    result = result_with(md, claims)

    log = self_correct(result, "TCP", EVIDENCE, None, NLI, search=no_search)

    assert log["method"] == "rules"
    assert result["content"] == "UDP never loses packets in practice."
    assert [e["action"] for e in log["edits"]] == ["removed", "kept"]


def test_nothing_risky_means_nothing_changes():
    md = "TCP is reliable."
    result = result_with(md, [claim("c1", md, "SUPPORTED", support=0.95)])

    log = self_correct(result, "TCP", [], RewriteLLM("x"), NLI, search=no_search)

    assert log["attempted"] is False
    assert result["content"] == md


def test_table_rows_are_flagged_not_edited():
    md = "| Feature | TCP |\n|---|---|\n| Speed | Always faster |"
    claims = [claim("c1", "TCP (Speed): Always faster.", "CONTRADICTED", contradiction=0.9,
                    evidence="TCP is not always faster.", sentence="Speed | Always faster",
                    block="table_row")]
    result = result_with(md, claims)

    log = self_correct(result, "TCP", [], RewriteLLM("x"), NLI, search=no_search)

    assert result["content"] == md
    assert "Table cells" in log["edits"][0]["note"]


def test_unverified_answers_are_not_corrected():
    md = "TCP is always faster than UDP."
    result = result_with(md, [claim("c1", md, "NOT_VERIFIED", absolute=["always"])])
    result["verification"] = {"available": False}

    log = self_correct(result, "TCP", [], RewriteLLM("x"), NLI, search=no_search)

    assert log["attempted"] is False
    assert result["content"] == md


def test_at_most_five_sentences_are_corrected():
    sentences = [f"Protocol {i} is always the fastest." for i in range(8)]
    claims = [claim(f"c{i}", s, "UNCERTAIN", absolute=["always"]) for i, s in enumerate(sentences)]
    result = result_with(" ".join(sentences), claims)

    log = self_correct(result, "protocols", [], RewriteLLM(*["Protocol is often fast."] * 8),
                       NLI, search=no_search)

    assert len(log["edits"]) == 5


# ------------------------------------------------------------
# Regressions from real answers (qwen2.5:3b)
# ------------------------------------------------------------

from claims import extract_claims  # noqa: E402
from verification import check_consistency, claim_subject  # noqa: E402


def test_label_is_not_the_subject():
    assert claim_subject("Method Overloading: Overloaded methods differ.") == "overload"
    assert claim_subject("TCP (Speed): Slower.") == "tcp"


def test_claims_about_different_subjects_are_not_compared():
    nli = FakeNLI([("", "", P(0.0, 0.99))])  # would call anything a contradiction
    claims = [
        {"id": "c1", "text": "Method Overloading: Overloaded methods have different parameter lists."},
        {"id": "c2", "text": "Method Overriding: Overriding methods have the same parameter list."},
        {"id": "c3", "text": "TCP (Reliability): Guaranteed delivery."},
        {"id": "c4", "text": "UDP (Reliability): No delivery guarantee."},
    ]

    assert check_consistency(claims, nli) == []


def test_rewrite_that_comments_on_the_answer_is_rejected():
    md = "UDP never loses packets in practice."
    claims = [claim("c1", md, "UNCERTAIN", absolute=["never"])]
    result = result_with(md, claims)

    log = self_correct(result, "UDP", [], RewriteLLM(
        "UDP can lose packets in practice, which contradicts the statement above."),
        NLI, search=no_search)

    assert "talks about the answer" in log["edits"][0]["note"]
    assert result["content"] == md


@pytest.mark.parametrize("sentence", [
    "Misconception: Overfitting is always a bad thing.",
    "Common mistake: More data always reduces overfitting.",
    "**Myth:** TCP is always faster than UDP.",
])
def test_described_misconceptions_are_not_claims(sentence):
    result = extract_claims(sentence)

    assert result["claims"] == []
    assert result["skipped"][0]["reason"] == "misconception (stated as wrong)"


@pytest.mark.parametrize("sentence", [
    "UDP doesn't guarantee delivery of packets.",
    "UDP offers no guarantees about delivery.",
    "A stack is never empty after a push.",
])
def test_negated_or_contracted_absolutes_are_not_flagged(sentence):
    signals = extract_claims(sentence)["claims"][0]["signals"]

    assert "guarantee" not in signals["absolute_terms"]
    assert "guaranteed" not in signals["absolute_terms"]


def test_table_cells_are_not_compared_with_each_other():
    nli = FakeNLI([("", "", P(0.0, 0.99))])
    claims = [
        {"id": "c1", "text": "UDP's complexity is lower.", "block": "table_row"},
        {"id": "c2", "text": "UDP's bandwidth efficiency is higher.", "block": "table_row"},
    ]

    assert check_consistency(claims, nli) == []


def test_parts_of_one_sentence_are_not_compared():
    # Regression: a model split of one sentence was flagged as a
    # self-contradiction and the (correct) sentence was removed.
    nli = FakeNLI([("", "", P(0.0, 0.99))])
    sentence = "Model quality depends on the data, the model and generalization."
    claims = [
        {"id": "c1", "text": "Model quality depends on the data.", "source_sentence": sentence},
        {"id": "c2", "text": "Model quality depends on the model choice.", "source_sentence": sentence},
    ]

    assert check_consistency(claims, nli) == []


def test_self_contradiction_never_changes_the_answer():
    md = "Overriding has no runtime cost. Dynamic dispatch has a small runtime cost."
    claims = [
        claim("c1", "Overriding has no runtime cost.", "UNCERTAIN", support=0.1),
        claim("c2", "Dynamic dispatch has a small runtime cost.", "SUPPORTED", support=0.9),
    ]
    result = result_with(md, claims, [{"a": "c1", "b": "c2", "contradiction": 0.9}])

    log = self_correct(result, "dispatch", [], RewriteLLM("anything"), NLI, search=no_search)

    assert result["content"] == md
    assert log["attempted"] is False


def test_paraphrase_of_a_contradicted_claim_is_not_a_correction():
    # Regression: "does not affect the relative importance" was
    # "corrected" to "without affecting their relative importance",
    # which is the same error, re-checked as merely uncertain.
    md = "TCP is always faster than UDP. TCP is reliable."
    claims = [
        claim("c1", "TCP is always faster than UDP.", "CONTRADICTED", contradiction=0.97,
              evidence="TCP is not always faster than UDP."),
        claim("c2", "TCP is reliable.", "SUPPORTED", support=0.95),
    ]
    result = result_with(md, claims)

    log = self_correct(result, "TCP", EVIDENCE,
                       RewriteLLM("TCP is generally quicker than UDP."), NLI, search=no_search)

    assert "not supported by the evidence" in log["edits"][0]["note"]
    assert log["edits"][0]["action"] == "removed"
    assert result["content"] == "TCP is reliable."


def test_supported_claim_is_not_rewritten_for_a_self_contradiction():
    claims = [
        claim("c1", "Model quality depends on the training data.", "SUPPORTED", support=0.95),
        claim("c2", "Model quality depends on the data.", "SUPPORTED", support=0.97),
    ]

    assert find_problems(claims, [{"a": "c1", "b": "c2", "contradiction": 0.9}]) == {}



# ------------------------------------------------------------
# Regressions from the end-to-end evaluation
# ------------------------------------------------------------

def test_sentences_about_the_answers_code_are_not_claims():
    md = (
        "```python\ndef find_largest_number(numbers):\n    return max(numbers)\n\n"
        "def factorial(n):\n    return 1 if n <= 1 else n * factorial(n - 1)\n```\n\n"
        "The function find_largest_number takes an array of numbers as input. "
        "So, factorial(3) returns 6. "
        "Recursion needs a base case to stop."
    )

    result = extract_claims(md)

    assert [c["text"] for c in result["claims"]] == ["Recursion needs a base case to stop."]
    reasons = {s["reason"] for s in result["skipped"]}
    assert reasons == {"describes the answer's code (needs execution to check)"}


def test_weakly_contradicted_sentence_is_kept_not_removed():
    md = "So the result is wrong here. TCP is reliable."
    claims = [
        claim("c1", "So the result is wrong here.", "CONTRADICTED", contradiction=0.83,
              evidence="Something else entirely."),
        claim("c2", "TCP is reliable.", "SUPPORTED", support=0.95),
    ]
    result = result_with(md, claims)

    log = self_correct(result, "TCP", [], None, NLI, search=no_search)

    assert result["content"] == md
    assert log["edits"][0]["action"] == "kept"



@pytest.mark.parametrize("sentence", [
    "The function factorial takes one parameter, n.",
    "The program iterates through the array once, making it efficient.",
    "We start from the second element and compare each number with the largest so far.",
])
def test_walkthrough_sentences_about_the_code_are_not_claims(sentence):
    md = "```python\ndef factorial(n):\n    return 1 if n <= 1 else n * factorial(n - 1)\n```\n\n" + sentence

    result = extract_claims(md)

    assert result["claims"] == []


def test_without_code_the_same_words_are_claims():
    result = extract_claims("Binary search compares the target with the middle element.")

    assert len(result["claims"]) == 1
