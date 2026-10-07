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
OPTIONS = 4

# Questions 6-8 are asked for only while the quiz is still quick.
TIME_BUDGET_S = 60
# The replacement call runs unless the first one was far slower than
# normal (50-100 s with qwen2.5:3b on a 4 GB GPU; it was 567 s while
# another NEXORA generation used the same model): then the learner gets
# an answer instead of a longer wait. (A 75 s limit here stopped normal
# replacements and made quizzes fail.)
REPLACE_WITHIN_S = 150
REPLACEMENT_MARGIN = 2      # extra questions in the one replacement call (see create)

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
    """The quiz could not be made; the message is shown to the learner."""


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
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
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

CODE_LIKE = re.compile(r"[{};=]|\w\(\)|\bSystem\.|\bdef |\breturn\b")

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
        content = _words(sentence)
        if len(content) < 4:
            continue
        if any(_overlap(sentence, kept) >= SAME_FACT_AT
               or len(content & _words(kept)) >= 0.8 * min(len(content), len(_words(kept)))
               for kept in targets):
            continue
        targets.append(sentence)
    return targets


def quiz_size(target_count):
    """
    5 questions; 6, 7 or 8 only when the answer has that many distinct
    facts and still a few spare ones for replacing a failed question.
    """

    if target_count < MIN_QUESTIONS:
        return 0
    return max(MIN_QUESTIONS, min(MAX_QUESTIONS, target_count - 3))


def _spread(items, count):
    """`count` items evenly spread over the list, first and last included."""

    if count >= len(items):
        return list(items)
    if count == 1:
        return [items[0]]
    step = (len(items) - 1) / (count - 1)
    return [items[int(i * step + 0.5)] for i in range(count)]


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

    # related to the answer the learner read
    tested = _words(question["question"] + " " + options[question["answer_index"]] + " "
                    + question["explanation"])
    related = tested & (lesson_words if lesson_words is not None else _words(slot["target"]))
    if len(related) < 2:
        return None, "not about the answer"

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
        # "Which of these is true?": a wrong option the answer states too
        # is a second right answer. (For other questions a true statement
        # can still be a wrong answer: "What does extends indicate? - A
        # subclass overrides a method" is true, and not what extends means.)
        if not ASKS_WHICH_IS_TRUE.search(question["question"]):
            continue
        for option_index, option in enumerate(question["options"]):
            if option_index != question["answer_index"] and is_statement(option):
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
    for (kind, owner), row in zip(owners, scores):
        if kind == "key":
            best[owner] = max(best[owner], row.get("entailment", 0))
        else:
            other[owner] = max(other[owner], row.get("entailment", 0))

    verdicts = []
    for question, entailment, wrong in zip(questions, best, other):
        if wrong >= ALSO_SUPPORTED_AT:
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
        self.calls, self.latency, self.model = 0, 0, None
        self.suggestions, self.nli_used = [], False

    def round(self, slots):
        """
        Writes one question per slot in one call, then checks each on its
        own. Valid questions are kept; returns the slots that failed.
        """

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
        return failed


def _concept_name(question, topic):
    """The model's concept label, or a short form of the fact it tests."""

    concept = question["concept"]
    if concept and learning.topic_key(concept) != learning.topic_key(topic):
        return concept
    words = question["source"].rstrip(".").split()
    return " ".join(words[:6]) + ("..." if len(words) > 6 else "")


