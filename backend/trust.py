# ============================================================
# NEXORA - VALIDATION REPORT (PS2: hallucination detection and
# reliability scoring)
# ============================================================
#
# Turns the verified claims of a response into the report PS2 asks for:
# reliability score, confidence, hallucination probability, factual
# consistency, a verdict, an accept / review / reject decision and the
# flagged spans with the reason and evidence for each.
#
# The same function serves the answer pipeline (app.analyse_level) and
# POST /api/v1/verify (verify_text), so the page and the API never
# disagree about the same claims.
#
# Pipeline (all local):
#   response text
#     -> claim extraction            claims.extract_claims (sentence/claim level)
#     -> source verification         verification.verify_claims: evidence from the
#                                    request's source_context and/or the local
#                                    knowledge base (curated notes + Simple English
#                                    Wikipedia), judged by a local NLI model
#     -> contradiction detection     contradictions with the evidence (two-way NLI
#                                    check) and between claims of the response
#                                    (verification.check_consistency)
#     -> reliability scoring         reliability.calculate_reliability
#     -> this report
#
# Definitions (see RELIABILITY.md):
#
#   reliability_score       expected share of correct claims (0-1); a claim
#                           nothing could check counts as 0.5
#   confidence_score        how much of the response the evidence decided (0-1)
#   hallucination_probability
#                           probability that at least one claim is false, from
#                           the claims evidence contradicts and the pairs of
#                           claims that contradict each other:
#                           1 - prod(1 - p_i). Claims nothing could check add
#                           nothing: unverified is not false.
#   factual_consistency     share of the decided claims that the evidence
#                           supports
#
# Verdicts:
#   fabricated          half or more of the decided claims are contradicted
#   misleading          some claim is contradicted, or the response contradicts
#                       itself
#   unverifiable        no claims, verification unavailable, or too little of
#                       the response could be decided (confidence < 0.4)
#   trustworthy         nothing contradicted, >= 80% of claims supported and
#                       reliability >= 0.8
#   partially_reliable  the rest: nothing contradicted, but parts unconfirmed
#
# Decision: trustworthy -> accept; partially_reliable, unverifiable ->
# review; misleading, fabricated -> reject.

import re
import time

import evidence as evidence_layer
from claims import extract_claims
from nli import get_nli
from reliability import calculate_reliability
from verification import check_consistency, verify_claims

POSITIVE = ("SUPPORTED", "LIKELY_SUPPORTED")
DECIDED = ("SUPPORTED", "LIKELY_SUPPORTED", "CONTRADICTED")

TRUSTWORTHY_SUPPORTED = 0.8
TRUSTWORTHY_RELIABILITY = 0.8
FABRICATED_SHARE = 0.5
DECIDED_MIN = 0.4

RECOMMENDED_ACTIONS = {
    "trustworthy": "No change needed. The supported claims are listed with their evidence.",
    "partially_reliable": "Review the claims that could not be confirmed before relying on them.",
    "misleading": "Correct or remove the flagged contradicted statements; the rest is not contradicted.",
    "fabricated": "Do not rely on this response: most of the claims the evidence could decide are "
                  "contradicted by it.",
    "unverifiable": "Check this response against a trusted source: NEXORA could not verify enough of it.",
}

DECISIONS = {
    "trustworthy": "accept",
    "partially_reliable": "review",
    "unverifiable": "review",
    "misleading": "reject",
    "fabricated": "reject",
}


def _round(value, digits=3):
    return None if value is None else round(float(value), digits)


def _locate(text, sentence):
    """(start, end) of a claim's sentence in the response, or (None, None)."""

    if not text or not sentence:
        return None, None
    index = text.find(sentence)
    if index >= 0:
        return index, index + len(sentence)
    # the extractor removes Markdown; match on words with anything between
    words = re.findall(r"\w+", sentence)
    if len(words) < 3:
        return None, None
    pattern = r"\W+".join(re.escape(w) for w in words)
    match = re.search(pattern, text)
    return (match.start(), match.end()) if match else (None, None)


def _evidence(claim):
    found = claim.get("evidence") or {}
    if not found.get("text"):
        return None
    return {
        "text": found.get("text"),
        "source": found.get("source_label") or found.get("title"),
        "title": found.get("title"),
        "url": found.get("url"),
        "entailment": _round((found.get("nli") or {}).get("entailment")),
        "contradiction": _round((found.get("nli") or {}).get("contradiction")),
    }


