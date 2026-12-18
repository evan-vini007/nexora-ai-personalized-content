"""
Phase 6: reliability and verification confidence from verified claims.
"""

import pytest

import answering
from app import app
from reliability import calculate_reliability, claim_probability
from verification import check_consistency

from test_phase5_verification import FakeNLI, P, passage


AVAILABLE = {"available": True}


def claim(cid, status, support=None, contradiction=None, absolute=None):
    return {
        "id": cid, "text": f"claim {cid}", "status": status,
        "support_score": support, "contradiction_score": contradiction,
        "signals": {"absolute_terms": absolute or []},
    }


def factor(result, key):
    return next(f for f in result["factors"] if f["key"] == key)


# ------------------------------------------------------------
# Per-claim probability
# ------------------------------------------------------------

@pytest.mark.parametrize("c, expected", [
    (claim("a", "SUPPORTED", 0.96, 0.01), 0.96),
    (claim("a", "LIKELY_SUPPORTED", 0.62, 0.05), 0.62),
    (claim("a", "CONTRADICTED", 0.02, 0.97), 0.03),
    (claim("a", "UNCERTAIN", 0.20, 0.10), 0.5),
    (claim("a", "NOT_VERIFIED"), 0.5),
])
def test_claim_probability(c, expected):
    assert claim_probability(c) == pytest.approx(expected)


# ------------------------------------------------------------
# Scores
# ------------------------------------------------------------

def test_fully_supported_answer():
    result = calculate_reliability(
        [claim("a", "SUPPORTED", 0.98, 0.0), claim("b", "SUPPORTED", 0.94, 0.01)],
        AVAILABLE)

    assert result["reliability_score"] == 96
    assert result["verification_confidence"] == 96
    assert result["verification_label"] == "Well verified"
    assert result["risk_level"] == "LOW"


def test_nothing_checkable_is_neither_reliable_nor_confident():
    result = calculate_reliability(
        [claim("a", "NOT_VERIFIED"), claim("b", "NOT_VERIFIED")], AVAILABLE)

    assert result["reliability_score"] == 50
    assert result["verification_confidence"] == 0
    assert result["verification_label"] == "Insufficient evidence"
    # Not knowing is not the same as being probably wrong.
    assert result["risk_level"] == "INSUFFICIENT_EVIDENCE"


def test_low_reliability_among_checked_claims_is_high_risk():
    result = calculate_reliability(
        [claim("a", "CONTRADICTED", 0.0, 0.95), claim("b", "CONTRADICTED", 0.01, 0.9)],
        AVAILABLE)

    assert result["risk_level"] == "HIGH"


def test_a_contradicted_claim_is_never_low_risk():
    claims = [claim(str(i), "SUPPORTED", 0.99, 0.0) for i in range(9)]
    claims.append(claim("x", "CONTRADICTED", 0.01, 0.95))

    result = calculate_reliability(claims, AVAILABLE)

    assert result["reliability_score"] == 90
    assert result["risk_level"] == "MEDIUM"
    assert any("contradicted" in w for w in result["warnings"])


def test_self_contradiction_caps_the_weaker_claim():
    claims = [claim("a", "SUPPORTED", 0.95, 0.0), claim("b", "UNCERTAIN", 0.1, 0.1)]
    conflicts = [{"a": "a", "b": "b", "contradiction": 0.9}]

    with_conflict = calculate_reliability(claims, AVAILABLE, conflicts)
    without = calculate_reliability(claims, AVAILABLE)

    # b drops from 0.5 to 0.05: (0.95 + 0.05) / 2
    assert with_conflict["reliability_score"] == 50
    assert without["reliability_score"] == 72
    assert factor(with_conflict, "consistency")["value"] == 0.0


def test_no_claims_means_no_score():
    result = calculate_reliability([], AVAILABLE)

    assert result["reliability_score"] is None
    assert result["risk_level"] == "UNVERIFIED"


def test_unavailable_verification_means_no_score():
    result = calculate_reliability(
        [claim("a", "NOT_VERIFIED")],
        {"available": False, "error": "The verification model is not installed."})

    assert result["reliability_score"] is None
    assert result["verification_confidence"] == 0
    assert "not installed" in result["warnings"][0]


# ------------------------------------------------------------
# Factors and warnings
# ------------------------------------------------------------

def test_factors_are_real_ratios():
    claims = [
        claim("a", "SUPPORTED", 0.9, 0.0),
        claim("b", "UNCERTAIN", 0.2, 0.1, absolute=["always"]),
        claim("c", "NOT_VERIFIED"),
        claim("d", "CONTRADICTED", 0.0, 0.9),
    ]

    result = calculate_reliability(claims, AVAILABLE)

    assert factor(result, "coverage")["value"] == 0.75
    assert factor(result, "supported")["value"] == 0.25
    assert factor(result, "contradiction_free")["value"] == 0.75
    assert factor(result, "qualified_wording")["value"] == 0.75
    assert factor(result, "consistency")["value"] == 1.0


