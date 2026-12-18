# ============================================================
# NEXORA - CONNECTED-TOPIC EXPANSION FOR QUIZZES
# ============================================================
#
# A focused answer can hold too few distinct facts for a meaningful 5-8
# question quiz. Instead of failing, the quiz is widened with the topic
# most directly connected to it, and ONE combined quiz covers both:
#
#   current answer -> too few assessment targets
#     -> the best connected topic for this learner (below)
#     -> its lesson: the learner's own earlier answer on it, else a short
#        lesson written by the local model and checked by NEXORA's claim
#        verification (contradicted sentences are removed)
#     -> current targets + connected targets -> one blueprint -> 5-8 MCQs
#
# Choosing the connected topic (nothing is hard-coded per subject: it
# comes from the learner's learning path, made by the local model):
#   1. a missing prerequisite of the current topic
#   2. a topic that builds directly on the current one
#   3. a prerequisite already studied but not yet mastered
#   4. the next core topic in the path
#   5. an application or extension (enrichment, advanced)
#   6. any other topic of the path
# Topics already mastered (mastery >= 0.8) are never chosen. When the
# answer is on no path yet, the local model picks the topic itself, told
# the learner's level, known and weak topics, in the same priority.
#
# Bounded: at most MAX_TRIES candidate topics, each costing at most one
# model call (none when the learner already has an answer on it).

import json
import re

import history
import learning
import paths
import quiz as quiz_engine
from llm import LLMUnavailable

MASTERED_AT = 0.8
MAX_TRIES = 2
MIN_USEFUL = 3          # facts a connected lesson needs to be used at all
LESSON_SENTENCES = "10-12"

LESSON_SYSTEM = f"""You write short, accurate lessons for students. Reply with the lesson text only: {LESSON_SENTENCES} plain sentences in one or two paragraphs, no headings, no lists, no questions, no analogies.

Rules:
- Start with what the topic is, then its key parts or steps, then why it matters.
- Include one or two sentences that state exactly how this topic relates to the topic the student just studied.
- Each sentence states one different fact. Only state facts you are sure of.
- Never mention the student, the lesson or what was learned before; state the facts themselves.
- Fit the student's level."""

PICK_SCHEMA = {
    "type": "object",
    "properties": {
        "topic": {"type": "string"},
        "reason": {"type": "string"},
        "lesson": {"type": "string"},
    },
    "required": ["topic", "reason", "lesson"],
}

PICK_SYSTEM = f"""You help a student continue learning. Reply with JSON only: {{"topic": ..., "reason": ..., "lesson": ...}}.

Choose ONE topic most directly connected to what the student just studied, in this order of preference: a prerequisite they are missing; a concept directly connected to it; the natural next step; an application or extension; a broader supporting concept. Never an unrelated or much more advanced topic, and never a topic the student already knows.

- topic: its name, 2-5 words.
- reason: one sentence, at most 30 words, on how it connects to what they just studied and why it helps.
- lesson: {LESSON_SENTENCES} plain sentences teaching the topic: what it is, its key parts or steps, why it matters, and one or two sentences on exactly how it relates to what they just studied. One different fact per sentence; only facts you are sure of; never mention the student or what they learned; no headings, lists, questions or analogies."""


# ------------------------------------------------------------
# CANDIDATES FROM THE LEARNING PATH
# ------------------------------------------------------------

def _mastered(topic):
    return topic.get("mastery") is not None and topic["mastery"] >= MASTERED_AT and not topic.get("weak")


def candidates(view, current_id):
    """[(topic, reason)] of a path view, best first (see the header)."""

    topics = view["topics"]
    by_id = {t["id"]: t for t in topics}
    current = by_id.get(current_id)
    found = []

    def add(topic, reason):
        if topic["id"] != current_id and not _mastered(topic) and all(t["id"] != topic["id"] for t, _ in found):
            found.append((topic, reason))

    name = current["name"] if current else view["subject"]
    if current:
        for pid in current["prerequisites"]:
            t = by_id.get(pid)
            if t and not t["learned"]:
                add(t, f"{name} builds on {t['name']}, which you have not studied yet. Learning it alongside "
                       f"{name} fills that gap.")
        dependents = [t for t in topics if current["id"] in t["prerequisites"] and not t["learned"]]
        for t in sorted(dependents, key=lambda t: paths.KINDS.index(t["kind"])):
            add(t, " ".join(filter(None, [f"{name} connects naturally to {t['name']}.", t["connection"]])))
        for pid in current["prerequisites"]:
            t = by_id.get(pid)
            if t and t["learned"]:
                add(t, f"{name} builds on {t['name']}, which you studied earlier and have not mastered yet.")
    position = next((i for i, t in enumerate(topics) if t["id"] == current_id), -1)
    later = topics[position + 1:] + topics[:max(position, 0)]
    for kinds in (("core",), ("enrichment", "advanced")):
        for t in later:
            if t["kind"] in kinds and not t["learned"]:
                add(t, " ".join(filter(None, [f"{t['name']} is the next step after {name} in {view['subject']}.",
                                              t["connection"]])))
    for t in later:
        add(t, t["connection"] or f"{t['name']} is part of {view['subject']}, like {name}.")
    return found


