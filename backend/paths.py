# ============================================================
# NEXORA - DYNAMIC LEARNING PATHS
# ============================================================
#
# Every question becomes part of a learning journey:
#
#   question -> subject and topic -> the learner's learning path for that
#   subject (made by the local model once, then reused) -> the topic is
#   marked learned -> progress, milestones and the next recommended topic
#
# A path is a small knowledge graph for one subject (8-12 topics): each
# topic has prerequisites (earlier topics it builds on), a kind (core,
# enrichment, advanced) and a "connection": the model's one-sentence
# reason it follows from its prerequisites. Nothing is hard-coded per
# subject: the same code builds Java, photosynthesis or OSPF paths.
#
# The model is asked once per subject and learner; the path is stored in
# the learner store (learning_paths) and later questions on the subject
# are mapped onto it by their words (no model call). The model sees the
# learner's level, the topics they already learned and their weak topics,
# so two learners can get different paths for the same question.
#
# Recommendation (deterministic, from the path and the learner's data),
# in this priority:
#   1. a missing prerequisite of the topic being studied
#   2. a weak topic (assessed, mastery below 0.6)
#   3. a topic that builds directly on the one just studied, ready to start
#   4. the next core topic whose prerequisites are learned
#   5. an enrichment topic, then 6. an advanced one
# Each comes with the reason: what the learner knows (learned topics,
# scores), what is needed, and the model's connection sentence.
#
# Progress = learned topics / path topics. Milestones unlock assessments:
#   20% Topic Check, 50% Module Assessment, 75% Challenge, 100% Final.

import json
import math
import re
import uuid

import learner_store as store
import learning
import mastery as mastery_model
from llm import LLMUnavailable

MIN_TOPICS = 6
MAX_TOPICS = 12
MATCH_AT = 0.5          # share of a topic name's words a question must contain
SAME_SUBJECT_AT = 0.6   # share of a question's words that must be words of the path
WEAK_BELOW = 0.6

MILESTONES = [
    (0.2, "topic_check", "Topic Check", "Foundation progress"),
    (0.5, "module", "Module Assessment", "Core concepts progress"),
    (0.75, "challenge", "Challenge Assessment", "Strong progress"),
    (1.0, "final", "Final Assessment", "Learning path complete"),
]
ASSESSMENT_MIN_TOPICS = 2

KINDS = ("core", "enrichment", "advanced")


# ------------------------------------------------------------
# MAKING A PATH (local model)
# ------------------------------------------------------------

PATH_SCHEMA = {
    "type": "object",
    "properties": {
        "subject": {"type": "string"},
        "asked_topic": {"type": "string"},
        "topics": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "name": {"type": "string"},
                "summary": {"type": "string"},
                "prerequisites": {"type": "array", "items": {"type": "string"}},
                "kind": {"type": "string", "enum": list(KINDS)},
                "connection": {"type": "string"},
            },
            "required": ["id", "name", "summary", "prerequisites", "kind", "connection"],
        }},
    },
    "required": ["subject", "asked_topic", "topics"],
}

