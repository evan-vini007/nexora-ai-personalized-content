"""Hallucination detection and reliability scoring: regression tests.

Deterministic fixtures: a fake NLI model that entails a claim found word
for word in a premise and contradicts planted false facts, and a fixed
source context, without the knowledge base. The exact scores come from
the documented formulas (reliability.py, trust.py); the tests check the
claim-level verdicts, the overall verdict and its limits, and what reaches
the API and the page.

Also the three root causes found on real answers (qwen2.5:3b):
  1. a revised answer opened with "Sure, let's expand the answer..." -
     shown to the learner and checked as a claim
  2. "X. Is that true?" never checked the user's statement X
  3. opinions and stated uncertainty were checked as facts
"""

import pytest

import answering
import app as app_module
import trust
from claims import extract_claims, skip_reason
from prompts import revision_message, strip_preamble
from test_phase2_generation import SequenceLLM
from understanding import rule_based_analysis, statement_in


class FakeNLI:
    """
    Entails a hypothesis found word for word in the premise; contradicts
    planted false facts in either direction (the verifier confirms a
    contradiction both ways before calling a claim false).
    """

    model_name, device, loaded = "fake-nli", "cpu", True
    FALSE = [("mitochondria", "chloroplast"), ("nitrogen", "oxygen is released"), ("sun orbits", "earth orbits")]

    def is_installed(self):
        return True

    def predict(self, pairs):
        rows = []
        for premise, hypothesis in pairs:
            h, p = hypothesis.rstrip(".").lower(), premise.lower()
            both = f"{h} {p}"           # symmetric: contradictions are confirmed both ways
            if any(a in both and b in both for a, b in self.FALSE):
                rows.append({"entailment": 0.01, "neutral": 0.02, "contradiction": 0.97})
            elif h in p:
                rows.append({"entailment": 0.98, "neutral": 0.01, "contradiction": 0.01})
            else:
                rows.append({"entailment": 0.05, "neutral": 0.9, "contradiction": 0.05})
        return rows


CONTEXT = [
    "Photosynthesis takes place in the chloroplasts of plant cells. "
    "Plants use light energy to turn carbon dioxide and water into glucose. "
    "Oxygen is released as a by-product of photosynthesis. "
    "Chlorophyll is the green pigment that absorbs light energy."
]
TRUE_1 = "Photosynthesis takes place in the chloroplasts of plant cells."
TRUE_2 = "Oxygen is released as a by-product of photosynthesis."
TRUE_3 = "Chlorophyll is the green pigment that absorbs light energy."
FALSE_1 = "Photosynthesis takes place in the mitochondria of plant cells."
FALSE_2 = "Nitrogen is released as a by-product of photosynthesis."
UNSUPPORTED = "Photosynthesis was first described by Jan Ingenhousz in the year 1779."


def verify(text, context=CONTEXT, kb=False):
    return trust.verify_text(text, context, use_knowledge_base=kb, nli=FakeNLI())


def statuses(report):
    return {c["text"]: c["status"] for c in report["claims"]}


# ------------------------------------------------------------
# 1-9: CLAIM AND RESPONSE VERDICTS
# ------------------------------------------------------------

def test_1_a_supported_answer_is_trustworthy():
    r = verify(f"{TRUE_1} {TRUE_2} {TRUE_3}")
    assert set(statuses(r).values()) == {"SUPPORTED"}
    assert r["verdict"] == "trustworthy" and r["decision"] == "accept"
    assert r["reliability_score"] >= 0.8 and r["hallucination_probability"] == 0
    assert not [s for s in r["flagged_spans"] if s["type"] == "contradicted"]


def test_2_a_contradicted_claim_is_flagged_with_its_evidence():
    r = verify(FALSE_1)
    assert statuses(r)[FALSE_1] == "CONTRADICTED"
    assert r["verdict"] == "fabricated" and r["decision"] == "reject"
    assert r["hallucination_probability"] > 0.9
    span = next(s for s in r["flagged_spans"] if s["type"] == "contradicted")
    assert "mitochondria" in span["text"] and "chloroplasts" in span["evidence"][0]["text"]
    assert span["reason"]


def test_3_an_unsupported_assertion_is_not_called_false():
    r = verify(f"{TRUE_1} {UNSUPPORTED}")
    assert statuses(r)[UNSUPPORTED] in ("UNCERTAIN", "NOT_VERIFIED")
    assert r["verdict"] not in ("misleading", "fabricated")
    assert r["hallucination_probability"] == 0              # not counted as false...
    assert any("could be neither confirmed nor refuted" in l for l in r["limitations"])   # ...and said so


def test_4_a_correct_answer_with_one_false_claim_is_misleading():
    r = verify(f"{TRUE_1} {TRUE_3} {FALSE_2}")
    s = statuses(r)
    assert s[TRUE_1] == s[TRUE_3] == "SUPPORTED" and s[FALSE_2] == "CONTRADICTED"
    assert r["verdict"] == "misleading" and r["decision"] == trust.DECISIONS["misleading"]
    flagged = [x["text"] for x in r["flagged_spans"] if x["type"] == "contradicted"]
    assert flagged == [FALSE_2] or (len(flagged) == 1 and "Nitrogen" in flagged[0])
    assert "Correct or remove" in r["recommended_action"]


