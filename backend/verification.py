# ============================================================
# NEXORA - CLAIM VERIFICATION
# ============================================================
#
# For every extracted claim:
#
#   1. Evidence: passages retrieved for the claim itself, plus those
#      already retrieved for the question.
#   2. Premises: passages are split into single sentences and pairs of
#      adjacent sentences; the windows sharing most words with the claim
#      are kept. NLI models judge short premises far more reliably than
#      whole passages.
#   3. NLI: each (premise, claim) pair is scored for entailment,
#      neutrality and contradiction.
#   4. Status, from the strongest entailment and contradiction found:
#
#        SUPPORTED         entailment >= SUPPORTED_MIN
#        LIKELY_SUPPORTED  entailment >= LIKELY_MIN
#        CONTRADICTED      contradiction >= CONTRADICTED_MIN in both
#                          directions (premise->claim and claim->premise)
#                          and contradiction > entailment
#        UNCERTAIN         relevant evidence, but no clear verdict, or
#                          support and contradiction at once (a conflict
#                          can resolve to CONTRADICTED, never to support)
#        NOT_VERIFIED      no relevant evidence in the knowledge base
#
# The status never comes from the claim's wording alone: without
# evidence a claim stays NOT_VERIFIED, however plausible it sounds.

import re
import time

import evidence as evidence_layer
from claims import split_sentences, strip_inline_markdown
from evidence.text import simple_stem, tokenize, STOPWORDS
from nli import NLIUnavailable


# Thresholds on NLI probabilities. Checked against the labelled claims
# in tests/data/verification_dev.json (tools/eval_verification.py).
SUPPORTED_MIN = 0.80
LIKELY_MIN = 0.50
CONTRADICTED_MIN = 0.70

# Contradiction at this level while some evidence at least likely
# supports the claim means the evidence disagrees with itself. Support
# only needs LIKELY_MIN: on a real answer, "Trees and shrubs take in
# water and carbon dioxide" (support 0.55) sat next to a sentence the
# model read as contradicting "leaves take in carbon dioxide" (0.76),
# and the claim is true.
CONFLICT_MIN = 0.70
CONFLICT_SUPPORT_MIN = LIKELY_MIN

# In a conflict, a premise must share at least this much more of the
# claim's words than the opposing premise to decide it.
CONFLICT_OVERLAP_MARGIN = 0.15

# ...or this many different sources contradict it at this level in both
# directions while support stays below SUPPORTED_MIN (see decide).
DECISIVE_CONTRADICTION = 0.95
DECISIVE_SOURCES = 2

# Kept at 3: with Wikipedia, 5 passages per claim brought in more
# loosely related sentences and more spurious contradictions than it
# recovered support (measured on tests/data/verification_dev.json).
PASSAGES_PER_CLAIM = 3
TITLE_PASSAGES_PER_CLAIM = 3      # the subject's article: openings + best match (subject_names)
# Raised from 6 after Wikipedia was added: with many more passages,
# curated sentences were crowded out of the budget.
PREMISES_PER_CLAIM = 10

# Each passage contributes at most this many premises, so one long or
# word-heavy source cannot fill the whole budget and push out a more
# relevant passage from another source.
PREMISES_PER_PASSAGE = 2

# Claims are searched with a looser keyword filter than questions: a
# contradiction is often worded differently from the claim ("unsorted"
# vs "sorted"), and the premise filter plus NLI judge relevance anyway.
CLAIM_SEARCH_MIN_COVERAGE = 0.4

# Share of a claim's content words a premise must contain to be judged
# at all. Below this the sentence is about something else.
MIN_PREMISE_OVERLAP = 0.25

STATUSES = (
    "SUPPORTED", "LIKELY_SUPPORTED", "UNCERTAIN", "CONTRADICTED", "NOT_VERIFIED"
)


# ------------------------------------------------------------
# PREMISES
# ------------------------------------------------------------

def _stems(text):
    return {
        simple_stem(t) for t in tokenize(text)
        if t not in STOPWORDS and (len(t) > 2 or t.isdigit())
    }


REFERRING_START = re.compile(
    r"^(it|its|this|these|they|their|such)\b", re.IGNORECASE
)


def passage_windows(passage_text, topic=""):
    """
    Single sentences and adjacent sentence pairs of a passage, as
    (text_for_nli, original_text) pairs.

    A sentence that starts with "It", "Its", "This" ... is shown to the
    NLI model with the passage topic in front, because the model cannot
    tell what the pronoun refers to ("Its time complexity is O(log n)"
    says nothing about binary search on its own). The original text is
    kept for measuring relevance, so the added topic words never make
    a sentence look more relevant than it is.
    """

    sentences = []

    for line in passage_text.splitlines():
        line = strip_inline_markdown(re.sub(r"^([-*+]|\d+[.)])\s+", "", line.strip()))
        if line:
            sentences.extend(split_sentences(line))

    def for_nli(sentence):
        if topic and REFERRING_START.match(sentence):
            return f"{topic}: {sentence}"
        return sentence

    windows = [(for_nli(s), s) for s in sentences]
    windows.extend(
        (f"{for_nli(a)} {b}", f"{a} {b}") for a, b in zip(sentences, sentences[1:])
    )

    return windows


