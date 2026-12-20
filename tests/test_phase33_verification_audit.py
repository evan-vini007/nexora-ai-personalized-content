"""
Stabilisation audit (2026-10-20), verification fixes found with the new
labelled set tests/data/ps2_responses_v2.json (tools/eval_ps2.py):

- a premise that names the claim's subject and supports it outranks one
  that is only "about" the claim by the swapped-subject rule
- two different sources that contradict a claim decisively outweigh
  support that is only likely
- a leading "At sea level," phrase is not the claim's subject, so such
  sentences are compared by the self-consistency check
- "may never" hedges and reported beliefs are set aside, not checked
- the evidence shown for an uncertain claim is the most relevant premise

The NLI model is scripted (see test_phase5_verification.FakeNLI).
"""

import json
import os

import pytest

import trust
from claims import extract_claims, skip_reason
from test_phase5_verification import FakeNLI, P, claims_of, passage
from verification import check_consistency, claim_subject, decide, select_premises, verify_claims

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def premise(text, p, names_subject="direct", overlap=0.75, doc="d1"):
    source = {**passage(text, heading=f"About {doc}"), "doc_id": doc, "chunk_id": doc}
    return (text, source, overlap, {**p, "names_subject": names_subject})


# ------------------------------------------------------------
# Subject strength
# ------------------------------------------------------------

def test_premises_say_whether_they_name_the_subject_or_only_swap_it():
    paris = passage("Paris is the capital city of France.", chunk_id=1)
    troyes = passage("Troyes is the capital city of the Aube department in north-central France.",
                     chunk_id=2)

    found = {text: names for text, _, _, names in
             select_premises("Paris is the capital city of France.", [paris, troyes])}

    assert found["Paris is the capital city of France."] == "direct"
    assert found["Troyes is the capital city of the Aube department in north-central France."] \
        == "swapped"


def test_direct_support_is_not_overruled_by_a_swapped_subject_sentence():
    # Regression: "Troyes ... is the capital city of ... France" made
    # "Paris is the capital city of France" uncertain.
    verdict = decide([
        premise("Paris is the capital city of France.", P(0.997, 0.001)),
        premise("Troyes is the capital city of the Aube department in France.",
                P(0.01, 0.91), names_subject="swapped", doc="d2"),
    ])

    assert verdict["status"] == "SUPPORTED"


def test_swapped_subject_sentence_still_contradicts_without_direct_support():
    # The rule it came from: "Oxygen is released as a by-product of
    # photosynthesis" contradicts the nitrogen version.
    verdict = decide([
        premise("Oxygen is released as a by-product of photosynthesis.", P(0.02, 0.95),
                names_subject="swapped"),
    ])

    assert verdict["status"] == "CONTRADICTED"


def test_swapped_subject_sentence_against_swapped_support_stays_a_conflict():
    verdict = decide([
        premise("A", P(0.9, 0.01), names_subject="swapped"),
        premise("B", P(0.01, 0.95), names_subject="swapped", doc="d2"),
    ])

    assert verdict["status"] == "UNCERTAIN"


# ------------------------------------------------------------
# Decisive contradiction from two sources
# ------------------------------------------------------------

def test_two_sources_contradicting_decisively_beat_likely_support():
    # Regression: "IPv6 addresses are 64 bits long" was "supported" (0.74)
    # by a sentence about the first 64 bits of an address and
    # contradicted (1.00) by the source context and by Wikipedia.
    verdict = decide([
        premise("IPv6 can translate the network prefix (the first 64 bits of the address).",
                P(0.74, 0.03), doc="wiki-ipv6-nat"),
        premise("IPv4 addresses are 32 bits long, while IPv6 addresses are 128 bits long.",
                P(0.0, 1.0), doc="context-0"),
        premise("An IPv6 is 128 bits long.", P(0.0, 1.0), doc="wiki-ip-address"),
    ])

    assert verdict["status"] == "CONTRADICTED"
    assert "2 sources" in verdict["reason"]