PATH_SYSTEM = """You design learning paths for students. Reply with JSON only.

A learning path is a whole MODULE: the broader subject a question belongs to, as 8-12 topics in the order a student should learn them, from foundations to advanced. A narrow question still gets the whole module, with the asked topic placed where it belongs (for example a question about one reaction belongs in a chemistry module that starts before it and continues after it).

Example of the format (a different subject):
{"subject": "Chemical Reactions", "asked_topic": "balancing-equations", "topics": [
 {"id": "atoms-molecules", "name": "Atoms and Molecules", "summary": "What matter is made of.", "prerequisites": [], "kind": "core", "connection": "Every reaction rearranges atoms, so this comes first."},
 {"id": "chemical-equations", "name": "Chemical Equations", "summary": "Writing reactions with formulas.", "prerequisites": ["atoms-molecules"], "kind": "core", "connection": "Equations describe how the molecules from the previous topic react."},
 {"id": "balancing-equations", "name": "Balancing Equations", "summary": "Conserving atoms in equations.", "prerequisites": ["chemical-equations"], "kind": "core", "connection": "Balancing applies conservation of atoms to the equations just learned."}, ...]}

Rules:
- 8-12 topics. id: short lowercase words joined by hyphens. name: 2-5 words. summary: at most 12 words.
- prerequisites: ids of EARLIER topics it directly builds on (empty for the first topics).
- kind: core (needed by everyone), enrichment (useful and related) or advanced (for strong learners).
- connection: at most 25 words, why this topic follows from its prerequisites (how it builds on them).
- subject: the module's name, 2-4 words. asked_topic: the id of the topic the question is about.
- The path must contain a topic named after the concept the question asks about (a question on photosynthesis in a Plant Biology module has a topic "Photosynthesis"; a question on recursion in a Java module has a topic "Recursion"), and asked_topic is that topic. For a request to learn a whole subject ("Teach me Python"), asked_topic is the first topic.
- Fit the learner: if they already learned some topics, keep those few as the first topics and spend most of the path on what builds on them (more advanced topics, tools, applications). Do not repeat a topic under a new name."""


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:40] or "topic"


def _clean(text, limit):
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def validate_path(data, question=""):
    """
    A clean path from the model's JSON, or (None, why): unique ids, names
    not repeated, prerequisites only to earlier topics, 6-12 topics.
    """

    if not isinstance(data, dict) or not isinstance(data.get("topics"), list):
        return None, "no topics"
    topics, ids, keys = [], {}, set()
    for raw in data["topics"]:
        if not isinstance(raw, dict):
            continue
        name = learning.clean_name(_clean(raw.get("name"), 60))
        key = learning.topic_key(name)
        if not name or not key or key in keys:
            continue
        tid = _slug(raw.get("id") or name)
        while tid in ids:
            tid += "-2"
        ids[_slug(raw.get("id") or name)] = tid
        ids[tid] = tid
        keys.add(key)
        topics.append({"id": tid, "name": name, "summary": _clean(raw.get("summary"), 200),
                       "kind": raw.get("kind") if raw.get("kind") in KINDS else "core",
                       "connection": _clean(raw.get("connection"), 260),
                       "raw_prerequisites": raw.get("prerequisites") or []})
        if len(topics) == MAX_TOPICS:
            break
    if len(topics) < MIN_TOPICS:
        return None, f"only {len(topics)} usable topics"
    seen = set()
    for topic in topics:
        prereqs = []
        for p in topic.pop("raw_prerequisites"):
            pid = ids.get(_slug(p))
            if pid in seen and pid not in prereqs:
                prereqs.append(pid)
        topic["prerequisites"] = prereqs
        seen.add(topic["id"])
    subject = learning.clean_name(_clean(data.get("subject"), 50)) or topics[0]["name"]
    return {"subject": subject, "topics": topics,
            "asked_topic": _asked_topic(topics, ids.get(_slug(data.get("asked_topic") or "")),
                                        question, subject)}, None


# words of a request, not of its topic ("Teach me Python", "Tell me about X")
REQUEST_WORDS = set(learning.words_of("teach me tell show learn learning understand help please "
                                      "work works working overview"))


def named_topic(topics, text):
    """
    The topic a text names in full (every word of the topic's name is in
    it: "Recursion Basics" for "Explain Java recursion"), the most specific
    one first; or None.
    """

    asked = _words(text) - REQUEST_WORDS
    full = [t for t in topics if _words(t["name"]) and _words(t["name"]) <= asked]
    return max(full, key=lambda t: len(_words(t["name"])))["id"] if full else None


def _asked_topic(topics, model_choice, question, subject):
    """
    The path topic a question is about:
      1. a topic the question names in full
      2. a question that names only the module ("Teach me Python.",
         "Explain photosynthesis." on a Photosynthesis path): the first topic
      3. the model's choice, when the question names part of it
      4. the best partial word match, else the first topic
    """

    named = named_topic(topics, question)
    if named:
        return named
    specific = _words(question) - _words(subject) - REQUEST_WORDS
    if not specific:
        return topics[0]["id"]
    by_id = {t["id"]: t for t in topics}
    if model_choice in by_id and _words(by_id[model_choice]["name"]) & specific:
        return model_choice
    best, score = best_topic(topics, " ".join(sorted(specific)))
    return best if score >= MATCH_AT else topics[0]["id"]


