# ============================================================
# NEXORA - ANSWER PROMPTS
# ============================================================
#
# Personalization changes presentation only:
#   level     -> depth, vocabulary, length
#   style     -> framing (story, practical, visual, simple)
#   interests -> choice of analogies and examples
# The accuracy rules are identical for every combination, so the
# underlying facts do not change with the audience.

import re


ACCURACY_RULES = """Accuracy rules (these override everything else):
- If the user's message contains a false, misleading or exaggerated premise, say so in the first sentence and correct it before anything else.
- Use absolute words such as "always", "never", "guaranteed" or "100%" only when the statement is strictly true. Prefer precise, qualified statements.
- Do not invent statistics, dates, names, quotes, studies, citations or URLs. Do not cite sources.
- If something is uncertain, debated or depends on context, say so plainly.
- Stories, analogies and interest-based examples are illustrations: they must not add facts that the explanation does not support.
- Answer the question that was asked, on any topic, from your own knowledge: first get the content right, then adapt it. Adapting to the learner changes depth, framing and examples, never the facts.
- Keep facts, assumptions and examples apart: introduce examples and analogies as such ("For example", "Imagine"), and state any assumption you make.
- Follow these rules silently: never mention them, the learner's profile or personalization in the answer."""


# Word range per level. Enforced after generation: an answer far below
# its minimum is regenerated once (see answering.py).
LEVEL_WORDS = {
    "beginner": (250, 400),
    "intermediate": (350, 550),
    "advanced": (450, 700),
}

# Each level lists what the answer must contain, not just how long it
# is: small models ignore length targets but follow checklists better.
LEVEL_GUIDANCE = {
    "beginner": (
        "Audience: a beginner. Use simple, everyday vocabulary and define "
        "every technical term the first time it appears. Avoid formulas "
        "and jargon unless the question needs them. Break complex ideas "
        "into small steps.\n"
        "The answer must include: (1) a plain-language explanation of what "
        "it is; (2) one everyday analogy; (3) one concrete example."
    ),
    "intermediate": (
        "Audience: an intermediate learner who knows the basics of the "
        "field. Use correct technical terminology with short definitions.\n"
        "The answer must include: (1) a precise explanation; (2) how it "
        "works, step by step; (3) a realistic example (with code if the "
        "topic is programming); (4) one or two common mistakes or "
        "misconceptions."
    ),
    "advanced": (
        "Audience: an advanced learner. Be technically precise and skip "
        "basic definitions. A short summary is not enough.\n"
        "The answer must include: (1) the underlying mechanism in depth "
        "(how it works internally or is implemented); (2) edge cases and "
        "limitations; (3) trade-offs, including performance or complexity "
        "where relevant; (4) an example, with code if the topic is "
        "programming."
    ),
}

STYLE_GUIDANCE = {
    "story-based": (
        "Style: story-based. Open with a short scenario of 2-4 sentences, "
        "under the heading \"### A Quick Story\", that sets up the problem "
        "the concept solves. Then give the real explanation."
    ),
    "practical": (
        "Style: practical. Focus on how the concept is used in real work: "
        "a worked example, when to use it, and when not to."
    ),
    "visual": (
        "Style: visual. Include a simple text diagram or flow (for example "
        "\"Input → Process → Output\") inside a ```text code block, or a "
        "Markdown table, to show the structure of the idea."
    ),
    "simple": (
        "Style: simple. Explain directly in plain paragraphs, with no story "
        "or decorative framing. Simple style changes the presentation "
        "only; still cover everything the audience level requires."
    ),
}

# Output token budget per level: the word targets above plus room
# for code, tables and Markdown syntax.
# Measured with qwen2.5:3b: a 600-word intermediate answer with code
# needed more than 900 tokens and was cut off.
MAX_TOKENS = {
    "beginner": 800,
    "intermediate": 1150,
    "advanced": 1400,
}


# What each interest offered on the page brings to mind, so a small
# model picks fitting examples. Other interests (older clients, API
# users) are passed on by name.
GENERAL_INTEREST = "General Knowledge"

