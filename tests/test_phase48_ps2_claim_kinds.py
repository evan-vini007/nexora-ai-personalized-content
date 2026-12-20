"""PS2: facts, assumptions, opinions, inferences and unverifiable statements (claim_kinds.py).

Only facts and inferences are judged. Opinions, assumptions and
unverifiable statements are reported with their kind, never flagged and
never counted as false.
"""

import pytest

import claim_kinds
import trust
from test_phase48_ps2_contract import CONTEXT, FALSE_1, TRUE_1, TRUE_2, TRUE_3, FakeNLI


def verify(text, context=CONTEXT):
    return trust.verify_text(text, context, use_knowledge_base=False, nli=FakeNLI())


@pytest.mark.parametrize("text, kind", [
    ("Python was created by Guido van Rossum.", "fact"),
    ("Water boils at 100 degrees Celsius at sea level.", "fact"),
    ("The loop will run five times.", "fact"),                       # "will" alone is not a prediction
    ("We use loops to repeat code.", "fact"),
    ("Assume the array is sorted.", "assumption"),
    ("Suppose that the input has n elements.", "assumption"),
    ("If we consider a sorted list, binary search takes log n steps.", "assumption"),
    ("Let's say the server has 8 cores.", "assumption"),
    ("In my opinion, Python is easier than Java.", "opinion"),
    ("Recursion is a fascinating idea.", "opinion"),
    ("Haskell is overrated.", "opinion"),
    ("Therefore, the algorithm runs in linear time.", "inference"),
    ("This means that the list must be sorted first.", "inference"),
    ("The array is sorted, so binary search applies.", "inference"),
    ("The bug is probably in the parser.", "inference"),
    ("Quantum computers will probably replace laptops.", "unverifiable"),
    ("By 2045, most cars will drive themselves.", "unverifiable"),
    ("Our lab has 42 computers.", "unverifiable"),
    ("I visited the museum last year.", "unverifiable"),
])
def test_statement_kinds(text, kind):
    assert claim_kinds.classify(text) == kind


@pytest.mark.parametrize("text", [
    "The array is sorted, so that searching is fast.",               # "so that" is purpose
    "The so-called Big O notation describes growth.",
    "So far, three planets have been visited.",
])
def test_so_is_an_inference_only_as_a_conclusion(text):
    assert claim_kinds.classify(text) == "fact"


@pytest.mark.parametrize("reason, kind", [
    ("opinion", "opinion"), ("prediction", "unverifiable"), ("stated uncertainty", "unverifiable"),
    ("reported belief", "unverifiable"), ("question", None), ("code", None)])
def test_skipped_sentences_get_the_kind_of_their_skip_reason(reason, kind):
    assert claim_kinds.classify("Some sentence here.", reason) == kind


def test_an_instruction_that_states_an_assumption_is_an_assumption():
    assert claim_kinds.classify("Suppose the list is empty.", "instruction or meta text") == "assumption"


def test_opinions_and_assumptions_are_reported_but_never_judged_or_flagged():
    text = (f"{TRUE_1} In my opinion, photosynthesis is the most elegant process. "
            "Assume that photosynthesis takes place in the mitochondria of plant cells. "
            "Our school garden has 42 plants.")
    r = verify(text)
    assert [c["text"] for c in r["claims"]] == [TRUE_1]
    assert r["verdict"] == "trustworthy" and r["hallucination_probability"] == 0
    assert r["flagged_spans"] == []
    kinds = {s["classification"] for s in r["statements_set_aside"]}
    assert kinds == {"opinion", "assumption", "unverifiable"}
    assert r["statement_kinds"]["fact"] == 1 and r["statement_kinds"]["assumption"] == 1


def test_a_contradicted_inference_counts_with_a_lower_weight():
    # (no sentence the false one could contradict inside the response: only the evidence decides)
    fact = verify(f"{TRUE_2} {TRUE_3} {FALSE_1}")
    inference = verify(f"{TRUE_2} {TRUE_3} Therefore, photosynthesis takes place in the mitochondria of "
                       "plant cells.")
    claim = next(c for c in inference["claims"] if c["status"] == "CONTRADICTED")
    assert claim["classification"] == "inference"
    assert inference["verdict"] == "misleading"                     # still flagged...
    assert inference["hallucination_probability"] == pytest.approx(
        fact["hallucination_probability"] * trust.INFERENCE_WEIGHT, abs=1e-3)   # ...with half the weight
    span = next(s for s in inference["flagged_spans"] if s["type"] == "contradicted")
    assert span["classification"] == "inference" and "inference" in span["explanation"]


def test_report_annotates_claims_from_other_pipelines():
    claims = [{"id": "c1", "text": "Assume the list is sorted.", "status": "CONTRADICTED",
               "contradiction_score": 0.95, "support_score": 0.0},
              {"id": "c2", "text": "A list holds items.", "status": "SUPPORTED", "support_score": 0.95}]
    r = trust.report(claims, {"reliability_score": 50, "verification_confidence": 95}, [], {"available": True},
                     "Assume the list is sorted. A list holds items.")
    assert claims[0]["classification"] == "assumption"
    # an assumption is never counted as false, even if a verifier judged it
    assert r["hallucination_probability"] == 0 and r["flagged_spans"] == []