# ------------------------------------------------------------
# THE CONNECTED LESSON
# ------------------------------------------------------------

def _sentences(text):
    return quiz_engine.lesson_sentences(text)


def verify_lesson(lesson, subject):
    """
    (lesson, summary): the lesson checked by NEXORA's claim verification
    (local knowledge base + NLI). Sentences with a contradicted claim are
    removed; the summary says what was checked.
    """

    import trust
    report = trust.verify_text(lesson, use_knowledge_base=True, subject=subject)
    claims = report.get("claims") or []
    bad = [c["text"] for c in claims if c.get("status") == "CONTRADICTED" and c.get("text")]
    sentences = _sentences(lesson)
    kept, dropped_previous = [], False
    for sentence in sentences:
        # A sentence that refers back ("They are defined with ...") goes with
        # the sentence it refers to: on a real lambda-functions lesson, the
        # removed first sentence left "They are an extension of Python
        # functions", and a quiz key "Classes extend functions" passed as
        # supported by it.
        dropped = (any(quiz_engine._overlap(sentence, b) >= 0.6 for b in bad)
                   or (dropped_previous and REFERS_BACK.match(sentence)))
        if not dropped:
            kept.append(sentence)
        dropped_previous = dropped
    summary = {
        "claims": len(claims),
        "supported": sum(1 for c in claims if c.get("status") in trust.POSITIVE),
        "removed": len(sentences) - len(kept),
        "verdict": report.get("verdict"),
    }
    # Most of what the evidence could decide is false: the model does not
    # know this topic, so none of its lesson is used for questions. One
    # contradiction is not enough, however few claims were decided: its
    # sentences are removed above (a correct lambda-functions lesson was
    # "fabricated" on one debatable contradiction of 2 decided claims).
    if report.get("verdict") == "fabricated" and len(bad) >= REJECT_AT_CONTRADICTED:
        summary["rejected"] = True
        return "", summary
    return " ".join(kept), summary


REJECT_AT_CONTRADICTED = 2

REFERS_BACK = re.compile(r"^(it|its|they|their|them|this|these|those|such|he|she)\b", re.IGNORECASE)


# sentences about the learner or the course, not about the topic: nothing
# to ask about ("...a natural next step for students who have learned...")
ABOUT_LEARNING = re.compile(r"\b(students?|learners?|you (have )?(just )?(learned|studied)|just studied|"
                            r"next step|this lesson|previous topic)\b", re.IGNORECASE)