def test_windows_of_one_passage_count_as_one_source():
    # Regression: NLI read "0 °C is the melting point of water" as
    # contradicting "water freezes at 0 °C" in two windows of the same
    # article. One source must not decide against weak support.
    verdict = decide([
        premise("Cryogenicists use the Kelvin scale.", P(0.89, 0.01)),
        premise("0 °C is the melting point of pure water at sea level.", P(0.0, 0.97), doc="celsius"),
        premise("Anders Celsius. 0 °C is the melting point of pure water.", P(0.01, 0.96),
                doc="celsius"),
    ])

    assert verdict["status"] == "UNCERTAIN"


def test_decisive_rule_needs_support_below_supported():
    verdict = decide([
        premise("A", P(0.9, 0.0), doc="s"),
        premise("B", P(0.0, 1.0), doc="x"),
        premise("C", P(0.0, 1.0), doc="y"),
    ])

    assert verdict["status"] == "UNCERTAIN"


# ------------------------------------------------------------
# Subjects and self-consistency
# ------------------------------------------------------------

@pytest.mark.parametrize("text, subject", [
    ("At sea level, water freezes at 50 degrees Celsius.", "water"),
    ("In Java, strings are immutable.", "string"),
    ("Water freezes at 0 degrees Celsius.", "water"),
    ("In 1991, Python was released.", "python"),
])
def test_a_leading_phrase_is_not_the_subject(text, subject):
    assert claim_subject(text) == subject


def test_a_short_sentence_keeps_its_first_word_as_subject():
    # Too little left after the phrase: it is the sentence, not a prefix.
    assert claim_subject("At sea level, it boils.") == "sea"


def test_sentences_starting_with_a_phrase_are_checked_for_contradiction():
    claims = [{"id": "c1", "text": "Water freezes at 0 degrees Celsius at sea level."},
              {"id": "c2", "text": "At sea level, water freezes at 50 degrees Celsius."}]
    nli = FakeNLI(rules=[("freezes at 0", "freezes at 50", P(0.0, 0.98))])

    conflicts = check_consistency(claims, nli)

    assert [(c["a"], c["b"]) for c in conflicts] == [("c1", "c2")]


# ------------------------------------------------------------
# Set-aside sentences
# ------------------------------------------------------------

@pytest.mark.parametrize("sentence, reason", [
    ("Historians may never agree on the single main cause of its fall.", "stated uncertainty"),
    ("We might never know who built the first wheel.", "stated uncertainty"),
    ("Some people believe sound cannot travel through water at all.", "reported belief"),
    ("Many beginners think that Java and JavaScript are the same language.", "reported belief"),
    ("It is often said that goldfish have a three-second memory.", "reported belief"),
    ("A common misconception is that bats are blind.", "reported belief"),
])
def test_hedges_and_reported_beliefs_are_set_aside(sentence, reason):
    assert skip_reason(sentence, "") == reason


@pytest.mark.parametrize("sentence", [
    "Sound travels faster in water than in air.",
    "Some programs never terminate.",
    "Many people use Python for data analysis.",
    "Binary search may require a sorted array.",
])
def test_ordinary_statements_are_still_claims(sentence):
    assert skip_reason(sentence, "") is None


def test_a_reported_belief_is_never_counted_as_false():
    text = ("Some people believe sound cannot travel through water at all. "
            "In fact, sound travels faster in water than in air.")
    data = extract_claims(text, llm=None)

    assert [c["text"] for c in data["claims"]] == [
        "In fact, sound travels faster in water than in air."]
    assert any("Some people believe" in s["text"] for s in data["skipped"])


# ------------------------------------------------------------
# Evidence shown for an uncertain claim
# ------------------------------------------------------------

