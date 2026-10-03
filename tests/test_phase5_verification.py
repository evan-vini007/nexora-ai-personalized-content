"""
Phase 5: claim verification against evidence with an NLI model.

These tests use a scripted NLI model so they run without torch or the
downloaded weights. Real-model accuracy is measured separately with
tools/eval_verification.py on tests/data/verification_dev.json.
"""

import json
import os

import pytest

import answering
import verification
from app import app
from verification import decide, select_premises, verify_claims


class FakeNLI:
    """Entailment / contradiction chosen by rules on the premise text."""

    name = "nli"
    model_name = "fake-nli"
    device = "cpu"

    def __init__(self, rules=None, installed=True, one_way=None):
        # rules: [(substring in premise, substring in claim, probabilities)],
        # matched in both directions (contradictions are re-checked with
        # premise and claim swapped). one_way rules match only forward.
        self.rules = rules or []
        self.one_way = one_way or []
        self.installed = installed
        self.calls = []

    def is_installed(self):
        return self.installed

    def predict(self, pairs):
        self.calls.append(list(pairs))
        out = []
        for premise, claim in pairs:
            probs = {"entailment": 0.05, "neutral": 0.9, "contradiction": 0.05}
            for in_premise, in_claim, p in self.rules:
                if ((in_premise in premise and in_claim in claim)
                        or (in_premise in claim and in_claim in premise)):
                    probs = p
                    break
            for in_premise, in_claim, p in self.one_way:
                if in_premise in premise and in_claim in claim:
                    probs = p
                    break
            out.append(probs)
        return out


def P(e, c):
    return {"entailment": e, "neutral": round(1 - e - c, 4), "contradiction": c}


def passage(text, heading="Notes > Section", chunk_id=1):
    return {"chunk_id": chunk_id, "heading": heading, "title": "Notes",
            "text": text, "source_label": "Nexora curated notes",
            "url": "", "license": ""}


def claims_of(*texts):
    return {"claims": [{"id": f"c{i}", "text": t} for i, t in enumerate(texts, 1)]}


def no_search(query, k=3, **kwargs):
    return []


# ------------------------------------------------------------
# Premise selection
# ------------------------------------------------------------

def test_premises_are_sentences_that_share_words_with_the_claim():
    p = passage(
        "UDP is connectionless. Photosynthesis happens in leaves. "
        "UDP headers are 8 bytes."
    )

    premises = [w for w, _, _, _ in select_premises("UDP is a connectionless protocol.", [p])]

    assert premises[0] == "UDP is connectionless."
    assert "Photosynthesis happens in leaves." not in premises


def test_unrelated_passages_give_no_premises():
    p = passage("Photosynthesis happens in chloroplasts.")

    assert select_premises("TCP uses a three-way handshake.", [p]) == []


def test_list_markers_are_removed_from_premises():
    p = passage("- **UDP** is connectionless.\n- TCP is reliable.")

    premises = [w for w, _, _, _ in select_premises("UDP is connectionless.", [p])]

    assert "UDP is connectionless." in premises


def test_pronoun_sentences_get_their_topic_for_the_model():
    p = passage("It requires the array to be sorted. Its time complexity is O(log n).",
                heading="Algorithms > Binary search")

    premises = [w for w, _, _, _ in select_premises(
        "Binary search has a time complexity of O(log n).", [p])]

    assert "Binary search: Its time complexity is O(log n)." in premises


def test_no_topic_is_attached_when_the_heading_names_several_things():
    # Regression: "It" below means overfitting, so prefixing the heading
    # "Overfitting and underfitting" let it "support" a claim about
    # underfitting.
    p = passage("It is more likely when the model is very complex.",
                heading="Machine Learning > Overfitting and underfitting")

    premises = [w for w, _, _, _ in select_premises(
        "Underfitting happens when a model is too complex.", [p])]

    assert premises == ["It is more likely when the model is very complex."]


def test_topic_words_do_not_inflate_relevance():
    p = passage("It is a protocol.", heading="Networking > TCP")

    (premise, _, overlap, _), = select_premises("TCP is a protocol.", [p])

    assert premise == "TCP: It is a protocol."
    # Only "protocol" is in the original sentence; "tcp" came from the topic.
    assert overlap == 0.5


# ------------------------------------------------------------
# Decision rules
# ------------------------------------------------------------

def scored(*probabilities):
    return [(f"premise {i}", passage(f"premise {i}", heading=f"H{i}"), 0.5, p)
            for i, p in enumerate(probabilities)]


@pytest.mark.parametrize("probabilities, status", [
    ([P(0.95, 0.01)], "SUPPORTED"),
    ([P(0.65, 0.05)], "LIKELY_SUPPORTED"),
    ([P(0.05, 0.90)], "CONTRADICTED"),
    ([P(0.20, 0.30)], "UNCERTAIN"),
    ([P(0.92, 0.01), P(0.01, 0.88)], "UNCERTAIN"),       # conflicting evidence
    ([P(0.10, 0.75), P(0.40, 0.05)], "CONTRADICTED"),     # contradiction wins
    ([P(0.10, 0.76), P(0.55, 0.05)], "UNCERTAIN"),        # mixed: partly supported
])
def test_status_thresholds(probabilities, status):
    assert decide(scored(*probabilities))["status"] == status


