# ============================================================
# NEXORA - CLAIM EXTRACTION
# ============================================================
#
# Breaks a generated Markdown answer into individual factual claims,
# the unit that later phases verify against evidence.
#
#   1. Rules parse the answer into sentences, list items and table
#      cells, and set aside text that makes no factual claim (code,
#      headings, stories, questions, instructions, meta text). Every
#      skipped sentence keeps its reason.
#   2. Optionally, the local model splits compound sentences into
#      atomic, self-contained claims. Its output is checked against
#      the source sentence; a claim that introduces content not in the
#      sentence is discarded and the sentence itself is kept, so the
#      extractor cannot add claims the answer never made.

import json
import re

from citations import strip_markers as strip_citation_markers
from llm import LLMUnavailable


MAX_CLAIMS = 20

# Sentences sent to the model for splitting into atomic claims.
MAX_MODEL_SENTENCES = 5
# Subject, verb, object: "TCP is reliable." is a complete claim.
MIN_CLAIM_WORDS = 3

# Sections that illustrate or coach rather than state facts.
ILLUSTRATIVE_SECTIONS = re.compile(
    r"\b(story|stories|analog(?:y|ies)|imagine|personali[sz]ed connection|connect it to you|"
    r"learning guidance|your story)\b",
    re.IGNORECASE
)

# Sentence openings that instruct, invite or narrate.
NON_CLAIM_OPENINGS = re.compile(
    r"^(?:(?:sure|certainly|of course|okay|ok|alright|absolutely|great|no problem)[,!.]?\s+)?"
    r"(let'?s|let us|imagine|picture|suppose|think of|think about|consider|"
    r"remember|try|feel free|keep in mind|hope|happy|now,? let|in this "
    r"(answer|explanation|section|lesson)|i will|i'll|we will|we'll|you will "
    r"learn|you'll learn|here('s| is| are)|below (is|are)|as you can see|"
    r"great question|in summary,?$)\b",
    re.IGNORECASE
)

# Imperative verbs that start step-by-step instructions.
IMPERATIVE_OPENINGS = re.compile(
    r"^(use|run|open|create|install|click|write|define|call|add|import|"
    r"compile|start|begin|check|make sure|ensure|set|go|choose|select|"
    r"declare|initiali[sz]e|print|return|repeat|continue|stop)\b",
    re.IGNORECASE
)

MISCONCEPTION_LABEL = re.compile(
    r"^(\*\*)?(common )?(misconceptions?|myths?|mistakes?|incorrect|wrong|"
    r"false belief|misunderstanding)\b[^:]{0,20}:",
    re.IGNORECASE
)

# Opinion, stated uncertainty and prediction: set aside (shown as such),
# never checked as facts, never counted as false.
OPINION = re.compile(
    r"\b(in my (opinion|view)|i (think|believe|feel)|personally|arguably|it seems to me|"
    r"my (view|opinion) is)\b",
    re.IGNORECASE
)
STATED_UNCERTAINTY = re.compile(
    r"^(perhaps|maybe|possibly)\b|\b(it is (still )?(unclear|unknown|uncertain|not known)|"
    r"no one (yet )?knows|(scientists|researchers|experts) (are|remain) (unsure|uncertain|divided)|"
    r"is (still )?(debated|disputed|an open question)|(may|might) never)\b",
    re.IGNORECASE
)
# A belief reported, not asserted: "Some people believe sound cannot
# travel through water" is true as a report and says nothing about sound.
REPORTED_BELIEF = re.compile(
    r"^(some|many|most|a few|few|other)\s+(people|students|learners|beginners|programmers|"
    r"developers|users|experts|scientists|researchers|historians)\s+(still\s+)?"
    r"(believe|think|assume|claim|say|feel|argue)\b|"
    r"^it is (often|commonly|sometimes|widely) (said|believed|thought|claimed)\b|"
    r"^a common (myth|misconception|belief) is\b",
    re.IGNORECASE
)
PREDICTION = re.compile(
    r"\b(will (probably|likely)|(is|are) expected to|(is|are) predicted to|(is|are) forecast to|"
    r"in the (coming|next) (years|decades))\b",
    re.IGNORECASE
)