def test_uncertain_claim_shows_the_most_relevant_premise():
    verdict = decide([
        premise("Another study estimates the losses of 61 metals.", P(0.19, 0.17),
                names_subject=False, overlap=0.25, doc="metals"),
        premise("The four necessary conditions are mutual exclusion and circular wait.",
                P(0.06, 0.19), overlap=0.75, doc="context-0"),
    ])

    assert verdict["status"] == "UNCERTAIN"
    assert verdict["evidence"]["text"].startswith("The four necessary conditions")


# ------------------------------------------------------------
# The labelled set and the report through /api/v1/verify's code
# ------------------------------------------------------------

def test_labelled_set_is_well_formed():
    items = json.load(open(os.path.join(ROOT, "tests", "data", "ps2_responses_v2.json"),
                           encoding="utf-8"))["items"]
    ids = [i["id"] for i in items]
    verdicts = {"trustworthy", "partially_reliable", "unverifiable", "misleading", "fabricated"}

    assert len(ids) == len(set(ids)) >= 50
    for item in items:
        assert set(item["acceptable_verdicts"]) <= verdicts
        assert item["hallucinated"] in (True, False, None)
        # a hallucinated item names its false sentences, and they occur in it
        assert bool(item["false_sentences"]) == (item["hallucinated"] is True)
        for target in item["false_sentences"] + item["set_aside"] + item["conflicting_sentences"]:
            assert target.lower() in item["response_text"].lower()


@pytest.mark.parametrize("text", ["", "```python\nprint('hi')\n```", "### Heading\n\n- \n- ",
                                  "????!!!! :) :)", None])
def test_malformed_responses_are_unverifiable_without_a_score(text):
    report = trust.verify_text(text, [None, 42], use_knowledge_base=False, nli=FakeNLI())

    assert report["classification"] == "unverifiable"
    assert report["hallucination_probability"] is None
    assert report["reliability_score"] is None


def test_odd_source_context_entries_are_ignored_not_crashed_on():
    nli = FakeNLI(rules=[("indentation to define code blocks", "indentation", P(0.97, 0.01))])
    text = "Python uses indentation to define code blocks. " * 50

    report = trust.verify_text(text, [None, 42, "Python uses indentation to define code blocks."],
                               use_knowledge_base=False, nli=nli)

    # repeated sentences are one claim, checked once
    assert report["claims_total"] == 1
    assert report["verdict"] == "trustworthy"


# ------------------------------------------------------------
# A claim opening with a pronoun (found 2026-10-21 on a real lesson)
# ------------------------------------------------------------

KANSAS = passage("The Kansas Legislature created Scott County in 1873. "
                 "At this time it was named in honor of General Winfield Scott.",
                 heading="Scott City, Kansas > History", chunk_id=7)
BINARY = passage("Binary search finds an item in a sorted array. It runs in O(log n) time.",
                 heading="Searching", chunk_id=8)


def only(*passages):
    return lambda query, k=3, **kwargs: list(passages)


def test_a_passage_about_something_else_cannot_contradict_a_pronoun_claim():
    # "They" were lambda functions; the claim's first content word "creat"
    # matched "created" in a sentence about Kansas
    nli = FakeNLI(rules=[("Legislature created", "creating", P(0.01, 0.95))])
    data = claims_of("Lambda functions are small anonymous functions.",
                     "They are used for creating small, one-time functions without a name.")

    verify_claims(data, [], nli, search=only(KANSAS))

    assert data["claims"][1]["status"] != "CONTRADICTED"


def test_a_pronoun_claim_is_contradicted_by_a_passage_on_what_it_refers_to():
    # before, only rodeo and wrestling passages ("running") were "about" it
    nli = FakeNLI(rules=[("O(log n)", "O(n squared)", P(0.01, 0.97))])
    data = claims_of("Binary search requires a sorted array.",
                     "Its running time is O(n squared).")

    verify_claims(data, [], nli, search=only(BINARY))

    assert data["claims"][1]["status"] == "CONTRADICTED"


def test_without_a_referent_a_pronoun_claim_is_handled_as_before():
    premises = select_premises("They are used for creating small functions.", [KANSAS])
    assert premises and premises[0][3] == "direct"
