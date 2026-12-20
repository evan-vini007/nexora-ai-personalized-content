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
# Classification (five-way, `classification`):
#   fabricated          half or more of the decided claims are contradicted
#   misleading          some claim is contradicted, the response contradicts
#                       itself, or it gives a malformed reference (a DOI that
#                       breaks the DOI syntax, a future year, a [n] marker with
#                       no entry in its reference list: citations.py)
#   unverifiable        no claims, verification unavailable, or too little of
#                       the response could be decided (confidence < 0.4)
#   trustworthy         nothing contradicted, >= 80% of claims supported and
#                       reliability >= 0.8
#   partially_reliable  the rest: nothing contradicted, but parts unconfirmed
#
# Verdict (the API contract's four values, `verdict`): the classification,
# except unverifiable -> partially_reliable. PS2's contract enum has no
# "unverifiable"; a response NEXORA could not check is not trustworthy (it
# was not confirmed) and not misleading or fabricated (nothing was
# contradicted, and unverified is not false), so the honest member of the
# enum is "partially reliable", with decision "review". Callers that need
# the five-way value read `classification`.
#
# Decision (from the classification): trustworthy -> accept;
# partially_reliable, unverifiable -> review; misleading, fabricated ->
# reject.
#
# Statement kinds (claim_kinds.py): only facts and inferences are judged.
# Opinions, assumptions and unverifiable statements (predictions, private
# matters) are reported with their kind and never counted as false; a
# contradicted inference weighs INFERENCE_WEIGHT in the hallucination
# probability.
#
# Source credibility (SOURCE_TIERS): every evidence item says what kind of
# source it came from and a fixed credibility prior for that kind. It is
# reported, not used in the scores (see RELIABILITY.md, "Source
# credibility").
#
# The scores are heuristic estimates built from NLI probabilities and fixed
# rules. They are NOT statistically calibrated probabilities; every report
# says so in `methodology`.

import re
import time

import citations as citation_check
import claim_kinds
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

# A contradicted inference may be wrong only because a premise was (which
# is flagged on its own), so it counts half in the hallucination probability.
INFERENCE_WEIGHT = 0.5
# A malformed reference (citations.py) is certainly wrong as written; the
# statement it backs may still be true, so it counts as a 0.6 chance that the
# response contains fabricated material. A fixed heuristic, not measured.
MALFORMED_CITATION_P = 0.6

VERDICTS = ("trustworthy", "partially_reliable", "misleading", "fabricated")
CLASSIFICATIONS = VERDICTS + ("unverifiable",)
VERDICT_OF = {"unverifiable": "partially_reliable"}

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

# The three-way verdict every claim and span carries (PS2: no "false" for
# missing evidence): internal statuses -> SUPPORTED / CONTRADICTED / UNCERTAIN.
VERIFICATION_VERDICTS = {
    "SUPPORTED": "SUPPORTED", "LIKELY_SUPPORTED": "SUPPORTED", "CONTRADICTED": "CONTRADICTED",
}

# Source credibility tiers: a fixed, documented prior per kind of source,
# not a learned value. The request's own source_context is what the caller
# asked us to check against; curated notes are reviewed for this deployment;
# Simple English Wikipedia is a general encyclopedia; an upload is whatever
# a user added, unreviewed.
SOURCE_TIERS = {
    "request": ("request_context", 1.0),
    "curated": ("curated_notes", 0.9),
    "wikipedia": ("encyclopedia", 0.75),
    "user": ("user_upload", 0.6),
}
UNKNOWN_SOURCE = ("unknown", 0.5)
ORIGIN_OF_LABEL = {
    "Provided source context": "request", "Nexora curated notes": "curated",
    "Simple English Wikipedia": "wikipedia", "Your documents": "user",
}