INTEREST_HINTS = {
    "Education & Learning": "studying, classrooms, teachers, exams",
    "Science & Technology": "experiments, inventions, engineering, computers",
    "Business & Finance": "companies, customers, money, budgets, forecasting",
    "Health & Wellness": "the body, food, sleep, exercise, medicine",
    "Psychology": "the mind, behaviour, memory, emotions, decisions",
    "Arts & Creativity": "drawing, music, design, patterns, writing",
    "History & Culture": "past events, traditions, civilisations, languages",
    "Nature & Environment": "plants, animals, weather, ecosystems, climate",
    "Sports & Fitness": "athletes, training, matches, scores, performance",
    "Current Affairs": "news, public decisions, society today",
    "Travel & Exploration": "journeys, maps, places, navigation",
    "Personal Development": "habits, goals, productivity, communication",
}


# The checklist items the interest rule applies to.
EXAMPLE_ITEMS = (
    ("one everyday analogy", "one analogy"),
    ("one concrete example", "one concrete example"),
    ("a realistic example", "a realistic example"),
    ("(4) an example", "(4) an example"),
)


def level_guidance(level, interests):
    """
    The level's checklist. With chosen interests (not General
    Knowledge), its example and analogy point to the Personalization
    rule: a small model follows the checklist over a separate rule.
    """

    text = LEVEL_GUIDANCE.get(level, LEVEL_GUIDANCE["beginner"])
    if [i for i in interests or [] if i and i != GENERAL_INTEREST]:
        for old, new in EXAMPLE_ITEMS:
            text = text.replace(old, new + " (see Personalization below)")
    return text


def interest_guidance(interests):
    """
    The interest rule of the answer prompt, or None.

    No interest: no rule (a neutral answer). General Knowledge alone:
    everyday examples for anyone. Otherwise the model picks the one
    interest that fits this question best, or none.
    """

    interests = [i for i in interests or [] if i]
    if not interests:
        return None

    if interests == [GENERAL_INTEREST]:
        return (
            "Personalization: the learner wants general knowledge. Make "
            "the examples and analogies everyday situations anyone would "
            "recognise, not examples from a particular field or hobby."
        )

    interests = [i for i in interests if i != GENERAL_INTEREST]
    named = "; ".join(
        f"{i} ({INTEREST_HINTS[i]})" if i in INTEREST_HINTS else i
        for i in interests
    )
    choose = (
        "Pick the ONE of these that fits this question best and use only "
        "that one; do not give an example for each interest."
        if len(interests) > 1 else ""
    )
    return (
        "Personalization: the learner is interested in "
        + named + ". " + choose + "\n"
        "The answer itself stays about the question's topic: open with "
        "the direct answer, and keep every heading about the topic. Only "
        "the concrete example, and its analogy if it has one, is set in "
        "that interest's world, after the explanation, so the idea feels "
        "familiar to this learner. If that would be strained or misleading for this "
        "particular question (for example a pure calculation), use an "
        "ordinary everyday example instead. The example illustrates the "
        "explanation; it must not add facts the explanation does not "
        "support."
    )


def interest_reminder(interests):
    """
    A short note after the question. Measured with qwen2.5:3b (3 runs
    each): the system rule alone used a fitting interest in 5 of 12
    answers; with this note in the question turn, 9 of 12.
    """

    interests = [i for i in interests or [] if i and i != GENERAL_INTEREST]
    if not interests:
        return ""
    which = interests[0] if len(interests) == 1 else "at most ONE of: " + ", ".join(interests)
    return (
        f"\n\n(For the example and analogy, use {which}, if it fits this "
        "question naturally; for a calculation, or where it would be "
        "strained, use an everyday example instead. Do not write a "
        "heading or a sentence about personalization.)"
    )