def test_5_opinions_and_stated_uncertainty_are_set_aside():
    text = (f"{TRUE_1} In my opinion, photosynthesis is the most elegant process in biology. "
            "Perhaps photosynthesis evolved only once in the history of life. "
            "Plant growth is expected to change in the coming decades.")
    r = verify(text)
    assert list(statuses(r)) == [TRUE_1]
    reasons = {skip_reason(s, "") for s in [
        "In my opinion, photosynthesis is the most elegant process in biology.",
        "Perhaps photosynthesis evolved only once in the history of life.",
        "Plant growth is expected to change in the coming decades."]}
    assert reasons == {"opinion", "stated uncertainty", "prediction"}
    assert r["verdict"] == "trustworthy"


def test_6_too_little_evidence_gives_no_confident_verdict():
    text = (f"{TRUE_1} Photosynthesis evolved in cyanobacteria about 2.4 billion years ago. "
            "Some deep sea bacteria use chemical energy instead of light energy. "
            "The Calvin cycle was mapped using radioactive carbon tracers.")
    r = verify(text)
    assert r["classification"] == "unverifiable"
    assert r["confidence_score"] < trust.DECIDED_MIN
    assert "Check this response against a trusted source" in r["recommended_action"]


def test_7_claims_with_different_outcomes_are_each_reported():
    r = verify(f"{TRUE_1} {FALSE_2} {UNSUPPORTED}")
    s = statuses(r)
    assert s[TRUE_1] == "SUPPORTED" and s[FALSE_2] == "CONTRADICTED"
    assert s[UNSUPPORTED] in ("UNCERTAIN", "NOT_VERIFIED")
    assert r["claims_total"] == 3 and r["claims_decided"] == 2
    assert r["verdict"] in ("misleading", "fabricated")
    assert 0 < r["reliability_score"] < 0.8


@pytest.mark.parametrize("text", ["", "   ", "### \n---\n", "```\n```"])
def test_8_empty_or_malformed_responses_have_no_score(text):
    r = verify(text)
    assert r["classification"] == "unverifiable"
    assert r["reliability_score"] is None and r["hallucination_probability"] is None
    assert any("not a sign that the response is correct" in l for l in r["limitations"])


def test_8_the_api_rejects_an_empty_response():
    client = app_module.app.test_client()
    assert client.post("/api/v1/verify", json={"response_text": ""}).status_code == 400


def test_9_valid_claims_without_any_evidence_are_unverifiable_not_trustworthy():
    r = verify(f"{TRUE_1} {TRUE_2}", context=None, kb=False)
    assert r["classification"] == "unverifiable" and r["decision"] != "accept"
    assert r["hallucination_probability"] == 0 and r["reliability_score"] is not None
    assert r["limitations"]


def test_the_two_scores_are_separate_measures():
    # same reliability family, different meaning: one contradicted claim of
    # five drops reliability a little but makes a hallucination near certain
    r = verify(f"{TRUE_1} {TRUE_2} {TRUE_3} {FALSE_2}")
    assert r["hallucination_probability"] > 0.9
    assert r["reliability_score"] > 0.5
    assert round(r["reliability_score"] + r["hallucination_probability"], 2) != 1.0


# ------------------------------------------------------------
# ROOT CAUSE 1: THE REVISION PREAMBLE
# ------------------------------------------------------------

PREAMBLE = ("Sure, let's expand the answer to cover more details and provide a clearer explanation "
            "for a beginner learner.")


def test_a_revision_preamble_is_removed_from_the_answer():
    text = f"{PREAMBLE}\n\n### What is Photosynthesis?\n{TRUE_1}"
    assert strip_preamble(text).startswith("### What is Photosynthesis?")
    revised = "Sure, here's a revised version:\n\nPhotosynthesis happens in chloroplasts."
    assert strip_preamble(revised) == "Photosynthesis happens in chloroplasts."


def test_an_answer_that_opens_with_sure_and_a_fact_is_kept():
    text = "Sure, photosynthesis happens in the chloroplasts of plant cells.\n\nMore detail."
    assert strip_preamble(text) == text


def test_the_revision_prompt_asks_for_the_answer_only():
    assert "no greeting and no comment about the revision" in revision_message(["Too short."])


def test_a_revised_answer_reaches_the_learner_without_its_preamble():
    short = "Polymorphism lets one interface have many forms. " * 20
    revised = f"{PREAMBLE}\n\n" + "Polymorphism lets objects of different classes respond to one call. " * 45
    llm = SequenceLLM([short, revised], classification={
        "domain": "Computer Science", "subdomain": "OOP", "subject": "polymorphism",
        "difficulty": "basic", "intent": "definition"})
    answering.clear_cache()
    result = answering.answer_question("What is polymorphism in Java?", {"level": "advanced"}, llm=llm)
    assert result["generator"]["revised_for_requirements"] is True
    assert not result["content"].startswith("Sure")
    assert all("let's expand" not in c["text"] for c in result["claims"]["claims"])


