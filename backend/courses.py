# ============================================================
# NEXORA - COURSES
# ============================================================
#
# The course catalogue. Each course is authored as one JSON file in
# data/courses/ (config.COURSES_DIR): its description, objectives,
# prerequisites, modules with lessons, milestones and assessment rules.
# At start-up every file is validated and synced into the course database
# (config.COURSES_PATH); the API and the pages read from the database.
# Adding a course means adding a file - nothing in the frontend changes.
#
#   course -> modules (in order, each may require earlier modules)
#          -> lessons (in order inside a module)
#   milestones: authored ones (a set of modules each), then two that
#   every course has: Final Assessment Unlocked (every module passed)
#   and Course Completed (final assessment passed)
#
# Lesson bodies are not authored here: a lesson is opened through the AI
# engine (generated at the learner's level, verified, cached). The files
# hold structure and objectives only.
#
# Sync: a course whose file has not changed (same content hash) is left
# alone; a changed one is replaced in one transaction; a course whose file
# disappeared is kept but marked inactive (progress may refer to it); an
# invalid file is reported (catalog_errors) and skipped, never half-loaded.

import hashlib
import json
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

import config

LEVELS = ("beginner", "intermediate", "advanced")
ACTIVITIES = ("lesson", "visual", "quiz")      # what a lesson consists of (see the header)
ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DEFAULT_MODULE_ASSESSMENT = {"questions": 6, "pass_percent": 70}

# Estimated time, from the course's content (not authored): the lessons'
# reading time plus a lesson quiz each, a module assessment per module and
# the final assessment.
QUIZ_MINUTES = 10
MODULE_ASSESSMENT_MINUTES = 15
FINAL_ASSESSMENT_MINUTES = 45
ESTIMATE_BASIS = (f"lesson time + {QUIZ_MINUTES} min per lesson quiz + {MODULE_ASSESSMENT_MINUTES} min per "
                  f"module assessment + {FINAL_ASSESSMENT_MINUTES} min final assessment")


def estimated_hours(modules, lessons, lesson_minutes):
    total = (lesson_minutes + QUIZ_MINUTES * lessons + MODULE_ASSESSMENT_MINUTES * modules
             + FINAL_ASSESSMENT_MINUTES)
    return round(total / 60 + 1e-9, 1)

SCHEMA = """
CREATE TABLE IF NOT EXISTS courses (
    course_id TEXT PRIMARY KEY,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    level TEXT NOT NULL,
    summary TEXT NOT NULL,
    description TEXT NOT NULL,
    objectives TEXT NOT NULL,
    prerequisites TEXT NOT NULL,
    tags TEXT NOT NULL,
    rules TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS modules (
    course_id TEXT NOT NULL,
    module_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    requires TEXT NOT NULL,
    PRIMARY KEY (course_id, module_id)
);
CREATE TABLE IF NOT EXISTS lessons (
    course_id TEXT NOT NULL,
    module_id TEXT NOT NULL,
    lesson_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    minutes INTEGER NOT NULL,
    objectives TEXT NOT NULL,
    topics TEXT NOT NULL,
    activities TEXT NOT NULL,
    PRIMARY KEY (course_id, module_id, lesson_id)
);
CREATE TABLE IF NOT EXISTS milestones (
    course_id TEXT NOT NULL,
    milestone_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    kind TEXT NOT NULL,
    modules TEXT NOT NULL,
    PRIMARY KEY (course_id, milestone_id)
);
CREATE INDEX IF NOT EXISTS lessons_course ON lessons (course_id, module_id, position);
CREATE TABLE IF NOT EXISTS lesson_cache (
    question TEXT NOT NULL,
    pref_key TEXT NOT NULL,
    result TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (question, pref_key)
);
"""