def generate_path(question, subject, level, known=(), weak=(), goals=(), llm=None):
    """A validated path from the local model. Raises LLMUnavailable."""

    lines = [f"QUESTION: {question}", f"TOPIC: {subject}", f"LEARNER LEVEL: {level or 'beginner'}"]
    if known:
        lines.append("ALREADY LEARNED: " + "; ".join(list(known)[:20]))
    if weak:
        lines.append("WEAK TOPICS (needs revision): " + "; ".join(list(weak)[:10]))
    if goals:
        lines.append("LEARNING GOAL: " + "; ".join(goals))
    lines.append("Design the learning path for the subject of this question.")
    messages = [{"role": "system", "content": PATH_SYSTEM}, {"role": "user", "content": "\n".join(lines)}]
    why = "no reply"
    # one more attempt at most, when the first path is too small or unreadable
    for _attempt in range(2):
        result = llm.chat(messages, temperature=0.2, max_tokens=1800, json_schema=PATH_SCHEMA)
        data = _read(result.text)
        path, why = validate_path(data, f"{question} {subject}")
        if path is not None:
            return path
        messages = messages + [
            {"role": "assistant", "content": result.text[:3000]},
            {"role": "user", "content": f"That path was not usable ({why}). Give the whole module the "
                                        "question belongs to: 8-12 topics, short fields, valid JSON."}]
    raise LLMUnavailable(f"The model's learning path was not usable ({why}).")


def _read(text):
    """The model's JSON; from a reply cut off at the token limit, its complete topics."""

    try:
        return json.loads(text)
    except ValueError:
        pass
    from quiz import _complete_objects
    objects = _complete_objects(str(text or ""))
    topics = [o for o in objects if isinstance(o, dict) and "name" in o and "id" in o]
    subject = re.search(r'"subject"\s*:\s*"([^"]*)"', str(text or ""))
    asked = re.search(r'"asked_topic"\s*:\s*"([^"]*)"', str(text or ""))
    return {"topics": topics, "subject": subject.group(1) if subject else "",
            "asked_topic": asked.group(1) if asked else ""}


# ------------------------------------------------------------
# STORAGE
# ------------------------------------------------------------

def save_path(student_id, path, question, level, method="model"):
    path_id = uuid.uuid4().hex[:16]
    now = store.now()
    with store.connect() as db:
        db.execute("INSERT INTO learning_paths (path_id, student_id, subject, topics, origin_question, level, "
                   "method, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (path_id, student_id, path["subject"], json.dumps(path["topics"]), question, level,
                    method, now, now))
    return path_id


def get_path(path_id):
    with store.connect() as db:
        row = db.execute("SELECT * FROM learning_paths WHERE path_id = ?", (path_id,)).fetchone()
    if row is None:
        return None
    path = dict(row)
    path["topics"] = json.loads(path["topics"])
    return path


def owned_path(path_id, student_id):
    """The path when it belongs to that learner, else None (another learner's path is not found)."""

    path = get_path(path_id) if path_id else None
    return path if path and path["student_id"] == student_id else None


def student_paths(student_id):
    with store.connect() as db:
        rows = db.execute("SELECT path_id FROM learning_paths WHERE student_id = ? ORDER BY updated_at DESC",
                          (student_id,)).fetchall()
    return [get_path(r[0]) for r in rows]


def progress_rows(path_id):
    with store.connect() as db:
        return {r["topic_id"]: dict(r) for r in db.execute(
            "SELECT * FROM path_progress WHERE path_id = ?", (path_id,))}


