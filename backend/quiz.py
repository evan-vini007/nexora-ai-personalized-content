# ============================================================
# NEXORA - QUIZ ENGINE
# ============================================================
#
# "Test your understanding" for one answer (one level of a saved
# interaction). Multiple choice only: 5-8 questions, 4 options each,
# exactly one correct.
#
#   1. targets    the answer is split into distinct knowledge targets
#                 (its factual sentences, near-duplicates merged), here,
#                 without the model. Their number decides the quiz size.
#   2. plan       each question slot gets its own target, a question kind
#                 and a difficulty (from the answer's level, shifted by
#                 the learner's results on the topic; learning.py)
#   3. write      the local model writes one question per assigned
#                 target: 5 in one call
#   4. validate   locally: each reply is normalized first (options as a
#                 list or {"A": ...}; the key as a letter, an index or
#                 the option text, under any usual name), then checked:
#                 4 distinct options, one correct, about the answer, not
#                 the same as another question
#   5. key check  the NLI model must find the answer supports each key,
#                 and the model, answering again without the key, must
#                 pick the keyed option
#   6. replace    each invalid question is written again once, on an
#                 unused fact (one call for all of them); questions 6-8
#                 only after 5 are valid, when the answer has more facts
#   7. grade      on the server, so the key never reaches the page
#                 before submission (learning.save_attempt)
#
# Why targets are chosen here: when the model chose what to ask about,
# qwen2.5:3b kept returning to the same few sentences, so questions were
# dropped as repeats, and whole batches were written again with spare
# questions, up to 2-3 minutes before failing.
#
# Why the model's concept label is not used to find repeats: traced with
# qwen2.5:3b on "Write binary search in Java", the model gave all five
# (valid, different) questions the same long concept description, and
# four were rejected as "the same concept".

import json
import random
import re
import time
import uuid

import learning
from llm import LLMUnavailable
from understanding import STATEMENT_VERB

MIN_QUESTIONS = 5
MAX_QUESTIONS = 8
# Fewest checked questions a quiz is offered with. An answer quiz still needs
# MIN_QUESTIONS distinct facts to be attempted at all (quiz_size); when only 3
# or 4 of its questions pass every check, they are offered as a short quiz
# rather than none (user decision, 2026-12-20). The weak-points quiz uses it too.
SHORT_MIN = 3
OPTIONS = 4

# A quiz should be ready in about 90 s. Questions 6-8 are asked for only
# while it is still quick; the replacement call only if the first round
# left time for it (a round takes 30-60 s with qwen2.5:3b).
TIME_BUDGET_S = 35
# The replacement call runs unless the first one was far slower than
# normal (50-100 s with qwen2.5:3b on a 4 GB GPU; it was 567 s while
# another NEXORA generation used the same model): then the learner gets
# an answer instead of a longer wait. (A 75 s limit here stopped normal
# replacements and made quizzes fail.)
REPLACE_WITHIN_S = 50
REPLACEMENT_MARGIN = 2      # extra questions in the one replacement call (see create)
RESCUE_WITHIN_S = 100       # the replacement round still runs this late when a quiz is below MIN_QUESTIONS

DIFFICULTIES = ("basic", "intermediate", "advanced")

# Difficulty by position (questions 1-8), per learning level.
DIFFICULTY_PLANS = {
    "beginner": ["basic", "basic", "basic", "basic", "intermediate", "basic", "intermediate", "basic"],
    "intermediate": ["basic", "intermediate", "intermediate", "intermediate", "advanced",
                     "intermediate", "advanced", "basic"],
    "advanced": ["intermediate", "advanced", "advanced", "advanced", "advanced",
                 "intermediate", "advanced", "advanced"],
}

# Kinds rotate, so a quiz tests the answer in different ways.
KINDS = ("concept", "understanding", "application", "scenario", "cause_effect",
         "comparison", "practical", "concept")

KIND_TEXT = {
    "concept": "what the idea in this fact means, as a concept or definition",
    "understanding": "why this fact holds or what it implies",
    "application": "applying this fact to a small concrete case",
    "scenario": "a short realistic scenario where this fact decides the outcome",
    "cause_effect": "the cause or the effect described in this fact",
    "comparison": "how the thing in this fact differs from something related in the explanation",
    "practical": "when or how this fact is used in practice",
}


class QuizError(RuntimeError):
    """
    The quiz could not be made; the message is shown to the learner.
    kind "too_few": the answer covers too few distinct points (the page
    suggests learning the next topic instead of showing an error).
    """

    def __init__(self, message, kind="failed", facts=()):
        super().__init__(message)
        self.kind = kind
        self.facts = list(facts)        # the facts whose questions failed (a retry asks others first)


def _text(value, limit):
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _words(text):
    return set(learning.words_of(text))


def _overlap(a, b):
    """Jaccard similarity of two texts' content words."""
    a, b = _words(a), _words(b)
    return len(a & b) / len(a | b) if a and b else 0.0


# ------------------------------------------------------------
# 1. KNOWLEDGE TARGETS
# ------------------------------------------------------------

def lesson_sentences(lesson):
    """The lesson's sentences, without Markdown or code blocks."""

    text = re.sub(r"```.*?```", " ", lesson, flags=re.DOTALL)
    # a sentence ends where the next one starts with a capital, a quote or a
    # bracket: real factorial answer, "(n! = n x (n-1) x (n-2) ... x 1)" was
    # cut into "(n!" and "which is n (n-1) (n-2) ...", both asked about
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\"'(\[])|\n+", text)
    cleaned = [re.sub(r"\s+", " ", re.sub(r"[#*`|>_]+", " ", p)) for p in parts]
    cleaned = [re.sub(r"^\s*(?:[-+]|\d+[.)])\s+", "", p).strip() for p in cleaned]
    return [s for s in cleaned if len(s.split()) >= 4]


# Sentences that talk to the reader or about the answer, not facts.
META = re.compile(
    r"^(?:imagine|let'?s|let us|think of|picture|in this (?:answer|explanation|section)|"
    r"here(?:'s| is| are)|below (?:is|are)|the following|as (?:we|you) (?:saw|can see)|"
    r"remember|great|certainly)\b"
    r"|^(?:now|so|okay|well),"
    r"|\b(?:you are at|beginner level|intermediate level|advanced level|personali[sz]|"
    r"this explanation|we (?:often )?talk about)\b"
    # misconceptions and myths are stated to be wrong: not facts to test
    r"|\b(?:misconception|myth|thinking that|it is wrong to)\b",
    re.IGNORECASE)

# Code, not prose that names a keyword: "def area(r):", "return n * f(n - 1)"
# are code; "defined with the def keyword" and "The return statement sends a
# value back" are facts (real Python-functions answer: 2 of its 3 facts were
# skipped, so it never had enough for a quiz).
CODE_LIKE = re.compile(r"[{};=]|\w\(\)|\bSystem\.|\bdef \w+\s*\(|(?:^|\n)\s*return\b"
                       r"|\breturn\s+[\w.]+\s*[-+*/%(\[]")

SAME_FACT_AT = 0.5      # word overlap at which two sentences state the same fact

# Analogies illustrate a fact ("This is like a player in a game who ...");
# questions on them test the story, not the subject. They are used only
# when the answer has too few plain facts.
ANALOGY = re.compile(
    r"^(?:this|that|it)(?:'s| is| works)? (?:just |a bit |much )?like\b|^just like\b|^(?:you can )?think of\b"
    r"|\b(?:is|are) (?:just )?like (?:a|an|the)\b|\bsimilar to how\b|\bis similar to\b|\bimagine\b",
    re.IGNORECASE)


def is_analogy(sentence):
    return bool(ANALOGY.search(sentence))


def knowledge_targets(lesson):
    """
    The distinct facts of an answer, in reading order: factual sentences
    of 6-45 words, with near-duplicates (a Key Takeaways bullet repeating
    an earlier sentence) kept once.
    """

    targets = []
    for sentence in lesson_sentences(lesson):
        words = sentence.split()
        if not 6 <= len(words) <= 45 or META.search(sentence) or CODE_LIKE.search(sentence):
            continue
        # "A recursive function for this would look like:" introduces code or a
        # list; a piece starting in lower case is a fragment, not a fact
        if sentence.rstrip().endswith(":") or sentence[:1].islower():
            continue
        content = _words(sentence)
        if len(content) < 4:
            continue
        if any(_overlap(sentence, kept) >= SAME_FACT_AT
               or len(content & _words(kept)) >= 0.8 * min(len(content), len(_words(kept)))
               for kept in targets):
            continue
        targets.append(sentence)
    return targets


# A fact that opens with a pronoun ("They allow for the creation of complex
# data structures.") does not say what it is about. Real combined quiz: the
# model asked "What does a function allow in Python?" with that key, where
# "They" were Python classes; every check passed, since the lesson does say
# the key. The model is shown the sentence the pronoun refers to, and for
# it/they the question or key must name that sentence's subject.
REFERS_BACK = re.compile(r"^(?:it|its|they|their|them|this|these|those|such)\b", re.IGNORECASE)
NAMES_A_THING = re.compile(r"^(?:it|its|they|their|them)\b", re.IGNORECASE)
LEADING_PHRASE = re.compile(r"^(?:in|at|on|for|during|when|after|before)\b[^,]{0,60},\s*", re.IGNORECASE)
# the subject ends at the first auxiliary verb; without a part-of-speech
# tagger other verbs cannot be told from nouns ("takes place", "calls")
SUBJECT_ENDS = re.compile(r"\s(?:is|are|was|were|has|have|had|can|could|will|would|may|might|"
                          r"must|should|does|do|did)\b", re.IGNORECASE)