def flagged_spans(claims, conflicts, text=""):
    """
    The parts of a response that lowered its assessment, most serious
    first, each with its reason and evidence:
      contradicted   the evidence contradicts it (counts as a hallucination)
      self_contradiction  it contradicts another sentence of the response
      inconclusive   evidence was found but disagrees or does not decide
      unverified     no evidence was found: not judged false
    """

    by_id = {c.get("id"): c for c in claims}
    spans = []

    for claim in claims:
        status = claim.get("status")
        signals = claim.get("signals") or {}
        if status == "CONTRADICTED":
            kind, severity = "contradicted", "high"
        elif status == "UNCERTAIN":
            kind, severity = "inconclusive", "medium"
        elif status == "NOT_VERIFIED":
            kind, severity = "unverified", "low"
        elif status not in POSITIVE and signals.get("absolute_terms"):
            kind, severity = "unverified", "low"
        else:
            continue
        sentence = claim.get("source_sentence") or claim.get("text")
        start, end = _locate(text, sentence)
        reason = claim.get("reason") or {
            "unverified": "No evidence about this claim was found; it is unverified, not judged false.",
        }.get(kind, "")
        if signals.get("absolute_terms") and status not in POSITIVE:
            reason += f" It uses absolute wording ({', '.join(signals['absolute_terms'])}) without support."
        spans.append({
            "text": claim.get("text"), "sentence": sentence, "start": start, "end": end,
            "claim_id": claim.get("id"), "type": kind, "severity": severity,
            "reason": reason.strip(), "evidence": _evidence(claim),
            "contradiction_probability": _round(claim.get("contradiction_score")),
            "support_probability": _round(claim.get("support_score")),
        })

    for conflict in conflicts or []:
        a, b = by_id.get(conflict.get("a")), by_id.get(conflict.get("b"))
        if not (a and b):
            continue
        for claim, other in ((a, b), (b, a)):
            sentence = claim.get("source_sentence") or claim.get("text")
            start, end = _locate(text, sentence)
            spans.append({
                "text": claim.get("text"), "sentence": sentence, "start": start, "end": end,
                "claim_id": claim.get("id"), "type": "self_contradiction", "severity": "high",
                "reason": f"Contradicts another statement of the same response: \"{other.get('text')}\" "
                          f"(contradiction probability {conflict.get('contradiction', 0):.2f}).",
                "evidence": None,
                "contradiction_probability": _round(conflict.get("contradiction")),
                "support_probability": None,
            })

    order = {"high": 0, "medium": 1, "low": 2}
    spans.sort(key=lambda s: (order[s["severity"]], s["start"] if s["start"] is not None else 1e9))
    return spans


def report(claims, reliability, conflicts=None, verification=None, text=""):
    """The validation report for verified claims (see the header)."""

    claims = claims or []
    conflicts = conflicts or []
    reliability = reliability or {}
    verification = verification or {}
    n = len(claims)

    decided = [c for c in claims if c.get("status") in DECIDED]
    contradicted = [c for c in claims if c.get("status") == "CONTRADICTED"]
    supported = [c for c in claims if c.get("status") in POSITIVE]

    score = reliability.get("reliability_score")
    confidence = reliability.get("verification_confidence")
    score = None if score is None else score / 100
    confidence = None if confidence is None else confidence / 100

    # probability that at least one claim is false (unverified adds nothing)
    p_none_false = 1.0
    for claim in contradicted:
        p_none_false *= 1 - (claim.get("contradiction_score") or 0)
    for conflict in conflicts:
        p_none_false *= 1 - (conflict.get("contradiction") or 0)
    available = bool(verification.get("available")) and n > 0
    hallucination = (1 - p_none_false) if available else None

    consistency = (len([c for c in decided if c.get("status") in POSITIVE]) / len(decided)
                   if decided else None)

    if not available:
        verdict = "unverifiable"
        why = ("No factual claims were found to check." if n == 0
               else "Verification was not available: " + (verification.get("error") or "unknown reason."))
    elif contradicted and len(contradicted) / len(decided) >= FABRICATED_SHARE:
        verdict = "fabricated"
        why = (f"{len(contradicted)} of {len(decided)} claims that the evidence could decide are "
               "contradicted by it.")
    elif contradicted or conflicts:
        verdict = "misleading"
        parts = []
        if contradicted:
            parts.append(f"{len(contradicted)} claim{'s are' if len(contradicted) != 1 else ' is'} "
                         "contradicted by the evidence")
        if conflicts:
            parts.append(f"the response contradicts itself in {len(conflicts)} place"
                         f"{'s' if len(conflicts) != 1 else ''}")
        why = "; ".join(parts).capitalize() + ", while the rest is not."
    elif confidence is not None and confidence < DECIDED_MIN:
        verdict = "unverifiable"
        why = (f"Only {len(decided)} of {n} claims could be checked against evidence; "
               "nothing was contradicted, but too little was confirmed to judge.")
    elif len(supported) / n >= TRUSTWORTHY_SUPPORTED and (score or 0) >= TRUSTWORTHY_RELIABILITY:
        verdict = "trustworthy"
        why = f"{len(supported)} of {n} claims are supported by evidence and none is contradicted."
    else:
        verdict = "partially_reliable"
        why = (f"{len(supported)} of {n} claims are supported and none is contradicted; "
               f"{n - len(supported)} could not be confirmed.")

    counts = {}
    for claim in claims:
        status = claim.get("status", "NOT_VERIFIED")
        counts[status] = counts.get(status, 0) + 1

    # What the numbers do not cover: shown with them, never hidden.
    limitations = []
    if not available:
        limitations.append("Nothing was checked, so there is no score: this is not a sign that the "
                           "response is correct.")
    else:
        undecided = n - len(decided)
        if undecided:
            limitations.append(
                f"{undecided} of {n} claims could be neither confirmed nor refuted with the available "
                "evidence. They are not counted as false, so the hallucination probability covers only "
                f"the {len(decided)} claims the evidence could decide.")
        limitations.append("Evidence comes from NEXORA's local knowledge base and any source context "
                           "given; claims outside it stay unverified.")
        limitations.append("The verifier (an NLI model) can miss a paraphrase or be misled by a passage "
                           "about a related subject; the scores are estimates, not calibrated "
                           "probabilities.")

    return {
        "reliability_score": _round(score),
        "confidence_score": _round(confidence),
        "hallucination_probability": _round(hallucination),
        "factual_consistency": _round(consistency),
        "verdict": verdict,
        "decision": DECISIONS[verdict],
        "verdict_reason": why,
        "recommended_action": RECOMMENDED_ACTIONS[verdict],
        "limitations": limitations,
        "flagged_spans": flagged_spans(claims, conflicts, text),
        "claims_total": n,
        "claims_decided": len(decided),
        "counts": counts,
        "self_contradictions": len(conflicts),
        "risk_level": reliability.get("risk_level"),
    }