def learner_guidance(learner):
    """
    What the learner's quiz results on this topic say (learning.py
    learner_context): the points they missed get extra care. None when
    there is no quiz evidence for the topic.
    """

    if not learner:
        return None
    weak = [c for c in learner.get("weak_concepts") or [] if c][:4]
    strong = [c for c in learner.get("strong_concepts") or [] if c][:4]
    state = learner.get("state")
    recent = learner.get("recent") or {}
    score = f"{recent.get('correct')}/{recent.get('total')}" if recent.get("total") else ""
    lines = ["Learner record: this learner has taken a quiz on this topic before."]

    # Struggling: simpler, with more examples. Doing well repeatedly: deeper.
    if state == "NEEDS_PRACTICE":
        lines.append(f"Their recent quiz results were weak ({score} correct). Explain more simply "
                     "than usual: short sentences, everyday words, and an extra concrete example "
                     "for each key point.")
    elif state == "STRONG" and (learner.get("quizzes") or 0) >= 2:
        lines.append(f"Their recent quiz results were strong ({score} correct). You may go a "
                     "little deeper than usual and spend less time on the basics.")
    elif not (weak or strong):
        return None
    if weak:
        lines.append("They answered questions on these points wrongly: " + "; ".join(weak)
                     + ". Explain each of these points clearly, with a short example, "
                     "and point out the common mistake.")
    if strong:
        lines.append("They answered these correctly more than once: " + "; ".join(strong)
                     + ". Cover them briefly instead of at length.")
    lines.append("Do not mention quizzes, scores or this record in the answer.")
    return " ".join(lines)


def format_guidance(understanding):

    intent = understanding.get("intent")
    rules = []

    if intent == "claim_assessment":
        rules.append(
            "The user wrote a statement, not a question. Assess whether "
            "it is accurate. Begin with exactly \"**Verdict: Accurate.**\", "
            "\"**Verdict: Partly accurate.**\" or \"**Verdict: Inaccurate.**\", "
            "then explain why with the correct, nuanced version."
        )

    if understanding.get("requires_comparison"):
        rules.append(
            "Include a Markdown comparison table with one row per "
            "feature (4-7 rows) and one column per item being compared."
        )

    if understanding.get("requires_code"):
        rules.append(
            "Give complete, runnable code in a fenced code block with the "
            "language name (for example ```java or ```python). Then "
            "explain how it works step by step and state its time "
            "complexity if relevant. Default to Python if no language "
            "is named."
        )

    if understanding.get("requires_calculation"):
        rules.append(
            "Show every calculation step on its own line and state the "
            "final result clearly in bold. Double-check the arithmetic."
        )

    if understanding.get("requires_steps"):
        rules.append("Present the procedure as a numbered list.")

    if intent in ("advantages", "disadvantages", "advantages_disadvantages"):
        rules.append(
            "Use bullet lists for advantages and/or disadvantages, each "
            "with a one-line reason."
        )

    return rules


# Passages are trimmed so several fit in the context window next to
# the instructions and the answer.
EVIDENCE_WORDS_PER_PASSAGE = 220


def evidence_block(evidence):

    passages = []

    for index, item in enumerate(evidence, 1):
        words = item["text"].split()
        text = " ".join(words[:EVIDENCE_WORDS_PER_PASSAGE])
        if len(words) > EVIDENCE_WORDS_PER_PASSAGE:
            text += " ..."
        passages.append(f"[{index}] {item['heading']}\n{text}")

    return (
        "Reference passages from Nexora's local knowledge base:\n\n"
        + "\n\n".join(passages)
        + "\n\nBase factual statements on these passages where they apply, "
        "and never contradict them. If they do not cover part of the "
        "question, you may use general knowledge, but be careful and "
        "qualify anything uncertain. Do not mention the passages, their "
        "numbers or the knowledge base in your answer."
    )


def build_answer_messages(question, understanding, preferences, evidence=None):

    level = preferences.get("level", "beginner")
    style = preferences.get("style", "simple")
    interests = preferences.get("interests") or []

    parts = [
        "You are Nexora, a careful tutor. Answer the user's question "
        "accurately and clearly in Markdown.",
        ACCURACY_RULES,
        level_guidance(level, interests),
        STYLE_GUIDANCE.get(style, STYLE_GUIDANCE["simple"]),
    ]


    layout = [
        "Layout:",
        "- Start with a direct answer of 1-2 sentences, with no heading and "
        "no filler such as \"Certainly!\" or \"Great question\".",
        "- Organize the rest with ### headings.",
    ]

    layout.extend(f"- {rule}" for rule in format_guidance(understanding))

    layout.append(
        "- End with \"### Key Takeaways\" containing 3-5 short bullet points."
    )

    if length_applies(understanding):
        low, high = LEVEL_WORDS.get(level, LEVEL_WORDS["beginner"])
        layout.append(f"- Length: {low}-{high} words. This is required.")

    parts.append("\n".join(layout))

    if evidence:
        parts.append(evidence_block(evidence))

    learner_rule = learner_guidance(preferences.get("learner"))
    if learner_rule:
        parts.append(learner_rule)

    # Last, so a small model does not lose it behind the checklists.
    interest_rule = interest_guidance(interests)
    if interest_rule:
        parts.append(interest_rule)

    return [
        {"role": "system", "content": "\n\n".join(parts)},
        {"role": "user", "content": question + interest_reminder(interests)}
    ]