def create(interaction, level, llm, nli=None, rng=None):
    """
    Writes, checks and stores a quiz on one answer. Raises QuizError.

      1. 5 questions, on 5 facts spread over the answer: one call
      2. each invalid one is written again once, on an unused fact: at
         most one more call, together
      3. only with 5 valid questions, and only when the answer has more
         distinct facts and time allows: questions 6-8 in one more call;
         those that fail are left out
    """

    started = time.monotonic()
    lesson = lesson_of(interaction, level).strip()
    if len(lesson.split()) < 40:
        raise QuizError("This answer is too short to make a quiz from.")

    key, topic, domain, area = learning.topic_of(interaction)
    if not key:
        raise QuizError("NEXORA could not tell what topic this answer is about.")

    targets = knowledge_targets(lesson)
    size = quiz_size(len(targets))
    if not size:
        raise QuizError(f"This answer states only {len(targets)} distinct facts; a quiz needs at "
                        f"least {MIN_QUESTIONS} different things to ask about.")

    if llm is None or not llm.is_available():
        raise QuizError("Quizzes are written by the local model, which is not available right now.")

    # the question counts as studied even if it was saved before quizzes existed
    try:
        learning.record_study(interaction)
    except Exception:  # noqa: BLE001 - the quiz does not depend on it
        pass

    state = learning.topic_state(key)
    difficulties, adaptation = difficulty_mix(level, state)
    recent = learning.recent_questions(key)
    chosen, spares = choose_targets(targets, MIN_QUESTIONS, [q.get("source") or "" for q in recent])
    run = _Run(topic, lesson, level, llm, nli, recent, rng or random.Random())

    # Each new quiz on the topic starts the question kinds further on, so
    # a fact asked about before is asked from another angle.
    turn = len({q.get("quiz") for q in recent})

    failed = run.round(make_slots(chosen, difficulties, kind_start=turn))
    if failed and time.monotonic() - started < REPLACE_WITHIN_S:
        # One new attempt per invalid question, all in one call: on an
        # unused fact while there are any, then on the failed question's
        # own fact (the fact was fine to ask about; that question was not).
        # The kinds move on, so a reused fact is asked from another angle.
        # REPLACEMENT_MARGIN more questions on unused facts go in the same
        # call: with about 1 in 4 real questions failing a check, one
        # attempt each left quizzes at 4 of 5 (measured with qwen2.5:3b).
        count = len(failed) + REPLACEMENT_MARGIN
        replacements, spares = spares[:count], spares[count:]
        replacements += [slot["target"] for slot in failed[len(replacements):]]
        run.round(make_slots(replacements, difficulties, start=MIN_QUESTIONS, kind_start=turn))

    extra = size - MIN_QUESTIONS
    if len(run.accepted) >= MIN_QUESTIONS and extra > 0 and spares \
            and time.monotonic() - started < TIME_BUDGET_S:
        run.round(make_slots(_spread(spares, extra), difficulties, start=MIN_QUESTIONS,
                             kind_start=turn))

    # no more than the answer's distinct facts allow (the margin is insurance)
    questions = run.accepted[:size]
    if len(questions) < MIN_QUESTIONS:
        print(f"QUIZ: {len(questions)} questions accepted; dropped: {run.dropped}")
        repeats_dropped = sum(1 for d in run.dropped if "same" in d or "repeats" in d)
        if repeats_dropped * 2 >= len(run.dropped) and run.dropped:
            raise QuizError(
                f"This answer explains only a few distinct points: most questions written about it "
                f"asked the same thing, so a {MIN_QUESTIONS}-question quiz could not be made "
                f"({len(questions)} distinct questions). A higher level of this answer covers more; "
                "a quiz on it may work.")
        raise QuizError(
            f"NEXORA could verify only {len(questions)} of the questions the local model wrote "
            f"for this answer (a quiz needs {MIN_QUESTIONS}).")

    # in the order of the answer
    order = {target: i for i, target in enumerate(targets)}
    questions.sort(key=lambda q: order.get(q["source"], len(order)))
    for number, question in enumerate(questions):
        question["id"] = f"q{number + 1}"
        question["concept"] = _concept_name(question, topic)

    quiz = {
        "id": uuid.uuid4().hex,
        "created_at": learning.now(),
        "interaction_id": interaction.get("interaction_id"),
        "level": level,
        "topic_key": key,
        "topic": topic,
        "domain": domain,
        "area": area,
        "question_text": interaction.get("topic"),
        "adaptation": adaptation,
        "topic_state_before": (state or {}).get("state") or "LEARNING",
        "questions": questions,
        "next_topics": run.suggestions,
        "generator": {
            "model": run.model, "latency_ms": run.latency, "model_calls": run.calls,
            "seconds": round(time.monotonic() - started, 1),
            "facts_found": len(targets), "planned": size, "dropped": run.dropped[:12],
            "key_check": ("each key supported by the answer (NLI model) and confirmed by a "
                          "blind re-answer" if run.nli_used else
                          "each key confirmed by a blind re-answer; the NLI check was off"),
        },
    }
    learning.save_quiz(quiz)
    return quiz


def public(quiz):
    """The quiz as the page sees it before submission: no answers, no explanations."""

    # the source sentence states the correct answer, so it is hidden too
    hidden = ("answer_index", "explanation", "key_check", "answer_check", "source")
    return {
        **{k: quiz.get(k) for k in ("id", "created_at", "interaction_id", "level", "topic",
                                    "topic_key", "adaptation", "question_text")},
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