_lock = threading.RLock()
_ready = set()
_sync = {"errors": [], "loaded": 0, "skipped": 0, "dir": None}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    path = config.COURSES_PATH
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with _lock:
        connection = sqlite3.connect(path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            if path not in _ready or not os.path.exists(path):
                connection.executescript(SCHEMA)
                _ready.add(path)
            yield connection
            connection.commit()
        finally:
            connection.close()


# ------------------------------------------------------------
# VALIDATION
# ------------------------------------------------------------

def _text(value, field, errors, required=True, limit=2000):
    if not isinstance(value, str) or (required and not value.strip()):
        if required or value is not None:
            errors.append(f"{field} must be a non-empty string")
        return ""
    if len(value) > limit:
        errors.append(f"{field} is longer than {limit} characters")
    return value.strip()


def _texts(value, field, errors, minimum=0):
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        errors.append(f"{field} must be a list of non-empty strings")
        return []
    if len(value) < minimum:
        errors.append(f"{field} needs at least {minimum} item(s)")
    return [v.strip() for v in value]


def _assessment(value, field, errors, defaults):
    rules = {**defaults, **(value or {})}
    questions, passing = rules.get("questions"), rules.get("pass_percent")
    if not isinstance(questions, int) or not 5 <= questions <= 40:
        errors.append(f"{field}.questions must be a whole number from 5 to 40")
    if not isinstance(passing, (int, float)) or not 0 < passing <= 100:
        errors.append(f"{field}.pass_percent must be above 0 and at most 100")
    return rules


def validate(data):
    """
    (course, errors): the normalized course, and every problem found
    (an empty list when the course is valid).
    """

    errors = []
    if not isinstance(data, dict):
        return None, ["the file must hold one JSON object"]

    course_id = data.get("id")
    if not isinstance(course_id, str) or not ID.match(course_id):
        errors.append("id must be lowercase words joined by hyphens")
    course = {
        "id": course_id,
        "title": _text(data.get("title"), "title", errors, limit=120),
        "category": _text(data.get("category"), "category", errors, limit=60),
        "level": data.get("level"),
        "summary": _text(data.get("summary"), "summary", errors, limit=400),
        "description": _text(data.get("description"), "description", errors),
        "objectives": _texts(data.get("objectives"), "objectives", errors, minimum=1),
        "tags": _texts(data.get("tags", []), "tags", errors),
        "order": data.get("order", 1000),
    }
    if course["level"] not in LEVELS:
        errors.append(f"level must be one of {', '.join(LEVELS)}")
    if not isinstance(course["order"], int):
        errors.append("order must be a whole number")

    prereq = data.get("prerequisites") or {}
    course["prerequisites"] = {
        "courses": _texts(prereq.get("courses", []), "prerequisites.courses", errors),
        "knowledge": _texts(prereq.get("knowledge", []), "prerequisites.knowledge", errors),
    }
    if course_id in course["prerequisites"]["courses"]:
        errors.append("a course cannot be its own prerequisite")

    # modules and lessons, in order; a module may require only earlier modules
    modules, seen = [], []
    for index, raw in enumerate(data.get("modules") or []):
        where = f"modules[{index}]"
        if not isinstance(raw, dict):
            errors.append(f"{where} must be an object")
            continue
        module_id = raw.get("id")
        if not isinstance(module_id, str) or not ID.match(module_id):
            errors.append(f"{where}.id must be lowercase words joined by hyphens")
            continue
        if module_id in seen:
            errors.append(f"module id {module_id} is used twice")
            continue
        requires = raw.get("requires", [seen[-1]] if seen else [])
        if not isinstance(requires, list):
            errors.append(f"{where}.requires must be a list of module ids")
            requires = []
        for required in requires:
            if required not in seen:
                errors.append(f"module {module_id} requires {required!r}, which is not an earlier module")
        lessons, lesson_ids = [], set()
        for l_index, lesson in enumerate(raw.get("lessons") or []):
            l_where = f"{where}.lessons[{l_index}]"
            lesson_id = (lesson or {}).get("id")
            if not isinstance(lesson_id, str) or not ID.match(lesson_id):
                errors.append(f"{l_where}.id must be lowercase words joined by hyphens")
                continue
            if lesson_id in lesson_ids:
                errors.append(f"lesson id {module_id}/{lesson_id} is used twice")
                continue
            lesson_ids.add(lesson_id)
            minutes = lesson.get("minutes")
            if not isinstance(minutes, int) or not 5 <= minutes <= 240:
                errors.append(f"{l_where}.minutes must be a whole number from 5 to 240")
            activities = lesson.get("activities", list(ACTIVITIES))
            if not isinstance(activities, list) or not set(activities) <= set(ACTIVITIES) or "lesson" not in activities:
                errors.append(f"{l_where}.activities must include 'lesson' and only {', '.join(ACTIVITIES)}")
            lessons.append({
                "id": lesson_id,
                "title": _text(lesson.get("title"), f"{l_where}.title", errors, limit=120),
                "minutes": minutes,
                "objectives": _texts(lesson.get("objectives"), f"{l_where}.objectives", errors, minimum=1),
                "topics": _texts(lesson.get("topics", []), f"{l_where}.topics", errors),
                "activities": activities,
            })
        if not lessons:
            errors.append(f"module {module_id} has no lessons")
        modules.append({
            "id": module_id,
            "title": _text(raw.get("title"), f"{where}.title", errors, limit=120),
            "summary": _text(raw.get("summary"), f"{where}.summary", errors, limit=300),
            "requires": requires,
            "lessons": lessons,
        })
        seen.append(module_id)
    if not modules:
        errors.append("a course needs at least one module")
    course["modules"] = modules

    # authored milestones: each a set of the course's modules
    milestones, milestone_ids = [], set()
    for index, raw in enumerate(data.get("milestones") or []):
        where = f"milestones[{index}]"
        milestone_id = (raw or {}).get("id")
        if not isinstance(milestone_id, str) or not ID.match(milestone_id) or milestone_id in milestone_ids \
                or milestone_id in ("final-unlocked", "completed"):
            errors.append(f"{where}.id must be a unique lowercase id")
            continue
        milestone_ids.add(milestone_id)
        listed = raw.get("modules") or []
        unknown = [m for m in listed if m not in seen]
        if not listed or unknown:
            errors.append(f"milestone {milestone_id} must list existing modules"
                          + (f" (unknown: {', '.join(map(str, unknown))})" if unknown else ""))
        milestones.append({"id": milestone_id, "kind": "modules", "modules": listed,
                           "title": _text(raw.get("title"), f"{where}.title", errors, limit=80),
                           "description": _text(raw.get("description"), f"{where}.description", errors, limit=300)})
    course["milestones"] = milestones

    final = data.get("final_assessment") or {}
    course["rules"] = {
        "module_assessment": _assessment(data.get("module_assessment"), "module_assessment", errors,
                                         DEFAULT_MODULE_ASSESSMENT),
        "final_assessment": _assessment(final, "final_assessment", errors, {}),
        "certificate": {"available": bool((data.get("certificate") or {}).get("available", True))},
    }
    attempts, wait = final.get("max_attempts"), final.get("retry_after_hours", 0)
    if not isinstance(attempts, int) or not 1 <= attempts <= 20:
        errors.append("final_assessment.max_attempts must be a whole number from 1 to 20")
    if not isinstance(wait, (int, float)) or wait < 0:
        errors.append("final_assessment.retry_after_hours must be zero or more")
    return course, errors


# ------------------------------------------------------------
# LOADING AND SYNC
# ------------------------------------------------------------

def _hash(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()


def read_dir(directory=None):
    """([(course, raw data, file name)], [errors]) of every *.json file, in name order."""

    directory = directory or config.COURSES_DIR
    found, errors, ids = [], [], set()
    if not os.path.isdir(directory):
        return [], [f"The course folder {directory} does not exist."]
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(directory, name), encoding="utf-8") as handle:
                raw = json.load(handle)
        except (OSError, ValueError) as error:
            errors.append(f"{name}: unreadable JSON ({error})")
            continue
        course, problems = validate(raw)
        if not problems and course["id"] in ids:
            problems = [f"course id {course['id']} is used by another file"]
        if problems:
            errors.append(f"{name}: " + "; ".join(problems))
            continue
        ids.add(course["id"])
        found.append((course, raw, name))
    found.sort(key=lambda item: (item[0]["order"], item[2]))
    # course prerequisites must be courses of the catalogue
    for course, _, name in found:
        missing = [c for c in course["prerequisites"]["courses"] if c not in ids]
        if missing:
            errors.append(f"{name}: prerequisite course(s) {', '.join(missing)} are not in the catalogue")
    return found, errors


def _final_milestones(course):
    rules = course["rules"]["final_assessment"]
    return [
        {"id": "final-unlocked", "kind": "all_modules", "modules": [m["id"] for m in course["modules"]],
         "title": "Final Assessment Unlocked",
         "description": "Every module's lessons are completed and its assessment is passed."},
        {"id": "completed", "kind": "final_passed", "modules": [],
         "title": "Course Completed",
         "description": f"The final assessment is passed with at least {rules['pass_percent']}%."},
    ]


def _store(db, course, position, content_hash):
    cid = course["id"]
    for table in ("courses", "modules", "lessons", "milestones"):
        db.execute(f"DELETE FROM {table} WHERE course_id = ?", (cid,))
    db.execute(
        "INSERT INTO courses (course_id, position, title, category, level, summary, description, objectives, "
        "prerequisites, tags, rules, content_hash, active, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
        (cid, position, course["title"], course["category"], course["level"], course["summary"],
         course["description"], json.dumps(course["objectives"]), json.dumps(course["prerequisites"]),
         json.dumps(course["tags"]), json.dumps(course["rules"]), content_hash, now()))
    for m_pos, module in enumerate(course["modules"]):
        db.execute("INSERT INTO modules (course_id, module_id, position, title, summary, requires) "
                   "VALUES (?, ?, ?, ?, ?, ?)",
                   (cid, module["id"], m_pos, module["title"], module["summary"], json.dumps(module["requires"])))
        for l_pos, lesson in enumerate(module["lessons"]):
            db.execute("INSERT INTO lessons (course_id, module_id, lesson_id, position, title, minutes, objectives, "
                       "topics, activities) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (cid, module["id"], lesson["id"], l_pos, lesson["title"], lesson["minutes"],
                        json.dumps(lesson["objectives"]), json.dumps(lesson["topics"]),
                        json.dumps(lesson["activities"])))
    for s_pos, milestone in enumerate(course["milestones"] + _final_milestones(course)):
        db.execute("INSERT INTO milestones (course_id, milestone_id, position, title, description, kind, modules) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (cid, milestone["id"], s_pos, milestone["title"], milestone["description"], milestone["kind"],
                    json.dumps(milestone["modules"])))


