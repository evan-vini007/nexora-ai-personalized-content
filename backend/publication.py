# ============================================================
# NEXORA - WHAT IS PUBLISHED OF A GENERATED ANSWER
# ============================================================
#
# NEXORA writes an answer and then checks it. If it then showed the student
# its own explanation with "this is contradicted by the evidence" inside,
# the student could not learn from it. So after verification and the
# sentence corrections (correction.py), the answer passes a publication
# decision (decide), before anything is shown:
#
#   no contradicted claim left     -> "verified" (or "corrected" when the
#                                     corrections changed sentences)
#   contradicted claims left       -> section repair: the section holding
#                                     each one (at most MAX_SECTIONS, one
#                                     attempt each) is rewritten by the local
#                                     model, fixing the listed statements
#                                     with the evidence, using only words of
#                                     the section and the evidence; every
#                                     claim of the new section is verified
#                                     again and the repair is kept only when
#                                     none is contradicted
#   two claims contradicting each  -> the one without supporting evidence
#   other (self-contradiction)        (both when neither has any) is held back
#   still contradicted             -> "held_back": those sentences are taken
#                                     out of the published text and listed
#                                     separately with their evidence and the
#                                     reason (never silently), with the
#                                     option to regenerate the answer
#   claims could not be verified   -> "unverified": shown, never as verified
#
# Only CONTRADICTED claims are acted on: a claim without decisive evidence
# (UNCERTAIN, NOT_VERIFIED) is not evidence that it is false and stays.
# Bounded: no loop, at most MAX_SECTIONS model calls. Course preparation
# (course_prep.publishable) also refuses a lesson that had to hold back more
# than COURSE_HELD_BACK_MAX sentences: it is written again instead.

import copy
import json
import re

import correction
from claims import extract_claims, strip_inline_markdown
from llm import LLMUnavailable
from verification import check_consistency, verify_claims

MAX_SECTIONS = 2
MIN_SECTION_GROUNDING = 0.85      # share of a repaired section's content words from the section or evidence
MIN_LENGTH_RATIO = 0.6            # a repair may not drop most of a section
COURSE_HELD_BACK_MAX = 2

HEADING = re.compile(r"^\s{0,3}#{1,6}\s")

SECTION_SCHEMA = {"type": "object", "properties": {"section": {"type": "string"}}, "required": ["section"]}
SECTION_SYSTEM = """You fix one section of an educational answer so that it is accurate. Reply with JSON only: {"section": "..."} where the value is the corrected section in Markdown.

Rules:
- Keep the first line (the heading) exactly as it is, if there is one.
- Fix only the listed statements so that they agree with the evidence. Keep every other sentence, its order and its style.
- Do not add facts that are in neither the section nor the evidence.
- Keep the section about as long as it was."""


def sections(markdown):
    """[(start line, end line)] of the answer's blocks: each heading with its body, and the text before the first."""
    lines = markdown.split("\n")
    starts = [0] + [i for i, line in enumerate(lines) if HEADING.match(line) and i > 0]
    bounds = []
    for k, start in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        if any(lines[i].strip() for i in range(start, end)):
            bounds.append((start, end))
    return lines, bounds


def section_of(markdown, sentence):
    """(start, end, text) of the block holding the sentence (plain-text match), or None."""
    lines, bounds = sections(markdown)
    for start, end in bounds:
        block = "\n".join(lines[start:end])
        if sentence in block or sentence in strip_inline_markdown(block):
            return start, end, block
    return None


def _repair(block, flagged, subject, llm):
    lines = [f"Topic: {subject or 'the question'}", "Section:", block, "", "Statements to fix:"]
    for claim in flagged:
        lines.append(f"- {claim['text']}")
    evidence = [((c.get("evidence") or {}).get("text")) for c in flagged]
    evidence = [e for e in dict.fromkeys(evidence) if e]
    if evidence:
        lines.append("Evidence:")
        lines += [f"- {e}" for e in evidence]
    result = llm.chat([{"role": "system", "content": SECTION_SYSTEM}, {"role": "user", "content": "\n".join(lines)}],
                      temperature=0, max_tokens=900, json_schema=SECTION_SCHEMA)
    try:
        text = json.loads(result.text).get("section", "")
    except (json.JSONDecodeError, AttributeError) as error:
        raise LLMUnavailable("Model returned invalid section JSON.") from error
    return str(text).strip(), evidence