SUBJECT_MAX_WORDS = 6


def referent(target, lesson):
    """
    The sentence a fact opening with a pronoun refers to: the nearest
    earlier sentence of the same section that does not open with one
    itself, or None.
    """

    if not REFERS_BACK.match(target):
        return None
    text = re.sub(r"```.*?```", " ", lesson, flags=re.DOTALL)
    previous = None
    for line in text.split("\n"):
        if line.lstrip().startswith("#"):
            previous = None         # a new section: nothing to refer back to
            continue
        for sentence in lesson_sentences(line):
            if sentence == target:
                return previous
            if not REFERS_BACK.match(sentence):
                previous = sentence
    return None


def other_subject(sentence, topic):
    """
    The content words of a sentence's subject that are not the quiz topic's
    ("Python classes are ..." in a Python-functions quiz -> {"classe"}),
    as a sorted tuple; () when the subject cannot be told or is the topic.
    """

    phrase = LEADING_PHRASE.sub("", sentence)
    end = SUBJECT_ENDS.search(" " + phrase)
    if not end or end.start() == 0 or len(phrase[:end.start()].split()) > SUBJECT_MAX_WORDS:
        return ()
    return tuple(sorted(_words(phrase[:end.start()]) - _words(topic)))


def quiz_size(target_count):
    """
    5 questions; 6, 7 or 8 only when the answer has that many distinct
    facts and still a few spare ones for replacing a failed question.
    Fewer than 5 distinct facts: no quiz (never fewer than five).
    """

    if target_count < MIN_QUESTIONS:
        return 0
    return max(MIN_QUESTIONS, min(MAX_QUESTIONS, target_count - 3))


def material_of(interaction, level):
    """
    [(level, text)] of one answer to quiz on: the level the learner read
    first, then its other ready levels (the same question, written and
    verified at more depth). A small topic's beginner answer often states
    too few facts for a quiz while its intermediate and advanced answers,
    already written, hold more; quizzing them stays on the topic and adds
    nothing that was not shown to the learner.
    """

    order = [level] + [lv for lv in ("beginner", "intermediate", "advanced") if lv != level]
    return [(lv, text) for lv in order for text in [lesson_of(interaction, lv).strip()] if text]


def choose_material_targets(targets, own, size, used=()):
    """
    (chosen, spares) as choose_targets, the facts of the level the learner
    read first: the other levels' facts fill in only what it lacks.
    """

    own = [t for t in targets if t in set(own)]
    if len(own) >= size:
        chosen, spares = choose_targets(own, size, used)
        return chosen, spares + [t for t in targets if t not in own]
    extra_chosen, extra_spares = choose_targets([t for t in targets if t not in own], size - len(own), used)
    return own + extra_chosen, extra_spares


def _spread(items, count):
    """`count` items evenly spread over the list, first and last included."""

    if count >= len(items):
        return list(items)
    if count == 1:
        return [items[0]]
    step = (len(items) - 1) / (count - 1)
    return [items[int(i * step + 0.5)] for i in range(count)]


def least_like(candidates, asked, count):
    """
    `count` of the candidate facts, those sharing the fewest content words
    with the facts already asked first; kept in the answer's order.
    """

    if count >= len(candidates):
        return list(candidates)
    score = {t: max((_overlap(t, a) for a in asked), default=0.0) for t in candidates}
    picked = set(sorted(candidates, key=lambda t: (score[t], candidates.index(t)))[:count])
    return [t for t in candidates if t in picked]


def choose_targets(targets, size, used=()):
    """
    (chosen, spares): `size` targets spread over the whole answer, and
    the rest for replacements. Facts asked about in recent quizzes on the
    topic are used last, so a new quiz tests other parts of the answer.
    """

    used = [u for u in used if u]
    # plain facts first, analogies only after them
    targets = [t for t in targets if not is_analogy(t)] + [t for t in targets if is_analogy(t)]
    fresh = [t for t in targets if not any(_overlap(t, u) >= SAME_FACT_AT for u in used)]
    stale = [t for t in targets if t not in fresh]
    plain = [t for t in fresh if not is_analogy(t)]
    if len(plain) >= size:
        fresh = plain + [t for t in fresh if t not in plain]
        chosen = _spread(plain, size)
        spares = [t for t in fresh + stale if t not in chosen]
        return chosen, spares
    if len(fresh) >= size:
        chosen = _spread(fresh, size)
    else:
        chosen = fresh + _spread(stale, size - len(fresh))
    spares = [t for t in fresh + stale if t not in chosen]
    return chosen, spares


# ------------------------------------------------------------
# 2. PLAN
# ------------------------------------------------------------

def difficulty_mix(level, topic_state=None):
    """
    (difficulties by position, adaptation note). A topic that needs
    practice gets the mix of the level below; a strong topic the mix of
    the level above.
    """

    level = level if level in DIFFICULTY_PLANS else "beginner"
    state = (topic_state or {}).get("state")
    recent = (topic_state or {}).get("recent") or {}
    score = f"{recent.get('correct')}/{recent.get('total')}" if recent.get("total") else ""

    if state == "NEEDS_PRACTICE" and level != "beginner":
        mix = learning.LEVELS[learning.LEVELS.index(level) - 1]
        return DIFFICULTY_PLANS[mix], f"Easier mix: your recent result on this topic was {score}."
    if state == "STRONG" and level != "advanced":
        mix = learning.LEVELS[learning.LEVELS.index(level) + 1]
        return DIFFICULTY_PLANS[mix], f"Harder mix: your recent result on this topic was {score}."
    if state == "NEEDS_PRACTICE":
        return DIFFICULTY_PLANS[level], f"Kept basic: your recent result on this topic was {score}."
    return DIFFICULTY_PLANS[level], None


def make_slots(targets, difficulties, start=0, kind_start=0):
    """One slot per target: {"target", "difficulty", "kind"}."""

    return [{"target": target,
             "difficulty": difficulties[(start + i) % len(difficulties)],
             "kind": KINDS[(kind_start + start + i) % len(KINDS)]}
            for i, target in enumerate(targets)]


# ------------------------------------------------------------
# 3. WRITE
# ------------------------------------------------------------

QUESTION_SCHEMA = {
    "type": "object",
    "properties": {
        "question": {"type": "string"},
        "options": {
            "type": "object",
            "properties": {letter: {"type": "string"} for letter in "ABCD"},
            "required": list("ABCD"),
        },
        "correct_answer": {"type": "string", "enum": list("ABCD")},
        "explanation": {"type": "string"},
        "concept": {"type": "string"},
    },
    "required": ["question", "options", "correct_answer", "explanation"],
}

QUIZ_SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {"type": "array", "items": QUESTION_SCHEMA},
        "next_topics": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["questions"],
}

SYSTEM = """You write multiple-choice questions that test whether a learner understood an explanation they just read. Reply with JSON only, in this form:
{"questions": [{"question": "...", "options": {"A": "...", "B": "...", "C": "...", "D": "..."}, "correct_answer": "B", "explanation": "...", "concept": "..."}], "next_topics": ["...", "..."]}

Rules:
- One question per numbered FACT, in the same order. Each question tests its own FACT, in the way its kind says. The correct answer must follow from the EXPLANATION.
- A FACT that starts with "It", "They" or "This" is about what its "follows" sentence names: the question names that, never only the pronoun and never another subject.
- Exactly 4 options A-D, exactly one correct. Wrong options are plausible but wrong according to the explanation. No "all of the above" or "none of the above".
- correct_answer: the letter of the correct option.
- explanation: one short sentence (at most 25 words) saying why the correct answer is right, from the explanation.
- concept: the idea this question tests, 1-4 words, different for each question.
- next_topics: 2 topics to study next (1-4 words each)."""


def _prompt(topic, lesson, level, slots, asked=()):
    lines = [f"TOPIC: {topic}", f"LEARNER LEVEL: {level}", "",
             f"Write {len(slots)} question{'s' if len(slots) != 1 else ''}, one per FACT:"]
    for number, slot in enumerate(slots, 1):
        lines.append(f"FACT {number} ({slot['difficulty']} difficulty; ask about "
                     f"{KIND_TEXT[slot['kind']]}): {slot['target']}")
        if slot.get("refers_to"):
            lines.append(f"   (follows: {slot['refers_to']})")
    if asked:
        # replacements: the model cannot see the questions it wrote before
        lines += ["", "ALREADY IN THE QUIZ (ask about something different):"]
        lines += [f"- {question}" for question in asked]
    lines += ["", "EXPLANATION:", lesson[:6000]]
    return "\n".join(lines)


def _complete_objects(text):
    """
    Every complete {...} object in a reply that was cut off, at any depth,
    innermost last: a balanced-brace scan that skips braces in strings.
    """

    found, stack, in_string, escaped = [], [], False, False
    for position, char in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char == "{":
            stack.append(position)
        elif char == "}" and stack:
            begin = stack.pop()
            try:
                found.append(json.loads(text[begin:position + 1]))
            except ValueError:
                pass
    return found


def _parse_json(text):
    """
    The JSON object in a model reply: as it is, inside ``` fences or after
    a preamble. A reply cut off before its end (the model ran out of
    tokens) keeps the questions that were complete.
    """

    text = str(text or "").strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except ValueError:
            pass
    complete = [item for item in _complete_objects(text)
                if isinstance(item, dict) and "question" in item and "options" in item]
    if complete:
        return {"questions": complete}
    raise LLMUnavailable("The model's reply contained no readable JSON.")