METHODOLOGY = {
    "calibrated": False,
    "note": ("Heuristic scores, not statistically calibrated probabilities. They combine the NLI "
             "verifier's probabilities with fixed rules and thresholds; no calibration against labelled "
             "outcomes (for example reliability bins or ECE) has been applied. Read them as ranked "
             "estimates, not as frequencies."),
    "claim_probability": ("p(correct) per judged claim: supported or likely supported -> its entailment "
                          "probability; contradicted -> 1 - its contradiction probability; uncertain or "
                          "not verified -> 0.5; two claims that contradict each other are capped to "
                          "p(a) + p(b) <= 1 by lowering the one with weaker evidence."),
    "reliability_score": "mean of p(correct) over the judged claims (0-1).",
    "confidence_score": ("mean over the judged claims of the strongest entailment or contradiction "
                         "probability found (0 when no evidence was found)."),
    "factual_consistency": "supported claims / decided claims (supported, likely supported or contradicted).",
    "hallucination_probability": ("1 - prod(1 - p_i) over: each contradicted fact (p_i = its contradiction "
                                  "probability), each contradicted inference (p_i x 0.5), each pair of "
                                  "claims that contradict each other (p_i = their contradiction "
                                  "probability) and each malformed reference (p_i = 0.6). Uncertain and "
                                  "unverified claims add nothing: unverified is not false. Assumes the "
                                  "events are independent, which overstates it when one false claim is "
                                  "counted twice (contradicted and in a self-contradiction)."),
    "not_judged": "opinions, assumptions and unverifiable statements are reported, never counted as false.",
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


def source_tier(evidence):
    """(source_type, credibility) of one evidence item (SOURCE_TIERS)."""

    evidence = evidence or {}
    origin = evidence.get("origin")
    if not origin and str(evidence.get("chunk_id") or "").startswith("context-"):
        origin = "request"
    origin = origin or ORIGIN_OF_LABEL.get(evidence.get("source_label") or evidence.get("source"))
    return SOURCE_TIERS.get(origin, UNKNOWN_SOURCE)


def verification_verdict(status):
    return VERIFICATION_VERDICTS.get(status, "UNCERTAIN")


def _evidence(claim):
    found = claim.get("evidence") or {}
    if not found.get("text"):
        return None
    source_type, credibility = source_tier(found)
    return {
        "text": found.get("text"),
        "source": found.get("source_label") or found.get("title") or found.get("heading"),
        # the verifier's evidence names its article in "heading" (verification._source)
        "title": found.get("title") or found.get("heading"),
        "url": found.get("url"),
        "source_type": source_type,
        "credibility": credibility,
        "entailment": _round((found.get("nli") or {}).get("entailment")),
        "contradiction": _round((found.get("nli") or {}).get("contradiction")),
    }


def _reference(evidence):
    """The source reference of an evidence item: its title, else url, else source."""

    if not evidence:
        return None
    title, source, url = evidence.get("title"), evidence.get("source"), evidence.get("url")
    if title and source and title != source:
        return f"{source}: {title}"
    return title or url or source


def _kind(claim):
    return claim.get("classification") or claim_kinds.classify(claim.get("text")) or "fact"


def _judged(claim):
    return _kind(claim) in claim_kinds.JUDGED


def _explain(kind, claim, evidence, other=None):
    """A plain-language explanation of why a span was flagged."""

    source = _reference(evidence) or "the evidence"
    quote = f" It says: \"{evidence['text']}\"" if evidence and evidence.get("text") else ""
    inference = (" This statement is an inference drawn from other statements, so it weighs less in the "
                 "hallucination probability." if _kind(claim) == "inference" else "")
    if kind == "contradicted":
        how = (" A plain check of names, dates and counts found the difference; the NLI model alone was "
               "inconclusive." if claim.get("contradiction_method") == "mismatch" else
               f" The verifier rates the contradiction at {claim.get('contradiction_score') or 0:.2f} in both "
               "directions.")
        return f"The statement disagrees with {source}.{quote}{how}{inference}"
    if kind == "inconclusive":
        return (f"Related evidence was found in {source}, but it neither confirms nor contradicts the "
                f"statement, or sources disagree.{quote} It is not counted as false.")
    if kind == "unverified":
        return ("Nothing in the source context or the local knowledge base addresses this statement, so it "
                "could not be checked. Unverified is not false: it adds nothing to the hallucination "
                "probability.")
    if kind == "self_contradiction":
        return (f"This statement and \"{other}\" cannot both be true; the response contradicts itself. "
                "The conflict alone does not say which one is wrong.")
    return ""


RECOMMENDATIONS = {
    "contradicted": "Replace this statement with what the evidence says, or remove it.",
    "self_contradiction": "Decide which of the two statements is right (check a trusted source) and remove "
                          "the other.",
    "inconclusive": "Check this statement against a trusted source before relying on it.",
    "unverified": "Add a source for this statement or check it against one.",
    "citation_malformed": "Fix or remove this reference: as written it cannot point to a real source.",
    "citation_contradicted": "The cited source says otherwise: correct the statement or the citation.",
    "citation_unverified": "Check that this source exists and says what the text attributes to it.",
}


def flagged_spans(claims, conflicts, text="", citations=None):
    """
    The parts of a response that lowered its assessment, most serious
    first, each with its reason, evidence, a plain explanation, the source
    reference, the statement kind, a three-way verification verdict and a
    confidence:
      contradicted   the evidence contradicts it (counts as a hallucination)
      self_contradiction  it contradicts another sentence of the response
      inconclusive   evidence was found but disagrees or does not decide
      unverified     no evidence was found: not judged false
      citation_malformed / citation_contradicted / citation_unverified
                     a reference that cannot be right as written, whose
                     source contradicts the statement, or that could not be
                     found (citations.py)
    Opinions, assumptions and unverifiable statements are never flagged.
    """

    by_id = {c.get("id"): c for c in claims}
    spans = []

    for claim in claims:
        if not _judged(claim):
            continue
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
        evidence = _evidence(claim)
        confidence = (claim.get("contradiction_score") if kind == "contradicted"
                      else claim.get("confidence") if kind == "inconclusive" else None)
        spans.append({
            "text": claim.get("text"), "sentence": sentence, "start": start, "end": end,
            "claim_id": claim.get("id"), "type": kind, "severity": severity,
            "reason": reason.strip(),
            "classification": _kind(claim),
            "verification_verdict": verification_verdict(status),
            "evidence": [evidence] if evidence else [],
            "source_reference": _reference(evidence),
            "explanation": _explain(kind, claim, evidence),
            "recommendation": RECOMMENDATIONS[kind],
            "confidence": _round(confidence),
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
                "classification": _kind(claim),
                "verification_verdict": "CONTRADICTED",
                "evidence": [],
                "source_reference": None,
                "explanation": _explain("self_contradiction", claim, None, other.get("text")),
                "recommendation": RECOMMENDATIONS["self_contradiction"],
                "confidence": _round(conflict.get("contradiction")),
                "contradiction_probability": _round(conflict.get("contradiction")),
                "support_probability": None,
            })

    for citation in citations or []:
        status = citation.get("status")
        if status == "verified":
            continue
        kind = f"citation_{status}"
        severity = {"contradicted": "high", "malformed": "medium"}.get(status, "low")
        claim = by_id.get(citation.get("claim_id")) or {}
        evidence = _evidence(claim) if status == "contradicted" else None
        spans.append({
            "text": citation.get("text"), "sentence": claim.get("source_sentence") or claim.get("text"),
            "start": citation.get("start"), "end": citation.get("end"),
            "claim_id": citation.get("claim_id"), "type": kind, "severity": severity,
            "reason": citation.get("reason"),
            "classification": "citation",
            "verification_verdict": "CONTRADICTED" if status in ("contradicted", "malformed") else "UNCERTAIN",
            "evidence": [evidence] if evidence else [],
            "source_reference": citation.get("matched_source") or citation.get("text"),
            "explanation": citation.get("reason"),
            "recommendation": RECOMMENDATIONS[kind],
            "confidence": _round(citation.get("confidence")),
            "contradiction_probability": _round(citation.get("confidence")) if status == "contradicted" else None,
            "support_probability": None,
            "citation_kind": citation.get("kind"),
        })

    order = {"high": 0, "medium": 1, "low": 2}
    spans.sort(key=lambda s: (order[s["severity"]], s["start"] if s["start"] is not None else 1e9))
    return spans


def statement_kinds(claims, set_aside=None):
    """Counts of every statement kind: the judged claims and the statements set aside."""

    counts = {kind: 0 for kind in claim_kinds.KINDS}
    for claim in claims or []:
        counts[_kind(claim)] = counts.get(_kind(claim), 0) + 1
    for item in set_aside or []:
        counts[item["classification"]] = counts.get(item["classification"], 0) + 1
    return counts


def report(claims, reliability, conflicts=None, verification=None, text="", citations=None, set_aside=None):
    """
    The validation report for verified claims (see the header).
    citations: citations.check() results; when None they are found in the
    text here (format checks and the claims' own evidence; no knowledge-base
    lookup). set_aside: statements not judged (opinions, assumptions,
    unverifiable), reported with their kind.
    """

    claims = claims or []
    conflicts = conflicts or []
    reliability = reliability or {}
    verification = verification or {}
    claim_kinds.annotate(claims)
    if citations is None:
        try:
            citations = citation_check.check(text, (), claims, lookup=None)
        except Exception:  # noqa: BLE001 - citations are an addition, never the reason a report fails
            citations = []
    n = len(claims)

    decided = [c for c in claims if c.get("status") in DECIDED]
    # an opinion, assumption or unverifiable statement is never counted as false
    contradicted = [c for c in claims if c.get("status") == "CONTRADICTED" and _judged(c)]
    supported = [c for c in claims if c.get("status") in POSITIVE]
    malformed = [c for c in citations if c.get("status") == "malformed"]

    score = reliability.get("reliability_score")
    confidence = reliability.get("verification_confidence")
    score = None if score is None else score / 100
    confidence = None if confidence is None else confidence / 100

    # probability that at least one claim is false (unverified adds nothing)
    p_none_false = 1.0
    for claim in contradicted:
        weight = INFERENCE_WEIGHT if _kind(claim) == "inference" else 1.0
        p_none_false *= 1 - weight * (claim.get("contradiction_score") or 0)
    for conflict in conflicts:
        p_none_false *= 1 - (conflict.get("contradiction") or 0)
    for _ in malformed:
        p_none_false *= 1 - MALFORMED_CITATION_P
    available = bool(verification.get("available")) and n > 0
    hallucination = (1 - p_none_false) if available else None

    consistency = (len([c for c in decided if c.get("status") in POSITIVE]) / len(decided)
                   if decided else None)

    if not available:
        classification = "unverifiable"
        why = ("No factual claims were found to check." if n == 0
               else "Verification was not available: " + (verification.get("error") or "unknown reason."))
    elif contradicted and len(contradicted) / len(decided) >= FABRICATED_SHARE:
        classification = "fabricated"
        why = (f"{len(contradicted)} of {len(decided)} claims that the evidence could decide are "
               "contradicted by it.")
    elif contradicted or conflicts or malformed:
        classification = "misleading"
        parts = []
        if contradicted:
            parts.append(f"{len(contradicted)} claim{'s are' if len(contradicted) != 1 else ' is'} "
                         "contradicted by the evidence")
        if conflicts:
            parts.append(f"the response contradicts itself in {len(conflicts)} place"
                         f"{'s' if len(conflicts) != 1 else ''}")
        if malformed:
            parts.append(f"{len(malformed)} reference{'s are' if len(malformed) != 1 else ' is'} malformed "
                         "and cannot point to a real source")
        why = "; ".join(parts).capitalize() + ", while the rest is not."
    elif confidence is not None and confidence < DECIDED_MIN:
        classification = "unverifiable"
        why = (f"Only {len(decided)} of {n} claims could be checked against evidence; "
               "nothing was contradicted, but too little was confirmed to judge.")
    elif len(supported) / n >= TRUSTWORTHY_SUPPORTED and (score or 0) >= TRUSTWORTHY_RELIABILITY:
        classification = "trustworthy"
        why = f"{len(supported)} of {n} claims are supported by evidence and none is contradicted."
    else:
        classification = "partially_reliable"
        why = (f"{len(supported)} of {n} claims are supported and none is contradicted; "
               f"{n - len(supported)} could not be confirmed.")

    verdict = VERDICT_OF.get(classification, classification)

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
    if any(c.get("status") == "unverified" for c in citations):
        limitations.append("Cited sources that are not in the source context or the local knowledge base "
                           "are unverified: NEXORA works offline and cannot prove that a source does not "
                           "exist.")

    return {
        "reliability_score": _round(score),
        "confidence_score": _round(confidence),
        "hallucination_probability": _round(hallucination),
        "factual_consistency": _round(consistency),
        "verdict": verdict,
        "classification": classification,
        "decision": DECISIONS[classification],
        "verdict_reason": why,
        "recommended_action": RECOMMENDED_ACTIONS[classification],
        "limitations": limitations,
        "flagged_spans": flagged_spans(claims, conflicts, text, citations),
        "citations": [{k: c.get(k) for k in ("text", "kind", "status", "reason", "matched_source",
                                             "start", "end", "claim_id", "confidence")}
                      for c in citations],
        "statement_kinds": statement_kinds(claims, set_aside),
        "statements_set_aside": list(set_aside or [])[:20],
        "methodology": dict(METHODOLOGY),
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
    Only facts and inferences are verified; opinions, assumptions and
    unverifiable statements are listed in statements_set_aside.
    """

    started = time.perf_counter()
    nli = get_nli() if nli == "default" else nli
    text = str(response_text or "")
    context = _context_passages(source_context)

    # rules only: the language model is not needed to find the claims, and
    # it would take most of the 10 s budget
    claim_data = extract_claims(text, subject=subject, llm=None)
    claim_kinds.annotate(claim_data["claims"])
    judged = [c for c in claim_data["claims"] if c["classification"] in claim_kinds.JUDGED]
    set_aside = [{"text": c.get("text"), "classification": c["classification"],
                  "reason": claim_kinds.REASONS[c["classification"]], "skip_reason": None}
                 for c in claim_data["claims"] if c["classification"] not in claim_kinds.JUDGED]
    set_aside += claim_kinds.set_aside(claim_data.get("skipped"))
    # "[2]" or "(Smith et al., 2019)" is not part of what a sentence states;
    # the NLI model sees the claim without it (the sentence keeps it, so the
    # span and the citation still point at the original text)
    for claim in judged:
        bare = citation_check.strip_markers(claim["text"])
        if bare and bare != claim["text"]:
            claim["source_sentence"] = claim.get("source_sentence") or claim["text"]
            claim["text"] = bare
    claim_data = {**claim_data, "claims": judged}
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
    try:
        found_citations = citation_check.check(
            text, context, claims,
            lookup=citation_check.knowledge_base_lookup if use_knowledge_base else None)
    except Exception:  # noqa: BLE001 - citations are an addition, never the reason a check fails
        found_citations = []
    finished = time.perf_counter()

    return {
        **report(claims, reliability, conflicts, verification, text, citations=found_citations,
                 set_aside=set_aside),
        "claims": [{
            "id": c.get("id"), "text": c.get("text"), "status": c.get("status"),
            "classification": c.get("classification"),
            "verification_verdict": verification_verdict(c.get("status")),
            "support_probability": _round(c.get("support_score")),
            "contradiction_probability": _round(c.get("contradiction_score")),
            "contradiction_method": c.get("contradiction_method") or (
                "nli" if c.get("status") == "CONTRADICTED" else None),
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
