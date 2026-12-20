"""PS2 contradiction detection: the deterministic entity / year / count
mismatch check (verification.mismatch).

An NLI model often stays neutral on a swapped name or date. The check
decides such a claim only when NLI was inconclusive and the premise names
the claim's subject with the same relation; it must never turn an
unrelated passage into a contradiction.
"""

import pytest

import trust
import verification


class NeutralNLI:
    """Entails word-for-word matches, otherwise neutral: never contradicts."""
    model_name, device, loaded = "neutral-nli", "cpu", True

    def is_installed(self):
        return True

    def predict(self, pairs):
        return [{"entailment": 0.98, "neutral": 0.01, "contradiction": 0.01}
                if h.rstrip(".").lower() in p.lower() else
                {"entailment": 0.05, "neutral": 0.9, "contradiction": 0.05} for p, h in pairs]


PYTHON = "Python was created by Guido van Rossum and first released in 1991."
GOSLING = "Python was created by James Gosling in 1975."


def verify(text, context):
    return trust.verify_text(text, context, use_knowledge_base=False, nli=NeutralNLI())


# ------------------------------------------------------------
# true positives
# ------------------------------------------------------------

def test_a_swapped_creator_is_contradicted_when_nli_is_inconclusive():
    r = verify(GOSLING, [PYTHON])
    [claim] = r["claims"]
    assert claim["status"] == "CONTRADICTED" and claim["contradiction_method"] == "mismatch"
    assert "Guido" in claim["reason"] and "James Gosling" in claim["reason"]
    assert r["verdict"] in ("misleading", "fabricated")
    span = next(s for s in r["flagged_spans"] if s["type"] == "contradicted")
    assert "names, dates and counts" in span["explanation"]
    assert span["confidence"] == verification.MISMATCH_CONTRADICTION


@pytest.mark.parametrize("claim, premise", [
    ("Python was created in 1975.", "Python was created in 1989 by Guido van Rossum."),
    ("Albert Einstein was born in 1890.", "Albert Einstein was born in 1879 in Ulm."),
    ("Microsoft was founded by Steve Jobs.", "Microsoft was founded by Bill Gates and Paul Allen in 1975."),
    ("The human hand has 32 bones.", "The human hand has 27 bones."),
])
def test_mismatches_on_the_same_subject_and_relation(claim, premise):
    assert verification.mismatch(claim, premise)


# ------------------------------------------------------------
# no false positives
# ------------------------------------------------------------

@pytest.mark.parametrize("claim, premise", [
    # the same agent, written differently
    ("Python was created by Guido van Rossum.", PYTHON),
    ("Python was created by van Rossum.", PYTHON),
    # creation year vs release year: different relations
    ("Python was created in 1989.", PYTHON),
    # a passage about another subject
    (GOSLING, "Java was created by James Gosling at Sun Microsystems in 1995."),
    ("Python was created by Guido van Rossum.", "Java was created by James Gosling in 1995."),
    # no shared relation
    ("Python was created in 1989.", "Python 3.0 was released in 2008."),
    # an approximate count is not a count
    ("An IPv6 address has 128 bits.", "An IPv6 address has about 64 bits for the network part."),
    # different units
    ("The hand has 27 bones.", "The hand has 5 fingers."),
    # a year the premise also gives
    ("Python was created in 1989.", "Python was created in 1989 and released in 1991."),
])
def test_no_mismatch_without_a_clear_conflict_on_the_same_subject(claim, premise):
    assert verification.mismatch(claim, premise) is None


def test_an_unrelated_passage_never_creates_a_contradiction():
    r = verify(GOSLING, ["Java was created by James Gosling at Sun Microsystems in 1995."])
    assert r["claims"][0]["status"] != "CONTRADICTED"
    assert r["verdict"] not in ("misleading", "fabricated")


def test_a_supported_claim_is_never_overridden():
    r = verify("Python was created by Guido van Rossum and first released in 1991.",
               [PYTHON + " Python was created by Guido van Rossum."])
    assert r["claims"][0]["status"] == "SUPPORTED"


def test_decide_uses_the_check_only_for_inconclusive_nli():
    passage = {"heading": "Python", "title": "Python", "chunk_id": "x"}
    neutral = {"entailment": 0.05, "neutral": 0.9, "contradiction": 0.05, "names_subject": "direct"}
    scored = [(PYTHON, passage, 0.6, neutral)]
    assert verification.decide(scored)["status"] == "UNCERTAIN"                   # no claim text: unchanged
    assert verification.decide(scored, GOSLING)["status"] == "CONTRADICTED"
    swapped = [(PYTHON, passage, 0.6, {**neutral, "names_subject": "swapped"})]
    assert verification.decide(swapped, GOSLING)["status"] == "UNCERTAIN"        # only premises naming it
    likely = [(PYTHON, passage, 0.6, {**neutral, "entailment": 0.6})]
    assert verification.decide(likely, GOSLING)["status"] == "LIKELY_SUPPORTED"  # NLI decided: kept