def write(llm, topic, lesson, level, slots, asked=()):
    """(raw question per slot or None, next topics, LLMResult)."""

    result = llm.chat(
        [{"role": "system", "content": SYSTEM},
         {"role": "user", "content": _prompt(topic, lesson, level, slots, asked)}],
        temperature=0.4,
        # room for the whole reply: at 150 per question a one-question
        # replacement call was cut off before its JSON closed
        max_tokens=260 * len(slots) + 200,
        json_schema=QUIZ_SCHEMA,
    )
    data = _parse_json(result.text)
    if isinstance(data, list):
        data = {"questions": data}
    if not isinstance(data, dict):
        raise LLMUnavailable("The model returned quiz data in the wrong shape.")

    raw = data.get("questions")
    if not isinstance(raw, list):
        raw = [data] if "question" in data else []

    # In order; a question that names its fact number goes to that slot.
    by_slot = [None] * len(slots)
    loose = []
    for item in raw:
        fact = item.get("fact") if isinstance(item, dict) else None
        if isinstance(fact, int) and not isinstance(fact, bool) and 1 <= fact <= len(slots) \
                and by_slot[fact - 1] is None:
            by_slot[fact - 1] = item
        else:
            loose.append(item)
    for index in range(len(slots)):
        if by_slot[index] is None and loose:
            by_slot[index] = loose.pop(0)
    return by_slot, data.get("next_topics"), result


# ------------------------------------------------------------
# 4. NORMALIZE, THEN VALIDATE (locally, deterministic)
# ------------------------------------------------------------
# Models vary the shape of the same question: options as a list or as
# {"A": ...}; the key as "correct_answer", "answer", "correct", ... and
# as a letter, an index or the option's text. Everything is brought to
# one form first, and only that form is validated:
#
#   {"question": str, "options": [4 str], "answer_index": 0-3,
#    "explanation": str, "concept": str}

LETTERS = "ABCD"
LETTER_PREFIX = re.compile(r"^\s*(?:\(?[A-Da-d]\)|[A-Da-d][.:]|\(?[1-4]\)|[1-4][.:])\s+")
ANSWER_KEYS = ("correct_answer", "correct", "answer", "correct_option", "answer_index",
               "correct_index", "correct_letter", "answer_letter", "key")
GIVEAWAY = re.compile(r"^\s*(all|none|both|neither) of (the|these|them)( above)?\b"
                      r"|^\s*(all|none) (of )?(the )?above\b|^\s*(true|false)\s*$", re.IGNORECASE)


def _clean(value, limit):
    """Text without surrounding Markdown emphasis or whitespace."""

    text = _text(value, limit)
    text = re.sub(r"^(\*\*|__)(.*)\1$", r"\2", text).strip()
    return text


def _same_text(a, b):
    def norm(text):
        return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()
    return norm(a) == norm(b)


def _options(raw):
    """The options as a list of texts (from a list, a list of objects, or {"A": ...})."""

    if isinstance(raw, dict):
        keyed = {str(k).strip().upper()[:1]: v for k, v in raw.items()}
        if set(keyed) >= set(LETTERS):
            raw = [keyed[letter] for letter in LETTERS] + \
                  [v for k, v in keyed.items() if k not in LETTERS]
        else:
            raw = list(raw.values())
    if not isinstance(raw, list):
        return None
    out = []
    for item in raw:
        if isinstance(item, dict):
            item = next((item[k] for k in ("text", "label", "option", "value") if k in item), "")
        out.append(LETTER_PREFIX.sub("", _clean(item, 200)))
    return out


def _answer_index(value, options):
    """
    The 0-based index of the correct option: from a letter ("B", "b",
    "(B)", "Option B"), an index (0-3), or the option's own text.
    (None, reason) when it cannot be matched to exactly one option.
    """

    if isinstance(value, list):
        if len(value) != 1:
            return None, "not exactly one correct answer"
        value = value[0]
    if isinstance(value, bool) or value is None:
        return None, "no correct answer"
    if isinstance(value, (int, float)) and float(value).is_integer():
        index = int(value)
        return (index, None) if 0 <= index < len(options) else (None, "the correct answer is not A-D")

    text = _clean(value, 200)
    letter = re.fullmatch(r"(?:option|answer)?\s*\(?([A-Za-z])\)?[.:)]?", text, re.IGNORECASE)
    if letter:
        index = ord(letter.group(1).upper()) - ord("A")
        return (index, None) if 0 <= index < len(options) else (None, "the correct answer is not A-D")
    if re.fullmatch(r"\d", text):
        return _answer_index(int(text), options)
    # "B) It finds the item" or just the option's text
    text = LETTER_PREFIX.sub("", text)
    matches = [i for i, option in enumerate(options) if _same_text(option, text)]
    if len(matches) == 1:
        return matches[0], None
    return None, "the correct answer matches no option" if not matches else "the correct answer matches two options"


def normalize(raw):
    """One question from the model in the standard form, or (None, reason)."""

    if not isinstance(raw, dict):
        return None, "missing"
    question = _clean(next((raw[k] for k in ("question", "text", "prompt", "stem") if raw.get(k)), ""), 300)
    options = _options(raw.get("options", raw.get("choices")))
    if options is None:
        return None, "no options"
    key = next((k for k in ANSWER_KEYS if k in raw), None)
    if key is None:
        return None, "no correct answer"
    index, why = _answer_index(raw[key], options)
    if why:
        return None, why
    return {
        "question": question,
        "options": options,
        "answer_index": index,
        "explanation": _clean(raw.get("explanation") or raw.get("reason") or "", 400),
        "concept": _clean(raw.get("concept") or "", 80).strip(" ."),
    }, None


SIMILAR_QUESTION_AT = 0.6   # overlap of question + correct answer that counts as the same question
SAME_ANSWER_AT = 0.6        # two correct answers saying the same thing...
RELATED_QUESTION_AT = 0.15  # ...to questions about the same thing: the same knowledge point
SAME_ANSWER_ANYWAY_AT = 0.8 # correct answers this alike: the same point whatever the wording
SAME_WORDING_AT = 0.7       # overlap of the question texts alone
REASKED_AT = 0.6            # overlap of two questions from different quizzes


# A wrong option that says all the correct answer says and more, or only
# part of it, is arguably right too. Real quiz: key "The method calls
# itself repeatedly until the base case is reached.", wrong option "... until
# the base case is reached, then the stack is cleared." Short options are
# exempt ("A function" vs "A function's parameters" is a fair choice), and
# so is an extra word that turns the statement around ("X is not sorted").
CONTAINED_MIN_WORDS = 3
TURNS_AROUND = frozenset(_words("not no never without cannot only always all none except"))


def contains_the_other(key, option):
    """True when one option's content words include all of the other's."""

    a, b = _words(key), _words(option)
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    if len(small) < CONTAINED_MIN_WORDS or not small <= large:
        return False
    return not (large - small) & TURNS_AROUND


def check_question(raw, slot, lesson_words=None):
    """
    A normalized, valid question for its slot, or (None, the rule that
    failed). lesson_words: the answer's content words (its relevance).
    """

    question, why = normalize(raw)
    if question is None:
        return None, why
    options = question["options"]

    if len(question["question"].split()) < 3:
        return None, "no question text"
    if len(options) != OPTIONS:
        return None, f"{len(options)} options instead of 4"
    if any(not option for option in options):
        return None, "an empty option"
    keys = [re.sub(r"[^a-z0-9]+", " ", o.lower()).strip() for o in options]
    if len(set(keys)) != OPTIONS:
        return None, "two options are the same"
    if any(GIVEAWAY.search(o) for o in options):
        return None, "an option is true/false or all/none of the above"
    if any(contains_the_other(options[question["answer_index"]], o)
           for i, o in enumerate(options) if i != question["answer_index"]):
        return None, "a wrong option contains the correct answer, or is part of it"

    # related to the answer the learner read
    tested = _words(question["question"] + " " + options[question["answer_index"]] + " "
                    + question["explanation"])
    related = tested & (lesson_words if lesson_words is not None else _words(slot["target"]))
    if len(related) < 2:
        return None, "not about the answer"

    # "They allow ..." about classes, asked as "What does a function allow?"
    subject = slot.get("subject") or ()
    if subject:
        named = _words(question["question"] + " " + options[question["answer_index"]])
        if not any(word[:5] == part[:5] for word in named for part in subject):
            return None, f"the question does not name what its fact is about ({' '.join(subject)})"

    # A label longer than a few words is not a concept name (models copy
    # one long description into every question): it is not used.
    if len(question["concept"].split()) > 5:
        question["concept"] = ""

    return {
        "type": "multiple_choice",
        "kind": slot["kind"],
        "difficulty": slot["difficulty"],
        **question,
        "explanation": question["explanation"] or slot["target"],
        "source": slot["target"],
    }, None


# Words every quiz question uses ("which of the following best describes")
# say nothing about what a question tests.
BOILERPLATE = set(learning.words_of(
    "which what following best describes describe statement statements correct true "
    "according explanation lesson answer option options say says regarding pick accurate "
    "description example main most likely happen happens would will "
    # function words that learning.STOPWORDS keeps, and the "s" of "network's"
    "by at from into onto than then this these those that there their they them s "
    "be been being has have had was were can could should may might must each also"))


def _stem_more(word):
    """"adjusting", "adjusts", "adjusted" -> "adjust" (for comparing questions only)."""
    for ending in ("ing", "ed", "es", "s"):
        if len(word) > len(ending) + 3 and word.endswith(ending):
            return word[:-len(ending)]
    return word


