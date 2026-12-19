# ============================================================
# NEXORA - LEARNER PROFILE, KNOWLEDGE MAP, RECOMMENDATIONS
# ============================================================
#
# One source of truth: two kinds of recorded events, nothing else.
#
#   study_events   one row per answered question (written when the
#                  interaction is first saved; see app.save_interaction)
#   quiz_attempts  one row per submitted quiz (quiz.py grades it; the
#                  quiz id is the primary key, so a quiz counts once)
#
# plus the quizzes themselves (questions, answer key, the topics the
# model suggested to learn next). The profile, the knowledge map, every
# topic state and every recommendation are derived from these rows on
# each read; none of them is stored, so they cannot disagree.
#
# Storage: new tables in the existing history database
# (config.HISTORY_PATH). Clearing the history does not clear learning
# progress; reset() does.
#
# Topic states (rules, so the page can explain them):
#
#   NOT_STARTED     only suggested as a next topic, never studied
#   LEARNING        studied (questions asked), no quiz taken yet
#   STRONG          >= 80% correct in the last RECENT_ATTEMPTS quizzes
#   DEVELOPING      50-79%
#   NEEDS_PRACTICE  below 50%
#
# Recent quizzes only: a topic that was weak and has been practised
# since is judged on the new results.

import json
import os
import re
import sqlite3
import threading
import uuid
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone

import config
import identity

_lock = threading.Lock()

LEVELS = ("beginner", "intermediate", "advanced")

# What the page calls each level (the first one is "Simple" there).
LEVEL_TEXT = {"beginner": "simple", "intermediate": "intermediate", "advanced": "advanced"}

STATES = ("NOT_STARTED", "LEARNING", "DEVELOPING", "STRONG", "NEEDS_PRACTICE")

STRONG_AT = 0.8
DEVELOPING_AT = 0.5
RECENT_ATTEMPTS = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS study_events (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    interaction_id TEXT UNIQUE,
    topic_key TEXT NOT NULL,
    topic TEXT NOT NULL,
    domain TEXT,
    area TEXT,
    level TEXT,
    style TEXT,
    question TEXT
);
CREATE INDEX IF NOT EXISTS study_topic ON study_events (topic_key);