# A short exclamation that points at what was just shown ("That's recursion
# in action!") remarks on it and states nothing to check; a factual
# sentence that merely ends in "!" is still a claim.
EXCLAMATION = re.compile(
    r"^(and\s+)?(that's|that is|this is|there you (go|have it)|here it is|voila|ta-da)\b[^.?]*!\s*$",
    re.IGNORECASE
)
EXCLAMATION_MAX_WORDS = 8

EVALUATIVE = re.compile(
    r"\b(amazing|fascinating|beautiful|exciting|cool|awesome|fun|wonderful)\b",
    re.IGNORECASE
)

# Clearly absolute wording only; words like "all" or "every" occur in
# too many ordinary sentences to be a useful risk signal.
ABSOLUTE_TERMS = re.compile(
    r"\b(always|never|guaranteed?|certainly|definitely|impossible|"
    r"completely|perfectly|entirely|without exception|cannot fail|"
    r"in all cases|every time|no exceptions)\b|\b100\s*%",
    re.IGNORECASE
)

HEDGE_TERMS = re.compile(
    r"\b(may|might|could|often|usually|typically|generally|sometimes|"
    r"likely|unlikely|tends? to|in most cases|approximately|roughly)\b",
    re.IGNORECASE
)

NUMBER = re.compile(r"\b\d+(?:[.,]\d+)?(?:\s?%)?")

# Abbreviations whose period does not end a sentence.
ABBREVIATIONS = ["e.g.", "i.e.", "etc.", "vs.", "approx.", "Dr.", "Mr.",
                 "Mrs.", "Ms.", "Fig.", "No.", "U.S.", "a.k.a."]


# ------------------------------------------------------------
# MARKDOWN -> TEXT UNITS
# ------------------------------------------------------------

def strip_inline_markdown(text):

    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = re.sub(r"(?<![\w*])([*_])(?!\s)(.+?)(?<!\s)\1(?![\w*])", r"\2", text)
    text = re.sub(r"<[^>]+>", "", text)

    return re.sub(r"\s+", " ", text).strip()


def split_sentences(text):

    protected = text

    for index, abbreviation in enumerate(ABBREVIATIONS):
        protected = protected.replace(abbreviation, f"\u0000{index}\u0000")

    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])", protected)

    sentences = []

    for part in parts:
        for index, abbreviation in enumerate(ABBREVIATIONS):
            part = part.replace(f"\u0000{index}\u0000", abbreviation)
        part = part.strip()
        if part:
            sentences.append(part)

    return sentences


