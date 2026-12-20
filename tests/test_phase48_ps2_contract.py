"""PS2 report contract (I-PS2): the official verdict enum, the five-way
classification, explainable spans, per-claim verdicts, source credibility
and the methodology note.

Deterministic: a fake NLI model that entails a hypothesis found word for
word in the premise and contradicts planted false facts both ways.
"""

import pytest

import app as app_module
import trust
from reliability import calculate_reliability

OFFICIAL = {"trustworthy", "partially_reliable", "misleading", "fabricated"}
FIVE_WAY = OFFICIAL | {"unverifiable"}
SPAN_KEYS = {"text", "reason", "classification", "verification_verdict", "type", "severity", "start", "end",
             "sentence", "evidence", "source_reference", "explanation", "confidence"}


class FakeNLI:
    model_name, device, loaded = "fake-nli", "cpu", True
    FALSE = [("mitochondria", "chloroplast"), ("nitrogen", "oxygen is released")]

    def is_installed(self):
        return True

    def predict(self, pairs):
        rows = []
        for premise, hypothesis in pairs:
            h, p = hypothesis.rstrip(".").lower(), premise.lower()
            both = f"{h} {p}"
            if any(a in both and b in both for a, b in self.FALSE):
                rows.append({"entailment": 0.01, "neutral": 0.02, "contradiction": 0.97})
            elif h in p:
                rows.append({"entailment": 0.98, "neutral": 0.01, "contradiction": 0.01})
            else:
                rows.append({"entailment": 0.05, "neutral": 0.9, "contradiction": 0.05})
        return rows


CONTEXT = [
    "Photosynthesis takes place in the chloroplasts of plant cells. "
    "Oxygen is released as a by-product of photosynthesis. "
    "Chlorophyll is the green pigment that absorbs light energy."
]
TRUE_1 = "Photosynthesis takes place in the chloroplasts of plant cells."
TRUE_2 = "Oxygen is released as a by-product of photosynthesis."
TRUE_3 = "Chlorophyll is the green pigment that absorbs light energy."
FALSE_1 = "Photosynthesis takes place in the mitochondria of plant cells."


def verify(text, context=CONTEXT, kb=False):
    return trust.verify_text(text, context, use_knowledge_base=kb, nli=FakeNLI())


# ------------------------------------------------------------
# verdict (official enum) and classification (five-way)
# ------------------------------------------------------------

@pytest.mark.parametrize("text, context", [
    (f"{TRUE_1} {TRUE_2} {TRUE_3}", CONTEXT),                 # trustworthy
    (f"{TRUE_1} {TRUE_3} {FALSE_1}", CONTEXT),               # misleading
    (FALSE_1, CONTEXT),                                       # fabricated
    (f"{TRUE_1} {TRUE_2}", None),                             # nothing to check against
    ("", CONTEXT), ("```\n```", CONTEXT), ("????", CONTEXT),  # nothing to check
])
def test_verdict_is_always_one_of_the_four_official_values(text, context):
    r = verify(text, context)
    assert r["verdict"] in OFFICIAL
    assert r["classification"] in FIVE_WAY
    assert r["decision"] == trust.DECISIONS[r["classification"]]


def test_unverifiable_maps_to_partially_reliable_with_review():
    r = verify(f"{TRUE_1} {TRUE_2}", context=None)
    assert r["classification"] == "unverifiable"
    assert r["verdict"] == "partially_reliable" and r["decision"] == "review"
    assert "Check this response against a trusted source" in r["recommended_action"]


def test_no_verifier_is_unverifiable_without_a_score():
    claim = {"id": "c1", "text": "A is B.", "status": "NOT_VERIFIED"}
    r = trust.report([claim], {"reliability_score": None}, [], {"available": False, "error": "off"}, "A is B.")
    assert r["classification"] == "unverifiable" and r["verdict"] == "partially_reliable"
    assert r["hallucination_probability"] is None and r["reliability_score"] is None


def test_other_classifications_equal_the_verdict():
    assert verify(f"{TRUE_1} {TRUE_2} {TRUE_3}")["classification"] == "trustworthy"
    r = verify(f"{TRUE_1} {TRUE_3} {FALSE_1}")
    assert r["classification"] == r["verdict"] == "misleading" and r["decision"] == "reject"


# ------------------------------------------------------------
# explainable spans and claims
# ------------------------------------------------------------

def test_every_flagged_span_has_the_explainability_fields():
    r = verify(f"{TRUE_1} {FALSE_1} The Calvin cycle was mapped using radioactive carbon tracers.")
    assert r["flagged_spans"]
    for span in r["flagged_spans"]:
        assert SPAN_KEYS <= set(span)
        assert span["verification_verdict"] in ("SUPPORTED", "CONTRADICTED", "UNCERTAIN")
        assert span["classification"] in ("fact", "assumption", "opinion", "inference", "citation",
                                          "unverifiable")
        assert isinstance(span["evidence"], list) and span["explanation"]
        for item in span["evidence"]:
            assert {"text", "source", "source_type", "credibility"} <= set(item)