def _topic(passage):
    """
    Most specific heading of a passage ("TCP and UDP > UDP" -> "UDP"),
    or "" when that heading names several things ("Overfitting and
    underfitting"): a pronoun's referent is then ambiguous, and guessing
    it wrongly would attach the claim's subject to the wrong sentence.
    """

    heading = passage.get("heading") or passage.get("title") or ""
    leaf = heading.split(" > ")[-1].strip()

    if re.search(r"\band\b|,|&|\bvs\.?\b|\bversus\b", leaf, re.IGNORECASE):
        return ""

    return leaf


# "Method Overloading: Overloaded methods must ..." -> the label is not
# the subject. Table claims ("TCP (Speed): ...") keep theirs: the column
# name is the subject.
LEADING_LABEL = re.compile(r"^[^:()]{1,40}:\s+")

# "At sea level, water freezes at 0 °C" -> the subject is water, not sea.
# "According to the WHO, water ..." -> the subject is water, not "according"
# (an attribution names a source, checked by citations.py, not the subject).
LEADING_PHRASE = re.compile(
    r"^(at|in|on|during|for|under|after|before|when|with|without|by|from|according to|"
    r"as (?:reported|stated|noted|described|shown) by)\b[^,]{1,40},\s+",
    re.IGNORECASE
)


# "Therefore, photosynthesis ..." -> the subject is photosynthesis: a
# connective opening an inference (claim_kinds.py) is not what it is about.
LEADING_CONNECTIVE = re.compile(
    r"^(therefore|thus|hence|consequently|accordingly|so|as a result|in other words|"
    r"this means that|it follows that|however|moreover|furthermore|also|in addition|in fact|"
    r"for example|for instance)\b,?\s+",
    re.IGNORECASE
)


SWAPPED_SUBJECT_MIN_WORDS = 3   # other content words a swapped-subject premise must all share

# A claim opening with a pronoun the claim splitter did not resolve does not
# say what it is about: in "They are used for creating small, one-time
# functions without a name." (lambda functions) the first content word was
# "creat", and a Wikipedia sentence about Kansas ("The Legislature created
# Scott County ... named in honor of ...") contradicted it. Such a claim may
# be contradicted only by a passage that mentions what the pronoun refers
# to: the subject of the nearest earlier claim without one. A window that
# names the referent is about the claim, as one naming its subject is.
UNRESOLVED_REFERENCE = re.compile(r"^(?:it|its|they|their|them|this|these|those|he|she|his|her)\b",
                                  re.IGNORECASE)


def claim_subject(claim_text):
    """
    The claim's first content word, usually its subject: "oxygen" in
    "The oxygen released during photosynthesis comes from water".
    """

    text = claim_text
    label = LEADING_LABEL.match(text)
    if label and len(label.group(0).split()) <= 4:
        text = text[label.end():]
    phrase = LEADING_PHRASE.match(text) or LEADING_CONNECTIVE.match(text)
    if phrase and len(text[phrase.end():].split()) >= 3:
        text = text[phrase.end():]

    for token in tokenize(text):
        if token not in STOPWORDS and (len(token) > 2 or token.isdigit()):
            return simple_stem(token)

    return None


def consistency_subject(claim_text):
    """
    What a claim is about, for comparing two claims of one answer, or None
    when that is unknown. A leading label names it ("Underfitting: The model
    is too simple ..." is about underfitting): with claim_subject alone, the
    label is dropped and "Overfitting: The model ..." and "Underfitting: The
    model ..." were both about "model" and judged to contradict each other.
    A claim opening with an unresolved pronoun ("This happens when ...")
    does not say what it is about.
    """

    text = claim_text.strip()
    if UNRESOLVED_REFERENCE.match(text):
        return None
    label = LEADING_LABEL.match(text)
    if label and len(label.group(0).split()) <= 4:
        stems = tuple(simple_stem(t) for t in tokenize(label.group(0))
                      if t not in STOPWORDS and (len(t) > 2 or t.isdigit()))
        if stems:
            return stems
    subject = claim_subject(text)
    return (subject,) if subject else None