def mark_learned(path_id, topic_id, interaction_id=None, level=None):
    """A topic of the path was studied (an answer on it was given). Once per topic."""

    with store.connect() as db:
        db.execute("INSERT OR IGNORE INTO path_progress (path_id, topic_id, interaction_id, level, learned_at) "
                   "VALUES (?, ?, ?, ?, ?)", (path_id, topic_id, interaction_id, level, store.now()))
        db.execute("UPDATE learning_paths SET updated_at = ? WHERE path_id = ?", (store.now(), path_id))


def save_lesson(path_id, topic_id, lesson, source=None):
    """The lesson a learner read on a topic outside an answer (a combined quiz's connected topic)."""

    if not lesson:
        return
    with store.connect() as db:
        db.execute("INSERT OR REPLACE INTO path_lessons (path_id, topic_id, lesson, source, created_at) "
                   "VALUES (?, ?, ?, ?, ?)", (path_id, topic_id, lesson, source, store.now()))


def get_lesson(path_id, topic_id):
    with store.connect() as db:
        row = db.execute("SELECT lesson FROM path_lessons WHERE path_id = ? AND topic_id = ?",
                         (path_id, topic_id)).fetchone()
    return row["lesson"] if row else ""


def topic_store_id(path_id, topic_id):
    """The learner-store topic id of a path topic (its assessments and mastery)."""
    return f"path:{path_id}:{topic_id}"


# ------------------------------------------------------------
# MAPPING A QUESTION TO A PATH TOPIC
# ------------------------------------------------------------

def _words(text):
    return set(learning.words_of(text))


def topic_match(topic, text):
    """How well a text matches a topic: share of the topic name's words in it."""

    name = _words(topic["name"])
    if not name:
        return 0.0
    asked = _words(text)
    share = len(name & asked) / len(name)
    # a little credit for the summary, to break ties between similar names
    summary = _words(topic.get("summary", ""))
    bonus = 0.1 * len(summary & asked) / len(summary) if summary else 0.0
    return round(share + bonus, 3)


def best_topic(topics, text):
    scored = sorted(((topic_match(t, text), t["id"]) for t in topics), reverse=True)
    if not scored:
        return None, 0.0
    return scored[0][1], scored[0][0]


def find_topic(student_id, text):
    """(path, topic_id, score) of the learner's path topic a text is about, or (None, None, 0)."""

    asked = _words(text) - REQUEST_WORDS
    best = (None, None, 0.0)
    for path in student_paths(student_id):
        # the text must belong to this subject: most of its words are words
        # of the path ("Python functions" is not on a Java path, although
        # both have functions)
        vocabulary = _words(path["subject"]) | set().union(*(_words(t["name"]) for t in path["topics"]))
        if not asked or len(asked & vocabulary) < SAME_SUBJECT_AT * len(asked):
            continue
        named = named_topic(path["topics"], text)
        if named:
            tid, score = named, 1.0
        elif not asked - _words(path["subject"]):
            tid, score = path["topics"][0]["id"], 1.0       # the subject itself
        else:
            tid, score = best_topic(path["topics"], text)
        if score > best[2]:
            best = (path, tid, score)
    return best if best[2] >= MATCH_AT else (None, None, best[2])


# ------------------------------------------------------------
# THE LEARNER'S VIEW OF A PATH
# ------------------------------------------------------------

def _mastery(path, student_id, level):
    prior = mastery_model.prior_for(level)
    by_topic = {}
    for row in store.assessments(student_id):
        if row["topic_id"].startswith(f"path:{path['path_id']}:"):
            by_topic.setdefault(row["topic_id"].split(":", 2)[2], []).append(row["score"] / row["max_score"])
    result = {}
    for topic in path["topics"]:
        scores = by_topic.get(topic["id"], [])
        value, evidence = mastery_model.topic_mastery(scores, prior) if scores else (None, 0)
        result[topic["id"]] = {"mastery": value, "evidence": evidence,
                               "last_score": round(scores[-1], 3) if scores else None}
    return result