def _table_cells(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def iter_units(markdown):
    """
    Yields (section, block, text) for every piece of prose in the
    answer. block is "paragraph", "list_item", "table_row" or one of
    the skipped kinds "code" and "heading".
    """

    section = ""
    paragraph = []
    in_code = False
    table_header = None

    def flush():
        if paragraph:
            text = " ".join(paragraph)
            paragraph.clear()
            return text
        return None

    for raw in markdown.splitlines():

        line = raw.strip()

        if line.startswith("```"):
            text = flush()
            if text:
                yield section, "paragraph", text
            in_code = not in_code
            if in_code:
                yield section, "code", ""
            continue

        if in_code:
            continue

        heading = re.match(r"^#{1,6}\s+(.*)$", line)
        if heading:
            text = flush()
            if text:
                yield section, "paragraph", text
            section = strip_inline_markdown(heading.group(1))
            table_header = None
            yield section, "heading", section
            continue

        if line.startswith("|"):
            text = flush()
            if text:
                yield section, "paragraph", text

            cells = _table_cells(line)

            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue

            if table_header is None:
                table_header = cells
            else:
                yield section, "table_row", (table_header, cells)
            continue

        table_header = None

        if not line:
            text = flush()
            if text:
                yield section, "paragraph", text
            continue

        item = re.match(r"^([-*+]|\d+[.)])\s+(.*)$", line)
        if item:
            text = flush()
            if text:
                yield section, "paragraph", text
            yield section, "list_item", item.group(2)
            continue

        if line.startswith(">"):
            line = line.lstrip("> ")

        paragraph.append(line)

    text = flush()
    if text:
        yield section, "paragraph", text


# First words of a cell that read as a verb phrase: "Establishes a
# connection", "Uses less memory", "Provides ordering".
NOT_VERBS = re.compile(r"(ss|ous|less|ics|ness|is|us|yes)$", re.IGNORECASE)


def _starts_with_verb(value):
    first = value.split()[0] if value.split() else ""
    return (
        len(first) > 3
        and first.lower().endswith("s")
        and first.isalpha()
        and not NOT_VERBS.search(first)
    )


def table_row_claims(header, cells):
    """
    One sentence per cell, so the NLI model sees a normal statement
    rather than a fragment:

    | Feature     | TCP                       | UDP            |
    | Connection  | Establishes a connection  | Connectionless |

      -> "TCP establishes a connection."
      -> "UDP's connection is connectionless."

    Analogy labels in headers ("UDP (Noisy Room)") are dropped.
    """

    if len(cells) < 2 or len(header) < 2:
        return []

    feature = strip_inline_markdown(cells[0])
    claims = []

    for column, value in zip(header[1:], cells[1:]):
        column = re.sub(r"\s*\([^)]*\)", "", strip_inline_markdown(column)).strip()
        value = strip_inline_markdown(value).rstrip(".")

        if not value or value in ("-", "—", "N/A", "n/a") or not column:
            continue

        if _starts_with_verb(value):
            text = f"{column} {value[0].lower()}{value[1:]}"
        else:
            text = f"{column}'s {feature.lower()} is {value[0].lower()}{value[1:]}"

        claims.append(text + ".")

    return claims


# ------------------------------------------------------------
# CLASSIFICATION
# ------------------------------------------------------------

def skip_reason(sentence, section):
    """Why a sentence is not a factual claim, or None if it is one."""

    # Typographic apostrophes ("Here’s", "Let’s") match the same rules.
    sentence = sentence.replace("\u2019", "'")

    words = sentence.split()

    if ILLUSTRATIVE_SECTIONS.search(section or ""):
        return "illustration"

    if sentence.rstrip().endswith("?"):
        return "question"

    # "Here's a simple comparison:" introduces a list or table.
    if sentence.rstrip().endswith(":"):
        return "introduces a list or table"

    # "(Smith et al., 2019)." or "[3]" on its own cites a source and states
    # nothing; the citation itself is checked by citations.py
    if (re.search(r"\[\d|\(\D*\d{4}", sentence)
            and not re.search(r"[A-Za-z]{3,}", strip_citation_markers(sentence))):
        return "citation only"

    if len(words) < MIN_CLAIM_WORDS:
        return "too short"

    if re.search(r"→|->|=>", sentence) and len(words) <= 12:
        return "diagram"

    if NON_CLAIM_OPENINGS.search(sentence):
        return "instruction or meta text"

    # The answer is describing a wrong belief, not asserting it.
    if MISCONCEPTION_LABEL.search(sentence):
        return "misconception (stated as wrong)"

    if IMPERATIVE_OPENINGS.search(sentence):
        return "instruction"

    if EVALUATIVE.search(sentence) or OPINION.search(sentence):
        return "opinion"

    if len(words) <= EXCLAMATION_MAX_WORDS and EXCLAMATION.search(sentence.strip()):
        return "exclamation"

    if STATED_UNCERTAINTY.search(sentence):
        return "stated uncertainty"

    if REPORTED_BELIEF.search(sentence):
        return "reported belief"

    if PREDICTION.search(sentence):
        return "prediction"

    if not re.search(r"[A-Za-z]{3,}", sentence) or re.search(r"[{};]\s*$", sentence):
        return "code"

    return None


def claim_signals(text):

    return {
        # "not always" is a qualified statement, not an absolute one.
        "absolute_terms": sorted({
            m.group(0).lower() for m in ABSOLUTE_TERMS.finditer(text)
            # "n't" has no word boundary before it ("doesn't").
            if not re.search(r"(\bnot|n't|\bno|\bnever)\s+$",
                             text[max(0, m.start() - 12):m.start()].lower())
        }),
        "hedges": sorted({
            m.group(0).lower() for m in HEDGE_TERMS.finditer(text)
        }),
        "numbers": [m.group(0).strip() for m in NUMBER.finditer(text)]
    }


def _content_words(text):
    # Numbers always count: "8 bytes" and "20 bytes" are different claims.
    tokens = (
        t.rstrip(".-")
        for t in re.findall(r"[a-z0-9][a-z0-9+#.-]*", text.lower())
    )

    return {w for w in tokens if len(w) > 2 or w[:1].isdigit()}


def _normalized(text):
    return " ".join(sorted(_content_words(text)))


# ------------------------------------------------------------
# MODEL DECOMPOSITION
# ------------------------------------------------------------

DECOMPOSE_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "claims": {"type": "array", "items": {"type": "string"}}
                },
                "required": ["id", "claims"]
            }
        }
    },
    "required": ["items"]
}