def select_premises(claim_text, passages, referent=None):
    """
    Returns [(premise, passage, overlap, names_subject)] for the windows
    that share the most content words with the claim, best first.
    names_subject says whether the window itself (not an added topic)
    mentions the claim's subject. referent: for a claim opening with a
    pronoun, the subject the pronoun refers to (a stem), if known.
    """

    claim_stems = _stems(claim_text)
    subject = claim_subject(claim_text)
    pronoun = referent is not None and UNRESOLVED_REFERENCE.match(claim_text.strip())

    if not claim_stems:
        return []

    scored = []
    seen = set()

    for passage in passages:
        from_passage = []
        # a passage about something else entirely says nothing about "it"
        off_topic = pronoun and referent not in _stems(
            f"{passage.get('heading') or passage.get('title') or ''} {passage['text']}")

        for premise, original in passage_windows(passage["text"], _topic(passage)):
            if premise in seen:
                continue
            seen.add(premise)

            original_stems = _stems(original)
            overlap = len(claim_stems & original_stems) / len(claim_stems)

            if overlap >= MIN_PREMISE_OVERLAP:
                # The same statement with another subject is about the claim
                # too: "Oxygen is released as a by-product of photosynthesis"
                # contradicts "Nitrogen is released as a by-product of
                # photosynthesis" (a swapped-subject error), although it
                # does not name nitrogen.
                # "direct" when the window names the subject, "swapped" when
                # only the rule above makes it about the claim.
                rest = claim_stems - {subject}
                swapped = len(rest) >= SWAPPED_SUBJECT_MIN_WORDS and rest <= original_stems
                # for "Its running time is O(n squared)" a window naming
                # binary search, what "its" refers to, names the subject too
                named = subject in original_stems or (pronoun and referent in original_stems)
                names_subject = (subject is not None and not off_topic and
                                 ("direct" if named else
                                  "swapped" if swapped else False))
                # Prefer single sentences over pairs when equally good.
                from_passage.append((overlap, -len(original), premise, passage, names_subject))

        from_passage.sort(key=lambda item: (item[0], item[1]), reverse=True)
        scored.extend(from_passage[:PREMISES_PER_PASSAGE])

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)

    return [
        (premise, passage, round(overlap, 3), names_subject)
        for overlap, _, premise, passage, names_subject in scored[:PREMISES_PER_CLAIM]
    ]


# ------------------------------------------------------------
# DECISION
# ------------------------------------------------------------

def _source(passage):
    return {
        "heading": passage.get("heading") or passage.get("title"),
        "title": passage.get("title") or passage.get("heading"),
        "source_label": passage.get("source_label"),
        "url": passage.get("url") or "",
        "license": passage.get("license") or "",
        "chunk_id": passage.get("chunk_id"),
        # for the report's source type and credibility (trust.SOURCE_TIERS)
        # and for matching a cited source (citations.py)
        "origin": passage.get("origin"),
        "doc_id": passage.get("doc_id"),
    }


# ------------------------------------------------------------
# DETERMINISTIC MISMATCH (entity / year / number)
# ------------------------------------------------------------
# NLI models often stay neutral on a swapped name or date: "Python was
# created by James Gosling in 1975" against "Python was created by Guido
# van Rossum and first released in 1991" scored neither entailment nor a
# two-way contradiction, so the claim stayed UNCERTAIN. A plain check
# catches it: the same subject, the same relation (created / released /
# born / founded ...), and a different agent, year or count.
#
# It only decides a claim the NLI model left inconclusive, and only with
# a premise that names the claim's subject itself; it never overrides a
# supported or contradicted verdict. To avoid false contradictions:
#   - the premise sentence must name the subject (subject_names) and use a
#     verb of the same relation family as the claim;
#   - a year or "by <Name>" belongs to the nearest relation verb before it,
#     so "created by X and first released in 1991" gives the creation no
#     year and a claim "created in 1989" is not contradicted;
#   - names are compared by their capitalised words: any shared word
#     ("van Rossum" vs "Guido van Rossum") counts as the same agent;
#   - a count is compared only for the same unit right after the number,
#     with the same verb, and never after "first", "about", "over", "up to",
#     "more than", "less than", "at least", "nearly", "around", "almost".

RELATIONS = {
    "creation": r"creat\w*|made|make[sn]?|invent\w*|develop\w*|design\w*|wr[io]te|written|author\w*|"
                r"devis\w*|conceiv\w*",
    "release": r"releas\w*|launch\w*|publish\w*|introduc\w*|first appeared|unveil\w*",
    "founding": r"found(?:ed|s|ing)?|establish\w*|incorporat\w*",
    "discovery": r"discover\w*|identif\w*|isolat\w*",
    "birth": r"born",
    "death": r"died|dies|death",
}
RELATION_WORD = re.compile(r"\b(" + "|".join(f"(?P<{k}>{v})" for k, v in RELATIONS.items()) + r")\b",
                           re.IGNORECASE)