def test_a_contradicted_span_explains_why_and_names_its_source():
    r = verify(f"{TRUE_1} {TRUE_3} {FALSE_1}")
    span = next(s for s in r["flagged_spans"] if s["type"] == "contradicted")
    assert span["verification_verdict"] == "CONTRADICTED" and span["classification"] == "fact"
    assert span["evidence"][0]["source_type"] == "request_context"
    assert span["evidence"][0]["credibility"] == 1.0
    assert "chloroplasts" in span["evidence"][0]["text"]
    assert span["source_reference"] and "Source context 1" in span["source_reference"]
    assert "disagrees" in span["explanation"] and span["confidence"] == pytest.approx(0.97)
    assert span["recommendation"]


def test_an_unverified_span_is_uncertain_with_no_confidence():
    r = verify(f"{TRUE_1} The Calvin cycle was mapped using radioactive carbon tracers.")
    span = next(s for s in r["flagged_spans"] if s["type"] in ("unverified", "inconclusive"))
    assert span["verification_verdict"] == "UNCERTAIN"
    assert "not false" in span["explanation"] or "not counted as false" in span["explanation"]


def test_every_claim_has_a_classification_and_a_three_way_verdict():
    r = verify(f"{TRUE_1} {FALSE_1} The Calvin cycle was mapped using radioactive carbon tracers.")
    mapping = {"SUPPORTED": "SUPPORTED", "LIKELY_SUPPORTED": "SUPPORTED", "CONTRADICTED": "CONTRADICTED",
               "UNCERTAIN": "UNCERTAIN", "NOT_VERIFIED": "UNCERTAIN"}
    for claim in r["claims"]:
        assert claim["classification"] == "fact"
        assert claim["verification_verdict"] == mapping[claim["status"]]


@pytest.mark.parametrize("status, expected", [
    ("SUPPORTED", "SUPPORTED"), ("LIKELY_SUPPORTED", "SUPPORTED"), ("CONTRADICTED", "CONTRADICTED"),
    ("UNCERTAIN", "UNCERTAIN"), ("NOT_VERIFIED", "UNCERTAIN"), (None, "UNCERTAIN")])
def test_verification_verdict_mapping(status, expected):
    assert trust.verification_verdict(status) == expected


# ------------------------------------------------------------
# source credibility
# ------------------------------------------------------------

@pytest.mark.parametrize("evidence, tier", [
    ({"origin": "request"}, ("request_context", 1.0)),
    ({"chunk_id": "context-0"}, ("request_context", 1.0)),
    ({"origin": "curated"}, ("curated_notes", 0.9)),
    ({"source_label": "Simple English Wikipedia"}, ("encyclopedia", 0.75)),
    ({"origin": "user"}, ("user_upload", 0.6)),
    ({}, ("unknown", 0.5)),
])
def test_source_tiers_are_fixed_and_ordered(evidence, tier):
    assert trust.source_tier(evidence) == tier


def test_credibility_tiers_rank_the_request_context_first():
    ranks = [trust.SOURCE_TIERS[o][1] for o in ("request", "curated", "wikipedia", "user")]
    assert ranks == sorted(ranks, reverse=True) and trust.UNKNOWN_SOURCE[1] < ranks[-1]


# ------------------------------------------------------------
# methodology: heuristic, not calibrated
# ------------------------------------------------------------

def test_the_report_says_the_scores_are_not_calibrated():
    r = verify(TRUE_1)
    assert r["methodology"]["calibrated"] is False
    assert "not statistically calibrated" in r["methodology"]["note"]
    assert "1 - prod(1 - p_i)" in r["methodology"]["hallucination_probability"]


def test_hallucination_probability_follows_the_documented_formula():
    claims = [
        {"id": "c1", "text": "A is B.", "status": "CONTRADICTED", "contradiction_score": 0.9, "support_score": 0.0},
        {"id": "c2", "text": "Therefore C is D.", "status": "CONTRADICTED", "contradiction_score": 0.8,
         "support_score": 0.0},
        {"id": "c3", "text": "E is F.", "status": "SUPPORTED", "support_score": 0.95},
        {"id": "c4", "text": "G is H.", "status": "UNCERTAIN", "support_score": 0.2, "contradiction_score": 0.1},
    ]
    rel = calculate_reliability(claims, verification={"available": True})
    r = trust.report(claims, rel, [], {"available": True}, "A is B. Therefore C is D. E is F. G is H.")
    # fact 0.9, inference 0.8 x 0.5; the supported and the uncertain claim add nothing
    expected = 1 - (1 - 0.9) * (1 - 0.8 * trust.INFERENCE_WEIGHT)
    assert r["hallucination_probability"] == pytest.approx(expected, abs=1e-3)


# ------------------------------------------------------------
# the API carries the new fields
# ------------------------------------------------------------

def test_api_verify_returns_the_i_ps2_fields(monkeypatch):
    monkeypatch.setattr("api_v1.get_nli", lambda: FakeNLI())
    client = app_module.app.test_client()
    reply = client.post("/api/v1/verify", json={
        "response_text": f"{TRUE_1} {FALSE_1} In my opinion, plants are amazing.",
        "source_context": CONTEXT, "use_knowledge_base": False})
    assert reply.status_code == 200
    data = reply.get_json()
    for key in ("reliability_score", "hallucination_probability", "verdict", "classification", "decision",
                "confidence_score", "factual_consistency", "flagged_spans", "claims", "citations",
                "methodology"):
        assert key in data
    assert data["verdict"] in OFFICIAL
    assert all({"text", "reason"} <= set(s) for s in data["flagged_spans"])
    assert data["statement_kinds"]["opinion"] == 1