def test_conflict_never_resolves_to_supported():
    # Regression (held-out v2): a better-matching supporting sentence
    # must not outvote a strong contradiction.
    on_topic = ("A", passage("A", heading="H1"), 0.9, P(0.67, 0.02))
    off_topic = ("B", passage("B", heading="H2"), 0.5, P(0.01, 0.97))

    assert decide([on_topic, off_topic])["status"] == "UNCERTAIN"


def test_conflict_can_resolve_to_contradicted():
    weak_support = ("A", passage("A", heading="H1"), 0.4, P(0.75, 0.02))
    strong_contra = ("B", passage("B", heading="H2"), 0.9, P(0.01, 0.97))

    assert decide([weak_support, strong_contra])["status"] == "CONTRADICTED"


def test_verdict_reports_the_premise_that_decided_it():
    verdict = decide(scored(P(0.10, 0.05), P(0.93, 0.02)))

    assert verdict["status"] == "SUPPORTED"
    assert verdict["evidence"]["text"] == "premise 1"
    assert verdict["confidence"] == 0.93
    assert "H1" in verdict["reason"]


# ------------------------------------------------------------
# verify_claims
# ------------------------------------------------------------

def test_claims_get_statuses_and_counts():
    nli = FakeNLI([
        ("not always faster", "always faster", P(0.02, 0.95)),
        ("connectionless", "connectionless", P(0.97, 0.01)),
    ])
    evidence = [passage(
        "UDP is connectionless. TCP is not always faster than UDP.")]
    data = claims_of(
        "UDP is a connectionless protocol.",
        "TCP is always faster than UDP.",
        "The Eiffel Tower is in Paris.",
    )

    summary = verify_claims(data, evidence, nli, search=no_search)

    statuses = [c["status"] for c in data["claims"]]
    assert statuses == ["SUPPORTED", "CONTRADICTED", "NOT_VERIFIED"]
    assert summary["counts"]["SUPPORTED"] == 1
    assert summary["counts"]["CONTRADICTED"] == 1
    assert summary["counts"]["NOT_VERIFIED"] == 1
    assert summary["available"] is True


def test_one_directional_contradiction_is_not_a_contradiction():
    # Regression from a real answer: a sentence about overloading
    # "contradicted" a true claim about overriding (0.94 forward, 0.24
    # backward).
    nli = FakeNLI(one_way=[("different parameter lists", "must match", P(0.02, 0.94))])
    data = claims_of("The parameter list of an overriding method must match.")
    evidence = [passage("Overloaded methods have different parameter lists.")]

    verify_claims(data, evidence, nli, search=no_search)

    claim = data["claims"][0]
    assert claim["status"] == "UNCERTAIN"
    assert claim["evidence"]["nli"]["contradiction_forward"] == 0.94
    # The fake's default (neutral) answer for the reversed pair.
    assert claim["evidence"]["nli"]["contradiction_backward"] == 0.05


def test_contradictions_are_rechecked_in_reverse():
    nli = FakeNLI([("not always faster", "always faster", P(0.02, 0.95))])
    data = claims_of("TCP is always faster than UDP.")

    verify_claims(data, [passage("TCP is not always faster than UDP.")], nli,
                  search=no_search)

    assert data["claims"][0]["status"] == "CONTRADICTED"
    assert len(nli.calls) == 2
    assert nli.calls[1] == [("TCP is always faster than UDP.",
                             "TCP is not always faster than UDP.")]


def test_sentence_about_another_subject_cannot_contradict():
    # Regression (Wikipedia): "It comes from the air into the water",
    # about oxygen in the ocean, "contradicted" a true claim about
    # photosynthesis. The premise never names the claim's subject.
    nli = FakeNLI([("comes from the air", "comes from water", P(0.01, 0.99))])
    data = claims_of("Oxygen released in photosynthesis comes from water.")
    evidence = [passage("It comes from the air into the water.",
                        heading="Oceanography > Chemical oceanography")]

    verify_claims(data, evidence, nli, search=no_search)

    assert data["claims"][0]["status"] == "UNCERTAIN"


def test_sentence_naming_the_subject_can_contradict():
    nli = FakeNLI([("UDP does not", "UDP guarantees", P(0.01, 0.98))])
    data = claims_of("UDP guarantees ordered delivery.")

    verify_claims(data, [passage("UDP does not guarantee ordered delivery.")], nli,
                  search=no_search)

    assert data["claims"][0]["status"] == "CONTRADICTED"


def test_all_pairs_are_scored_in_one_batch():
    nli = FakeNLI()
    evidence = [passage("TCP is reliable. UDP is fast. TCP uses handshakes.")]

    verify_claims(claims_of("TCP is reliable.", "UDP is fast."), evidence, nli,
                  search=no_search)

    assert len(nli.calls) == 1