CREATE TABLE IF NOT EXISTS quizzes (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    interaction_id TEXT,
    level TEXT,
    topic_key TEXT NOT NULL,
    topic TEXT NOT NULL,
    domain TEXT,
    area TEXT,
    quiz TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS quizzes_interaction ON quizzes (interaction_id, level);

CREATE TABLE IF NOT EXISTS quiz_attempts (
    quiz_id TEXT PRIMARY KEY REFERENCES quizzes (id),
    submitted_at TEXT NOT NULL,
    topic_key TEXT NOT NULL,
    level TEXT,
    correct INTEGER NOT NULL,
    total INTEGER NOT NULL,
    result TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS attempts_topic ON quiz_attempts (topic_key, submitted_at);
"""


@contextmanager
def _connect():
    path = config.HISTORY_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript(SCHEMA)
        identity.ensure_owner_column(connection, path, ("study_events", "quizzes", "quiz_attempts"))
        yield connection
        connection.commit()
    finally:
        connection.close()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _loads(text, fallback):
    """Stored JSON; a damaged row reads as the fallback instead of failing."""

    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return fallback
    expected = dict if fallback is None else type(fallback)
    return value if isinstance(value, expected) else fallback


# ------------------------------------------------------------
# TOPIC NAMES
# ------------------------------------------------------------
# "Java inheritance", "inheritance in Java" and "Inheritance (Java)"
# are one topic: the key is the sorted set of significant words.

STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "for", "and", "or", "to", "with", "about",
    "what", "is", "are", "how", "why", "does", "do", "explain", "describe", "define",
    "definition", "meaning", "concept", "concepts", "basics", "basic", "introduction",
    "overview", "using", "use", "its", "it", "between", "vs", "versus",
}


def _stem(word):
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def words_of(text):
    return [_stem(w) for w in re.findall(r"[a-z0-9+#]+", str(text or "").lower())
            if w not in STOPWORDS]


def topic_key(name):
    """The identity of a topic or concept name ("" when it has no content words)."""

    return " ".join(sorted(set(words_of(name))))


def clean_name(name, limit=80):
    name = re.sub(r"\s+", " ", str(name or "")).strip(" .?!:;,-")
    return name[:1].upper() + name[1:limit] if name else ""


def topic_of(body):
    """
    (key, name, domain, area) of a saved interaction, from the question
    understanding (model classification, or the rule-based subject).
    """

    understanding = body.get("understanding") or {}
    name = clean_name(understanding.get("subject")) or clean_name(body.get("topic"))
    domain = clean_name(understanding.get("domain"), 60)
    if not domain or domain == "Unclassified":
        domain = "Other topics"
    area = clean_name(understanding.get("subdomain"), 60)
    return topic_key(name), name, domain, area


# ------------------------------------------------------------
# RECORDING
# ------------------------------------------------------------

def record_study(body):
    """
    Records one answered question (once per interaction). Returns the
    topic key, or None when the question has no usable topic.
    """

    key, name, domain, area = topic_of(body)
    if not key:
        return None

    preferences = body.get("preferences") or {}
    row = {
        "id": uuid.uuid4().hex,
        "owner": identity.current(),
        "created_at": body.get("created_at") or now(),
        "interaction_id": body.get("interaction_id"),
        "topic_key": key,
        "topic": name,
        "domain": domain,
        "area": area,
        "level": preferences.get("level"),
        "style": preferences.get("style"),
        "question": str(body.get("topic") or "")[:500],
    }

    with _lock, _connect() as connection:
        connection.execute(
            f"INSERT OR IGNORE INTO study_events ({', '.join(row)}) "
            f"VALUES ({', '.join('?' for _ in row)})",
            tuple(row.values()),
        )
    return key


def save_quiz(quiz):
    """Stores a generated quiz (with its answer key)."""

    with _lock, _connect() as connection:
        connection.execute(
            "INSERT INTO quizzes (id, owner, created_at, interaction_id, level, topic_key, topic, "
            "domain, area, quiz) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (quiz["id"], identity.current(), quiz["created_at"], quiz.get("interaction_id"), quiz.get("level"),
             quiz["topic_key"], quiz["topic"], quiz.get("domain"), quiz.get("area"),
             json.dumps(quiz, ensure_ascii=False)),
        )


def get_quiz(quiz_id):
    """(quiz, attempt result or None), or (None, None)."""

    with _lock, _connect() as connection:
        row = connection.execute("SELECT quiz FROM quizzes WHERE id = ? AND owner = ?",
                                 (quiz_id, identity.current())).fetchone()
        attempt = connection.execute(
            "SELECT result FROM quiz_attempts WHERE quiz_id = ? AND owner = ?",
            (quiz_id, identity.current())).fetchone()

    if row is None:
        return None, None
    quiz = _loads(row["quiz"], None)
    return quiz, (_loads(attempt["result"], None) if attempt else None)


def latest_quiz(interaction_id, level):
    """The newest quiz made from this answer, or None."""

    with _lock, _connect() as connection:
        row = connection.execute(
            "SELECT id FROM quizzes WHERE interaction_id = ? AND level = ? AND owner = ? "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1", (interaction_id, level, identity.current())).fetchone()
    return row["id"] if row else None


def recent_questions(key, limit=16):
    """
    Questions of the last quizzes on a topic, with the answer sentence
    each was based on, so a new quiz can ask about other things:
    [{"question", "source"}].
    """

    with _lock, _connect() as connection:
        rows = connection.execute(
            "SELECT id, quiz FROM quizzes WHERE topic_key = ? AND owner = ? ORDER BY created_at DESC LIMIT 3",
            (key, identity.current())).fetchall()
    asked = []
    for row in rows:
        for question in (_loads(row["quiz"], {}).get("questions") or []):
            options = question.get("options") or []
            index = question.get("answer_index")
            answer = options[index] if isinstance(index, int) and 0 <= index < len(options) else ""
            asked.append({"question": str(question.get("question", "")), "answer": str(answer),
                          "source": str(question.get("source") or ""), "quiz": row["id"]})
    return asked[:limit]


def recent_quizzes_for_path(path_id, kind, limit=3):
    """Ids of the latest assessments of one kind on a learning path, newest first."""

    with _lock, _connect() as connection:
        rows = connection.execute(
            "SELECT id, quiz FROM quizzes WHERE interaction_id IS NULL AND owner = ? "
            "ORDER BY created_at DESC LIMIT 50", (identity.current(),)
        ).fetchall()
    found = []
    for row in rows:
        data = _loads(row["quiz"], {})
        if data.get("path_id") == path_id and data.get("assessment_kind") == kind:
            found.append(row["id"])
        if len(found) == limit:
            break
    return found


class AlreadySubmitted(Exception):
    def __init__(self, result):
        super().__init__("This quiz has already been submitted.")
        self.result = result


def save_attempt(quiz, result):
    """
    Stores a graded quiz. A quiz is submitted once: a second submission
    (double click, retry after a lost response) raises AlreadySubmitted
    with the stored result, so statistics are never counted twice.
    """

    with _lock, _connect() as connection:
        try:
            connection.execute(
                "INSERT INTO quiz_attempts (quiz_id, owner, submitted_at, topic_key, level, correct, "
                "total, result) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (quiz["id"], identity.current(), result["submitted_at"], quiz["topic_key"], quiz.get("level"),
                 result["correct"], result["total"], json.dumps(result, ensure_ascii=False)),
            )
        except sqlite3.IntegrityError:
            row = connection.execute(
                "SELECT result FROM quiz_attempts WHERE quiz_id = ?", (quiz["id"],)).fetchone()
            raise AlreadySubmitted(_loads(row["result"], {}) if row else {}) from None


def graded_quizzes(topic_key, limit=12):
    """[(quiz, result)] of the learner's graded quizzes on a topic, newest first (weak-point quizzes)."""

    with _lock, _connect() as connection:
        rows = connection.execute(
            "SELECT q.quiz, a.result FROM quiz_attempts a JOIN quizzes q ON q.id = a.quiz_id "
            "WHERE a.owner = ? AND a.topic_key = ? ORDER BY a.submitted_at DESC LIMIT ?",
            (identity.current(), topic_key, limit)).fetchall()
    return [(_loads(r["quiz"], {}), _loads(r["result"], {})) for r in rows]


def reset():
    """Deletes all learning data (not the answer history)."""

    with _lock, _connect() as connection:
        counts = {table: connection.execute(f"DELETE FROM {table} WHERE owner = ?", (identity.current(),)).rowcount
                  for table in ("quiz_attempts", "quizzes", "study_events")}
    return counts


# ------------------------------------------------------------
# DERIVED STATE
# ------------------------------------------------------------

def _load():
    with _lock, _connect() as connection:
        me = (identity.current(),)
        studies = [dict(r) for r in connection.execute(
            "SELECT * FROM study_events WHERE owner = ? ORDER BY created_at, rowid", me)]
        quizzes = {r["id"]: dict(r) for r in connection.execute(
            "SELECT id, created_at, interaction_id, level, topic_key, topic, domain, area, quiz "
            "FROM quizzes WHERE owner = ? ORDER BY created_at, rowid", me)}
        attempts = [dict(r) for r in connection.execute(
            "SELECT * FROM quiz_attempts WHERE owner = ? ORDER BY submitted_at, rowid", me)]
    for attempt in attempts:
        attempt["result"] = _loads(attempt["result"], {})
    return studies, quizzes, attempts


def classify(correct, total):
    """A topic or concept state from quiz answers (None without answers)."""

    if not total:
        return None
    share = correct / total
    if share >= STRONG_AT:
        return "STRONG"
    if share >= DEVELOPING_AT:
        return "DEVELOPING"
    return "NEEDS_PRACTICE"


def _topics(studies, quizzes, attempts):
    """Every topic with its evidence, keyed by topic key."""

    topics = {}

    def topic(key, name, domain, area):
        item = topics.get(key)
        if item is None:
            item = topics[key] = {
                "key": key, "name": name, "domain": domain or "Other topics", "area": area or "",
                "questions": 0, "levels": Counter(), "interaction_id": None,
                "first_seen": None, "last_seen": None, "attempts": [],
                "concepts": {}, "suggested_by": [],
            }
        # the latest naming and placement win
        item["name"], item["domain"] = name or item["name"], domain or item["domain"]
        item["area"] = area or item["area"]
        return item

    for study in studies:
        item = topic(study["topic_key"], study["topic"], study["domain"], study["area"])
        item["questions"] += 1
        if study["level"]:
            item["levels"][study["level"]] += 1
        item["interaction_id"] = study["interaction_id"] or item["interaction_id"]
        item["first_seen"] = item["first_seen"] or study["created_at"]
        item["last_seen"] = study["created_at"]

    for attempt in attempts:
        quiz = quizzes.get(attempt["quiz_id"])
        if quiz is None:
            continue
        item = topic(attempt["topic_key"], quiz["topic"], quiz["domain"], quiz["area"])
        result = attempt["result"]
        item["attempts"].append({
            "quiz_id": attempt["quiz_id"], "submitted_at": attempt["submitted_at"],
            "level": attempt["level"], "correct": attempt["correct"], "total": attempt["total"],
        })
        item["first_seen"] = item["first_seen"] or attempt["submitted_at"]
        item["last_seen"] = max(item["last_seen"] or "", attempt["submitted_at"])
        if not item["interaction_id"]:
            item["interaction_id"] = quiz["interaction_id"]
        missed_here = set()
        for answer in result.get("answers") or []:
            ckey = topic_key(answer.get("concept"))
            if not ckey:
                continue
            concept = item["concepts"].setdefault(
                ckey, {"name": answer.get("concept"), "correct": 0, "total": 0, "last": None,
                       "missed_quizzes": 0})
            concept["total"] += 1
            concept["correct"] += 1 if answer.get("is_correct") else 0
            concept["last"] = bool(answer.get("is_correct"))
            if not answer.get("is_correct"):
                missed_here.add(ckey)
        for ckey in missed_here:
            item["concepts"][ckey]["missed_quizzes"] += 1

    # topics the model suggested after a quiz, not studied yet
    finished = {a["quiz_id"] for a in attempts}
    for quiz in quizzes.values():
        if quiz["id"] not in finished:
            continue        # only quizzes the learner finished
        data = _loads(quiz["quiz"], {})
        for suggestion in data.get("next_topics") or []:
            name = clean_name(suggestion)
            key = topic_key(name)
            if not key or key == quiz["topic_key"]:
                continue
            item = topic(key, topics[key]["name"] if key in topics else name,
                         topics[key]["domain"] if key in topics else quiz["domain"],
                         topics[key]["area"] if key in topics else quiz["area"])
            if quiz["topic"] not in item["suggested_by"]:
                item["suggested_by"].append(quiz["topic"])

    for item in topics.values():
        recent = item["attempts"][-RECENT_ATTEMPTS:]
        correct = sum(a["correct"] for a in recent)
        total = sum(a["total"] for a in recent)
        item["recent"] = {"correct": correct, "total": total, "quizzes": len(recent)}
        if total:
            item["state"] = classify(correct, total)
        elif item["questions"]:
            item["state"] = "LEARNING"
        else:
            item["state"] = "NOT_STARTED"
        item["last_attempt"] = item["attempts"][-1] if item["attempts"] else None
        # first and latest quiz, once there are two to compare
        item["trend"] = None
        if len(item["attempts"]) >= 2:
            first, latest = item["attempts"][0], item["attempts"][-1]
            item["trend"] = {
                "first": {"correct": first["correct"], "total": first["total"]},
                "latest": {"correct": latest["correct"], "total": latest["total"]},
                "change": round(100 * latest["correct"] / latest["total"])
                - round(100 * first["correct"] / first["total"]),
                "quizzes": len(item["attempts"]),
            }
        item["concepts"] = sorted(
            ({**c, "key": k, "state": classify(c["correct"], c["total"])}
             for k, c in item["concepts"].items()),
            key=lambda c: (c["correct"] / c["total"], c["name"].lower()))
        item["levels"] = dict(item["levels"])

    return topics


def _public_topic(item):
    keep = ("key", "name", "domain", "area", "state", "questions", "levels", "interaction_id",
            "first_seen", "last_seen", "recent", "last_attempt", "concepts", "suggested_by",
            "trend")
    data = {k: item[k] for k in keep}
    data["quizzes"] = len(item["attempts"])
    data["history"] = item["attempts"][-6:]
    return data


def _most_common(counter):
    if not counter:
        return None
    (value, count), = counter.most_common(1)
    return {"value": value, "count": count, "of": sum(counter.values())}


def _by_difficulty(attempts):
    """Correct answers per question difficulty, over every submitted quiz."""

    totals = {}
    for attempt in attempts:
        for answer in attempt["result"].get("answers") or []:
            entry = totals.setdefault(answer.get("difficulty") or "unknown", {"correct": 0, "total": 0})
            entry["total"] += 1
            entry["correct"] += 1 if answer.get("is_correct") else 0
    order = {"basic": 0, "intermediate": 1, "advanced": 2}
    return [{"difficulty": k, **v} for k, v in sorted(totals.items(), key=lambda kv: order.get(kv[0], 3))]


def snapshot():
    """Profile, knowledge map and recommendations, all from the recorded events."""

    studies, quizzes, attempts = _load()
    topics = _topics(studies, quizzes, attempts)
    studied = [t for t in topics.values() if t["state"] != "NOT_STARTED"]

    answered = sum(a["total"] for a in attempts)
    correct = sum(a["correct"] for a in attempts)

    def by_recent(items):
        return sorted(items, key=lambda t: t["last_seen"] or "", reverse=True)

    activity = [{"kind": "question", "at": s["created_at"], "topic": s["topic"],
                 "topic_key": s["topic_key"], "text": s["question"], "level": s["level"],
                 "interaction_id": s["interaction_id"]} for s in studies]
    activity += [{"kind": "quiz", "at": a["submitted_at"],
                  "topic": quizzes[a["quiz_id"]]["topic"] if a["quiz_id"] in quizzes else "",
                  "topic_key": a["topic_key"], "level": a["level"],
                  "correct": a["correct"], "total": a["total"]} for a in attempts]
    activity.sort(key=lambda e: e["at"] or "", reverse=True)

    profile = {
        "has_data": bool(studies or attempts),
        "questions": len(studies),
        "topics_studied": len(studied),
        "quizzes": len(attempts),
        "answers": {"correct": correct, "total": answered},
        "accuracy": round(100 * correct / answered) if answered else None,
        "usual_level": _most_common(Counter(s["level"] for s in studies if s["level"])),
        "preferred_style": _most_common(Counter(s["style"] for s in studies if s["style"])),
        "strong": [t["name"] for t in by_recent(studied) if t["state"] == "STRONG"],
        "needs_practice": [t["name"] for t in by_recent(studied) if t["state"] == "NEEDS_PRACTICE"],
        "developing": [t["name"] for t in by_recent(studied) if t["state"] == "DEVELOPING"],
        "untested": [t["name"] for t in by_recent(studied) if t["state"] == "LEARNING"],
        "revisited": [{"name": t["name"], "questions": t["questions"]}
                      for t in sorted(studied, key=lambda t: -t["questions"]) if t["questions"] >= 2],
        "recent_activity": activity[:8],
        # concepts answered wrongly in two or more quizzes
        "repeated_mistakes": sorted(
            ({"topic": t["name"], "concept": c["name"], "times": c["missed_quizzes"],
              "still_missed": c["last"] is False}
             for t in studied for c in t["concepts"] if c.get("missed_quizzes", 0) >= 2),
            key=lambda m: (-m["times"], m["concept"].lower())),
        "improvement": [{"topic": t["name"], **t["trend"]}
                        for t in by_recent(studied) if t.get("trend")],
        "by_difficulty": _by_difficulty(attempts),
    }

    return {
        "profile": profile,
        "map": knowledge_map(topics),
        "recommendations": recommend(topics),
        "rules": {"strong_at": STRONG_AT, "developing_at": DEVELOPING_AT,
                  "recent_attempts": RECENT_ATTEMPTS},
    }


def topic_state(key):
    """One topic as the map shows it, or None."""

    topics = _topics(*_load())
    item = topics.get(key)
    return _public_topic(item) if item else None


# ------------------------------------------------------------
# KNOWLEDGE MAP
# ------------------------------------------------------------

def knowledge_map(topics):
    """
    domain -> area -> topics (with their quiz concepts). Only real
    topics: studied ones, and next topics suggested after a finished quiz.
    """

    domains = {}
    for item in topics.values():
        domain = domains.setdefault(item["domain"], {})
        domain.setdefault(item["area"] or "", []).append(_public_topic(item))

    order = {"NEEDS_PRACTICE": 0, "DEVELOPING": 1, "LEARNING": 2, "STRONG": 3, "NOT_STARTED": 4}
    result = []
    for name, areas in domains.items():
        area_list = []
        for area, items in areas.items():
            items.sort(key=lambda t: (order[t["state"]], t["name"].lower()))
            area_list.append({"name": area, "topics": items})
        area_list.sort(key=lambda a: (a["name"] == "", a["name"].lower()))
        counts = Counter(t["state"] for a in area_list for t in a["topics"])
        result.append({"name": name, "areas": area_list, "counts": dict(counts),
                       "last_seen": max((t["last_seen"] or "" for a in area_list for t in a["topics"]),
                                        default="")})
    result.sort(key=lambda d: d["last_seen"], reverse=True)
    return result


# ------------------------------------------------------------
# RECOMMENDATIONS
# ------------------------------------------------------------

def _step(level, delta):
    if level not in LEVELS:
        return level
    return LEVELS[max(0, min(len(LEVELS) - 1, LEVELS.index(level) + delta))]


def _weak_concepts(item, limit=3):
    return [c["name"] for c in item["concepts"] if c["last"] is False][:limit]


def recommend(topics):
    """
    Next learning actions from the topic states, most important first.
    Each says why, using the learner's own results.
    """

    items = sorted(topics.values(), key=lambda t: t["last_seen"] or "", reverse=True)
    out = []

    def add(action, item, reason, level=None, target=None):
        out.append({"action": action, "topic": item["name"], "topic_key": item["key"],
                    "target": target, "reason": reason, "level": level,
                    "interaction_id": item["interaction_id"], "state": item["state"]})

    def score(item):
        r = item["recent"]
        return f"{r['correct']}/{r['total']}"

    for item in items:
        if item["state"] == "NEEDS_PRACTICE":
            last = item["last_attempt"]
            weak = _weak_concepts(item)
            add("revise", item,
                f"You answered {score(item)} correctly on {item['name']}"
                + (f"; missed: {', '.join(weak)}" if weak else "")
                + ". Review the explanation, then take a new quiz.",
                level=_step(last["level"], -1) if last else None)

    for item in items:
        if item["state"] == "LEARNING" and item["interaction_id"]:
            add("quiz", item,
                f"You have studied {item['name']} ({item['questions']} question"
                f"{'s' if item['questions'] != 1 else ''}) but not tested it yet.",
                level=max(item["levels"], key=item["levels"].get) if item["levels"] else None)

    for item in items:
        if item["state"] == "DEVELOPING":
            weak = _weak_concepts(item)
            last = item["last_attempt"]
            add("practice", item,
                f"{score(item)} correct so far on {item['name']}"
                + (f"; still missing: {', '.join(weak)}" if weak else "")
                + ". Another quiz will show whether it has settled.",
                level=last["level"] if last else None)

    for item in items:
        if item["state"] != "STRONG":
            continue
        last = item["last_attempt"]
        nexts = [t for t in topics.values()
                 if t["state"] == "NOT_STARTED" and item["name"] in t["suggested_by"]]
        for nxt in nexts[:2]:
            add("learn_next", nxt,
                f"You scored {score(item)} on {item['name']}, a good foundation for "
                f"{nxt['name']} (suggested when your {item['name']} quiz was written).",
                level=last["level"] if last else None, target=item["name"])
        if not nexts and last and last["level"] != "advanced":
            add("level_up", item,
                f"You scored {score(item)} on {item['name']} at {LEVEL_TEXT.get(last['level'], last['level'])} "
                f"level. Try it at {LEVEL_TEXT.get(_step(last['level'], 1))} level.",
                level=_step(last["level"], 1))

    if not out and not topics:
        out.append({"action": "start", "topic": None, "topic_key": None, "target": None,
                    "reason": "Ask your first question to start your learning profile.",
                    "level": None, "interaction_id": None, "state": None})
    return out[:6]


# ------------------------------------------------------------
# FEEDBACK INTO NEW ANSWERS
# ------------------------------------------------------------

def learner_context(question):
    """
    What the learner's quiz results say about the topic of a new
    question, for the answer prompt; None when there is nothing to use.
    Matched on the question's words: every content word of a studied
    topic name must appear in the question.
    """

    asked = set(words_of(question))
    if not asked:
        return None

    topics = _topics(*_load())
    matches = [t for t in topics.values()
               if t["attempts"] and t["key"] and set(t["key"].split()) <= asked]
    if not matches:
        return None

    # the most specific topic (most words) is the one asked about
    item = max(matches, key=lambda t: (len(t["key"].split()), t["last_seen"] or ""))
    weak = [c["name"] for c in item["concepts"] if c["last"] is False][:4]
    strong = [c["name"] for c in item["concepts"]
              if c["state"] == "STRONG" and c["total"] >= 2][:4]
    return {"topic": item["name"], "topic_key": item["key"], "state": item["state"],
            "recent": item["recent"], "quizzes": len(item["attempts"]),
            "weak_concepts": weak, "strong_concepts": strong}