def acceptable(new, old, evidence, subject):
    """Why a repaired section may not be used ([] when it may)."""
    problems = []
    if not new:
        return ["empty"]
    old_lines = old.strip().split("\n")
    if HEADING.match(old_lines[0]) and new.split("\n")[0].strip() != old_lines[0].strip():
        problems.append("the heading changed")
    if "```" in old or "```" in new:
        problems.append("the section holds code, which is never rewritten")
    allowed = (correction._content_words(old) | correction._content_words(" ".join(evidence))
               | correction._content_words(subject or "") | correction.QUALIFIERS)
    words = correction._content_words(new)
    if words and len(words & allowed) / len(words) < MIN_SECTION_GROUNDING:
        problems.append("it adds content that is in neither the section nor the evidence")
    if len(new) < MIN_LENGTH_RATIO * len(old):
        problems.append("it drops most of the section")
    meta = (correction._content_words(new) & correction.META_WORDS) - correction._content_words(old)
    if meta:
        problems.append("it talks about the answer instead of the topic")
    return problems


def remove(markdown, claim):
    """
    The answer without the claim's sentence; a table row is removed whole
    (taking text out of one cell would break the table). None when the
    text cannot be found.
    """
    sentence = claim.get("source_sentence") or claim["text"]
    if claim.get("block") == "table_row":
        lines = markdown.split("\n")
        cells = [c.strip() for c in sentence.split("|") if c.strip()]
        for index, line in enumerate(lines):
            plain = strip_inline_markdown(line)
            if line.lstrip().startswith("|") and cells and all(c in plain for c in cells):
                del lines[index]
                return "\n".join(lines)
        return None
    return correction.replace_sentence(markdown, sentence, "")


def _counts(claims):
    counts = {s: 0 for s in ("SUPPORTED", "LIKELY_SUPPORTED", "UNCERTAIN", "CONTRADICTED", "NOT_VERIFIED")}
    for claim in claims:
        status = claim.get("status", "NOT_VERIFIED")
        counts[status] = counts.get(status, 0) + 1
    return counts