def _clean_lesson(text):
    text = re.sub(r"^\s*#+.*$", "", str(text or ""), flags=re.MULTILINE)      # headings, if any
    text = re.sub(r"^\s*[-*]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"\s+", " ", text).strip()
    return " ".join(s for s in _sentences(text) if not ABOUT_LEARNING.search(s))


def _write_lesson(llm, name, current, subject, level):
    result = llm.chat([
        {"role": "system", "content": LESSON_SYSTEM},
        {"role": "user", "content": f"TOPIC: {name}\nPART OF: {subject}\nTHE STUDENT JUST STUDIED: {current}\n"
                                    f"STUDENT LEVEL: {level or 'intermediate'}\nWrite the lesson."},
    ], temperature=0.2, max_tokens=520)
    return _clean_lesson(result.text)


def _earlier_answer(view, topic, level):
    """The learner's own answer on a path topic, if they studied it."""

    if not topic.get("interaction_id"):
        return ""
    interaction = history.get(topic["interaction_id"])
    if not interaction:
        return ""
    for lvl in [level] + [x for x in ("beginner", "intermediate", "advanced") if x != level]:
        text = quiz_engine.lesson_of(interaction, lvl)
        if text:
            return text
    return ""


# ------------------------------------------------------------
# THE CONNECTOR GIVEN TO quiz.create
# ------------------------------------------------------------

def make_connector(interaction, level, student_id, llm, verify="default"):
    """
    A function connect(need) -> the connected topic for this answer, or
    None: {"name", "reason", "lesson", "source", "verification",
    "path_id", "topic_id", "current": {"name", "topic_id"}}, whose lesson
    gives at least `need` distinct facts to ask about.
    """

    if verify == "default":
        verify = verify_lesson
    question = str(interaction.get("topic") or "")
    understanding = interaction.get("understanding") or {}
    subject = understanding.get("subject") or question

    def located():
        iid = interaction.get("interaction_id")
        if iid:
            with paths.store.connect() as db:
                row = db.execute("SELECT path_id, topic_id FROM path_progress WHERE interaction_id = ?",
                                 (iid,)).fetchone()
            if row:
                return paths.get_path(row["path_id"]), row["topic_id"]
        path, topic_id, _ = paths.find_topic(student_id, f"{subject} {question}")
        return path, topic_id

    def on_path(path, current_id, need, exclude):
        view = paths.view(path, student_id, current_id)
        current = next((t for t in view["topics"] if t["id"] == current_id), None)
        current_name = current["name"] if current else subject
        tries = 0
        for topic, reason in candidates(view, current_id):
            if topic["name"] in exclude:
                continue
            lesson = _earlier_answer(view, topic, level)
            source, checked = "your earlier answer", None
            if not lesson:
                if tries >= MAX_TRIES:
                    break
                tries += 1
                try:
                    lesson = _write_lesson(llm, topic["name"], current_name, view["subject"], level)
                except LLMUnavailable:
                    return None
                source = "written by the local model and checked by NEXORA's verification"
                if verify:
                    lesson, checked = verify(lesson, topic["name"])
            found = {"name": topic["name"], "reason": reason, "lesson": lesson, "source": source,
                     "verification": checked, "path_id": view["path_id"], "topic_id": topic["id"],
                     "subject": view["subject"], "current": {"name": current_name, "topic_id": current_id}}
            # the best connected topic is kept even when its lesson is thinner
            # than asked: the quiz then adds the next connected topic as well
            if len(quiz_engine.knowledge_targets(lesson)) >= min(need, MIN_USEFUL):
                return found
        return None

    def off_path(need, exclude):
        # the learner's topics in this subject only: other subjects would
        # only distract the model
        own = learning.words_of(f"{subject} {question}")
        known, weak = [[t for t in names if set(learning.words_of(t)) & set(own)]
                       for names in paths._learner_topics(student_id)]
        lines = [f"THE STUDENT JUST STUDIED: {subject} (their question: {question})",
                 f"STUDENT LEVEL: {level or 'intermediate'}"]
        avoid = list(known[:20]) + list(exclude)
        if avoid:
            lines.append("ALREADY KNOWN OR TAKEN (do not choose): " + "; ".join(avoid))
        if weak:
            lines.append("WEAK TOPICS: " + "; ".join(weak[:10]))
        try:
            result = llm.chat([{"role": "system", "content": PICK_SYSTEM},
                               {"role": "user", "content": "\n".join(lines)}],
                              temperature=0.2, max_tokens=700, json_schema=PICK_SCHEMA)
            data = json.loads(result.text)
        except (LLMUnavailable, ValueError):
            return None
        name = learning.clean_name(str(data.get("topic") or "")[:60])
        lesson = _clean_lesson(data.get("lesson"))
        if not name or learning.topic_key(name) == learning.topic_key(subject):
            return None
        checked = None
        if verify:
            lesson, checked = verify(lesson, name)
        if len(quiz_engine.knowledge_targets(lesson)) < min(need, MIN_USEFUL):
            return None
        return {"name": name, "reason": str(data.get("reason") or "")[:300], "lesson": lesson,
                "source": "written by the local model and checked by NEXORA's verification",
                "verification": checked, "path_id": None, "topic_id": None, "subject": subject,
                "current": {"name": subject, "topic_id": None}}

    def connect(need, exclude=()):
        path, current_id = located()
        if path is not None:
            found = on_path(path, current_id, need, set(exclude))
            if found:
                return found
        return off_path(need, set(exclude))

    return connect
