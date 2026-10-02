# ============================================================
# NEXORA - RELIABILITY ENGINE
# ============================================================
#
# Turns per-claim verification results into two separate numbers.
# The reasoning behind every rule is in RELIABILITY.md.
#
# RELIABILITY: the expected share of the answer's claims that are
# correct. Each claim gets a probability of being correct:
#
#   SUPPORTED / LIKELY_SUPPORTED  -> its entailment probability
#   CONTRADICTED                  -> 1 - its contradiction probability
#   UNCERTAIN / NOT_VERIFIED      -> 0.5: nothing is known either way,
#                                    so the claim is neither credited
#                                    nor condemned
#
# and two claims of the answer that contradict each other cannot both
# be true, so their probabilities are capped to add up to at most 1.
#
# VERIFICATION CONFIDENCE: how much of the answer the evidence could
# actually decide. Each claim contributes the strength of the strongest
# verdict it received (0 if it could not be checked at all).
#
# The two are reported separately on purpose: an answer can look
# reliable only because almost nothing in it could be checked.

UNKNOWN_PROBABILITY = 0.5

# Risk bands on reliability.
LOW_RISK_MIN = 0.80
MEDIUM_RISK_MIN = 0.60

# Labels on verification confidence.
WELL_VERIFIED_MIN = 0.70
PARTLY_VERIFIED_MIN = 0.40

POSITIVE = ("SUPPORTED", "LIKELY_SUPPORTED")
CHECKED = ("SUPPORTED", "LIKELY_SUPPORTED", "UNCERTAIN", "CONTRADICTED")


def claim_probability(claim):
    """Estimated probability that a single claim is correct."""

    status = claim.get("status")

    if status in POSITIVE:
        return claim.get("support_score") or UNKNOWN_PROBABILITY

    if status == "CONTRADICTED":
        return 1 - (claim.get("contradiction_score") or 0)

    return UNKNOWN_PROBABILITY


def claim_decisiveness(claim):
    """How clearly the evidence decided this claim (0 = not at all)."""

    if claim.get("status") not in CHECKED:
        return 0.0

    return max(claim.get("support_score") or 0, claim.get("contradiction_score") or 0)


def apply_consistency(claims, probabilities, conflicts):
    """
    For each pair of mutually contradicting claims, at most one is true:
    p(a) + p(b) <= 1. The claim with weaker evidence is lowered.
    """

    index = {c["id"]: i for i, c in enumerate(claims)}

    for conflict in conflicts:
        a, b = index.get(conflict["a"]), index.get(conflict["b"])
        if a is None or b is None:
            continue

        excess = probabilities[a] + probabilities[b] - 1
        if excess <= 0:
            continue

        weaker = a if claim_decisiveness(claims[a]) < claim_decisiveness(claims[b]) else b
        probabilities[weaker] = max(0.0, probabilities[weaker] - excess)

    return probabilities


def exact_factor(claims, check, key, label, noun, nothing):
    """Share of the deterministic checks of one kind that passed."""

    items = [c for c in claims if c.get("check") == check]
    decided = [c for c in items if c.get("status") in ("SUPPORTED", "CONTRADICTED")]
    passed = sum(1 for c in decided if c["status"] == "SUPPORTED")

    if not items:
        detail = nothing
    elif not decided:
        detail = f"{len(items)} {noun}{'s' if len(items) != 1 else ''} could not be run"
    else:
        detail = f"{passed} of {len(decided)} {noun}{'s' if len(decided) != 1 else ''} passed"

    return {"key": key, "label": label, "value": _ratio(passed, len(decided)), "detail": detail}


def exact_factors(claims):
    return [
        exact_factor(claims, "calculation", "calculations", "Calculations correct",
                     "calculation", "no calculation to check"),
        exact_factor(claims, "code", "code", "Code runs",
                     "code check", "no code to run"),
    ]


def _ratio(numerator, denominator):
    return round(numerator / denominator, 3) if denominator else None


