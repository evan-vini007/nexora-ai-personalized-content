# ============================================================
# NEXORA - INPUT WORDING SIGNALS
# ============================================================
#
# Flags strong certainty, absolute performance claims, unsupported
# numbers and appeals to authority in the user's own input. These are
# wording signals only; whether a statement is actually true is decided
# by evidence and NLI in verification.py. (The former keyword-based
# check of generated answers was replaced by claim verification.)

import re


# ============================================================
# SENTENCE EXTRACTION
# ============================================================

def _extract_sentences(content):
    """Extract readable sentences from generated Markdown."""

    if not content:
        return []

    content = re.sub(
        r"```.*?```",
        "",
        content,
        flags=re.DOTALL
    )

    content = re.sub(
        r"^\s*#{1,6}\s*",
        "",
        content,
        flags=re.MULTILINE
    )

    content = re.sub(
        r"^\s*[-*]\s+",
        "",
        content,
        flags=re.MULTILINE
    )

    sentences = re.split(
        r"(?<=[.!?])\s+",
        content
    )

    return [
        sentence.strip()
        for sentence in sentences
        if sentence.strip()
    ]


# ============================================================
# CLAIM DETECTION
# ============================================================

def _looks_like_claim(sentence):

    claim_patterns = [
        r"\bis\b",
        r"\bare\b",
        r"\bwas\b",
        r"\bwere\b",
        r"\bhas\b",
        r"\bhave\b",
        r"\bcan\b",
        r"\bcannot\b",
        r"\bcan't\b",
        r"\bcauses\b",
        r"\bcontains\b",
        r"\buses\b",
        r"\bused\b",
        r"\bhelps\b",
        r"\ballows\b",
        r"\bprovides\b",
        r"\bconsists\b",
        r"\bmeans\b",
        r"\brequires\b",
        r"\bprevents\b",
        r"\bsupports\b",
        r"\bimproves\b",
        r"\bdepends\b",
        r"\bworks\b",
        r"\breturns\b"
    ]

    sentence_lower = sentence.lower()

    return any(
        re.search(pattern, sentence_lower)
        for pattern in claim_patterns
    )


# ============================================================
# SUSPICIOUS CLAIM DETECTION
# ============================================================

QUESTION_START = re.compile(
    r"^(is|are|was|were|do|does|did|can|could|will|would|should|shall|may|might|has|have|had|"
    r"what|why|how|when|where|which|who|whom|whose)\b", re.IGNORECASE)


def _is_question(sentence):
    """A question asks rather than asserts ("Is recursion always faster?").
    A statement with a tag ("Recursion is always faster, right?") still asserts."""
    sentence = sentence.strip()
    return sentence.endswith("?") and bool(QUESTION_START.match(sentence))


def _contains_strong_certainty(sentence):

    # (bare "completely"/"perfectly" were dropped: "completely different"
    # is not a claim of certainty; their certain uses are listed)
    certainty_patterns = [
        r"\balways\b",
        r"\bnever\b",
        r"\bdefinitely\b",
        r"\bcertainly\b",
        r"\bguaranteed\b",
        r"\b100\s*%",
        r"\bproven\b",
        r"\b(completely|perfectly|totally|absolutely) (safe|accurate|reliable|correct|true|secure)\b",
        r"\bwithout (a|any) doubt\b",
        r"\bno doubt\b",
        r"\bimpossible to fail\b",
        r"\bwithout any risk\b",
        r"\bzero risk\b",
        r"\bwithout exception\b"
    ]

    sentence_lower = sentence.lower()

    return any(
        re.search(pattern, sentence_lower)
        for pattern in certainty_patterns
    )


def _contains_authority_claim(sentence):

    authority_patterns = [
        r"\b(studies|research|experts?|scientists?|researchers|doctors|professors|specialists)"
        r"\s+(have\s+|has\s+)?(show|shows|showed|shown|prove|proves|proved|proven|say|says|said|agree|agrees|"
        r"agreed|confirm|confirms|confirmed|found|recommend|recommends|believe|believes)\b",
        r"\baccording to (research|experts?|scientists?|studies|researchers)\b",
        r"\beveryone knows\b",
        r"\bit is (a )?(well[- ]known|proven|scientific) fact\b",
        r"\bscience (says|proves|has proven)\b"
    ]

    sentence_lower = sentence.lower()

    return any(
        re.search(pattern, sentence_lower)
        for pattern in authority_patterns
    )


def _contains_absolute_performance_claim(sentence):

    performance_patterns = [
        r"always faster",
        r"always better",
        r"guaranteed to",
        r"never causes",
        r"\bcan never\b",
        r"always performs",
        r"100\s*%\s*faster",
        r"100\s*%\s*accurate",
        r"completely eliminates",
        r"cannot fail"
    ]

    sentence_lower = sentence.lower()

    return any(
        re.search(pattern, sentence_lower)
        for pattern in performance_patterns
    )


# ============================================================
# INPUT CLAIM ANALYSIS
# ============================================================

def analyze_input_claim(question, topic=None):
    """
    Analyze the user's original statement/question for
    potentially exaggerated or unsupported factual claims.

    This is separate from generated-content hallucination
    detection.
    """

    question = str(question or "").strip()

    if not question:
        return {
            "claim_detected": False,
            "risk": "LOW",
            "issues": [],
            "claims_checked": 0,
            "score": 1.0
        }

    sentences = _extract_sentences(question)

    if not sentences:
        sentences = [question]

    # questions ask rather than claim: only statements are screened
    claims = [
        sentence
        for sentence in sentences
        if not _is_question(sentence)
        and (_looks_like_claim(sentence)
             or _contains_strong_certainty(sentence)
             or _contains_absolute_performance_claim(sentence)
             or _contains_authority_claim(sentence))
    ]

    issues = []

    certainty_claims = [
        claim
        for claim in claims
        if _contains_strong_certainty(claim)
    ]

    performance_claims = [
        claim
        for claim in claims
        if _contains_absolute_performance_claim(claim)
    ]

    numerical_claims = [
        claim
        for claim in claims
        if re.search(
            r"\b\d+(?:\.\d+)?\s*%",       # no \b after "%": "100% sure" has none
            claim
        )
    ]

    authority_claims = [
        claim
        for claim in claims
        if _contains_authority_claim(claim)
    ]

    if certainty_claims:
        issues.append(
            f"{len(certainty_claims)} input claim(s) use unusually strong certainty."
        )

    if performance_claims:
        issues.append(
            f"{len(performance_claims)} input claim(s) make absolute performance claims."
        )

    if numerical_claims:
        issues.append(
            f"{len(numerical_claims)} input claim(s) contain numerical information requiring verification."
        )

    if authority_claims:
        issues.append(
            f"{len(authority_claims)} input claim(s) reference research or experts without supporting evidence."
        )

    score = 1.0

    score -= min(
        0.35,
        len(certainty_claims) * 0.20
    )

    score -= min(
        0.30,
        len(performance_claims) * 0.20
    )

    score -= min(
        0.15,
        len(numerical_claims) * 0.05
    )

    score -= min(
        0.15,
        len(authority_claims) * 0.10
    )

    score = max(
        0.0,
        min(
            1.0,
            round(score, 2)
        )
    )

    if score >= 0.85:
        risk = "LOW"
    elif score >= 0.60:
        risk = "MEDIUM"
    else:
        risk = "HIGH"

    return {
        "claim_detected": len(issues) > 0,
        "risk": risk,
        "issues": issues,
        "claims_checked": len(claims),
        "score": score
    }