def test_code_and_calculation_factors_are_empty_without_such_checks():
    result = calculate_reliability([claim("a", "SUPPORTED", 0.9, 0.0)], AVAILABLE)

    assert factor(result, "calculations")["value"] is None
    assert factor(result, "calculations")["detail"] == "no calculation to check"
    assert factor(result, "code")["value"] is None
    assert factor(result, "code")["detail"] == "no code to run"


def test_supported_absolute_claims_are_not_penalised():
    result = calculate_reliability(
        [claim("a", "SUPPORTED", 0.95, 0.0, absolute=["never"])], AVAILABLE)

    assert factor(result, "qualified_wording")["value"] == 1.0


def test_truncated_answer_is_warned_about():
    result = calculate_reliability(
        [claim("a", "SUPPORTED", 0.9, 0.0)], AVAILABLE,
        generator={"truncated": True})

    assert any("length limit" in w for w in result["warnings"])


# ------------------------------------------------------------
# Internal consistency check
# ------------------------------------------------------------

def test_mutually_contradicting_claims_are_found():
    nli = FakeNLI([("no runtime overhead", "runtime overhead cost", P(0.0, 0.95))])
    claims = [
        {"id": "c1", "text": "Method overriding has no runtime overhead."},
        {"id": "c2", "text": "Method overriding has a runtime overhead cost."},
        {"id": "c3", "text": "Photosynthesis happens in chloroplasts."},
    ]

    conflicts = check_consistency(claims, nli)

    assert conflicts == [{"a": "c1", "b": "c2", "contradiction": 0.95}]
    assert claims[0]["conflicts_with"] == ["c2"]
    assert "conflicts_with" not in claims[2]


def test_one_directional_conflict_between_claims_is_ignored():
    nli = FakeNLI(one_way=[("no runtime overhead", "runtime overhead cost", P(0.0, 0.95))])
    claims = [
        {"id": "c1", "text": "Method overriding has no runtime overhead."},
        {"id": "c2", "text": "Method overriding has a runtime overhead cost."},
    ]

    assert check_consistency(claims, nli) == []


def test_unrelated_claims_are_not_compared():
    nli = FakeNLI()
    claims = [
        {"id": "c1", "text": "TCP uses a three-way handshake."},
        {"id": "c2", "text": "Photosynthesis happens in chloroplasts."},
    ]

    assert check_consistency(claims, nli) == []
    assert nli.calls == []


# ------------------------------------------------------------
# Pipeline
# ------------------------------------------------------------

@pytest.fixture(autouse=True)
def empty_cache():
    answering.clear_cache()
    yield
    answering.clear_cache()


def test_user_statement_is_checked_against_evidence(monkeypatch):
    nli = FakeNLI([("not always faster", "always faster", P(0.01, 0.97))])
    monkeypatch.setattr(answering, "get_nli", lambda: nli)

    app.config["TESTING"] = True
    data = app.test_client().post(
        "/generate", json={"topic": "TCP is always faster than UDP."}
    ).get_json()

    check = data["input_claim_analysis"]["evidence_check"]

    assert check["status"] == "CONTRADICTED"
    assert check["evidence"]["text"]


def test_questions_have_no_statement_check():
    app.config["TESTING"] = True
    data = app.test_client().post(
        "/generate", json={"topic": "What is TCP?"}
    ).get_json()

    assert data["input_claim_analysis"]["evidence_check"] is None


def test_verified_answer_gets_a_score_from_its_claims(monkeypatch):
    nli = FakeNLI([("Inheritance", "nheritance", P(0.9, 0.0))])
    monkeypatch.setattr(answering, "get_nli", lambda: nli)

    app.config["TESTING"] = True
    data = app.test_client().post(
        "/generate", json={"topic": "What is inheritance in Java?"}
    ).get_json()

    reliability = data["reliability"]

    assert isinstance(reliability["reliability_score"], int)
    assert reliability["claims_total"] == len(data["claims"]["claims"])
    assert {f["key"] for f in reliability["factors"]} >= {
        "coverage", "supported", "contradiction_free", "consistency"}


def test_an_offline_answer_from_evidence_is_never_scored_unverified():
    # no model, no NLI: the answer quotes reference passages; its claims
    # are listed but nothing is scored without verification
    app.config["TESTING"] = True
    data = app.test_client().post(
        "/generate", json={"topic": "Explain photosynthesis"}
    ).get_json()

    assert data["generator"]["backend"] == "evidence"
    assert all(c["status"] == "NOT_VERIFIED" for c in data["claims"]["claims"])
    assert data["reliability_score"] is None