def calculate_reliability(claims, verification=None, conflicts=None, generator=None):
    """
    Returns:
    {
      "reliability_score": int 0-100 | None,
      "verification_confidence": int 0-100 | None,
      "verification_label": str,
      "risk_level": "LOW" | "MEDIUM" | "HIGH" | "INSUFFICIENT_EVIDENCE"
                    | "UNVERIFIED",
      "factors": [{"key", "label", "value" (0-1 | None), "detail"}],
      "warnings": [str],
      "counts": {status: n},
      "claims_checked": int, "claims_total": int
    }
    """

    claims = claims or []
    conflicts = conflicts or []
    verification = verification or {}
    n = len(claims)

    counts = {}
    for claim in claims:
        counts[claim.get("status", "NOT_VERIFIED")] = counts.get(claim.get("status", "NOT_VERIFIED"), 0) + 1

    checked = sum(counts.get(s, 0) for s in CHECKED)
    positive = sum(counts.get(s, 0) for s in POSITIVE)
    contradicted = counts.get("CONTRADICTED", 0)
    in_conflict = {cid for c in conflicts for cid in (c["a"], c["b"])}
    absolute_unsupported = sum(
        1 for c in claims
        if (c.get("signals") or {}).get("absolute_terms")
        and c.get("status") not in POSITIVE
    )

    warnings = []

    if generator and generator.get("truncated"):
        warnings.append(
            "The answer reached the length limit and may be cut off."
        )

    # ---- nothing to score -------------------------------------
    if n == 0:
        return {
            "reliability_score": None,
            "verification_confidence": None,
            "verification_label": "No factual claims",
            "risk_level": "UNVERIFIED",
            "factors": [],
            "warnings": warnings + ["No factual claims were found to check."],
            "counts": counts,
            "claims_checked": 0,
            "claims_total": 0,
        }

    # Code runs and recomputed maths are checked without the NLI model.
    exact = [c for c in claims if c.get("method") == "deterministic"]

    # Without the NLI model the text claims are unchecked, so no score is
    # given even when code or maths could be checked exactly; those
    # checks are still reported as factors.
    if not verification.get("available"):
        return {
            "reliability_score": None,
            "verification_confidence": 0,
            "verification_label": "Not verified",
            "risk_level": "UNVERIFIED",
            "factors": [f for f in exact_factors(claims) if exact],
            "warnings": warnings + [
                ("Text claims" if exact else "Claims") + " could not be checked: "
                + (verification.get("error") or "verification is unavailable.")
            ] + [
                f"Failed check: {c['text']} {c.get('reason') or ''}".strip()
                for c in exact if c.get("status") == "CONTRADICTED"
            ],
            "counts": counts,
            "claims_checked": 0,
            "claims_total": n,
        }

    # ---- scores -----------------------------------------------
    probabilities = apply_consistency(
        claims, [claim_probability(c) for c in claims], conflicts
    )

    reliability = sum(probabilities) / n
    confidence = sum(claim_decisiveness(c) for c in claims) / n

    if reliability >= LOW_RISK_MIN:
        risk = "LOW"
    elif reliability >= MEDIUM_RISK_MIN:
        risk = "MEDIUM"
    else:
        risk = "HIGH"

    # A contradicted claim is never low risk, however good the rest is.
    if contradicted and risk == "LOW":
        risk = "MEDIUM"

    # A low score that comes from not knowing is not a high risk: with
    # little decided either way and nothing contradicted, the honest
    # label is "insufficient evidence", not "probably wrong".
    if confidence < PARTLY_VERIFIED_MIN and not contradicted and not conflicts:
        risk = "INSUFFICIENT_EVIDENCE"

    if confidence >= WELL_VERIFIED_MIN:
        label = "Well verified"
    elif confidence >= PARTLY_VERIFIED_MIN:
        label = "Partially verified"
    else:
        label = "Insufficient evidence"

    # ---- factors (each a real ratio over the claims) ----------
    factors = [
        {"key": "coverage", "label": "Evidence coverage",
         "value": _ratio(checked, n),
         "detail": f"{checked} of {n} claims had relevant evidence"},
        {"key": "supported", "label": "Supported claims",
         "value": _ratio(positive, n),
         "detail": f"{positive} of {n} claims supported by evidence"},
        {"key": "contradiction_free", "label": "Free of contradictions",
         "value": _ratio(n - contradicted, n),
         "detail": f"{contradicted} claim{'s' if contradicted != 1 else ''} contradicted by evidence"},
        {"key": "consistency", "label": "Internal consistency",
         "value": _ratio(n - len(in_conflict), n),
         "detail": (f"{len(conflicts)} pair{'s' if len(conflicts) != 1 else ''} "
                    "of claims contradict each other") if conflicts
                   else "no claims contradict each other"},
        {"key": "qualified_wording", "label": "Qualified wording",
         "value": _ratio(n - absolute_unsupported, n),
         "detail": f"{absolute_unsupported} unsupported claim"
                   f"{'s' if absolute_unsupported != 1 else ''} use absolute wording"},
        *exact_factors(claims),
    ]

    # ---- warnings -----------------------------------------------
    wrong_exact = sum(1 for c in exact if c.get("status") == "CONTRADICTED")
    if wrong_exact:
        warnings.append(
            f"{wrong_exact} code or calculation check{'s' if wrong_exact != 1 else ''} failed "
            "(compiled, run or recomputed, not compared with text)."
        )
    text_contradicted = contradicted - wrong_exact
    if text_contradicted:
        warnings.append(
            f"{text_contradicted} claim{'s are' if text_contradicted != 1 else ' is'} "
            "contradicted by the evidence."
        )
    if conflicts:
        warnings.append(
            f"The answer contradicts itself in {len(conflicts)} place"
            f"{'s' if len(conflicts) != 1 else ''}."
        )
    unchecked = n - checked
    if unchecked:
        warnings.append(
            f"{unchecked} claim{'s' if unchecked != 1 else ''} could not be "
            "checked: no relevant evidence in the knowledge base."
        )
    if counts.get("UNCERTAIN"):
        warnings.append(
            f"{counts['UNCERTAIN']} claim{'s' if counts['UNCERTAIN'] != 1 else ''} "
            "had related evidence that neither confirmed nor contradicted them."
        )
    if absolute_unsupported:
        warnings.append(
            f"{absolute_unsupported} claim{'s' if absolute_unsupported != 1 else ''} "
            "use absolute wording (always, never, 100%) without support."
        )

    return {
        "reliability_score": round(reliability * 100),
        "verification_confidence": round(confidence * 100),
        "verification_label": label,
        "risk_level": risk,
        "factors": factors,
        "warnings": warnings,
        "counts": counts,
        "claims_checked": checked,
        "claims_total": n,
    }
