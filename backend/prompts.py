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


ACCURACY_RULES = """Accuracy rules (these override everything else):
- If the user's message contains a false, misleading or exaggerated premise, say so in the first sentence and correct it before anything else.
- Use absolute words such as "always", "never", "guaranteed" or "100%" only when the statement is strictly true. Prefer precise, qualified statements.
- Do not invent statistics, dates, names, quotes, studies, citations or URLs. Do not cite sources.
- If something is uncertain, debated or depends on context, say so plainly.
- Stories, analogies and interest-based examples are illustrations: they must not add facts that the explanation does not support."""


LEVEL_GUIDANCE = {
    "beginner": (
        "Audience: a beginner. Use simple, everyday vocabulary and define "
        "every technical term the first time it appears. Include one "
        "everyday analogy and one concrete example. Avoid formulas and "
        "jargon unless the question needs them. Length: about 250-400 words."
    ),
    "intermediate": (
        "Audience: an intermediate learner who knows the basics of the "
        "field. Use correct technical terminology with short definitions, "
        "explain how it works, give a realistic example, and mention one "
        "or two common mistakes. Length: about 350-550 words."
    ),
    "advanced": (
        "Audience: an advanced learner. Be technically precise: cover the "
        "underlying mechanism, edge cases, trade-offs, limitations and, "
        "where relevant, complexity or performance characteristics. Skip "
        "basic definitions. Length: about 450-700 words."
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
        "Style: simple. Explain directly in short paragraphs with no "
        "story or extra framing."
    ),
}

# Output token budget per level: the word targets above plus room
# for code, tables and Markdown syntax.
MAX_TOKENS = {
    "beginner": 700,
    "intermediate": 900,
    "advanced": 1200,
}


def format_guidance(understanding):

    intent = understanding.get("intent")
    rules = []

    if intent == "claim_assessment":
        rules.append(
            "The user wrote a statement, not a question. Assess whether "
            "it is accurate. Begin with a clear verdict (accurate, "
            "partly accurate, or inaccurate), then explain why with "
            "the correct, nuanced version."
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
        LEVEL_GUIDANCE.get(level, LEVEL_GUIDANCE["beginner"]),
        STYLE_GUIDANCE.get(style, STYLE_GUIDANCE["simple"]),
    ]

    if interests:
        parts.append(
            "The learner is interested in: " + ", ".join(interests) + ". "
            "Where it fits naturally, draw an analogy or example from one "
            "of these interests. Do not force it, and do not change any "
            "facts to fit it."
        )

    layout = [
        "Layout:",
        "- Start with a direct answer of 1-2 sentences, with no heading.",
        "- Organize the rest with ### headings.",
    ]

    layout.extend(f"- {rule}" for rule in format_guidance(understanding))

    layout.append(
        "- End with \"### Key Takeaways\" containing 3-5 short bullet points."
    )

    parts.append("\n".join(layout))

    if evidence:
        parts.append(evidence_block(evidence))

    return [
        {"role": "system", "content": "\n\n".join(parts)},
        {"role": "user", "content": question}
    ]


def max_tokens_for(preferences):
    return MAX_TOKENS.get(preferences.get("level"), MAX_TOKENS["beginner"])