def _content(text, topic_words=frozenset()):
    topic = {_stem_more(w) for w in topic_words}
    return {_stem_more(w) for w in _words(text) - BOILERPLATE} - topic


def _similarity(a, b, topic_words=frozenset()):
    a, b = _content(a, topic_words), _content(b, topic_words)
    return len(a & b) / len(a | b) if a and b else 0.0


def _option_keys(question):
    return {learning.topic_key(o) or o.lower() for o in question["options"]}


def repeats(question, accepted, avoid=(), topic=""):
    """
    Why a question asks the same thing as an accepted or recent one, or
    None. Questions on the same topic are expected: they are compared on
    the words that carry their content (not question boilerplate, not
    the topic's own name), and on their options and correct answer.
    The model's concept label is not used: models repeat one label.
    """

    topic_words = frozenset(_words(topic))
    correct = question["options"][question["answer_index"]]
    for other in accepted:
        other_correct = other["options"][other["answer_index"]]
        wording = _similarity(question["question"], other["question"], topic_words)
        answers = _similarity(correct, other_correct, topic_words) if \
            not _same_text(correct, other_correct) else 1.0
        if wording >= SAME_WORDING_AT:
            return "the same question as another one"
        if _similarity(_signature(question), _signature(other), topic_words) >= SIMILAR_QUESTION_AT:
            return "asks the same thing as another question"
        if answers >= 0.8 and len(_option_keys(question) & _option_keys(other)) >= 3:
            return "the same options and answer as another question"
        # "How does it improve over time? -> by adjusting the weights" and
        # "What does it do to improve after a prediction? -> it adjusts the
        # weights" (traced with qwen2.5:3b) test one point twice
        if (answers >= SAME_ANSWER_AT and wording >= RELATED_QUESTION_AT) \
                or answers >= SAME_ANSWER_ANYWAY_AT:
            return "tests the same point as another question"
    # A later quiz may test a fact again, from another angle (a short
    # answer has few facts), but never with the same question.
    for earlier in avoid:
        if _similarity(question["question"], earlier["question"], topic_words) >= REASKED_AT:
            return "repeats a question from a recent quiz"
    return None


def _signature(question):
    """What a question tests: its wording plus its correct answer."""
    return question["question"] + " " + question["options"][question["answer_index"]]


def _shuffle(question, rng):
    order = list(range(len(question["options"])))
    rng.shuffle(order)
    question["options"] = [question["options"][i] for i in order]
    question["answer_index"] = order.index(question["answer_index"])
    return question


def next_topics(raw, topic):
    out, keys = [], {learning.topic_key(topic)}
    for item in raw if isinstance(raw, list) else []:
        name = learning.clean_name(item, 50)
        key = learning.topic_key(name)
        if key and key not in keys and len(name.split()) <= 6:
            keys.add(key)
            out.append(name)
    return out[:2]


# ------------------------------------------------------------
# 5. KEY CHECKS
# ------------------------------------------------------------
# Measured with qwen2.5:3b (2 quizzes, 10 questions): 4 answer keys
# were wrong or ambiguous (two correct options, a "correct" snippet that
# does not compile, a key contradicting its own explanation). So each
# key is checked twice, by two different means:
#   - the NLI model: the answer must support the key (its explanation,
#     or the correct option when that is a statement)
#   - a blind re-answer: the model sees the explanation and the options
#     but not the key, and must pick the keyed option

SOLVE_SCHEMA = {
    "type": "object",
    "properties": {
        "answers": {"type": "array", "items": {
            "type": "object",
            "properties": {"number": {"type": "integer"},
                           "answer": {"type": "string", "enum": ["A", "B", "C", "D", "X"]}},
            "required": ["number", "answer"]}},
    },
    "required": ["answers"],
}

# One best letter per question. (Asked to list every correct option,
# qwen2.5:3b listed 2-3 for plainly keyed questions, and those were
# dropped although their keys were right.)
SOLVE_SYSTEM = """You answer quiz questions using an explanation. Reply with JSON only.
For each question give the letter of the one correct option according to the EXPLANATION.
Answer X only if no option is correct, or if two options are equally correct."""


def _solve_prompt(questions, lesson):
    lines = ["EXPLANATION:", lesson[:6000], "", "QUESTIONS:"]
    for number, q in enumerate(questions, 1):
        lines.append(f"{number}. {q['question']}")
        lines += [f"   {LETTERS[i]}. {o}" for i, o in enumerate(q["options"])]
    return "\n".join(lines)


def solve(questions, lesson, llm):
    """
    The option the model picks for each question without seeing the key:
    [index, "X" (none or two are right) or None (no answer)].
    """

    result = llm.chat(
        [{"role": "system", "content": SOLVE_SYSTEM},
         {"role": "user", "content": _solve_prompt(questions, lesson)}],
        temperature=0,
        max_tokens=20 * len(questions) + 40,
        json_schema=SOLVE_SCHEMA,
    )
    try:
        data = _parse_json(result.text)
    except LLMUnavailable:
        return [None] * len(questions), result
    found = [None] * len(questions)
    items = data.get("answers") if isinstance(data, dict) else data
    for position, item in enumerate(items if isinstance(items, list) else []):
        if not isinstance(item, dict):
            continue
        number = item.get("number")
        index = number - 1 if isinstance(number, int) and not isinstance(number, bool) else position
        if not 0 <= index < len(questions):
            continue
        value = next((item[k] for k in ("answer", "correct", "correct_answer", "letter") if k in item), None)
        letter = str(value[0] if isinstance(value, list) and len(value) == 1 else value or "").strip().upper()
        letter = re.sub(r"^(OPTION|ANSWER)\s*", "", letter).strip("().: ")[:1]
        if letter == "X":
            found[index] = "X"
        elif letter and letter in LETTERS:
            found[index] = LETTERS.index(letter)
    return found, result


def blind_check(questions, lesson, llm):
    """
    [None if the model, answering without the key, picks the keyed
    option, else why not], per question. A question the check skipped is
    kept only if the NLI model found its key supported by the answer.
    """

    try:
        found, _ = solve(questions, lesson, llm)
    except LLMUnavailable as error:
        found = [None] * len(questions)
        reason = f"answer check failed: {error}"
    else:
        reason = "not answered in the answer check"

    verdicts = []
    for q, chosen in zip(questions, found):
        if chosen is None:
            if q.get("key_check") == "supported":
                q["answer_check"] = "skipped"
                verdicts.append(None)
            else:
                verdicts.append(reason)
        elif chosen == "X":
            verdicts.append("the answer check found no single correct option")
        elif chosen != q["answer_index"]:
            verdicts.append("the answer check chose another option")
        else:
            q["answer_check"] = "agreed"
            verdicts.append(None)
    return verdicts


def _windows(lesson, size=3):
    sentences = [s for s in re.split(r"(?<=[.!?])\s+|\n+", lesson) if len(s.split()) >= 4]
    sentences = [re.sub(r"[#*`|>]+", " ", s).strip() for s in sentences]
    return [" ".join(sentences[i:i + size]) for i in range(0, max(1, len(sentences)), 2)] or [lesson]


SUPPORTED_AT = 0.5
ALSO_SUPPORTED_AT = 0.9     # a wrong option the answer supports this much is a second right one
NEAR_KEY_OVERLAP = 0.5      # a wrong option sharing this much wording with the key is checked as a second key
PARAPHRASE_AT = 0.8         # ...and is the same statement when each entails the other this much


# Options such as "To override a method" or "The number of neurons" are
# not statements: the NLI model finds them "supported" by any passage
# that uses their words, which says nothing about the question.
FRAGMENT_START = re.compile(r"^(to|that|by|because|when|if|which|whether|the number|a way)\b",
                            re.IGNORECASE)


ASKS_WHICH_IS_TRUE = re.compile(
    r"\b(which|what)\b.*\b(true|correct|accurate|valid|best describes?|statement|differences?|differ)\b",
    re.IGNORECASE)


# Verbs of description that understanding.STATEMENT_VERB does not list.
MORE_VERBS = re.compile(r"\b(consists|involves|includes|allows|lets|depends|relies|sends|"
                        r"stores|returns|calls|inherits|extends|implements|learns|adjusts|"
                        r"divides|checks|operates|ensures|offers|introduces)\b", re.IGNORECASE)


def is_statement(option):
    """A complete sentence that can be true or false on its own."""

    return (len(option.split()) >= 5 and not FRAGMENT_START.match(option)
            and bool(STATEMENT_VERB.search(option) or MORE_VERBS.search(option)))


def _key_statements(question):
    """
    Sentences that state the key: the explanation, and the correct option
    itself when it is a statement (an option such as "While loop" is not).
    """

    statements = [question["explanation"]]
    correct = question["options"][question["answer_index"]]
    if len(correct.split()) >= 5:
        statements.append(correct)
    return [s for s in statements if s]