def sync(directory=None):
    """
    Loads the course files into the database (see the header). Returns
    {"loaded", "unchanged", "inactive", "errors"}.
    """

    found, errors = read_dir(directory)
    loaded = unchanged = 0
    with connect() as db:
        current = {r["course_id"]: r["content_hash"] for r in db.execute("SELECT course_id, content_hash FROM courses")}
        for position, (course, raw, _) in enumerate(found):
            content_hash = _hash(raw)
            if current.get(course["id"]) == content_hash:
                db.execute("UPDATE courses SET position = ?, active = 1 WHERE course_id = ?",
                           (position, course["id"]))
                unchanged += 1
            else:
                _store(db, course, position, content_hash)
                loaded += 1
        present = {course["id"] for course, _, _ in found}
        gone = [cid for cid in current if cid not in present]
        for cid in gone:
            db.execute("UPDATE courses SET active = 0 WHERE course_id = ?", (cid,))
    for problem in errors:
        print("COURSE CATALOGUE:", problem)
    _sync.update(errors=errors, loaded=loaded, skipped=unchanged, dir=directory or config.COURSES_DIR)
    return {"loaded": loaded, "unchanged": unchanged, "inactive": len(gone), "errors": errors}


def catalog_errors():
    return list(_sync["errors"])


def ensure_synced():
    """Syncs the course files once per process (and again when the folder or database changes)."""

    key = (config.COURSES_DIR, config.COURSES_PATH)
    with _lock:
        if _sync.get("key") != key or not os.path.exists(config.COURSES_PATH):
            sync()
            _sync["key"] = key