def test_conversational_openings_are_never_claims():
    claims = extract_claims(f"{PREAMBLE} {TRUE_1}")
    assert [c["text"] for c in claims["claims"]] == [TRUE_1]


# ------------------------------------------------------------
# ROOT CAUSE 2: A STATEMENT INSIDE A QUESTION
# ------------------------------------------------------------

@pytest.mark.parametrize("question, statement", [
    ("The Sun orbits the Earth once a year. Is that true?", "The Sun orbits the Earth once a year."),
    ("Is it true that bats are blind?", "Bats are blind."),
    ("True or false: water boils at 50 C at sea level.", "Water boils at 50 C at sea level."),
    ("TCP is always faster than UDP.", "TCP is always faster than UDP."),
    ("What is photosynthesis?", ""),
    ("How does it work? Is that right?", ""),
])
def test_the_statement_to_check_is_found(question, statement):
    assert statement_in(question) == statement
    assert (rule_based_analysis(question)["intent"] == "claim_assessment") == bool(statement)


def test_a_false_statement_inside_a_question_is_checked(monkeypatch):
    monkeypatch.setattr(answering, "get_nli", lambda: FakeNLI())
    monkeypatch.setattr(answering, "retrieve_evidence", lambda q: ([{
        "text": "The Earth orbits the Sun once a year.", "title": "Solar System", "source_label": "Notes",
        "term_coverage": 1.0}], None))
    answering.clear_cache()
    data = app_module.app.test_client().post(
        "/generate", json={"topic": "The Sun orbits the Earth once a year. Is that true?"}).get_json()
    check = data["input_claim_analysis"]["evidence_check"]
    assert check["text"] == "The Sun orbits the Earth once a year."
    assert check["status"] == "CONTRADICTED"


# ------------------------------------------------------------
# 10 (API part): THE REPORT THE PAGE RENDERS
# ------------------------------------------------------------

def test_the_answer_carries_the_full_report_for_the_page(monkeypatch):
    monkeypatch.setattr(answering, "get_nli", lambda: FakeNLI())
    answering.clear_cache()
    data = app_module.app.test_client().post("/generate", json={"topic": "What is photosynthesis?"}).get_json()
    level = data["preferences"]["level"]
    variant = data["variants"][level] if data.get("variants") else data
    report = (variant.get("reliability") or data["reliability"])["validation"]
    for key in ("verdict", "decision", "verdict_reason", "recommended_action", "limitations",
                "reliability_score", "hallucination_probability", "confidence_score",
                "flagged_spans", "claims_total", "claims_decided", "counts"):
        assert key in report


# ------------------------------------------------------------
# FOUND ON A REAL ANSWER: COMPOUND SENTENCES
# ------------------------------------------------------------

COMPOUND = ("Using the energy from sunlight, the leaf converts these ingredients into glucose, "
            "which it uses for energy, and releases oxygen into the air.")
RESPIRATION = ["Glucose is used in respiration to release energy in cells. "
               "It is stored in the form of starch."]


class WholeSentenceNLI(FakeNLI):
    """Contradicts the whole compound sentence with the respiration passage, none of its parts
    (what deberta did on the real answer)."""

    def predict(self, pairs):
        rows = []
        for premise, hypothesis in pairs:
            both = f"{premise} {hypothesis}".lower()
            whole = "which it uses for energy" in both and "respiration" in both
            rows.append({"entailment": 0.05, "neutral": 0.16, "contradiction": 0.79} if whole else
                        {"entailment": 0.05, "neutral": 0.9, "contradiction": 0.05})
        return rows


def test_a_compound_sentence_is_not_false_when_none_of_its_parts_is():
    r = trust.verify_text(COMPOUND, RESPIRATION, use_knowledge_base=False, nli=WholeSentenceNLI())
    claim = r["claims"][0]
    assert claim["status"] == "UNCERTAIN"
    assert "joins several statements" in claim["reason"]
    assert r["verdict"] not in ("misleading", "fabricated")


def test_a_false_part_of_a_compound_sentence_is_still_caught():
    text = "Photosynthesis takes place in the mitochondria of plant cells, and oxygen leaves the leaf."
    r = verify(text)
    claim = r["claims"][0]
    assert claim["status"] == "CONTRADICTED"
    assert "mitochondria" in claim["reason"] and r["verdict"] in ("misleading", "fabricated")


def test_simple_contradicted_claims_are_not_rechecked():
    r = verify(FALSE_1)
    assert r["claims"][0]["status"] == "CONTRADICTED"
    assert "contradicted part" not in r["claims"][0]["reason"]