def nli_check(questions, lesson, nli):
    """
    ([None if the answer supports the key, else why not], whether the NLI
    model ran). Supported: the answer entails the explanation of the key
    or the correct option's statement. (The explanation alone often adds
    wording of its own that the answer does not literally say.)
    """

    if nli is None or not questions:
        for q in questions:
            q["key_check"] = "not_checked"
        return [None] * len(questions), False

    windows = _windows(lesson)
    pairs, owners = [], []
    for index, question in enumerate(questions):
        for statement in _key_statements(question):
            for window in windows:
                pairs.append((window, statement))
                owners.append(("key", index))
        correct = question["options"][question["answer_index"]]
        which_is_true = ASKS_WHICH_IS_TRUE.search(question["question"])
        for option_index, option in enumerate(question["options"]):
            if option_index == question["answer_index"]:
                continue
            # A wrong option worded almost like the key is a second right
            # answer when the two say the same thing, whatever the question
            # (real quiz: "a method calls itself to solve a smaller version
            # of a problem" against "a function calls itself to ...").
            near = _overlap(option, correct) >= NEAR_KEY_OVERLAP and len(option.split()) >= 4
            if near:
                pairs.extend([(correct, option), (option, correct)])
                owners.extend([("same", index), ("same_back", index)])
            # "Which of these is true?": a wrong option the answer states too
            # is a second right answer. (For other questions a true statement
            # can still be a wrong answer: "What does extends indicate? - A
            # subclass overrides a method" is true, and not what extends
            # means.) A near-copy is NOT checked against the lesson: the NLI
            # model finds "calls itself to solve a larger version of a
            # problem" supported by "...a smaller version..." (real Java
            # recursion quiz), so good opposite distractors were dropped.
            if which_is_true and is_statement(option):
                for window in windows:
                    pairs.append((window, option))
                    owners.append(("other", index))
    try:
        scores = nli.predict(pairs)
    except Exception:  # noqa: BLE001 - the blind answer check still runs
        for q in questions:
            q["key_check"] = "not_checked"
        return [None] * len(questions), False

    best = [0.0] * len(questions)
    other = [0.0] * len(questions)
    same = [0.0] * len(questions)
    forward = None
    for (kind, owner), row in zip(owners, scores):
        entailment = row.get("entailment", 0)
        if kind == "key":
            best[owner] = max(best[owner], entailment)
        elif kind == "same":
            forward = entailment
        elif kind == "same_back":
            # the option and the key entail each other: the same statement
            same[owner] = max(same[owner], min(forward, entailment))
        else:
            other[owner] = max(other[owner], entailment)

    verdicts = []
    for question, entailment, wrong, paraphrase in zip(questions, best, other, same):
        if paraphrase >= PARAPHRASE_AT:
            question["key_check"] = "ambiguous"
            verdicts.append("another option says the same as the key")
        elif wrong >= ALSO_SUPPORTED_AT:
            # traced: "TCP is connection-oriented, UDP connectionless" as a
            # "wrong" option of a TCP vs UDP question
            question["key_check"] = "ambiguous"
            verdicts.append("another option is also supported by the answer")
        elif entailment < SUPPORTED_AT:
            question["key_check"] = "unsupported"
            verdicts.append("the answer does not support its key")
        else:
            question["key_check"] = "supported"
            verdicts.append(None)
    return verdicts, True


# ------------------------------------------------------------
# MAKE A QUIZ
# ------------------------------------------------------------

def lesson_of(interaction, level):
    """The answer text the learner read at this level, or ""."""

    variant = ((interaction.get("variants") or {}).get(level) or {})
    if variant.get("status") == "ready":
        return str((variant.get("content") or {}).get("content") or "")
    if not interaction.get("variants") and (interaction.get("preferences") or {}).get("level") == level:
        return str((interaction.get("content") or {}).get("content") or "")
    return ""


class _Run:
    """One quiz being made: accepted questions, and what was dropped and why."""

    def __init__(self, topic, lesson, level, llm, nli, avoid, rng):
        self.topic, self.lesson, self.level = topic, lesson, level
        self.llm, self.nli, self.avoid, self.rng = llm, nli, avoid, rng
        self.topic_key = learning.topic_key(topic)
        self.lesson_words = _words(lesson)
        self.accepted, self.dropped = [], []
        self.failed_facts = []          # the facts of the questions that failed a check
        self.calls, self.latency, self.model = 0, 0, None
        self.suggestions, self.nli_used = [], False

    def round(self, slots):
        """
        Writes one question per slot in one call, then checks each on its
        own. Valid questions are kept; returns the slots that failed.
        """

        for slot in slots:
            if "refers_to" not in slot:
                slot["refers_to"] = referent(slot["target"], self.lesson)
                slot["subject"] = (other_subject(slot["refers_to"], self.topic)
                                   if slot["refers_to"] and NAMES_A_THING.match(slot["target"]) else ())
        self.calls += 1
        try:
            raw, topics, result = write(self.llm, self.topic, self.lesson, self.level, slots,
                                        [q["question"] for q in self.accepted])
        except LLMUnavailable as error:
            self.dropped.append(f"writing failed: {error}")
            return list(slots)
        self.latency += result.latency_ms
        self.model = result.model
        self.suggestions = self.suggestions or next_topics(topics, self.topic)

        # local checks first: they cost nothing
        candidates, failed = [], []
        for number, (slot, item) in enumerate(zip(slots, raw), 1):
            question, why = check_question(item, slot, self.lesson_words)
            if question is not None:
                why = repeats(question, self.accepted + candidates, self.avoid, self.topic)
            if why:
                self.dropped.append(f"question {number} ({_text(slot['target'], 40)}...): {why}")
                failed.append(slot)
            else:
                candidates.append(question)

        # then the two key checks, each on the whole batch at once
        if candidates:
            verdicts, used = nli_check(candidates, self.lesson, self.nli)
            self.nli_used = self.nli_used or used
            survivors = []
            for question, why in zip(candidates, verdicts):
                if why:
                    self.dropped.append(f"'{_text(question['question'], 50)}': {why}")
                    failed.append(next(s for s in slots if s["target"] == question["source"]))
                else:
                    survivors.append(question)
            if survivors:
                self.calls += 1
                for question, why in zip(survivors, blind_check(survivors, self.lesson, self.llm)):
                    if why:
                        self.dropped.append(f"'{_text(question['question'], 50)}': {why}")
                        failed.append(next(s for s in slots if s["target"] == question["source"]))
                    else:
                        self.accepted.append(_shuffle(question, self.rng))
        self.failed_facts += [slot["target"] for slot in failed if slot["target"] not in self.failed_facts]
        return failed


def _concept_name(question, topic):
    """The model's concept label, or a short form of the fact it tests."""

    concept = question["concept"]
    if concept and learning.topic_key(concept) != learning.topic_key(topic):
        return concept
    words = question["source"].rstrip(".").split()
    return " ".join(words[:6]) + ("..." if len(words) > 6 else "")


# A quiz on the answer alone needs this many distinct facts: 5 questions
# and 2 spare, since about 1 in 4 written questions fails a check. With
# fewer, the quiz is widened with a connected topic (connect.py).
SOLO_TARGETS = MIN_QUESTIONS + 2
COMBINED_PLAN = MIN_QUESTIONS + 2   # questions written for a combined quiz (2 spare)
CURRENT_SHARE = 4                   # at most this many of them on the current answer
EXPAND_WITHIN_S = 45                # a solo quiz that falls short widens only this early
COMBINED_REPLACE_WITHIN_S = 60
SECOND_TOPIC_WITHIN_S = 50          # a second connected topic only this early

# Shown when even a widened quiz cannot be made: never counts or checks.
KEEP_LEARNING = "Keep learning: the next connected topic will give you a fuller quiz."


def _unavailable(llm):
    # the same status as for answers: which problem, and the fix
    from answering import unavailable_message
    state = "rules_mode" if llm is None else (llm.health()["state"] if hasattr(llm, "health") else "")
    return QuizError("Quizzes are written by the local model. " + unavailable_message(state), "unavailable")