YEAR = re.compile(r"(?<![\d.,])(1[0-9]{3}|20[0-9]{2})(?![\d.,]\d)")
AGENT = re.compile(r"\bby\s+((?:[A-Z][\w.'’-]*|van|von|de|der|da|del|la|le)(?:\s+(?:[A-Z][\w.'’-]*|"
                   r"van|von|de|der|da|del|la|le))*)")
COUNT = re.compile(r"\b(has|have|had|is|are|was|were|contains?|consists? of)\s+(?:exactly\s+)?(\d+(?:[.,]\d+)?)"
                   r"\s+([a-z]+)\b", re.IGNORECASE)
APPROXIMATE = re.compile(r"\b(first|about|over|up to|more than|less than|at least|nearly|around|almost|"
                         r"roughly|approximately|some|only)\s+$", re.IGNORECASE)
AGENT_STOP = {"van", "von", "de", "der", "da", "del", "la", "le", "The", "A", "An"}

MISMATCH_CONTRADICTION = 0.8      # the contradiction score given to a mismatch (heuristic, not from NLI)


def _relation_facts(sentence):
    """
    {family: {"years": set, "agents": [(name words, name)]}} for the relation
    verbs of one sentence; a year or agent belongs to the nearest verb
    before it (or the first verb when none is before it).
    """

    verbs = [(m.start(), next(k for k in RELATIONS if m.group(k))) for m in RELATION_WORD.finditer(sentence)]
    if not verbs:
        return {}

    def owner(position):
        before = [family for start, family in verbs if start < position]
        return before[-1] if before else verbs[0][1]

    facts = {}
    for _, family in verbs:
        facts.setdefault(family, {"years": set(), "agents": []})
    for match in YEAR.finditer(sentence):
        facts[owner(match.start())]["years"].add(match.group(1))
    for match in AGENT.finditer(sentence):
        words = {w for w in re.findall(r"[A-Z][\w'’-]*", match.group(1)) if w not in AGENT_STOP}
        if words:
            facts[owner(match.start())]["agents"].append((words, match.group(1).strip()))
    return facts


def _counts(sentence):
    found = {}
    for match in COUNT.finditer(sentence):
        if APPROXIMATE.search(sentence[:match.start(2)]):
            continue
        verb = re.sub(r"s$", "", match.group(1).lower())
        verb = {"ha": "have", "had": "have", "is": "be", "are": "be", "was": "be", "were": "be"}.get(verb, verb)
        found.setdefault((verb, simple_stem(match.group(3).lower())), set()).add(match.group(2))
    return found