DECOMPOSE_SYSTEM = """You split sentences into atomic factual claims. Reply with JSON only.

For each numbered sentence:
- Return 1 to 3 claims. Each claim states exactly one fact.
- Make each claim self-contained: replace "it", "this", "they" and similar words with the thing they refer to. The topic is: {subject}.
- Use only information that is in the sentence. Do not add facts, examples or explanations.
- Keep the original wording as much as possible.
- If the sentence has no factual content, return an empty list."""

# Share of a model claim's content words that must come from its source
# sentence or the topic. Lower values let paraphrases through; higher
# values reject legitimate pronoun resolution.
MIN_GROUNDED_WORDS = 0.75

# Share of a sentence's content words that its replacement claims must
# keep. Connectives such as "meaning" or "ensuring" may be dropped;
# facts may not.
MIN_SENTENCE_COVERAGE = 0.6


LEADING_REFERENCE = re.compile(
    r"^(it|its|this|these|that|those|they|their|them|both|he|she|"
    r"such|the latter|the former)\b",
    re.IGNORECASE
)

COMPOUND = re.compile(r";|, (and|but|while|whereas|which|meaning|ensuring)\b|\band also\b")


def needs_decomposition(sentence):
    """
    True when a sentence is unlikely to be a single self-contained
    claim: it starts with a reference to something earlier, joins
    several statements, or is long.
    """

    words = len(sentence.split())

    return bool(
        LEADING_REFERENCE.search(sentence)
        or COMPOUND.search(sentence)
        # "X is A and does B": two facts joined without a comma.
        or (words >= 8 and re.search(r"\band\b", sentence))
        or words > 22
    )


def model_decomposition(sentences, subject, llm):
    """
    Returns {sentence_index: [claims]} for the sentences the model
    split acceptably. Raises LLMUnavailable on model failure.
    """

    numbered = "\n".join(f"{i}. {s}" for i, s in enumerate(sentences, 1))

    result = llm.chat(
        [
            {"role": "system",
             "content": DECOMPOSE_SYSTEM.format(subject=subject or "the question")},
            {"role": "user", "content": numbered}
        ],
        temperature=0,
        max_tokens=60 * len(sentences) + 100,
        json_schema=DECOMPOSE_SCHEMA
    )

    try:
        items = json.loads(result.text).get("items", [])
    except (json.JSONDecodeError, AttributeError) as error:
        raise LLMUnavailable("Model returned invalid claim JSON.") from error

    # Small models misnumber their output (claims for sentence 3 filed
    # under id 2, and so on), so ids are ignored: every claim is matched
    # to the sentence it draws its words from.
    allowed_extra = _content_words(subject or "")
    sentence_words = [_content_words(s) for s in sentences]
    assigned = {}

    for item in items:
        if not isinstance(item, dict):
            continue

        for claim in item.get("claims") or []:
            claim = re.sub(r"\s+", " ", str(claim)).strip()
            words = _content_words(claim)

            if len(claim.split()) < MIN_CLAIM_WORDS or not words:
                continue

            best_index, best_grounded = None, 0.0

            for index, source in enumerate(sentence_words):
                grounded = len(words & (source | allowed_extra)) / len(words)
                if grounded > best_grounded:
                    best_index, best_grounded = index, grounded

            if best_grounded >= MIN_GROUNDED_WORDS:
                assigned.setdefault(best_index, []).append(
                    claim if claim.endswith((".", "!")) else claim + "."
                )

    # A sentence is replaced only when its claims together keep most of
    # what it said; a split that silently drops content is not used.
    accepted = {}

    for index, group in assigned.items():
        group = list(dict.fromkeys(group))[:3]
        source = sentence_words[index]
        covered = set().union(*(_content_words(c) for c in group))

        if source and len(source & covered) / len(source) >= MIN_SENTENCE_COVERAGE:
            accepted[index] = group

    return accepted


