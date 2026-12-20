"""Content verification of text from any source (backend/content_check.py):
claims checked against the local evidence one by one, five statuses with
their meaning, corrections only from evidence (a rewrite that is verified
again, else the evidence quoted), input limits, a bounded queue, and checks
stored per learner.
"""

import json
import threading

import pytest

import app as app_module
import config
import content_check
import identity
from llm import LLMResult

FACTS = [
    "Photosynthesis takes place in the chloroplasts of plant cells.",
    "Oxygen is released as a by-product of photosynthesis.",
    "Plants absorb carbon dioxide from the air.",
]


def passage(text, n=0):
    return {"chunk_id": f"kb-{n}", "doc_id": f"kb-{n}", "title": "Photosynthesis", "heading": "Photosynthesis",
            "text": text, "source_label": "Simple English Wikipedia: Photosynthesis", "origin": "wikipedia",
            "url": "https://simple.wikipedia.org/wiki/Photosynthesis", "license": "CC BY-SA",
            "term_coverage": 1.0, "matched_terms": [], "method": "bm25"}


class EvidenceNLI:
    """Entails a claim that a passage states word for word; contradicts planted false facts."""
    model_name, device, loaded = "fake-nli", "cpu", True

    def __init__(self, installed=True):
        self.installed = installed

    def is_installed(self):
        return self.installed

    def predict(self, pairs):
        rows = []
        for premise, hypothesis in pairs:
            h = hypothesis.rstrip(".").lower()
            joined = f"{h} {premise.lower()}"
            if "mitochondria" in joined and "chloroplast" in joined:
                rows.append({"entailment": 0.01, "neutral": 0.02, "contradiction": 0.97})
            elif "nitrogen" in joined and "oxygen is released" in joined:
                rows.append({"entailment": 0.01, "neutral": 0.02, "contradiction": 0.96})
            elif h and h in premise.lower():
                rows.append({"entailment": 0.97, "neutral": 0.02, "contradiction": 0.01})
            else:
                rows.append({"entailment": 0.04, "neutral": 0.92, "contradiction": 0.04})
        return rows


class RewriteLLM:
    """The local model's sentence rewrite (correction.rewrite_sentence), scripted."""
    name, model = "fake", "fake-model"

    def __init__(self, sentence):
        self.sentence = sentence
        self.calls = 0

    def is_available(self):
        return True

    def chat(self, messages, **kwargs):
        self.calls += 1
        return LLMResult(text=json.dumps({"sentence": self.sentence}), model="fake-model", latency_ms=5)


@pytest.fixture(autouse=True)
def evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    found = [passage(f, n) for n, f in enumerate(FACTS)]
    monkeypatch.setattr(content_check.evidence_layer, "search",
                        lambda query, k=5, min_coverage=None: list(found))
    monkeypatch.setattr(content_check.evidence_layer, "title_passages", lambda name, query, k=3: [])
    return found


def run(text, llm=None, corrections=True):
    return content_check.check(text, llm=llm, nli=EvidenceNLI(), corrections=corrections)


def statuses(result):
    return {c["text"]: c["status"] for c in result["claims"]}


# ------------------------------------------------------------
# CLASSIFICATION
# ------------------------------------------------------------

def test_correct_content_is_verified_claim_by_claim():
    result = run(" ".join(FACTS))
    assert result["summary"]["claims"] == 3 and result["summary"]["contradicted"] == 0
    assert set(statuses(result).values()) == {"VERIFIED"}
    assert result["verdict"] == "trustworthy"
    assert all(c["evidence"]["source"].startswith("Simple English Wikipedia") for c in result["claims"])


def test_a_contradicted_claim_is_flagged_with_its_evidence():
    result = run("Photosynthesis takes place in the mitochondria of plant cells. " + FACTS[1])
    flagged = [c for c in result["claims"] if c["status"] == "CONTRADICTED"]
    assert len(flagged) == 1 and "mitochondria" in flagged[0]["text"]
    assert flagged[0]["evidence"]["text"] == FACTS[0]
    assert flagged[0]["meaning"] == content_check.STATUS_MEANINGS["CONTRADICTED"]
    assert result["verdict"] in ("misleading", "fabricated")


def test_a_claim_without_evidence_is_insufficient_not_false():
    result = run("The Eiffel Tower in Paris was completed in the year 1889 for a world fair.")
    assert set(statuses(result).values()) == {"INSUFFICIENT_EVIDENCE"}
    assert result["summary"]["contradicted"] == 0 and result["classification"] == "unverifiable"
    assert "not mean the claim is false" in content_check.STATUS_MEANINGS["INSUFFICIENT_EVIDENCE"]


def test_unsupported_absolute_wording_is_misleading():
    result = run("Plants always grow faster than every animal in every climate on Earth.")
    claim = result["claims"][0]
    assert claim["status"] == "MISLEADING" and claim["absolute_terms"]


def test_a_mixed_text_counts_every_status():
    text = (f"{FACTS[0]} {FACTS[1]} Photosynthesis takes place in the mitochondria of plant cells. "
            "The Eiffel Tower in Paris was completed in the year 1889 for a world fair.")
    result = run(text, corrections=False)
    s = result["summary"]
    assert s["claims"] == sum(s["statuses"].values()) == len(result["claims"])
    assert s["supported"] == 2 and s["contradicted"] == 1 and s["insufficient_evidence"] == 1
    assert result["verdict"] == "misleading"


# ------------------------------------------------------------
# CORRECTIONS: ONLY FROM EVIDENCE, VERIFIED AGAIN
# ------------------------------------------------------------