# Calculations and short factual questions are complete when they are
# short; padding them to a word count would only add filler.
SHORT_ANSWER_INTENTS = ("mathematics", "factual", "claim_assessment")


def length_applies(understanding):
    return understanding.get("intent") not in SHORT_ANSWER_INTENTS


# Below these an answer is revised once. Measured with qwen2.5:3b: at
# 60% of each level's target (270 words for advanced) advanced answers
# of 328 and 353 words passed unrevised, shorter than the intermediate
# answer to the same question.
MIN_WORDS = {
    "beginner": 150,
    "intermediate": 250,
    "advanced": 400,
}


def minimum_words(understanding, preferences, floor=0):
    """
    Words below which an answer is revised, or 0 for no check.

    floor: a length the answer must exceed because a lower level of the
    same question is already that long (see app.process_generation);
    never more than the level's own upper target.
    """

    if not length_applies(understanding):
        return 0

    level = preferences.get("level")
    _, high = LEVEL_WORDS.get(level, LEVEL_WORDS["beginner"])
    return max(MIN_WORDS.get(level, MIN_WORDS["beginner"]), min(int(floor or 0), high))


def required_parts(level):
    """The level checklist's items: "(1) a precise explanation; (2) ..." """

    text = LEVEL_GUIDANCE.get(level, LEVEL_GUIDANCE["beginner"])
    return [p.strip(" .") for p in re.findall(r"\(\d\)\s*([^;]+?)(?=;|\.\s*$|$)", text)]


def too_short_message(words, preferences, minimum=0):
    level = preferences.get("level", "beginner")
    low, high = LEVEL_WORDS.get(level, LEVEL_WORDS["beginner"])
    low = max(low, minimum)

    # Small models lengthen an answer more reliably when told what to
    # add than when told how many words to write.
    parts = required_parts(level)
    expand = (" Give each required part more depth: " + "; ".join(parts) + "."
              if parts else "")

    return (
        f"That answer has only {words} words, which is too short for "
        f"{'an' if level[:1] in 'aeiou' else 'a'} {level} learner. Rewrite the complete answer, covering every "
        f"required point for this level, in {low}-{high} words." + expand +
        " Follow all the earlier rules."
    )


TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$\n^\s*\|[\s:|-]+\|\s*$", re.MULTILINE)


def unmet_requirements(text, understanding, preferences, floor=0):
    """
    Requirements the answer was asked to meet but did not. Small models
    often ignore instructions (in the end-to-end evaluation qwen2.5:3b
    left out the comparison table in 2 of 3 comparisons), so these are
    checked deterministically after generation.
    """

    problems = []
    words = len(text.split())

    minimum = minimum_words(understanding, preferences, floor)
    if words < minimum:
        problems.append(too_short_message(words, preferences, minimum))

    if understanding.get("requires_comparison") and not TABLE_ROW.search(text):
        problems.append(
            "The answer has no comparison table. Add a Markdown table with "
            "one row per feature (4-7 rows) and one column per item being "
            "compared."
        )

    if understanding.get("requires_code") and "```" not in text:
        problems.append(
            "The answer has no code. Add complete, runnable code in a fenced "
            "code block with the language name."
        )

    # Measured with qwen2.5:3b (tools/check_personalization.py): a story-based
    # answer opened with the same definition as the simple one, no story.
    if preferences.get("style") == "story-based" and not STORY_SECTION.search(text):
        problems.append(
            "The answer has no story. Start it with the heading \"### A Quick Story\" "
            "and a short scenario of 2-4 sentences that sets up the problem the concept "
            "solves, then keep the explanation."
        )

    framing = framing_problem(text, preferences)
    if framing:
        problems.append(framing)

    return problems