# ------------------------------------------------------------
# PUBLIC API
# ------------------------------------------------------------

CODE_FENCE = re.compile(r"```[\w+#-]*\n(.*?)```", re.DOTALL)

# Names a sentence can only be talking about if it describes the
# answer's own code: identifiers with underscores or inner capitals, and
# names followed by "(" in the code (functions, methods, constructors).
IDENTIFIER = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
CODE_WORD = re.compile(r"\b([A-Za-z]+_[A-Za-z0-9_]+|[a-z]+[A-Z][A-Za-z0-9]*)\b")
COMMON_NAMES = {"print", "main", "len", "range", "return", "if", "for", "while",
                "int", "str", "list", "max", "min", "sum", "input", "System"}


# Functions, methods and classes the code defines (Python and Java/C-like).
DEFINED_NAME = re.compile(
    r"\bdef\s+(\w+)|\bclass\s+(\w+)"
    r"|\b(?:public|private|protected|static)\s+(?:static\s+)?[\w<>\[\]]+\s+(\w+)\s*\("
)

# Sentences that walk through "the program" rather than state a fact
# about the topic.
CODE_REFERENCE = re.compile(
    r"\b(the|this|our|above|following|that) (program|code|function|method|loop|"
    r"script|snippet|implementation|example)\b"
    r"|^\s*(we|here,? we|first,? we|then,? we|next,? we)\b"
    r"|\bwe (start|begin|iterate|compare|loop|check|call|return|initiali[sz]e|"
    r"set|use|update|keep|define|create|pass|print|store)\b",
    re.IGNORECASE
)


def code_identifiers(markdown):
    """Identifiers defined or called in the answer's code blocks."""

    names = set()

    for code in CODE_FENCE.findall(markdown or ""):
        names.update(IDENTIFIER.findall(code))
        names.update(CODE_WORD.findall(code))
        for groups in DEFINED_NAME.findall(code):
            names.update(g for g in groups if g)

    return {n for n in names if n not in COMMON_NAMES and len(n) > 2}


def describes_code(sentence, identifiers):
    """
    True for sentences about the answer's own code ("factorial(3)
    returns 6", "The function find_largest_number takes an array").
    They can only be checked by running the code, not against a
    knowledge base: Wikipedia sentences about other functions
    "contradicted" them in the end-to-end evaluation.
    """

    if not identifiers:
        return False

    if CODE_REFERENCE.search(sentence):
        return True

    if re.search(r"\b[A-Za-z_]\w*\([^)]*\)", sentence):
        name = re.search(r"\b([A-Za-z_]\w*)\(", sentence).group(1)
        if name in identifiers:
            return True

    for name in identifiers:
        word = re.escape(name)

        # find_largest_number, isEmpty: only ever a code name.
        if ("_" in name or re.search(r"[a-z][A-Z]", name)) and re.search(rf"\b{word}\b", sentence):
            return True

        # factorial, search: also ordinary words, so only when framed as
        # code ("the function factorial", "the search method").
        if re.search(rf"\b(function|method|class|procedure)\s+{word}\b"
                     rf"|\b{word}\s+(function|method|class|procedure)\b", sentence, re.IGNORECASE):
            return True

    return False