def _names_subject(sentence, names):
    return any(re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", sentence, re.IGNORECASE) for n in names)


def mismatch(claim_text, premise):
    """
    Why the premise contradicts the claim on a plain entity, year or
    count (see above), or None. Both must be about the claim's subject.
    """

    names = subject_names(claim_text)
    if not names:
        return None
    claim_facts = _relation_facts(claim_text)
    claim_counts = _counts(claim_text)
    if not claim_facts and not claim_counts:
        return None

    for sentence in split_sentences(premise) or [premise]:
        if not _names_subject(sentence, names):
            continue
        facts = _relation_facts(sentence)
        for family, said in claim_facts.items():
            found = facts.get(family)
            if not found:
                continue
            if said["years"] and found["years"] and not (said["years"] & found["years"]):
                return (f"the evidence gives {', '.join(sorted(found['years']))} where the claim says "
                        f"{', '.join(sorted(said['years']))} ({family}, \"{sentence.strip()}\")")
            for agent, written in said["agents"]:
                if found["agents"] and not any(agent & other for other, _ in found["agents"]):
                    theirs = " / ".join(text for _, text in found["agents"])
                    return (f"the evidence names {theirs} where the claim names {written} "
                            f"({family}, \"{sentence.strip()}\")")
        counts = _counts(sentence)
        for key, values in claim_counts.items():
            if key in counts and not (values & counts[key]):
                return (f"the evidence gives {', '.join(sorted(counts[key]))} {key[1]} where the claim says "
                        f"{', '.join(sorted(values))} (\"{sentence.strip()}\")")
    return None


def decide(scored, claim_text=None):
    """
    scored: [(premise, passage, overlap, probabilities)]
    Returns the verdict fields for one claim. claim_text (optional) enables
    the deterministic mismatch check for claims NLI leaves inconclusive.
    """

    best_support = max(scored, key=lambda s: s[3]["entailment"])
    support = best_support[3]["entailment"]

    # Only a sentence about the claim's own subject may contradict it.
    # With Wikipedia, "It comes from the air into the water" (about
    # oxygen dissolved in the ocean) "contradicted" the true claim that
    # photosynthetic oxygen comes from water; "IP is a connectionless
    # protocol" conflicted with "UDP is a connectionless protocol".
    about_subject = [s for s in scored if s[3].get("names_subject", True)]

    # A premise that names the subject and supports the claim outranks
    # one that is only about it by the swapped-subject rule. Wikipedia's
    # "Troyes ... is the capital city of the Aube department in France"
    # had "contradicted" "Paris is the capital city of France", which a
    # sentence about Paris supported (1.00).
    if (support >= LIKELY_MIN and best_support[3].get("names_subject", True) != "swapped"
            and any(s[3].get("names_subject") == "swapped" for s in about_subject)):
        about_subject = [s for s in about_subject if s[3].get("names_subject") != "swapped"]

    if about_subject:
        best_contra = max(about_subject, key=lambda s: s[3]["contradiction"])
        contradiction = best_contra[3]["contradiction"]
    else:
        best_contra = best_support
        contradiction = 0.0

    def verdict(status, confidence, driver, reason):
        premise, passage, overlap, probabilities = driver
        return {
            "status": status,
            "confidence": round(confidence, 3),
            "support_score": round(support, 3),
            "contradiction_score": round(contradiction, 3),
            "evidence": {
                "text": premise,
                **_source(passage),
                "nli": probabilities,
                "word_overlap": overlap,
            },
            "reason": reason,
        }

    heading = lambda d: d[1].get("heading") or d[1].get("title")  # noqa: E731

    if support >= CONFLICT_SUPPORT_MIN and contradiction >= CONFLICT_MIN:

        # NLI models often "contradict" a claim with a sentence about a
        # related but different thing (overriding vs overloading). When
        # one premise is clearly more on-topic, it decides; only a real
        # tie stays uncertain.
        support_overlap = best_support[2]
        contra_overlap = best_contra[2]

        # A conflict is never resolved towards "supported". On the second
        # held-out set, "javac turns Java directly into native machine
        # code" (contradiction 0.97) was marked likely supported because
        # the supporting sentence shared more words. Marking a false
        # claim as supported is the costliest error, so conflicting
        # evidence yields at most "uncertain".
        if contra_overlap - support_overlap >= CONFLICT_OVERLAP_MARGIN:
            return verdict(
                "CONTRADICTED", contradiction, best_contra,
                f"\"{heading(best_contra)}\" contradicts this claim "
                f"(contradiction probability {contradiction:.2f}); a "
                "supporting sentence was about a related but different point."
            )

        # Two independent sources that name the subject and contradict the
        # claim decisively both ways outweigh support that is only likely.
        # On the 2026-10-20 set, "IPv6 addresses are 64 bits long" was
        # contradicted (1.00) by the source context and by Wikipedia, and
        # "supported" (0.74) by a sentence about the first 64 bits of an
        # address. Windows of one passage count once: one article's
        # sentence read as contradicting a true claim must not decide.
        decisive = {
            s[1].get("doc_id") or s[1].get("chunk_id") for s in about_subject
            if s[3].get("names_subject", True) == "direct"
            and min(s[3].get("contradiction_forward", s[3]["contradiction"]),
                    s[3]["contradiction"]) >= DECISIVE_CONTRADICTION
        }
        if support < SUPPORTED_MIN and len(decisive) >= DECISIVE_SOURCES:
            return verdict(
                "CONTRADICTED", contradiction, best_contra,
                f"{len(decisive)} sources contradict this claim (contradiction probability "
                f"{contradiction:.2f}); the only support ({support:.2f}) was weaker and indirect."
            )

        return verdict(
            "UNCERTAIN", 1 - abs(support - contradiction), best_contra,
            "The evidence disagrees with itself: one passage supports this "
            f"claim ({support:.2f}) and another contradicts it "
            f"({contradiction:.2f})."
        )

    if contradiction >= CONTRADICTED_MIN and contradiction > support:
        return verdict(
            "CONTRADICTED", contradiction, best_contra,
            f"\"{heading(best_contra)}\" contradicts this claim "
            f"(contradiction probability {contradiction:.2f})."
        )

    if support >= SUPPORTED_MIN:
        return verdict(
            "SUPPORTED", support, best_support,
            f"\"{heading(best_support)}\" states this directly "
            f"(entailment probability {support:.2f})."
        )

    if support >= LIKELY_MIN:
        return verdict(
            "LIKELY_SUPPORTED", support, best_support,
            f"\"{heading(best_support)}\" partly supports this claim "
            f"(entailment probability {support:.2f}), but not conclusively."
        )

    # NLI was inconclusive: a premise that names the subject and states a
    # different agent, year or count for the same relation decides it
    # (see DETERMINISTIC MISMATCH). Only "direct" premises: one that is
    # about the claim only by the swapped-subject rule is not enough.
    if claim_text:
        direct = sorted((s for s in scored if s[3].get("names_subject", True) == "direct"
                         or s[3].get("names_subject") is True),
                        key=lambda s: s[2], reverse=True)
        for candidate in direct:
            why = mismatch(claim_text, candidate[0])
            if why:
                contradiction = max(contradiction, MISMATCH_CONTRADICTION)
                result = verdict(
                    "CONTRADICTED", contradiction, candidate,
                    f"\"{heading(candidate)}\" contradicts this claim: {why}. Decided by the entity/date "
                    "check because the NLI model was inconclusive "
                    f"(best support {support:.2f})."
                )
                result["contradiction_method"] = "mismatch"
                return result

    # Shown as evidence: the most relevant premise, not whichever one an
    # unrelated sentence happened to "support" most.
    most_relevant = max(about_subject or scored, key=lambda s: (s[2], s[3]["entailment"]))
    return verdict(
        # Confidence that the evidence neither supports nor refutes it.
        "UNCERTAIN", 1 - max(support, contradiction), most_relevant,
        "Related evidence was found, but it neither confirms nor "
        f"contradicts this claim (best support {support:.2f}, best "
        f"contradiction {contradiction:.2f})."
    )


def not_verified(reason):
    return {
        "status": "NOT_VERIFIED",
        "confidence": None,
        "support_score": None,
        "contradiction_score": None,
        "evidence": None,
        "reason": reason,
    }


# ------------------------------------------------------------
# PUBLIC API
# ------------------------------------------------------------

def subject_names(claim_text):
    """
    Article titles the claim's subject may have, most specific first:
    "The Pacific Ocean is ..." -> ["Pacific Ocean", "Pacific"].
    """

    text = claim_text.strip()
    label = LEADING_LABEL.match(text)
    if label and len(label.group(0).split()) <= 4:
        text = text[label.end():]
    phrase = LEADING_PHRASE.match(text) or LEADING_CONNECTIVE.match(text)
    if phrase and len(text[phrase.end():].split()) >= 3:
        text = text[phrase.end():]
    words = re.findall(r"[A-Za-z][A-Za-z0-9+#.-]*", text)
    while words and words[0].lower() in ("the", "a", "an"):
        words.pop(0)
    # a pronoun or other function word first: the subject is not named
    # ("Its running time is ..." is not about running)
    if not words or len(words[0]) < 3 or words[0].lower() in STOPWORDS or UNRESOLVED_REFERENCE.match(words[0]):
        return []
    names = [words[0]]
    if len(words) > 1 and words[1][:1].isupper() and words[1].lower() not in STOPWORDS:
        names.insert(0, f"{words[0]} {words[1]}")
    return names


def _claim_passages(claim, question_evidence, search, title_search=None):

    passages = {}

    for passage in question_evidence or []:
        passages[passage.get("chunk_id")] = passage

    try:
        for passage in search(claim["text"], k=PASSAGES_PER_CLAIM,
                              min_coverage=CLAIM_SEARCH_MIN_COVERAGE):
            passages.setdefault(passage.get("chunk_id"), passage)
    except Exception:  # noqa: BLE001 - a failed search leaves the question evidence
        pass

    # The article about the claim's subject, whatever its other words: a
    # passage contradicting a false claim lacks the false details, and the
    # coverage rule of search() drops it ("Python was created by James
    # Gosling in 1975" found only passages about Gosling, never Python's).
    if title_search is not None:
        for name in subject_names(claim["text"]):
            try:
                found = title_search(name, claim["text"], k=TITLE_PASSAGES_PER_CLAIM)
            except Exception:  # noqa: BLE001
                found = []
            for passage in found:
                passages.setdefault(passage.get("chunk_id"), passage)
            if found:
                break

    return list(passages.values())


def verify_claims(claim_data, question_evidence, nli, search=None, title_search="default"):
    """
    Adds a verdict to every claim in claim_data["claims"] (in place) and
    returns a summary:

    {
      "available": bool, "method": "nli" | None, "model": str | None,
      "device": str | None, "counts": {status: n},
      "latency_ms": int, "error": str | None
    }
    """

    # the subject's article (subject_names): by default with the real index, and not when
    # a caller passes its own search without one (tests with their own passages)
    if title_search == "default":
        title_search = evidence_layer.title_passages if search is None else None
    search = search or evidence_layer.search
    claims = (claim_data or {}).get("claims", [])
    counts = {status: 0 for status in STATUSES}
    started = time.perf_counter()

    summary = {
        "available": False, "method": None, "model": None, "device": None,
        "counts": counts, "latency_ms": 0, "error": None,
    }

    if nli is None or not nli.is_installed():
        reason = (
            "Verification is turned off." if nli is None
            else "The verification model is not installed."
        )
        for claim in claims:
            claim.update(not_verified(reason))
        counts["NOT_VERIFIED"] = len(claims)
        summary["error"] = reason
        return summary

    # Gather every (premise, claim) pair first, so the model runs in a
    # few large batches instead of once per claim.
    plans = []
    pairs = []

    referent = None
    for claim in claims:
        premises = select_premises(
            claim["text"], _claim_passages(claim, question_evidence, search, title_search), referent
        )
        if not UNRESOLVED_REFERENCE.match(claim["text"].strip()):
            referent = claim_subject(claim["text"])
        plans.append((claim, premises, len(pairs)))
        pairs.extend((premise, claim["text"]) for premise, _, _, _ in premises)

    try:
        probabilities = nli.predict(pairs)

        # A contradiction must hold in both directions. Measured on real
        # answers: sentences about a related but different concept
        # ("overloading uses different parameter lists" against a claim
        # about overriding) scored 0.74-0.94 forward but 0.01-0.24
        # backward, while every genuine contradiction scored >= 0.93
        # both ways. Only strong candidates are re-checked.
        reverse = [
            i for i, p in enumerate(probabilities)
            if p["contradiction"] >= min(CONTRADICTED_MIN, CONFLICT_MIN)
        ]

        if reverse:
            backward = nli.predict([(pairs[i][1], pairs[i][0]) for i in reverse])

            for i, b in zip(reverse, backward):
                forward = probabilities[i]["contradiction"]
                probabilities[i] = {
                    **probabilities[i],
                    "contradiction": min(forward, b["contradiction"]),
                    "contradiction_forward": forward,
                    "contradiction_backward": b["contradiction"],
                }

    except (NLIUnavailable, RuntimeError, OSError) as error:
        for claim in claims:
            claim.update(not_verified(f"Verification failed: {error}"))
        counts["NOT_VERIFIED"] = len(claims)
        summary["error"] = str(error)
        return summary

    for claim, premises, offset in plans:

        if not premises:
            claim.update(not_verified(
                "No passage in the local knowledge base addresses this claim."
            ))
        else:
            scored = [
                (premise, passage, overlap,
                 {**probabilities[offset + i], "names_subject": names_subject})
                for i, (premise, passage, overlap, names_subject) in enumerate(premises)
            ]
            claim.update(decide(scored, claim["text"]))
            claim["premises_checked"] = len(scored)

        counts[claim["status"]] += 1

    try:
        clause_pairs = confirm_compound_contradictions(claims, nli, counts)
    except (NLIUnavailable, RuntimeError, OSError):
        clause_pairs = 0        # the claim-level verdicts stand

    summary.update({
        "available": True,
        "method": "nli",
        "model": nli.model_name,
        "device": nli.device,
        "pairs_scored": len(pairs) + len(reverse) + clause_pairs,
        "latency_ms": round((time.perf_counter() - started) * 1000),
    })

    return summary


# ------------------------------------------------------------
# COMPOUND CLAIMS
# ------------------------------------------------------------
# A sentence that joins several statements should reach verification as
# separate claims (claims.model_decomposition). When it does not - the
# split was rejected, or the text came from POST /api/v1/verify - the NLI
# model judges the whole sentence, and one passage about part of it can
# "contradict" all of it. Measured on a real answer: "Using the energy
# from sunlight, the leaf converts these ingredients into glucose, which
# it uses for energy, and releases oxygen into the air" was contradicted
# (0.79) by "Glucose is used in respiration (to release energy in cells)",
# which contradicts none of its three facts.
#
# So a compound claim is called false only when the same evidence also
# contradicts one of its parts on its own (the main clause, or a later
# clause long enough to state something): both ways, like any
# contradiction. Otherwise it stays uncertain, with that reason.

COMPOUND_JOIN = re.compile(r";|, (?:and|but|while|whereas|which|meaning|ensuring)\b|\band also\b")
CLAUSE_MIN_WORDS = 5


def clauses(claim_text):
    """The parts of a compound claim worth checking alone; [] if it is not compound."""

    parts = [p.strip(" ,.") for p in COMPOUND_JOIN.split(claim_text)]
    if len(parts) < 2:
        return []
    main, rest = parts[0], parts[1:]
    return [main] + [p for p in rest if len(p.split()) >= CLAUSE_MIN_WORDS]


def confirm_compound_contradictions(claims, nli, counts):
    """
    Re-checks contradicted compound claims clause by clause (see above),
    in place; returns the number of NLI pairs scored.
    """

    checks = []
    for claim in claims:
        # a mismatch names the contradicted fact itself (a name, a year)
        if claim.get("contradiction_method") == "mismatch":
            continue
        if claim.get("status") == "CONTRADICTED" and (claim.get("evidence") or {}).get("text"):
            parts = clauses(claim["text"])
            if parts:
                checks.append((claim, claim["evidence"]["text"], parts))
    if not checks:
        return 0

    pairs = [(premise, part) for _, premise, parts in checks for part in parts]
    forward = nli.predict(pairs)
    backward = nli.predict([(part, premise) for premise, part in pairs])

    i = 0
    for claim, premise, parts in checks:
        scores = [min(forward[i + k]["contradiction"], backward[i + k]["contradiction"])
                  for k in range(len(parts))]
        i += len(parts)
        best = max(range(len(parts)), key=lambda k: scores[k])
        if scores[best] >= CONTRADICTED_MIN:
            claim["reason"] += f' The contradicted part: "{parts[best]}" ({scores[best]:.2f}).'
            claim["contradicted_part"] = parts[best]
            continue
        counts["CONTRADICTED"] -= 1
        counts["UNCERTAIN"] += 1
        claim.update({
            "status": "UNCERTAIN",
            "confidence": round(1 - claim.get("contradiction_score", 0), 3),
            "reason": ("This sentence joins several statements. The evidence contradicts the sentence as a "
                       f"whole ({claim.get('contradiction_score', 0):.2f}) but none of its parts on its own "
                       f"(at most {scores[best]:.2f}), so it is not called false."),
        })
    return len(pairs) * 2


# ------------------------------------------------------------
# INTERNAL CONSISTENCY
# ------------------------------------------------------------
# Two claims of the same answer can contradict each other ("overriding
# adds no runtime overhead" / "dynamic dispatch adds a small performance
# cost"). At most one of them can be true, whatever the evidence says.

# Claim pairs must share this many content words to be compared;
# unrelated claims cannot contradict each other.
CONSISTENCY_MIN_SHARED = 2
CONSISTENCY_MAX_PAIRS = 60


def check_consistency(claims, nli):
    """
    Returns [{"a": id, "b": id, "contradiction": p}] for claim pairs that
    contradict each other in both directions (the same rule as for
    evidence). Adds "conflicts_with" to the claims involved.
    """

    if nli is None or not nli.is_installed() or len(claims) < 2:
        return []

    stems = [_stems(c["text"]) for c in claims]
    subjects = [consistency_subject(c["text"]) for c in claims]
    candidates = []

    for i in range(len(claims)):
        for j in range(i + 1, len(claims)):
            # Claims about different things cannot contradict each
            # other: on real answers, "overloaded methods have different
            # parameter lists" vs "overriding methods have the same
            # parameter list", and TCP vs UDP table cells, were flagged.
            if subjects[i] is None or subjects[i] != subjects[j]:
                continue
            # Cells of a comparison table describe different features
            # ("Complexity: lower", "Bandwidth: higher"); comparing them
            # produced false self-contradictions.
            if claims[i].get("block") == claims[j].get("block") == "table_row":
                continue
            # Parts of one sentence restate it; a model split of "depends
            # on A, B and C" was judged to contradict itself.
            if claims[i].get("source_sentence") and \
                    claims[i].get("source_sentence") == claims[j].get("source_sentence"):
                continue
            shared = len(stems[i] & stems[j])
            if shared >= CONSISTENCY_MIN_SHARED:
                candidates.append((shared, i, j))

    # The most closely related pairs first, within a fixed budget.
    candidates.sort(reverse=True)
    candidates = candidates[:CONSISTENCY_MAX_PAIRS]

    if not candidates:
        return []

    try:
        forward = nli.predict(
            [(claims[i]["text"], claims[j]["text"]) for _, i, j in candidates]
        )
        strong = [
            (k, c) for k, c in enumerate(candidates)
            if forward[k]["contradiction"] >= CONTRADICTED_MIN
        ]
        backward = nli.predict(
            [(claims[j]["text"], claims[i]["text"]) for _, (_, i, j) in strong]
        ) if strong else []
    except (NLIUnavailable, RuntimeError, OSError):
        return []

    conflicts = []

    for (k, (_, i, j)), b in zip(strong, backward):
        score = min(forward[k]["contradiction"], b["contradiction"])

        if score >= CONTRADICTED_MIN:
            a_id, b_id = claims[i]["id"], claims[j]["id"]
            conflicts.append({"a": a_id, "b": b_id, "contradiction": round(score, 3)})
            claims[i].setdefault("conflicts_with", []).append(b_id)
            claims[j].setdefault("conflicts_with", []).append(a_id)

    return conflicts
