# ============================================================
# NEXORA - WHAT KIND OF STATEMENT A CLAIM IS (PS2)
# ============================================================
#
# PS2 asks the detector to tell apart factual information, assumptions,
# opinions and generated inferences. Each statement of a response gets
# one kind:
#
#   fact          states something evidence can confirm or refute
#                 ("Python was created by Guido van Rossum.")
#   inference     a conclusion drawn from other statements ("therefore",
#                 "this means", "which suggests", ", so", "is likely",
#                 "must be"). Checked like a fact, but a contradicted
#                 inference weighs less in the hallucination probability
#                 (trust.INFERENCE_WEIGHT): it may be wrong because a
#                 premise was, and that premise is flagged on its own
#   assumption    a premise the response adopts on purpose ("assume",
#                 "suppose", "if we consider", "let's say"). Not a claim
#                 about the world: reported, never judged
#   opinion       a judgement ("in my opinion", "arguably", "amazing"):
#                 reported, never judged
#   unverifiable  a prediction, a private matter or something untestable
#                 ("will probably", "in the future", "my team"): reported,
#                 never judged and never counted as false
#
# Only facts and inferences are verified. The rules reuse the claim
# extractor's (claims.OPINION, EVALUATIVE, PREDICTION, STATED_UNCERTAINTY,
# REPORTED_BELIEF), so a sentence the extractor already set aside gets the
# same kind here as the reason it was set aside for.
#
# The rules look at wording only, so they are deliberately narrow: a fact
# wrongly called an opinion would escape checking (a missed hallucination),
# so each pattern names an explicit marker, never a topic.

import re

import claims as claim_rules

KINDS = ("fact", "inference", "assumption", "opinion", "unverifiable")
JUDGED = ("fact", "inference")

ASSUMPTION = re.compile(
    r"\b(assum(?:e|es|ed|ing)(?: that)?|suppos(?:e|ing)(?: that)?|let'?s say|let us say|"
    r"if we (?:consider|assume|take|suppose|imagine)|hypothetically|for the sake of argument|"
    r"imagine (?:that|a|an|we|you)|given that we assume|in a hypothetical)\b",
    re.IGNORECASE
)

# Extra judgement words beyond claims.EVALUATIVE (kept short on purpose).
JUDGEMENT = re.compile(
    r"\b(elegant|overrated|underrated|boring|delightful|"
    r"the (?:best|worst|greatest|nicest) (?:language|choice|way|option|book|film|movie|team|player))\b",
    re.IGNORECASE
)

INFERENCE = re.compile(
    r"^(?:therefore|thus|hence|consequently|accordingly|as a result|it follows that|so,)\b|"
    r"\b(?:this|which|that|it) (?:means|implies|suggests|indicates|shows) (?:that )?|"
    r"\b(?:therefore|thus|hence|consequently)\b|"
    r",\s*so\s+(?!that\b|far\b|on\b|called\b|much\b|many\b)|"
    r"\b(?:is|are|was|were) (?:probably|likely|presumably)\b|"
    r"\b(?:must|probably|likely) (?:be|have been|have)\b|"
    r"\bwe can (?:conclude|infer|deduce)\b",
    re.IGNORECASE
)

UNVERIFIABLE = re.compile(
    r"\b(will (?:probably|likely|eventually|soon|one day|someday)|in the (?:far |near )?future|"
    r"one day (?:will|we)|(?:by|in) (?:20[3-9]\d|2[1-9]\d\d)\b(?! (?:bc|bce))|"
    r"(?:my|our) (?:family|friend|friends|team|company|lab|school|teacher|house|home|dog|cat|"
    r"office|class|grandmother|grandfather|mother|father|brother|sister)\b|"
    r"no one will ever know|cannot be (?:tested|measured|proven|disproven))",
    re.IGNORECASE
)
FIRST_PERSON = re.compile(r"^(?:i|i'm|i've|i'd|my)\b", re.IGNORECASE)

# The extractor's skip reasons that are a kind of statement.
SKIP_KINDS = {
    "opinion": "opinion",
    "prediction": "unverifiable",
    "stated uncertainty": "unverifiable",
    "reported belief": "unverifiable",
}

REASONS = {
    "fact": "A factual statement: checked against the evidence.",
    "inference": "A conclusion drawn from other statements: checked against the evidence, with a lower "
                 "weight when contradicted.",
    "assumption": "An assumption the text adopts on purpose: reported, not judged true or false.",
    "opinion": "An opinion or judgement: reported, not judged true or false.",
    "unverifiable": "A prediction, a private matter or something untestable: reported, not judged and "
                    "never counted as false.",
}


def classify(text, skip_reason=None):
    """The kind of one statement (see the header); None for a sentence that
    states nothing (a question, an instruction, code)."""

    text = (text or "").replace("’", "'").strip()
    if not text:
        return None
    if skip_reason is not None:
        if skip_reason in SKIP_KINDS:
            return SKIP_KINDS[skip_reason]
        if skip_reason.startswith("instruction") and ASSUMPTION.search(text):
            return "assumption"
        return None

    if ASSUMPTION.search(text):
        return "assumption"
    if claim_rules.OPINION.search(text) or claim_rules.EVALUATIVE.search(text) or JUDGEMENT.search(text):
        return "opinion"
    if (claim_rules.PREDICTION.search(text) or claim_rules.STATED_UNCERTAINTY.search(text)
            or claim_rules.REPORTED_BELIEF.search(text) or UNVERIFIABLE.search(text)
            or FIRST_PERSON.search(text)):
        return "unverifiable"
    if INFERENCE.search(text):
        return "inference"
    return "fact"


def annotate(claims):
    """Adds "classification" to every claim that has none (in place)."""

    for claim in claims or []:
        if not claim.get("classification"):
            claim["classification"] = classify(claim.get("text")) or "fact"
    return claims


def set_aside(skipped):
    """The skipped sentences that are a kind of statement, with that kind:
    [{text, classification, reason}]."""

    found = []
    for item in skipped or []:
        kind = classify(item.get("text"), item.get("reason") or "")
        if kind:
            found.append({"text": item.get("text"), "classification": kind,
                          "reason": REASONS[kind], "skip_reason": item.get("reason")})
    return found