STORY_SECTION = re.compile(r"^#{2,4}\s*(a\s+)?(quick\s+)?story\b", re.IGNORECASE | re.MULTILINE)


# Measured with qwen2.5:3b and a Sports & Fitness interest: "Core Concepts
# of Java" opened with "Accuracy rules have been applied. Here's the answer
# tailored to the context of Sports & Fitness: Java, in the context of
# Sports & Fitness, can be thought of as a tool for analyzing performance
# data": the interest replaced the answer instead of illustrating it.
LEAKED = re.compile(r"accuracy rules|(?:answer|explanation) (?:is |has been )?tailored|"
                    r"tailored to (?:the|your)|personali[sz]|learner'?s (?:profile|interest)",
                    re.IGNORECASE)


def _interest_words(interests):
    words = set()
    for interest in interests or []:
        if interest == GENERAL_INTEREST:
            continue
        words |= {w for w in re.findall(r"[a-z]+", interest.lower()) if len(w) > 3}
    return words


def framing_problem(text, preferences):
    """
    The answer was framed around the learner's interest (in its opening
    or a heading) or talks about its instructions; None if not.
    Personalization may change the examples, never what the answer is.
    """

    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    headings = " ".join(l for l in lines if l.startswith("#")).lower()
    body = " ".join(l for l in lines if not l.startswith("#"))
    opening = " ".join(re.split(r"(?<=[.!?])\s+", body)[:2]).lower()
    interest = _interest_words(preferences.get("interests"))
    framed = sorted(w for w in interest if re.search(rf"\b{w}\b", opening) or re.search(rf"\b{w}\b", headings))
    leaked = LEAKED.search(" ".join([opening, headings]))
    if not (framed or leaked):
        return None
    return ("The answer is framed around the learner's interest or mentions its instructions "
            "instead of answering the question directly. Rewrite the complete answer: start with the "
            "direct answer to the question itself, keep every heading about the topic, use the "
            "learner's interest only for one example or analogy after the explanation, and do not "
            "mention rules, the learner or personalization.")


def revision_message(problems):
    return (
        "Revise the answer. "
        + " ".join(problems)
        + " Keep everything else that was correct and follow all the earlier rules."
        + " Reply with the complete revised answer only: no greeting and no comment about the revision."
    )


# Measured with qwen2.5:3b: a revised answer opened with "Sure, let's
# expand the answer to cover more details and provide a clearer
# explanation for a beginner learner." - talk about the revision, shown
# to the learner and checked as if it were a claim.
PREAMBLE_START = re.compile(
    r"^(sure|certainly|of course|okay|ok|alright|absolutely|great|no problem|here'?s|here is|below is|"
    r"i('ve| have) (revised|expanded|updated|rewritten)|let'?s (expand|revise|improve|rewrite|make))\b",
    re.IGNORECASE)
PREAMBLE_TOPIC = re.compile(r"\b(answer|explanation|version|revis\w*|expand\w*|rewrit\w*|more detail\w*|"
                            r"clearer|easier to understand|below|following)\b", re.IGNORECASE)


def strip_preamble(text):
    """
    The answer without an opening paragraph that only talks about the
    answer itself ("Sure, let's expand the answer... Here's a revised
    version:"). Anything else is returned unchanged.
    """

    text = str(text or "")
    lines = text.lstrip().split("\n")
    first = []
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            break
        first.append(line)
    paragraph = " ".join(first).strip().replace("\u2019", "'")
    if (paragraph and len(paragraph.split()) <= 45 and PREAMBLE_START.search(paragraph)
            and PREAMBLE_TOPIC.search(paragraph)):
        rest = "\n".join(lines[len(first):]).lstrip()
        return rest or text
    return text


def max_tokens_for(preferences):
    return MAX_TOKENS.get(preferences.get("level"), MAX_TOKENS["beginner"])