def create(interaction, level, llm, nli=None, rng=None, connect=None, save=True, avoid_facts=(),
           waiting=True):
    """
    Writes, checks and stores a quiz on one answer. Raises QuizError
    (kind "unavailable": the local model is not running; otherwise the
    page shows the next connected topic instead of an error).

    Answer with SOLO_TARGETS distinct facts or more: a quiz on it alone
      1. 5 questions, on 5 facts spread over the answer: one call
      2. each invalid one is written again once, on an unused fact: at
         most one more call, together
      3. only with 5 valid questions, and only when the answer has more
         distinct facts and time allows: questions 6-8 in one more call
    Fewer facts (or a solo quiz still short of 5 early enough), and a
    connector given: ONE combined quiz on this answer and its connected
    topic (see combined).
    """

    started = time.monotonic()
    lesson = lesson_of(interaction, level).strip()
    key, topic, domain, area = learning.topic_of(interaction)
    if not key:
        raise QuizError("This answer has no topic to make a quiz about.", "too_few")
    own_targets = knowledge_targets(lesson)
    material_levels = [level] if lesson else []
    targets = own_targets

    if connect is None:
        # the answer's other ready levels too: same topic, already shown
        parts = material_of(interaction, level)
        material_levels = [lv for lv, _ in parts]
        lesson = "\n\n".join(text for _, text in parts)
        targets = knowledge_targets(lesson)
        if len(lesson.split()) < 40:
            raise QuizError("This answer is too short to make a quiz from.", "too_few")
        if not quiz_size(len(targets)):
            raise QuizError(f"This answer states only {len(targets)} distinct facts across its "
                            f"{len(parts)} level{'s' if len(parts) != 1 else ''}; a quiz needs at least "
                            f"{MIN_QUESTIONS} different things to ask about.", "too_few")
    if llm is None or not llm.is_available():
        raise _unavailable(llm)

    # the question counts as studied even if it was saved before quizzes existed
    try:
        learning.record_study(interaction)
    except Exception:  # noqa: BLE001 - the quiz does not depend on it
        pass

    state = learning.topic_state(key)
    difficulties, adaptation = difficulty_mix(level, state)
    recent = learning.recent_questions(key)
    # Each new quiz on the topic starts the question kinds further on, so
    # a fact asked about before is asked from another angle.
    turn = len({q.get("quiz") for q in recent})
    context = {"interaction": interaction, "level": level, "key": key, "topic": topic, "domain": domain,
               "area": area, "state": state, "adaptation": adaptation, "difficulties": difficulties,
               "recent": recent, "turn": turn, "started": started, "targets": targets}

    if connect is not None and (len(targets) < SOLO_TARGETS or len(lesson.split()) < 40):
        return combined(context, lesson, llm, nli, rng, connect, [])

    size = quiz_size(len(targets))
    # the level the learner read first; the other levels only fill in
    # avoid_facts: the facts whose questions failed in an earlier attempt at
    # this quiz (quiz_prep.py retries) are asked last, so a retry differs
    # (even from the level read first, which otherwise always goes in)
    avoided = set(avoid_facts)
    chosen, spares = choose_material_targets(targets, [t for t in own_targets if t not in avoided],
                                             min(MIN_QUESTIONS, size),
                                             [q.get("source") or "" for q in recent] + list(avoid_facts))
    run = _Run(topic, lesson, level, llm, nli, recent, rng or random.Random())

    failed = run.round(make_slots(chosen, difficulties, kind_start=turn))
    # waiting=False: prepared in the background (quiz_prep.py), nobody waits,
    # and the clock also runs while its calls pause for a lesson being
    # written (priority.py): the time limits, which bound a learner's wait,
    # do not apply (measured: every first round there ended past 100 s, so
    # the replacement round never ran). The checks and rounds are the same.
    elapsed = time.monotonic() - started
    # below a short quiz, the replacement round runs later too: measured on a
    # real photosynthesis answer, 2 questions were kept and the round was
    # skipped at 50 s, so no quiz at all (RESCUE_WITHIN_S)
    if failed and (not waiting or elapsed < REPLACE_WITHIN_S
                   or (len(run.accepted) < MIN_QUESTIONS and elapsed < RESCUE_WITHIN_S)):
        # One new attempt per invalid question, all in one call: on an
        # unused fact while there are any, then on the failed question's
        # own fact (the fact was fine to ask about; that question was not).
        # The kinds move on, so a reused fact is asked from another angle.
        # REPLACEMENT_MARGIN more questions on unused facts go in the same
        # call: with about 1 in 4 real questions failing a check, one
        # attempt each left quizzes at 4 of 5 (measured with qwen2.5:3b).
        count = len(failed) + REPLACEMENT_MARGIN
        # the spare facts least like those already asked: in a beginner answer
        # the next sentences often restate them, and a restated fact gives the
        # same question, dropped as a repeat (measured with qwen2.5:3b: three
        # attempts in a row lost the same 3 replacement questions this way)
        asked = [q["source"] for q in run.accepted] + [slot["target"] for slot in failed]
        replacements = least_like(spares, asked, count)
        spares = [t for t in spares if t not in replacements]
        replacements += [slot["target"] for slot in failed[len(replacements):]]
        run.round(make_slots(replacements, difficulties, start=MIN_QUESTIONS, kind_start=turn))

    extra = size - MIN_QUESTIONS
    if len(run.accepted) >= MIN_QUESTIONS and extra > 0 and spares \
            and (not waiting or time.monotonic() - started < TIME_BUDGET_S):
        run.round(make_slots(_spread(spares, extra), difficulties, start=MIN_QUESTIONS,
                             kind_start=turn))

    # no more than the answer's distinct facts allow (the margin is insurance)
    questions = run.accepted[:size]
    # five or more checked questions; 3-4 only as a short quiz (SHORT_MIN), never
    # fewer, and only for an answer that has the five distinct facts (quiz_size)
    if len(questions) < MIN_QUESTIONS:
        print(f"QUIZ: {len(questions)} questions accepted; dropped: {run.dropped}")
        if connect is not None and time.monotonic() - started < EXPAND_WITHIN_S:
            # widen with the connected topic; the questions kept so far stay
            return combined(context, lesson, llm, nli, rng, connect, run.accepted, run)
        if connect is not None:
            raise QuizError(KEEP_LEARNING, "too_few")
        if len(questions) < SHORT_MIN:
            repeats_dropped = sum(1 for d in run.dropped if "same" in d or "repeats" in d)
            if repeats_dropped * 2 >= len(run.dropped) and run.dropped:
                raise QuizError(
                    f"This answer explains only a few distinct points: most questions written about it "
                    f"asked the same thing, so a quiz could not be made ({len(questions)} distinct "
                    f"questions; at least {SHORT_MIN} are needed).", "too_few", run.failed_facts)
            raise QuizError(
                f"NEXORA could verify only {len(questions)} of the questions the local model wrote "
                f"for this answer (a quiz needs at least {SHORT_MIN}). Try again for a new set.", "unverified",
                run.failed_facts)

    # in the order of the answer
    order = {target: i for i, target in enumerate(targets)}
    questions.sort(key=lambda q: order.get(q["source"], len(order)))
    for number, question in enumerate(questions):
        question["id"] = f"q{number + 1}"
        question["concept"] = _concept_name(question, topic)
    return _save(context, questions, run, size, {"material_levels": material_levels,
                                                  "short": len(questions) < MIN_QUESTIONS}, save=save)


WEAK_QUIZZES = 12        # graded quizzes on the topic looked through for missed facts


def weak_points(topic_key, load):
    """
    (missed facts newest first, material text, levels, the latest quiz) for
    a topic: the source sentence of every question answered wrongly in the
    learner's recent quizzes on it, with the answers they came from (all
    their ready levels) as the material. Facts that came from somewhere
    else (a connected lesson no longer at hand) are left out.
    load: interaction id -> saved answer or None (history.get).
    """

    graded = learning.graded_quizzes(topic_key, WEAK_QUIZZES)
    missed, sources, texts, levels = [], set(), [], []
    seen_interactions = set()
    for quiz, result in graded:
        interaction_id = quiz.get("interaction_id")
        if interaction_id and interaction_id not in seen_interactions:
            seen_interactions.add(interaction_id)
            interaction = load(interaction_id)
            if interaction:
                for level, text in material_of(interaction, quiz.get("level") or "beginner"):
                    texts.append(text)
                    levels.append(level)
        for answer in result.get("answers") or []:
            source = (answer.get("source") or "").strip()
            if not answer.get("is_correct") and source and source not in sources:
                sources.add(source)
                missed.append(source)
    material = "\n\n".join(texts)
    sentences = lesson_sentences(material)
    missed = [m for m in missed if m in material or any(_overlap(m, s) >= SAME_FACT_AT for s in sentences)]
    return missed, material, sorted(set(levels)), (graded[0][0] if graded else None)


def create_weak(topic_key, llm, nli=None, rng=None, load=None):
    """
    A quiz on what the learner got wrong on a topic: each missed fact asked
    again from another angle (the question kinds move on), from the
    answers it came from, checked like every quiz. A short quiz (3-4
    questions) when only that many facts were missed; fewer: QuizError
    "too_few". The quiz is on the topic itself, so mastery, statistics
    and recommendations take it as any quiz on the topic.
    """

    started = time.monotonic()
    if load is None:
        import history
        load = history.get
    missed, material, levels, latest = weak_points(topic_key, load)
    topic = (latest or {}).get("topic") or topic_key
    if len(missed) < SHORT_MIN:
        raise QuizError(f"No weak points to practise on {topic} yet: a quiz on them needs at least {SHORT_MIN} "
                        f"questions you answered wrongly ({len(missed)} so far).", "too_few")
    if llm is None or not llm.is_available():
        raise _unavailable(llm)

    level = (latest or {}).get("level") or "beginner"
    state = learning.topic_state(topic_key)
    difficulties, adaptation = difficulty_mix(level, state)
    turn = len({q.get("quiz") for q in learning.recent_questions(topic_key)}) + 1
    size = min(MAX_QUESTIONS, len(missed))
    chosen = missed[:size]
    # not compared with earlier quizzes: the same fact is asked again on purpose,
    # from another angle; within this quiz, duplicates are still dropped
    run = _Run(topic, material, level, llm, nli, [], rng or random.Random())
    failed = run.round(make_slots(chosen, difficulties, kind_start=turn))
    if failed and time.monotonic() - started < REPLACE_WITHIN_S:
        run.round(make_slots([slot["target"] for slot in failed], difficulties, start=size, kind_start=turn + 1))
    questions = run.accepted[:size]
    if len(questions) < SHORT_MIN:
        raise QuizError(f"NEXORA could verify only {len(questions)} of the questions written on your weak "
                        f"points in {topic} (at least {SHORT_MIN} are needed). Try again for a new set.",
                        "unverified")
    order = {target: i for i, target in enumerate(missed)}
    questions.sort(key=lambda q: order.get(q["source"], len(order)))
    for number, question in enumerate(questions):
        question["id"] = f"q{number + 1}"
        question["concept"] = _concept_name(question, topic)
    context = {"interaction": {"interaction_id": (latest or {}).get("interaction_id"),
                               "topic": (latest or {}).get("question_text")},
               "level": level, "key": topic_key, "topic": topic, "domain": (latest or {}).get("domain"),
               "area": (latest or {}).get("area"), "adaptation": adaptation, "state": state,
               "targets": missed, "started": started}
    return _save(context, questions, run, size, {"assessment_label": f"Weak points · {topic}",
                                                  "weak_review": True, "material_levels": levels,
                                                  "short": len(questions) < MIN_QUESTIONS})