def view(path, student_id, current_topic=None):
    """Topics with status and mastery, progress, milestones and the recommendation."""

    student = store.get_student(student_id) or {}
    level = student.get("level")
    learned = progress_rows(path["path_id"])
    scores = _mastery(path, student_id, level)
    names = {t["id"]: t["name"] for t in path["topics"]}
    if current_topic is None and learned:
        current_topic = max(learned.values(), key=lambda r: r["learned_at"])["topic_id"]

    topics = []
    for topic in path["topics"]:
        info = scores[topic["id"]]
        weak = info["evidence"] and info["mastery"] < WEAK_BELOW
        status = ("current" if topic["id"] == current_topic and topic["id"] in learned
                  else "learned" if topic["id"] in learned else "remaining")
        topics.append({**topic, "status": status, "learned": topic["id"] in learned,
                       "weak": bool(weak), "mastery": info["mastery"], "evidence": info["evidence"],
                       "last_score": info["last_score"],
                       "interaction_id": (learned.get(topic["id"]) or {}).get("interaction_id"),
                       "prerequisite_names": [names[p] for p in topic["prerequisites"] if p in names]})

    done = sum(1 for t in topics if t["learned"])
    share = done / len(topics)
    milestones = []
    for threshold, key, label, title in MILESTONES:
        required = max(ASSESSMENT_MIN_TOPICS, math.ceil(threshold * len(topics) - 1e-9))
        unlocked = done >= required
        milestones.append({"key": key, "label": label, "title": title, "threshold": threshold,
                           "unlocked": unlocked, "topics_required": required,
                           "topics_needed": max(0, required - done),
                           "last_attempt": _last_attempt(path["path_id"], key) if unlocked else None})
    next_milestone = next((m for m in milestones if not m["unlocked"]), None)
    return {
        "path_id": path["path_id"], "subject": path["subject"], "level": path.get("level"),
        "topics": topics,
        "progress": {"learned": done, "total": len(topics), "percent": round(100 * share)},
        "current_topic": current_topic,
        "milestones": milestones,
        "next_milestone": next_milestone,
        "recommendation": recommend(topics, current_topic, path["subject"]),
        "complete": done == len(topics),
    }


def _last_attempt(path_id, kind):
    """The newest assessment of a milestone: {quiz_id, submitted, correct, total, accuracy}, or None."""

    for quiz_id in learning.recent_quizzes_for_path(path_id, kind, 1):
        _, result = learning.get_quiz(quiz_id)
        if result is None:
            return {"quiz_id": quiz_id, "submitted": False}
        return {"quiz_id": quiz_id, "submitted": True, "correct": result.get("correct"),
                "total": result.get("total"), "accuracy": result.get("accuracy")}
    return None


def recommend(topics, current_topic=None, subject=""):
    """The next step on a path, with its reason (see the header for the order)."""

    by_id = {t["id"]: t for t in topics}
    learned = {t["id"] for t in topics if t["learned"]}
    current = by_id.get(current_topic)

    def ready(t):
        return all(p in learned for p in t["prerequisites"])

    def known_text(t):
        done = [by_id[p]["name"] for p in t["prerequisites"] if p in learned]
        return f"You've learned {', '.join(done)}." if done else ""

    def item(topic, action, reason):
        return {"topic_id": topic["id"], "topic": topic["name"], "action": action, "reason": reason,
                "summary": topic["summary"], "kind": topic["kind"]}

    # 1. a missing prerequisite of what is being studied
    if current:
        missing = [by_id[p] for p in current["prerequisites"] if p not in learned and p in by_id]
        if missing:
            first = missing[0]
            return item(first, "prerequisite",
                        f"{current['name']} builds on {first['name']}, which you have not studied yet. "
                        f"Learning it first will make {current['name']} easier to understand.")

    # 2. a weak topic
    weak = sorted((t for t in topics if t["weak"]), key=lambda t: t["mastery"])
    if weak:
        t = weak[0]
        dependents = [d["name"] for d in topics if t["id"] in d["prerequisites"] and not d["learned"]]
        nxt = f" before moving on to {dependents[0]}" if dependents else ""
        return item(t, "review",
                    f"You scored {round(t['last_score'] * 100)}% on {t['name']} questions "
                    f"(mastery {t['mastery']:.2f}). Strengthening it will help{nxt}.")

    candidates = [t for t in topics if not t["learned"] and ready(t)]
    # 3. builds directly on the topic just studied
    if current:
        direct = [t for t in candidates if current["id"] in t["prerequisites"]]
        core_first = sorted(direct, key=lambda t: KINDS.index(t["kind"]))
        if core_first:
            t = core_first[0]
            return item(t, "next", " ".join(filter(None, [
                f"You've learned {current['name']}.", t["connection"] or
                f"{t['name']} builds directly on it."])))
    # 4-6. next core, then enrichment, then advanced topic that is ready
    for kind, action in (("core", "next"), ("enrichment", "enrich"), ("advanced", "advance")):
        options = [t for t in candidates if t["kind"] == kind]
        if options:
            t = options[0]
            return item(t, action, " ".join(filter(None, [known_text(t), t["connection"] or
                                                          f"{t['name']} is the next step in {subject}."])))
    # something not ready yet: its first missing prerequisite
    remaining = [t for t in topics if not t["learned"]]
    if remaining:
        t = remaining[0]
        return item(t, "next", t["connection"] or f"{t['name']} is the next step in {subject}.")
    return {"topic_id": None, "topic": None, "action": "complete", "summary": "",
            "kind": None, "reason": f"You've completed the {subject} learning path. "
                                    "The Final Assessment is unlocked."}