def extract_claims(markdown, subject="", llm=None):
    """
    Returns:
    {
      "claims": [{
          "id", "text", "source_sentence", "section", "block",
          "extraction": "rules" | "model",
          "signals": {"absolute_terms", "hedges", "numbers"},
          "status": "NOT_VERIFIED"
      }],
      "skipped": [{"text", "section", "reason"}],
      "sentences_considered": int,
      "method": "rules" | "rules+model",
      "model_error": str | None,
      "truncated": bool
    }
    """

    candidates = []     # (sentence, section, block, preset_claims)
    skipped = []
    considered = 0
    identifiers = code_identifiers(markdown)

    for section, block, payload in iter_units(markdown or ""):

        if block in ("heading", "code"):
            continue

        if block == "table_row":
            header, cells = payload
            row_text = " | ".join(strip_inline_markdown(c) for c in cells)
            considered += 1

            if ILLUSTRATIVE_SECTIONS.search(section or ""):
                skipped.append({"text": row_text, "section": section,
                                "reason": "illustration"})
                continue

            row_claims = table_row_claims(header, cells)
            if row_claims:
                candidates.append((row_text, section, block, row_claims))
            continue

        for sentence in split_sentences(strip_inline_markdown(payload)):
            considered += 1
            reason = skip_reason(sentence, section)

            if not reason and describes_code(sentence, identifiers):
                reason = "describes the answer's code (needs execution to check)"

            if reason:
                skipped.append({"text": sentence, "section": section,
                                "reason": reason})
            else:
                candidates.append((sentence, section, block, None))

    # Model decomposition only for prose sentences that need it (table
    # rows are already one claim per cell, and short self-contained
    # sentences are atomic already). On a laptop GPU this step costs
    # about half a second per sentence.
    model_claims = {}
    model_error = None
    prose = [
        i for i, c in enumerate(candidates)
        if c[3] is None and needs_decomposition(c[0])
    ]

    # At most MAX_MODEL_SENTENCES go to the model (claim splitting was
    # the slowest checking step, 18 s median in the end-to-end
    # evaluation). Sentences opening with a pronoun come first, since an
    # unresolved "it" hurts verification most, then the longest ones.
    # The rest are verified as whole sentences.
    if len(prose) > MAX_MODEL_SENTENCES:
        ranked = sorted(
            prose,
            key=lambda i: (bool(LEADING_REFERENCE.search(candidates[i][0])),
                           len(candidates[i][0].split())),
            reverse=True
        )
        prose = sorted(ranked[:MAX_MODEL_SENTENCES])

    if llm is not None and prose:
        try:
            split = model_decomposition(
                [candidates[i][0] for i in prose], subject, llm
            )
            model_claims = {prose[k]: v for k, v in split.items()}
        except LLMUnavailable as error:
            model_error = str(error)

    claims = []
    seen = set()
    truncated = False

    for index, (sentence, section, block, preset) in enumerate(candidates):

        if preset is not None:
            texts, extraction = preset, "rules"
        elif index in model_claims:
            texts, extraction = model_claims[index], "model"
        else:
            texts, extraction = [sentence], "rules"

        for text in texts:
            key = _normalized(text)

            # Key takeaways often repeat earlier sentences.
            if not key or key in seen:
                continue
            seen.add(key)

            if len(claims) == MAX_CLAIMS:
                truncated = True
                break

            claims.append({
                "id": f"c{len(claims) + 1}",
                "text": text,
                "source_sentence": sentence,
                "section": section,
                "block": block,
                "extraction": extraction,
                "signals": claim_signals(text),
                "status": "NOT_VERIFIED"
            })

    return {
        "claims": claims,
        "skipped": skipped,
        "sentences_considered": considered,
        "method": "rules+model" if model_claims else "rules",
        "model_error": model_error,
        "truncated": truncated
    }