def _save(context, questions, run, planned, extra=None, save=True):
    interaction = context["interaction"]
    quiz = {
        "id": uuid.uuid4().hex,
        "created_at": learning.now(),
        "interaction_id": interaction.get("interaction_id"),
        "level": context["level"],
        "topic_key": context["key"],
        "topic": context["topic"],
        "domain": context["domain"],
        "area": context["area"],
        "question_text": interaction.get("topic"),
        "adaptation": context["adaptation"],
        "topic_state_before": (context["state"] or {}).get("state") or "LEARNING",
        "questions": questions,
        "next_topics": run.suggestions,
        "generator": {
            "model": run.model, "latency_ms": run.latency, "model_calls": run.calls,
            "seconds": round(time.monotonic() - context["started"], 1),
            "facts_found": len(context["targets"]), "planned": planned, "dropped": run.dropped[:12],
            "key_check": ("each key supported by the answer (NLI model) and confirmed by a "
                          "blind re-answer" if run.nli_used else
                          "each key confirmed by a blind re-answer; the NLI check was off"),
        },
        **(extra or {}),
    }
    if save:
        learning.save_quiz(quiz)
    return quiz


def combined_blueprint(current_targets, connected_targets, accepted, topic_words, used=()):
    """
    (chosen, spares) for a combined quiz: up to CURRENT_SHARE facts of the
    current answer (spread over it, fresh ones first), then facts of the
    connected lesson, a sentence relating the two topics first, so that
    COMBINED_PLAN questions are written in all.
    """

    asked = {q["source"] for q in accepted}
    used = [u for u in used if u]
    fresh = [t for t in current_targets if t not in asked
             and not any(_overlap(t, u) >= SAME_FACT_AT for u in used)]
    stale = [t for t in current_targets if t not in asked and t not in fresh]
    current_left = [t for t in fresh if not is_analogy(t)] + [t for t in fresh if is_analogy(t)] + stale
    on_current = sum(1 for q in accepted if q["source"] in current_targets)
    n_current = min(len(current_left), max(0, CURRENT_SHARE - on_current))
    chosen_current = _spread(current_left, n_current) if n_current else []

    relating = [t for t in connected_targets if _words(t) & topic_words]
    others = [t for t in connected_targets if t not in relating]
    ordered = relating[:1] + others + relating[1:]
    n_connected = max(0, COMBINED_PLAN - len(accepted) - len(chosen_current))
    chosen_connected = ordered[:n_connected]
    spares = ordered[n_connected:] + [t for t in current_left if t not in chosen_current]
    return chosen_current + chosen_connected, spares


def combined(context, lesson, llm, nli, rng, connect, accepted, prior=None):
    """
    ONE quiz on this answer and its connected topic. Bounded: one call to
    find the connected lesson (none when the learner already has an answer
    on it), one writing round, one replacement round only while time
    allows. Each question is tagged with its topic (topic_of: "current" or
    "connected"), so mastery can be updated for both.
    """

    started = context["started"]
    topic, level = context["topic"], context["level"]
    current_targets = context["targets"]
    # the facts the connected lesson should give: the rest of the plan (a
    # thinner lesson of the best connected topic is still preferred to a
    # fuller one of a less connected topic; a second topic can follow)
    need = max(COMBINED_PLAN - len(accepted) - min(len(current_targets), CURRENT_SHARE), 3)
    connected = connect(need)
    if not connected:
        raise QuizError(KEEP_LEARNING, "too_few")

    connected_targets = knowledge_targets(connected["lesson"])
    second, second_set = None, set()
    if len(connected_targets) < need and time.monotonic() - started < SECOND_TOPIC_WITHIN_S:
        # the connected lesson is short: the next connected topic joins the quiz
        second = connect(need - len(connected_targets), exclude=(connected["name"],))
        if second:
            second_set.update(knowledge_targets(second["lesson"]))
            connected_targets += [t for t in knowledge_targets(second["lesson"]) if t not in connected_targets]
    whole = f"{lesson}\n\n## {connected['name']}\n\n{connected['lesson']}" if lesson else connected["lesson"]
    if second:
        whole += f"\n\n## {second['name']}\n\n{second['lesson']}"
    run = _Run(topic, whole, level, llm, nli, context["recent"], rng or random.Random())
    run.accepted = list(accepted)
    if prior is not None:
        run.dropped, run.calls, run.latency = list(prior.dropped), prior.calls, prior.latency
        run.model, run.suggestions, run.nli_used = prior.model, prior.suggestions, prior.nli_used

    chosen, spares = combined_blueprint(current_targets, connected_targets, accepted,
                                        _words(f"{topic} {connected['current']['name']}"),
                                        [q.get("source") or "" for q in context["recent"]])
    difficulties, turn = context["difficulties"], context["turn"]
    failed = run.round(make_slots(chosen, difficulties, start=len(accepted), kind_start=turn))
    count = MIN_QUESTIONS - len(run.accepted) + REPLACEMENT_MARGIN
    if second is None and len(run.accepted) < MIN_QUESTIONS and len(spares) < count \
            and time.monotonic() - started < SECOND_TOPIC_WITHIN_S:
        # the connected lesson ran out of facts: the next connected topic too
        second = connect(count - len(spares), exclude=(connected["name"],))
        if second:
            more = knowledge_targets(second["lesson"])
            second_set.update(more)
            spares += more
            connected_targets += more
            run.lesson += f"\n\n## {second['name']}\n\n{second['lesson']}"
            run.lesson_words = _words(run.lesson)
    if len(run.accepted) < MIN_QUESTIONS and failed and spares \
            and time.monotonic() - started < COMBINED_REPLACE_WITHIN_S:
        run.round(make_slots(spares[:count], difficulties, start=len(accepted) + len(chosen),
                             kind_start=turn))

    questions = run.accepted[:MAX_QUESTIONS]
    if len(questions) < MIN_QUESTIONS:
        print(f"COMBINED QUIZ: {len(questions)} questions accepted; dropped: {run.dropped}")
        raise QuizError(KEEP_LEARNING, "too_few")

    # the current answer first, in its order, then the connected topic
    current_set = set(current_targets)
    order = {t: i for i, t in enumerate(current_targets + connected_targets)}
    questions.sort(key=lambda q: order.get(q["source"], len(order)))
    topic_of = {}
    for number, question in enumerate(questions):
        question["id"] = f"q{number + 1}"
        role = ("current" if question["source"] in current_set else
                "second" if question["source"] in second_set else "connected")
        topic_of[question["id"]] = role
        question["concept"] = {"current": connected["current"]["name"], "connected": connected["name"],
                               "second": (second or {}).get("name")}[role]

    return _save(context, questions, run, len(accepted) + len(chosen), {
        "topic_of": topic_of,
        "combined": {
            "current": connected["current"],
            "connected": {k: connected.get(k) for k in ("name", "topic_id", "reason", "lesson", "source",
                                                        "verification")},
            "second": {k: second.get(k) for k in ("name", "topic_id", "reason", "lesson", "source",
                                                  "verification")} if second else None,
            "path_id": connected.get("path_id"),
            "subject": connected.get("subject"),
        },
    })


def public(quiz):
    """The quiz as the page sees it before submission: no answers, no explanations."""

    # the source sentence states the correct answer, so it is hidden too
    hidden = ("answer_index", "explanation", "key_check", "answer_check", "source")
    return {
        **{k: quiz.get(k) for k in ("id", "created_at", "interaction_id", "level", "topic",
                                    "topic_key", "adaptation", "question_text", "path_id",
                                    "assessment_kind", "assessment_label", "combined",
                                    "weak_review", "short", "material_levels")},
        "questions": [{k: v for k, v in q.items() if k not in hidden} for q in quiz["questions"]],
        "key_check": (quiz.get("generator") or {}).get("key_check"),
    }


# ------------------------------------------------------------
# 5. GRADE
# ------------------------------------------------------------

class InvalidSubmission(ValueError):
    pass


def grade(quiz, answers):
    """
    answers: {question id: chosen option index}. Every question must be
    answered. Returns the result (also stored).
    """

    if not isinstance(answers, dict):
        raise InvalidSubmission("Answers must be an object of question id -> option index.")

    graded = []
    for question in quiz["questions"]:
        choice = answers.get(question["id"])
        if isinstance(choice, bool) or not isinstance(choice, int) \
                or not 0 <= choice < len(question["options"]):
            raise InvalidSubmission(f"Question {question['id'][1:]} has no valid answer.")
        graded.append({
            "id": question["id"],
            "question": question["question"],
            "type": question["type"],
            "difficulty": question["difficulty"],
            "concept": question["concept"],
            "options": question["options"],
            "chosen": choice,
            "answer_index": question["answer_index"],
            "is_correct": choice == question["answer_index"],
            "explanation": question["explanation"],
            "key_check": question.get("key_check", "not_checked"),
            "source": question.get("source"),
        })

    correct = sum(1 for g in graded if g["is_correct"])
    total = len(graded)

    concepts = {}
    for item in graded:
        entry = concepts.setdefault(learning.topic_key(item["concept"]) or item["concept"],
                                    {"name": item["concept"], "correct": 0, "total": 0})
        entry["total"] += 1
        entry["correct"] += 1 if item["is_correct"] else 0

    by_difficulty = {}
    for item in graded:
        entry = by_difficulty.setdefault(item["difficulty"], {"correct": 0, "total": 0})
        entry["total"] += 1
        entry["correct"] += 1 if item["is_correct"] else 0

    return {
        "quiz_id": quiz["id"],
        "submitted_at": learning.now(),
        "topic": quiz["topic"],
        "topic_key": quiz["topic_key"],
        "level": quiz.get("level"),
        "correct": correct,
        "incorrect": total - correct,
        "total": total,
        "accuracy": round(100 * correct / total) if total else 0,
        "strong_concepts": [c["name"] for c in concepts.values() if c["correct"] == c["total"]],
        "weak_concepts": [c["name"] for c in concepts.values() if c["correct"] < c["total"]],
        "concepts": list(concepts.values()),
        "by_difficulty": by_difficulty,
        "answers": graded,
    }