def decide(result, subject, question_evidence, llm, nli, search=None):
    """
    The publication decision for one generated answer (see the header).
    Changes result["content"], ["claims"], ["consistency"] and the
    verification counts in place when sections are repaired or sentences
    held back; returns the record kept as result["publication"].
    """

    verification = result.get("verification") or {}
    claim_data = result.get("claims") or {}
    claims = claim_data.get("claims", [])
    corrected = [e for e in (result.get("correction") or {}).get("edits", []) if e.get("action") != "kept"]
    record = {"status": None, "explanation": "", "held_back": [], "sections_repaired": [], "repairs_rejected": [],
              "corrected_sentences": len(corrected)}

    if not verification.get("available"):
        record.update(status="unverified", explanation="The claims could not be checked against evidence, so this "
                      "answer is shown as unverified, not as verified.")
        return record

    def contradicted():
        return [c for c in claims if c.get("status") == "CONTRADICTED"]

    if not contradicted() and not result.get("consistency"):
        record.update(status="corrected" if corrected else "verified",
                      explanation=(f"{len(corrected)} sentence{'s' if len(corrected) != 1 else ''} corrected against "
                                   "the evidence; no claim is contradicted now." if corrected
                                   else "No claim is contradicted by the evidence."))
        return record

    markdown = result.get("content", "")
    changed = False

    # ---- section repair (bounded) ----
    if llm is not None and llm.is_available():
        by_block = {}
        for claim in contradicted():
            found = section_of(markdown, claim.get("source_sentence") or claim["text"])
            if found:
                by_block.setdefault(found[2], []).append(claim)
        for block, flagged in list(by_block.items())[:MAX_SECTIONS]:
            try:
                new, evidence = _repair(block, flagged, subject, llm)
            except LLMUnavailable as error:
                record["repairs_rejected"].append({"section": block.split("\n")[0][:80], "why": [str(error)]})
                continue
            why = acceptable(new, block, evidence, subject)
            new_claims = []
            if not why:
                data = extract_claims(new, subject=subject, llm=None)
                verify_claims(data, question_evidence, nli, **({"search": search} if search else {}))
                new_claims = data["claims"]
                if any(c.get("status") == "CONTRADICTED" for c in new_claims):
                    why.append("the repaired section is still contradicted by the evidence")
            if why:
                record["repairs_rejected"].append({"section": block.split("\n")[0][:80], "why": why})
                continue
            if block not in markdown:
                continue
            markdown = markdown.replace(block, new, 1)
            plain_block = strip_inline_markdown(block)
            claims = [c for c in claims if (c.get("source_sentence") or c["text"]) not in block
                      and (c.get("source_sentence") or c["text"]) not in plain_block]
            for k, c in enumerate(new_claims, 1):
                c["id"] = f"s{len(record['sections_repaired']) + 1}c{k}"
                c["repaired"] = True
                claims.append(c)
            record["sections_repaired"].append({"section": block.split("\n")[0][:80],
                                                "fixed": [c["text"] for c in flagged]})
            changed = True

    # ---- hold back what is still contradicted ----
    for claim in contradicted():
        sentence = claim.get("source_sentence") or claim["text"]
        new_markdown = remove(markdown, claim)
        if new_markdown is None:
            continue
        markdown = new_markdown
        same = [c for c in claims if (c.get("source_sentence") or c["text"]) == sentence]
        claims = [c for c in claims if (c.get("source_sentence") or c["text"]) != sentence]
        evidence = claim.get("evidence") or {}
        record["held_back"].append({
            "sentence": sentence, "claims": [c["text"] for c in same],
            "reason": claim.get("reason") or "The evidence contradicts this statement.",
            "evidence": {"text": evidence.get("text"), "source": evidence.get("source_label") or evidence.get("title"),
                         "url": evidence.get("url")} if evidence.get("text") else None})
        changed = True

    # ---- claims of the answer that contradict each other ----
    # Which of the two is wrong is not known: the one without supporting
    # evidence is held back, or both when neither has support.
    conflicts = check_consistency([copy.copy(c) for c in claims], nli) if changed else (result.get("consistency") or [])
    by_id = {c["id"]: c for c in claims}
    for conflict in conflicts:
        pair = [by_id.get(conflict["a"]), by_id.get(conflict["b"])]
        if None in pair:
            continue
        supported = [c for c in pair if c.get("status") in correction.POSITIVE]
        hold = [c for c in pair if c not in supported] if len(supported) == 1 else             (pair if not supported else [pair[1]])
        for claim in hold:
            sentence = claim.get("source_sentence") or claim["text"]
            new_markdown = remove(markdown, claim)
            if new_markdown is None:
                continue
            markdown = new_markdown
            other = pair[1] if claim is pair[0] else pair[0]
            same = [c for c in claims if (c.get("source_sentence") or c["text"]) == sentence]
            claims = [c for c in claims if (c.get("source_sentence") or c["text"]) != sentence]
            for c in same:
                by_id.pop(c["id"], None)
            record["held_back"].append({
                "sentence": sentence, "claims": [c["text"] for c in same],
                "reason": f"It contradicts another statement of the same answer (“{other['text']}”), and the "
                          "evidence did not settle which is right.",
                "evidence": None})
            changed = True

    if changed:
        final = []
        for c in claims:
            c = copy.copy(c)
            c.pop("conflicts_with", None)
            final.append(c)
        result["content"] = markdown
        result["claims"] = {**claim_data, "claims": final}
        result["consistency"] = check_consistency(final, nli)
        result["verification"] = {**verification, "counts": _counts(final)}

    held, repaired = len(record["held_back"]), len(record["sections_repaired"])
    if held:
        record.update(status="held_back", explanation=(
            f"NEXORA held back {held} statement{'s' if held != 1 else ''} that the evidence contradicted, or that "
            "contradicted the answer itself, and that could not be corrected; the rest of the answer is shown. The held-back statements are listed with "
            "their evidence, and you can ask for a new version."))
    else:
        record.update(status="corrected", explanation=(
            f"{repaired} section{'s' if repaired != 1 else ''} rewritten and checked again against the evidence; "
            "no claim is contradicted now."))
    return record