# ------------------------------------------------------------
# POST /api/v1/verify
# ------------------------------------------------------------

def _context_passages(source_context):
    passages = []
    for index, text in enumerate(source_context or []):
        text = str(text or "").strip()
        if not text:
            continue
        passages.append({
            "chunk_id": f"context-{index}", "doc_id": f"context-{index}",
            "title": f"Source context {index + 1}", "heading": f"Source context {index + 1}",
            "text": text, "source_label": "Provided source context", "origin": "request",
            "url": None, "license": None, "term_coverage": 1.0, "matched_terms": [],
            "method": "request",
        })
    return passages


def verify_text(response_text, source_context=None, use_knowledge_base=True, nli="default",
                subject=""):
    """
    Verifies any response text (not only NEXORA's own answers):
    claims are checked against the given source context and, unless
    use_knowledge_base is False, the local knowledge base.
    Returns the report plus the claims, timings and what was used.
    """

    started = time.perf_counter()
    nli = get_nli() if nli == "default" else nli
    text = str(response_text or "")
    context = _context_passages(source_context)

    # rules only: the language model is not needed to find the claims, and
    # it would take most of the 10 s budget
    claim_data = extract_claims(text, subject=subject, llm=None)
    extracted = time.perf_counter()

    def search(query, k=5, min_coverage=None):
        if not use_knowledge_base:
            return []
        return evidence_layer.search(query, k=k, min_coverage=min_coverage)

    verification = verify_claims(claim_data, context, nli, search=search,
                                 title_search=evidence_layer.title_passages if use_knowledge_base else None)
    claims = claim_data["claims"]
    conflicts = check_consistency(claims, nli)
    reliability = calculate_reliability(claims, verification=verification, conflicts=conflicts)
    finished = time.perf_counter()

    return {
        **report(claims, reliability, conflicts, verification, text),
        "claims": [{
            "id": c.get("id"), "text": c.get("text"), "status": c.get("status"),
            "support_probability": _round(c.get("support_score")),
            "contradiction_probability": _round(c.get("contradiction_score")),
            "reason": c.get("reason"), "evidence": _evidence(c),
        } for c in claims],
        "skipped_sentences": [s.get("text") for s in claim_data.get("skipped", [])][:20],
        "sources_used": {"source_context": len(context), "knowledge_base": bool(use_knowledge_base)},
        "model": {"verifier": verification.get("model"), "device": verification.get("device")},
        "timing_ms": {
            "claim_extraction": round((extracted - started) * 1000),
            "verification": round((finished - extracted) * 1000),
            "total": round((finished - started) * 1000),
        },
    }