def test_claim_specific_search_adds_evidence():
    nli = FakeNLI([("handshake", "handshake", P(0.9, 0.0))])

    def search(query, k=3, **kwargs):
        return [passage("TCP uses a three-way handshake.", chunk_id=7)]

    data = claims_of("TCP uses a three-way handshake.")
    verify_claims(data, [], nli, search=search)

    assert data["claims"][0]["status"] == "SUPPORTED"


def test_missing_model_leaves_every_claim_not_verified():
    data = claims_of("UDP is connectionless.", "TCP is reliable.")

    summary = verify_claims(data, [passage("UDP is connectionless.")],
                            FakeNLI(installed=False), search=no_search)

    assert {c["status"] for c in data["claims"]} == {"NOT_VERIFIED"}
    assert "not installed" in data["claims"][0]["reason"]
    assert summary["available"] is False


def test_no_claim_is_supported_without_evidence():
    # Even if the model would say "entailment" to anything, a claim with
    # no relevant passage is never marked supported.
    nli = FakeNLI([("", "", P(0.99, 0.0))])
    data = claims_of("Water boils at 100 degrees Celsius at sea level.")

    verify_claims(data, [passage("TCP uses a three-way handshake.")], nli,
                  search=no_search)

    assert data["claims"][0]["status"] == "NOT_VERIFIED"


def test_model_failure_is_reported_not_raised():
    class Broken(FakeNLI):
        def predict(self, pairs):
            raise RuntimeError("CUDA out of memory")

    data = claims_of("UDP is connectionless.")
    summary = verify_claims(data, [passage("UDP is connectionless.")], Broken(),
                            search=no_search)

    assert data["claims"][0]["status"] == "NOT_VERIFIED"
    assert "CUDA out of memory" in summary["error"]


# ------------------------------------------------------------
# Pipeline
# ------------------------------------------------------------

@pytest.fixture(autouse=True)
def empty_cache():
    answering.clear_cache()
    yield
    answering.clear_cache()


def test_generate_endpoint_returns_verified_claims(monkeypatch):
    nli = FakeNLI([("Polymorphism", "olymorphism", P(0.9, 0.02))])
    monkeypatch.setattr(answering, "get_nli", lambda: nli)

    app.config["TESTING"] = True
    data = app.test_client().post(
        "/generate", json={"topic": "What is polymorphism in Java?"}
    ).get_json()

    assert data["verification"]["available"] is True
    statuses = {c["status"] for c in data["claims"]["claims"]}
    assert statuses <= set(verification.STATUSES)
    assert "SUPPORTED" in statuses


# ------------------------------------------------------------
# Labelled set used for calibration
# ------------------------------------------------------------

def test_dev_set_is_well_formed():
    path = os.path.join(os.path.dirname(__file__), "data", "verification_dev.json")

    with open(path, encoding="utf-8") as handle:
        items = json.load(handle)["items"]

    assert len(items) >= 30
    for item in items:
        assert item["expected"] in verification.STATUSES
        for status in item.get("acceptable", []):
            assert status in verification.STATUSES
    expected = {item["expected"] for item in items}
    assert {"SUPPORTED", "CONTRADICTED", "NOT_VERIFIED"} <= expected



def test_nli_moves_to_cpu_when_the_gpu_is_out_of_memory():
    from nli import NLIModel

    model = NLIModel("unused")
    model.model = object()
    model.device = "cuda"
    calls = []

    def fake_predict(pairs):
        calls.append(model.device)
        if model.device == "cuda":
            raise RuntimeError("CUDA out of memory. Tried to allocate 20.00 MiB")
        return [{"entailment": 1.0, "neutral": 0.0, "contradiction": 0.0}]

    def fake_move():
        model.device = "cpu"

    model.load = lambda: None
    model._predict = fake_predict
    model.move_to_cpu = fake_move

    assert model.predict([("a", "b")])[0]["entailment"] == 1.0
    assert calls == ["cuda", "cpu"]


def test_nli_warm_up_and_requests_never_share_the_tokenizer():
    # The start-up warm-up and the first request run in different
    # threads; the fast tokenizer fails ("Already borrowed") if both
    # use it at once.
    import contextlib
    import threading
    import time
    from types import SimpleNamespace

    from nli import NLIModel

    model = NLIModel("unused", max_length=128)
    model.model = lambda **encoded: None
    model.device = "cpu"
    model._torch = SimpleNamespace(inference_mode=contextlib.nullcontext)
    model.load = lambda: None
    users = []

    class Batch(dict):
        def to(self, device):
            return self

    def tokenizer(*args, **kwargs):
        users.append(1)
        assert len(users) == 1, "tokenizer used by two threads at once"
        time.sleep(0.05)
        users.pop()
        return Batch()

    model.tokenizer = tokenizer

    def fake_predict(pairs):
        model.tokenizer(pairs)
        return [{"entailment": 1.0, "neutral": 0.0, "contradiction": 0.0}]

    model._predict = fake_predict
    errors = []

    def run(task):
        try:
            task()
        except AssertionError as error:
            errors.append(error)

    threads = [threading.Thread(target=run, args=(model.warm_up,))]
    threads += [threading.Thread(target=run, args=(lambda: model.predict([("a", "b")]),))
                for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