def submit(quiz_id, answers):
    """
    Grades and stores a submission, then returns the result with the
    topic's state before and after and the recommendations that follow.
    A repeated submission returns the stored result (already_submitted).
    """

    quiz, existing = learning.get_quiz(quiz_id)
    if quiz is None:
        raise LookupError("This quiz no longer exists.")

    before = learning.topic_state(quiz["topic_key"])
    if existing is not None:
        return {**existing, "already_submitted": True, **after(quiz)}

    result = grade(quiz, answers)
    result["state_before"] = (before or {}).get("state") or quiz.get("topic_state_before")
    try:
        learning.save_attempt(quiz, result)
    except learning.AlreadySubmitted as done:
        return {**done.result, "already_submitted": True, **after(quiz)}

    return {**result, "already_submitted": False, **after(quiz)}


def after(quiz):
    """The topic's state now and the recommendations that concern it."""

    snapshot = learning.snapshot()
    topic = learning.topic_state(quiz["topic_key"])
    related = [r for r in snapshot["recommendations"]
               if r["topic_key"] == quiz["topic_key"] or r.get("target") == quiz["topic"]]
    return {
        "topic_state": topic,
        "state_after": (topic or {}).get("state"),
        "recommendations": related or snapshot["recommendations"][:1],
    }



# ------------------------------------------------------------
# CUMULATIVE ASSESSMENTS (learning paths)
# ------------------------------------------------------------
# A path assessment tests the topics the learner actually studied, not
# one answer. A hidden blueprint comes first:
#
#   Q1 -> topic A (a fact from the learner's answer on A)
#   Q2 -> topic B
#   ...
#   extra questions (up to 8) -> the weakest topics
#
# Then the questions are written one per blueprint slot, checked like any
# quiz (validation, duplicates, NLI key check, blind re-answer) and each is
# tagged with its topic, so the result gives a score per topic. The whole
# run is bounded: one writing round, one replacement round only if time
# allows (ASSESSMENT_BUDGET_S), never more.

ASSESSMENT_BUDGET_S = 90
ASSESSMENT_REPLACE_WITHIN_S = 50
FACTS_PER_TOPIC_IN_PROMPT = 6
ASSESSMENT_SPARE = 2


def assessment_blueprint(topics, lessons, kind, avoid_sources=()):
    """
    [(topic, fact)] for an assessment: one per studied topic (spread over the
    path when there are more than 8), then extra ones for weak or
    low-mastery topics until 5-8. topics: path view topics (learned ones).
    """

    facts = {}
    for topic in topics:
        found = knowledge_targets(lessons.get(topic["id"], ""))
        fresh = [f for f in found if not any(_overlap(f, u) >= SAME_FACT_AT for u in avoid_sources if u)]
        plain = [f for f in fresh if not is_analogy(f)] + [f for f in fresh if is_analogy(f)]
        facts[topic["id"]] = plain or found
    usable = [t for t in topics if facts.get(t["id"])]
    if not usable:
        return []

    # weakest first for the extra questions (challenge: weak topics twice)
    def weakness(t):
        return t["mastery"] if t["mastery"] is not None else 0.65
    by_weakness = sorted(usable, key=weakness)

    if len(usable) > MAX_QUESTIONS:
        primary = _spread(usable, MAX_QUESTIONS)
    else:
        primary = list(usable)
    blueprint = [(t, facts[t["id"]][0]) for t in primary]
    used = {t["id"]: 1 for t in primary}
    # two spare questions: a question that fails its checks still leaves 5
    target = min(MAX_QUESTIONS, max(MIN_QUESTIONS + ASSESSMENT_SPARE,
                                    len(primary) + sum(1 for t in usable if t["weak"])))
    if kind == "challenge":
        target = MAX_QUESTIONS
    while len(blueprint) < target:
        added = False
        for t in by_weakness:
            n = used.get(t["id"], 0)
            if n < len(facts[t["id"]]):
                blueprint.append((t, facts[t["id"]][n]))
                used[t["id"]] = n + 1
                added = True
                if len(blueprint) >= target:
                    break
        if not added:
            break
    return blueprint


def create_assessment(path_view, kind, lessons, llm, nli=None, rng=None, level="intermediate",
                      recent=()):
    """
    A cumulative assessment over the learned topics of a path. Raises
    QuizError (kind "too_few" when the studied topics give fewer than 5
    questions to ask). lessons: {topic_id: the learner's answer text}.
    """

    started = time.monotonic()
    learned = [t for t in path_view["topics"] if t["learned"] and lessons.get(t["id"])]
    if len(learned) < 2:
        raise QuizError("Learn at least two topics of this path before an assessment.", "too_few")
    if llm is None or not llm.is_available():
        from answering import unavailable_message
        state = "rules_mode" if llm is None else (llm.health()["state"] if hasattr(llm, "health") else "")
        raise QuizError("Assessments are written by the local model. " + unavailable_message(state),
                        "unavailable")

    blueprint = assessment_blueprint(learned, lessons, kind, [q.get("source") for q in recent])
    if len(blueprint) < MIN_QUESTIONS:
        raise QuizError("The topics learned so far do not give enough distinct points for an "
                        "assessment yet.", "too_few")

    # what the model reads: each studied topic's facts, under its name
    sections = []
    for topic in learned:
        topic_facts = knowledge_targets(lessons[topic["id"]])[:FACTS_PER_TOPIC_IN_PROMPT]
        if topic_facts:
            sections.append(f"## {topic['name']}\n" + "\n".join(f"- {f}" for f in topic_facts))
    lesson = "\n\n".join(sections)

    difficulties, _ = difficulty_mix("advanced" if kind == "challenge" else level, None)
    topic_of_fact = {fact: topic for topic, fact in blueprint}
    run = _Run(path_view["subject"], lesson, level, llm, nli, list(recent), rng or random.Random())
    turn = len({q.get("quiz") for q in recent})
    slots = make_slots([fact for _, fact in blueprint], difficulties, kind_start=turn)
    failed = run.round(slots)

    if failed and time.monotonic() - started < ASSESSMENT_REPLACE_WITHIN_S:
        # once more for the failed slots, on another fact of the same topic
        replacements = []
        for slot in failed:
            topic = topic_of_fact[slot["target"]]
            others = [f for f in knowledge_targets(lessons[topic["id"]])
                      if f not in topic_of_fact and f not in replacements]
            fact = others[0] if others else slot["target"]
            topic_of_fact.setdefault(fact, topic)
            replacements.append(fact)
        run.round(make_slots(replacements, difficulties, start=len(slots), kind_start=turn))

    questions = run.accepted[:MAX_QUESTIONS]
    if len(questions) < MIN_QUESTIONS:
        print(f"ASSESSMENT: {len(questions)} questions accepted; dropped: {run.dropped}")
        raise QuizError(
            f"NEXORA could verify only {len(questions)} assessment questions in time "
            f"(it needs {MIN_QUESTIONS}). Keep learning and try again in a moment.", "unverified")

    order = {t["id"]: i for i, t in enumerate(path_view["topics"])}
    questions.sort(key=lambda q: order.get(topic_of_fact[q["source"]]["id"], 99))
    topic_of = {}
    for number, question in enumerate(questions):
        question["id"] = f"q{number + 1}"
        topic = topic_of_fact[question["source"]]
        question["concept"] = topic["name"]          # the score is per path topic
        topic_of[question["id"]] = topic["id"]

    key = learning.topic_key(path_view["subject"])
    labels = {"topic_check": "Topic Check", "module": "Module Assessment",
              "challenge": "Challenge Assessment", "final": "Final Assessment"}
    quiz = {
        "id": uuid.uuid4().hex,
        "created_at": learning.now(),
        "interaction_id": None,
        "level": level,
        "topic_key": key,
        "topic": path_view["subject"],
        "domain": None, "area": None,
        "question_text": labels.get(kind, "Assessment"),
        "adaptation": None,
        "topic_state_before": None,
        "questions": questions,
        "next_topics": [],
        "path_id": path_view["path_id"],
        "assessment_kind": kind,
        "assessment_label": labels.get(kind, "Assessment"),
        "topic_of": topic_of,
        "blueprint": [{"topic": t["name"], "target": f[:120]} for t, f in blueprint],
        "generator": {
            "model": run.model, "latency_ms": run.latency, "model_calls": run.calls,
            "seconds": round(time.monotonic() - started, 1), "planned": len(blueprint),
            "dropped": run.dropped[:12],
            "key_check": ("each key supported by the studied answers (NLI model) and confirmed by a "
                          "blind re-answer" if run.nli_used else
                          "each key confirmed by a blind re-answer; the NLI check was off"),
        },
    }
    learning.save_quiz(quiz)
    return quiz


def per_topic_scores(quiz, result):
    """{path topic id: (correct, total)} of a submitted path assessment."""

    scores = {}
    for answer in result.get("answers", []):
        topic_id = (quiz.get("topic_of") or {}).get(answer["id"])
        if topic_id:
            correct, total = scores.get(topic_id, (0, 0))
            scores[topic_id] = (correct + (1 if answer["is_correct"] else 0), total + 1)
    return scores