# ------------------------------------------------------------
# READING
# ------------------------------------------------------------

def _course_row(row, counts):
    rules = json.loads(row["rules"])
    modules, lessons, minutes = counts.get(row["course_id"], (0, 0, 0))
    return {
        "id": row["course_id"], "title": row["title"], "category": row["category"], "level": row["level"],
        "summary": row["summary"], "objectives": json.loads(row["objectives"]),
        "prerequisites": json.loads(row["prerequisites"]),
        "estimated_hours": estimated_hours(modules, lessons, minutes), "estimate_basis": ESTIMATE_BASIS,
        "tags": json.loads(row["tags"]), "modules": modules, "lessons": lessons, "lesson_minutes": minutes,
        "certificate": rules["certificate"]["available"],
    }


def _counts(db):
    counts = {}
    for row in db.execute("SELECT course_id, COUNT(DISTINCT module_id) AS m, COUNT(*) AS l, SUM(minutes) AS t "
                          "FROM lessons GROUP BY course_id"):
        counts[row["course_id"]] = (row["m"], row["l"], row["t"] or 0)
    return counts


def _words(text):
    return re.findall(r"[a-z0-9+#]+", str(text or "").lower())


def list_courses(query="", category="", level=""):
    """
    Active courses, in catalogue order, filtered by category and level and
    searched by query: every query word must appear in the course (title,
    summary, tags, objectives) or in one of its modules or lessons; the
    lessons that match are returned with the course ("matches").
    """

    words = _words(query)
    with connect() as db:
        counts = _counts(db)
        rows = db.execute("SELECT * FROM courses WHERE active = 1 ORDER BY position").fetchall()
        module_titles = {}
        for row in db.execute("SELECT course_id, title FROM modules"):
            module_titles.setdefault(row["course_id"], []).append(row["title"])
        lessons = {}
        if words:
            for row in db.execute("SELECT l.course_id, l.module_id, l.lesson_id, l.title, l.topics, m.title AS module "
                                  "FROM lessons l JOIN modules m USING (course_id, module_id) "
                                  "ORDER BY m.position, l.position"):
                lessons.setdefault(row["course_id"], []).append(row)
    results = []
    for row in rows:
        if category and row["category"].lower() != category.lower():
            continue
        if level and row["level"] != level:
            continue
        course = _course_row(row, counts)
        if words:
            own = " ".join([row["title"], row["summary"], row["category"], " ".join(course["tags"]),
                            " ".join(course["objectives"]), " ".join(module_titles.get(row["course_id"], []))]).lower()
            matches = []
            for lesson in lessons.get(row["course_id"], []):
                text = " ".join([lesson["title"], " ".join(json.loads(lesson["topics"]))]).lower()
                if all(w in text or w in own for w in words) and any(w in text for w in words):
                    matches.append({"module_id": lesson["module_id"], "lesson_id": lesson["lesson_id"],
                                    "title": lesson["title"], "module": lesson["module"]})
            if not (all(w in own for w in words) or matches):
                continue
            course["matches"] = matches[:5]
        results.append(course)
    return results