# ------------------------------------------------------------
# A QUESTION JOINS ITS PATH
# ------------------------------------------------------------

class PathUnavailable(RuntimeError):
    pass


def path_for_interaction(interaction, student_id, llm, explicit=None):
    """
    The learning path of an answered question: an existing path topic it
    matches, else a new path from the local model. The topic is marked
    learned. Returns the path view. Raises PathUnavailable.
    """

    understanding = interaction.get("understanding") or {}
    question = str(interaction.get("topic") or "")
    subject = understanding.get("subject") or question
    level = (interaction.get("preferences") or {}).get("level")
    iid = interaction.get("interaction_id")

    path = None
    if explicit and explicit.get("path_id"):
        path = owned_path(explicit["path_id"], student_id)
        topic_id = explicit.get("topic_id") if path and any(
            t["id"] == explicit.get("topic_id") for t in path["topics"]) else None
        if path and topic_id is None:
            topic_id, _ = best_topic(path["topics"], f"{subject} {question}")
    if path is None:
        path, topic_id, _ = find_topic(student_id, f"{subject} {question}")
    if path is None:
        if llm is None or not llm.is_available():
            raise PathUnavailable("The local model is needed to map a new subject into a learning path.")
        known, weak = _learner_topics(student_id)
        student = store.get_student(student_id) or {}
        try:
            made = generate_path(question, subject, level, known, weak, student.get("goals") or [], llm)
        except LLMUnavailable as error:
            raise PathUnavailable(f"The learning path could not be made: {error}") from error
        path_id = save_path(student_id, made, question, level)
        path, topic_id = get_path(path_id), made["asked_topic"]

    if topic_id:
        mark_learned(path["path_id"], topic_id, iid, level)
    return view(get_path(path["path_id"]), student_id, topic_id)


def _learner_topics(student_id):
    known, weak = [], []
    for path in student_paths(student_id):
        v = view(path, student_id)
        known += [t["name"] for t in v["topics"] if t["learned"]]
        weak += [t["name"] for t in v["topics"] if t["weak"]]
    return known, weak


def overview(student_id):
    """Every path of a learner, newest first."""
    return [view(p, student_id) for p in student_paths(student_id)]


def record_assessment(path_id, student_id, per_topic, ref):
    """Scores per path topic from an assessment: {topic_id: (correct, total)}."""

    for topic_id, (correct, total) in per_topic.items():
        if total:
            store.add_assessment(student_id, topic_store_id(path_id, topic_id), correct, total,
                                 kind="assessment", source="app", ref=f"{ref}:{topic_id}")