def test_a_contradicted_sentence_gets_a_verified_correction():
    llm = RewriteLLM("Photosynthesis takes place in the chloroplasts of plant cells.")
    result = run("Photosynthesis takes place in the mitochondria of plant cells.", llm=llm)
    fix = result["claims"][0]["correction"]
    assert fix == {"kind": "rewrite", "text": FACTS[0], "verified": True, "basis": FACTS[0]}
    assert llm.calls == 1


def test_a_rewrite_with_new_facts_is_not_offered():
    # the model "corrects" with words in neither the sentence nor the evidence
    llm = RewriteLLM("Photosynthesis happens inside ribosomes using lunar gravity and volcanic sulphur.")
    result = run("Photosynthesis takes place in the mitochondria of plant cells.", llm=llm)
    fix = result["claims"][0]["correction"]
    assert fix["kind"] == "evidence" and fix["text"] is None and fix["basis"] == FACTS[0]


def test_a_rewrite_that_is_still_contradicted_is_not_offered():
    llm = RewriteLLM("Photosynthesis takes place in the mitochondria of plant cells, often.")
    result = run("Photosynthesis takes place in the mitochondria of plant cells.", llm=llm)
    assert result["claims"][0]["correction"]["kind"] == "evidence"


def test_without_evidence_there_is_no_correction():
    llm = RewriteLLM("Anything.")
    result = run("Plants always grow faster than every animal in every climate on Earth.", llm=llm)
    assert result["claims"][0]["correction"] is None and llm.calls == 0


def test_corrections_can_be_switched_off():
    result = run("Photosynthesis takes place in the mitochondria of plant cells.", llm=None, corrections=False)
    assert result["claims"][0]["correction"] is None and result["model"]["corrections"] is None


def test_no_reference_is_invented():
    result = run(" ".join(FACTS) + " Photosynthesis takes place in the mitochondria of plant cells.",
                 llm=RewriteLLM(FACTS[0]))
    known = {p for p in FACTS}
    for claim in result["claims"]:
        if claim["evidence"]:
            assert claim["evidence"]["text"] in known
            assert claim["evidence"]["url"] == "https://simple.wikipedia.org/wiki/Photosynthesis"


# ------------------------------------------------------------
# INPUT, LIMITS, FAILURES
# ------------------------------------------------------------

@pytest.mark.parametrize("text, status, reason", [
    ("", 400, "empty"), ("   ", 400, "empty"), (None, 400, "empty"), ("Too short.", 400, "too_short"),
    ("A plant is green. " * 2000, 413, "too_long"),
], ids=["empty", "spaces", "none", "too-short", "too-long"])
def test_bad_input_is_refused_with_a_reason(text, status, reason):
    with pytest.raises(content_check.CheckError) as refused:
        run(text)
    assert refused.value.status == status and refused.value.reason == reason


def test_without_the_verifier_nothing_is_checked():
    with pytest.raises(content_check.CheckError) as refused:
        content_check.check(" ".join(FACTS), nli=EvidenceNLI(installed=False))
    assert refused.value.status == 503 and refused.value.reason == "verifier_unavailable"


def test_a_full_queue_answers_busy(monkeypatch):
    monkeypatch.setattr(content_check, "MAX_WAITING", 0)
    with pytest.raises(content_check.CheckError) as refused:
        run(" ".join(FACTS))
    assert refused.value.status == 503 and refused.value.reason == "busy"


def test_concurrent_checks_each_get_their_own_result():
    results, errors = {}, []

    def one(name, text):
        try:
            with identity.acting_as(name):
                results[name] = run(text, corrections=False)
        except Exception as error:  # noqa: BLE001
            errors.append(error)
    threads = [threading.Thread(target=one, args=("guest-" + "a" * 32, " ".join(FACTS))),
               threading.Thread(target=one, args=("guest-" + "b" * 32,
                                                  "Photosynthesis takes place in the mitochondria of plant cells."))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not errors
    assert results["guest-" + "a" * 32]["verdict"] == "trustworthy"
    assert results["guest-" + "b" * 32]["summary"]["contradicted"] == 1


# ------------------------------------------------------------
# STORED PER LEARNER
# ------------------------------------------------------------

def test_a_check_is_stored_for_its_owner_only():
    me, other = "guest-" + "c" * 32, "guest-" + "d" * 32
    with identity.acting_as(me):
        made = run(" ".join(FACTS), corrections=False)
        assert content_check.get(made["id"])["verdict"] == "trustworthy"
        assert [c["id"] for c in content_check.history()] == [made["id"]]
    with identity.acting_as(other):
        assert content_check.get(made["id"]) is None
        assert content_check.history() == []
        assert content_check.delete(made["id"]) is False
    with identity.acting_as(me):
        assert content_check.delete(made["id"]) is True and content_check.history() == []


def test_the_routes(monkeypatch):
    monkeypatch.setattr("api_v1.get_nli", lambda: EvidenceNLI())
    monkeypatch.setattr("api_v1.get_backend", lambda: RewriteLLM(FACTS[0]))
    web = app_module.app.test_client()
    made = web.post("/api/v1/content-checks", json={"text": "Photosynthesis takes place in the mitochondria of "
                                                            "plant cells. " + FACTS[1]})
    assert made.status_code == 201
    body = made.get_json()
    assert body["summary"]["contradicted"] == 1 and body["claims"][0]["correction"]["kind"] == "rewrite"
    assert web.get("/api/v1/content-checks").get_json()["checks"][0]["id"] == body["id"]
    assert web.get(f"/api/v1/content-checks/{body['id']}").get_json()["text"].startswith("Photosynthesis")
    assert web.post("/api/v1/content-checks", json={"text": ""}).status_code == 400
    assert web.post("/api/v1/content-checks", json={"text": "x" * 20001}).status_code == 413
    assert web.delete(f"/api/v1/content-checks/{body['id']}").status_code == 200
    assert web.get(f"/api/v1/content-checks/{body['id']}").status_code == 404