def facets():
    """The categories and levels of the active courses, with counts."""

    with connect() as db:
        rows = db.execute("SELECT category, level FROM courses WHERE active = 1 ORDER BY position").fetchall()
    categories, levels = {}, {}
    for row in rows:
        categories[row["category"]] = categories.get(row["category"], 0) + 1
        levels[row["level"]] = levels.get(row["level"], 0) + 1
    return {"categories": [{"name": k, "courses": v} for k, v in categories.items()],
            "levels": [{"name": k, "courses": levels[k]} for k in LEVELS if k in levels]}


def lesson_question(course_title, module_title, lesson_title, objectives):
    """
    What the AI tutor is asked to teach for a lesson: its title in its
    course and module, and its objectives, so the generated lesson covers
    what the curriculum promises.
    """

    goals = "; ".join(o[0].lower() + o[1:] for o in objectives)
    return f"Teach me the lesson “{lesson_title}” ({course_title}, {module_title}) so that I can: {goals}."


def get_course(course_id):
    """The whole course: modules with lessons, milestones and rules; None if unknown or inactive."""

    with connect() as db:
        row = db.execute("SELECT * FROM courses WHERE course_id = ? AND active = 1", (course_id,)).fetchone()
        if row is None:
            return None
        counts = _counts(db)
        modules = db.execute("SELECT * FROM modules WHERE course_id = ? ORDER BY position", (course_id,)).fetchall()
        lessons = db.execute("SELECT * FROM lessons WHERE course_id = ? ORDER BY position", (course_id,)).fetchall()
        milestones = db.execute("SELECT * FROM milestones WHERE course_id = ? ORDER BY position",
                                (course_id,)).fetchall()
        titles = {r["course_id"]: r["title"] for r in db.execute("SELECT course_id, title FROM courses")}
    course = _course_row(row, counts)
    course["description"] = row["description"]
    course["rules"] = json.loads(row["rules"])
    course["prerequisite_courses"] = [{"id": c, "title": titles.get(c, c)}
                                      for c in course["prerequisites"]["courses"]]
    module_titles = {m["module_id"]: m["title"] for m in modules}
    by_module = {}
    for lesson in lessons:
        objectives = json.loads(lesson["objectives"])
        by_module.setdefault(lesson["module_id"], []).append({
            "id": lesson["lesson_id"], "title": lesson["title"], "minutes": lesson["minutes"],
            "objectives": objectives, "topics": json.loads(lesson["topics"]),
            "activities": json.loads(lesson["activities"]),
            "question": lesson_question(row["title"], module_titles.get(lesson["module_id"], ""),
                                        lesson["title"], objectives),
        })
    course["modules_detail"] = [{
        "id": m["module_id"], "title": m["title"], "summary": m["summary"],
        "requires": [{"id": r, "title": module_titles.get(r, r)} for r in json.loads(m["requires"])],
        "lessons": by_module.get(m["module_id"], []),
        "minutes": sum(l["minutes"] for l in by_module.get(m["module_id"], [])),
    } for m in modules]
    course["milestones"] = [{
        "id": s["milestone_id"], "title": s["title"], "description": s["description"], "kind": s["kind"],
        "modules": [{"id": mid, "title": module_titles.get(mid, mid)} for mid in json.loads(s["modules"])],
    } for s in milestones]
    return course
