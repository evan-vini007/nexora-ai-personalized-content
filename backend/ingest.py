# ============================================================
# NEXORA - LEARNER DATA INGESTION AND PREPROCESSING (PS4)
# ============================================================
#
# Loads learner, assessment, engagement and content data (CSV or JSON
# lists of records) into the learner store, with preprocessing:
#
#   - the PS4 export's five files by their official names (ingest_dir):
#       students.csv          student_id, cohort / grade, enrollment_date
#       content_catalog.csv   content_id, title, topic, subtopic,
#                             difficulty (1-5), format, duration_minutes
#       assessment_scores.csv student_id, content_id / topic_id, score,
#                             max_score, attempt_number, timestamp
#       engagement_logs.csv   student_id, content_id, event_type,
#                             timestamp, time_spent_seconds
#       topic_mastery.csv     student_id, topic_id, mastery_level (0-1),
#                             last_updated   (reference only, see below)
#     and the earlier names (assessments.csv, engagement.csv, content.csv)
#   - column names are matched case-insensitively, with common aliases
#     (e.g. "learner_id" for student_id, "obtained" for score)
#   - timestamps: ISO-8601, "YYYY-MM-DD HH:MM[:SS]", dates, or Unix seconds
#   - scores clamped to [0, max_score]; rows with max_score <= 0 dropped
#   - an assessment without topic_id gets its content's topic
#   - exact duplicate rows are loaded once (a ref from the row's values)
#   - rows referring to unknown topics or content are reported, not guessed
#   - event types: the store's own (view, start, complete, skip, like,
#     question) and plain synonyms (completed, finished, opened, ...);
#     anything else is rejected, not guessed
#
# Content catalog decisions:
#   - difficulty: the scale is read per file (0-1, 1-5 or 1-10; or given
#     with difficulty_scale) and mapped to the store's 0-1 by value / 5
#     (or / 10), so 1 -> 0.2 (the bundled catalog's easiest), 5 -> 1.0.
#     The file's own value is kept in content.difficulty_raw. A row out
#     of the file's scale is rejected.
#   - topic: an existing topic is found by id, then by name or alias
#     (case-insensitive). A topic the store does not know is created
#     from the file (id = the file's topic_id, or the topic value; name =
#     the topic value), without prerequisites unless a topics file gives
#     them: the official catalog must load in full, and an official topic
#     is a real topic, not an error.
#
# topic_mastery.csv is the dataset's own mastery estimate. It goes to a
# separate table (learner_store.reference_mastery) for evaluation only:
# it never overwrites or feeds computed mastery, which comes only from
# assessment scores (mastery.py).
#
# Every dropped row is counted with its reason, and listed (file, row
# number, reason; the first REJECTED_LIMIT) in the returned report.
# dry_run=True checks and counts everything, then rolls back.
# Nothing is sent anywhere: the data stays in the local store.

import csv
import hashlib
import json
import os
from datetime import datetime, timezone

import learner_store as store
import mastery

ALIASES = {
    "student_id": ("student_id", "learner_id", "user_id", "studentid"),
    "topic_id": ("topic_id", "topic", "skill_id", "skill"),
    "content_id": ("content_id", "item_id", "resource_id", "contentid"),
    "score": ("score", "obtained", "marks", "points"),
    "max_score": ("max_score", "maximum_score", "max_marks", "total", "out_of"),
    "attempt": ("attempt", "attempt_number", "attempt_no"),
    "timestamp": ("timestamp", "taken_at", "at", "time", "date", "created_at"),
    "event_type": ("event_type", "event", "action", "type"),
    "time_spent_s": ("time_spent_s", "time_spent_seconds", "time_spent", "duration_s", "seconds"),
    "kind": ("kind", "assessment_type", "source_type"),
    "enrolled_at": ("enrolled_at", "enrollment_date", "enrolment_date"),
    "duration_min": ("duration_min", "duration_minutes", "duration"),
    "mastery_level": ("mastery_level", "mastery"),
    "last_updated": ("last_updated", "updated_at", "timestamp"),
}

# official file names first, then the names used before
FILES = {
    "students": ("students",),
    "content": ("content_catalog", "content"),
    "topics": ("topics",),
    "assessments": ("assessment_scores", "assessments"),
    "engagement": ("engagement_logs", "engagement"),
    "topic_mastery": ("topic_mastery",),
}

EVENT_SYNONYMS = {
    "viewed": "view", "open": "view", "opened": "view", "access": "view", "accessed": "view",
    "read": "view", "watch": "view", "watched": "view", "reread": "view", "revisit": "view",
    "started": "start", "begin": "start", "play": "start",
    "completed": "complete", "finish": "complete", "finished": "complete", "done": "complete",
    "skipped": "skip", "liked": "like", "asked": "question",
}

SCALES = {"0-1": 1.0, "1-5": 5.0, "1-10": 10.0}
REJECTED_LIMIT = 500


def read_records(path):
    """Rows of a .csv or .json file as dicts with lower-case keys."""

    if path.lower().endswith(".json"):
        data = json.load(open(path, encoding="utf-8"))
        rows = data if isinstance(data, list) else data.get("items") or data.get("records") or []
    else:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
    return [{str(k).strip().lower(): v for k, v in row.items()} for row in rows]


def field(row, name, default=None):
    for key in ALIASES.get(name, (name,)):
        value = row.get(key)
        if value not in (None, ""):
            return value.strip() if isinstance(value, str) else value
    return default


def parse_time(value):
    """ISO-8601 UTC text, or None if the value is not a time."""

    if value in (None, ""):
        return None
    if isinstance(value, (int, float)) or str(value).strip().isdigit():
        return datetime.fromtimestamp(float(value), timezone.utc).isoformat(timespec="seconds")
    text = str(value).strip().replace("Z", "+00:00")
    for parse in (datetime.fromisoformat,
                  lambda t: datetime.strptime(t, "%Y-%m-%d %H:%M:%S"),
                  lambda t: datetime.strptime(t, "%Y-%m-%d %H:%M"),
                  lambda t: datetime.strptime(t, "%Y-%m-%d"),
                  lambda t: datetime.strptime(t, "%d/%m/%Y")):
        try:
            moment = parse(text)
        except ValueError:
            continue
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc).isoformat(timespec="seconds")
    return None


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _ref(source, kind, row):
    digest = hashlib.sha1(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest()[:20]
    return f"{source}:{kind}:{digest}"


def _list(text):
    text = text or ""
    if isinstance(text, list):
        return [str(p).strip() for p in text if str(p).strip()]
    if text.startswith("["):
        return json.loads(text)
    return [p.strip() for p in text.replace(";", ",").split(",") if p.strip()]


def event_type(value):
    """The store's event type for a file's value, or None."""

    text = str(value or "").strip().lower()
    text = EVENT_SYNONYMS.get(text, text)
    return text if text in store.EVENT_TYPES else None


def difficulty_scale(values):
    """
    "0-1", "1-5" or "1-10" for a file's difficulty values: fractions in
    [0, 1] are already the store's scale; otherwise the narrowest scale
    holding at least 80% of the values (the rest are rejected): a 1-10
    file has about half its values above 5, a 1-5 file with a few stray
    values still reads as 1-5.
    """

    values = [v for v in values if v is not None]
    if not values:
        return "0-1"
    if all(0 <= v <= 1 for v in values) and any(v != int(v) for v in values):
        return "0-1"
    for scale, top in (("1-5", 5), ("1-10", 10)):
        if sum(1 <= v <= top for v in values) >= 0.8 * len(values):
            return scale
    return "0-1"


def level_for(difficulty):
    """beginner / intermediate / advanced for a 0-1 difficulty (as in the bundled catalog)."""

    return "beginner" if difficulty < 0.5 else "intermediate" if difficulty < 0.7 else "advanced"


class TopicResolver:
    """Finds a topic by id, then by name or alias, case-insensitively."""

    def __init__(self, topics):
        self.ids, self.lower = set(), {}
        for topic in topics.values():
            self.add(topic["topic_id"], topic.get("name"), topic.get("aliases") or [])

    def add(self, topic_id, name=None, aliases=()):
        self.ids.add(topic_id)
        self.lower.setdefault(str(topic_id).lower(), topic_id)
        for text in [name, *aliases]:
            if text:
                self.lower.setdefault(str(text).strip().lower(), topic_id)

    def __call__(self, value):
        if value in (None, ""):
            return None
        if value in self.ids:
            return value
        return self.lower.get(str(value).strip().lower())


def find_files(directory):
    """{kind: path} for the files of a dataset folder, official names first."""

    found = {}
    names = {name.lower(): name for name in os.listdir(directory)}
    for kind, stems in FILES.items():
        for stem in stems:
            match = next((names[f"{stem}{ext}"] for ext in (".csv", ".json") if f"{stem}{ext}" in names), None)
            if match:
                found[kind] = os.path.join(directory, match)
                break
    return found


def ingest_dir(directory, **options):
    """Loads every known file of a dataset folder (see FILES). Same report as ingest()."""

    files = find_files(directory)
    report = ingest(**files, **options)
    report["files"] = {kind: os.path.basename(path) for kind, path in files.items()}
    return report


def ingest(students=None, assessments=None, engagement=None, content=None, topics=None,
           source="dataset", recompute=True, topic_mastery=None, dry_run=False, scale=None,
           replace_catalog=False):
    """
    Loads the given files (paths; any may be None). Returns a report:
    {"loaded": {table: n}, "dropped": {reason: n}, "students_updated": n,
     "rejected": [{"file", "row", "reason"}], "rejected_total": n,
     "warnings": {reason: n}, "created_topics": n, "difficulty_scale": scale,
     "dry_run": bool}
    scale: the content file's difficulty scale ("0-1", "1-5", "1-10"),
    read from the values when not given. replace_catalog: the content
    and topics files replace the store's catalog (an official catalog
    judged on its own) instead of adding to it.
    """

    report = {"loaded": {}, "dropped": {}, "rejected": [], "rejected_total": 0, "warnings": {},
              "dry_run": bool(dry_run)}

    def drop(reason, path=None, row=None):
        report["dropped"][reason] = report["dropped"].get(reason, 0) + 1
        report["rejected_total"] += 1
        if len(report["rejected"]) < REJECTED_LIMIT:
            report["rejected"].append({"file": os.path.basename(path) if path else None, "row": row,
                                       "reason": reason})

    def warn(reason):
        report["warnings"][reason] = report["warnings"].get(reason, 0) + 1

    with store.bulk() as db:
        try:
            if topics or content:
                _load_catalog(report, drop, warn, content, topics, source, scale, replace_catalog)
            store.ensure_catalog()
            _load_events(report, drop, students, assessments, engagement, source)
            if topic_mastery:
                _load_reference(report, drop, warn, topic_mastery, source)
        finally:
            if dry_run:
                db.rollback()
    if dry_run:
        store._catalog_cache.update(topics=None, content=None)
        report["students_updated"] = len(report.pop("_touched"))
        return report
    if recompute:
        for sid in report.pop("_touched"):
            mastery.refresh(sid)
    else:
        report["students_updated"] = len(report.pop("_touched"))
    return report


def _load_catalog(report, drop, warn, content, topics, source, scale, replace=False):
    catalog = {"topics": [], "content": []}
    resolve = TopicResolver({} if replace else store.topics())
    for row in read_records(topics) if topics else []:
        topic_id = field(row, "topic_id")
        if not topic_id:
            warn("topics: missing topic_id (skipped)")
            continue
        topic = {"topic_id": topic_id, "name": row.get("name") or row.get("topic_name") or topic_id,
                 "subject": row.get("subject"), "prerequisites": _list(row.get("prerequisites")),
                 "aliases": _list(row.get("aliases")),
                 "outcome": row.get("outcome") or row.get("learning_outcome"), "source": source}
        catalog["topics"].append(topic)
        resolve.add(topic_id, topic["name"], topic["aliases"])

    rows = read_records(content) if content else []
    scale = scale or difficulty_scale([_number(r.get("difficulty")) for r in rows])
    top = SCALES[scale]
    report["difficulty_scale"] = scale
    seen, created = set(), 0
    for number, row in enumerate(rows, 1):
        cid = field(row, "content_id")
        raw_topic = row.get("topic_id") or field(row, "topic_id")
        raw_difficulty = _number(row.get("difficulty"))
        if not cid or not raw_topic or raw_difficulty is None:
            drop("content: missing id, topic or difficulty", content, number)
            continue
        if cid in seen:
            drop("content: duplicate content_id", content, number)
            continue
        low = 0.0 if scale == "0-1" else 1.0
        if not low <= raw_difficulty <= top:
            drop(f"content: difficulty outside {scale}", content, number)
            continue
        seen.add(cid)
        topic_id = resolve(raw_topic)
        if topic_id is None:
            # an official topic the store does not know yet: created from the file
            name = (row.get("topic") if row.get("topic_id") and row.get("topic") else None) or raw_topic
            topic_id = str(raw_topic).strip()
            catalog["topics"].append({"topic_id": topic_id, "name": name, "prerequisites": [], "aliases": [],
                                      "source": source})
            resolve.add(topic_id, name)
            created += 1
        difficulty = max(0.0, min(1.0, raw_difficulty / top))
        duration = _number(field(row, "duration_min"))
        if field(row, "duration_min") is not None and not (duration and duration > 0):
            warn("content: unreadable duration (kept without one)")
            duration = None
        catalog["content"].append({
            "content_id": cid, "title": row.get("title") or cid, "topic_id": topic_id,
            "subtopic": row.get("subtopic") or None, "difficulty": round(difficulty, 4),
            "difficulty_raw": raw_difficulty if scale != "0-1" else None,
            "level": row.get("level") or level_for(difficulty),
            "format": (row.get("format") or "").strip().lower() or None,
            "duration_min": int(round(duration)) if duration else None,
            "learning_outcome": row.get("learning_outcome") or None,
            "prerequisites": _list(row.get("prerequisites")),
            "source": source})
    store.load_catalog(catalog, replace=replace, source=source)
    report["loaded"]["topics"] = len(catalog["topics"])
    report["loaded"]["content"] = len(catalog["content"])
    report["created_topics"] = created


def _load_events(report, drop, students, assessments, engagement, source):
    resolve = TopicResolver(store.topics())
    content_topics = {c["content_id"]: c["topic_id"] for c in store.content()}
    touched = set()

    if students:
        n = 0
        for number, row in enumerate(read_records(students), 1):
            sid = field(row, "student_id")
            if not sid:
                drop("student: missing student_id", students, number)
                continue
            store.upsert_student(sid, cohort=row.get("cohort"), grade=row.get("grade"),
                                 enrolled_at=parse_time(field(row, "enrolled_at")),
                                 level=row.get("level"), preferred_format=row.get("preferred_format"),
                                 learning_style=row.get("learning_style"),
                                 minutes_per_day=int(_number(row.get("minutes_per_day")) or 0) or None,
                                 source=source)
            n += 1
        report["loaded"]["students"] = n

    if assessments:
        n = 0
        for number, row in enumerate(read_records(assessments), 1):
            sid, score, top = field(row, "student_id"), _number(field(row, "score")), _number(field(row, "max_score"))
            topic_id = resolve(field(row, "topic_id")) or content_topics.get(field(row, "content_id"))
            when = parse_time(field(row, "timestamp"))
            reason = None
            if not sid:
                reason = "assessment: missing student_id"
            elif score is None or top is None or top <= 0:
                reason = "assessment: missing or invalid score / max_score"
            elif topic_id is None:
                reason = "assessment: unknown topic"
            elif when is None:
                reason = "assessment: missing or unreadable timestamp"
            else:
                store.upsert_student(sid, source=source)
                added = store.add_assessment(
                    sid, topic_id, score, top, kind=str(field(row, "kind", "quiz")).lower(),
                    content_id=field(row, "content_id"), attempt=int(_number(field(row, "attempt")) or 0) or None,
                    taken_at=when, source=source, ref=_ref(source, "assessment", row))
                if added is None:
                    reason = "assessment: duplicate row"
                else:
                    n += 1
                    touched.add(sid)
            if reason:
                drop(reason, assessments, number)
        report["loaded"]["assessments"] = n

    if engagement:
        n = 0
        for number, row in enumerate(read_records(engagement), 1):
            sid, event = field(row, "student_id"), event_type(field(row, "event_type", ""))
            cid = field(row, "content_id")
            when = parse_time(field(row, "timestamp"))
            spent = _number(field(row, "time_spent_s"))
            reason = None
            if not sid or event is None:
                reason = "engagement: missing student_id or unknown event_type"
            elif cid and cid not in content_topics:
                reason = "engagement: unknown content"
            elif when is None:
                reason = "engagement: missing or unreadable timestamp"
            elif spent is not None and spent < 0:
                reason = "engagement: negative time spent"
            else:
                store.upsert_student(sid, source=source)
                added = store.add_engagement(
                    sid, event, content_id=cid,
                    topic_id=content_topics.get(cid) or resolve(field(row, "topic_id")) or field(row, "topic_id"),
                    time_spent_s=spent, at=when, source=source, ref=_ref(source, "engagement", row))
                if added is None:
                    reason = "engagement: duplicate row"
                else:
                    n += 1
            if reason:
                drop(reason, engagement, number)
        report["loaded"]["engagement"] = n

    report["students_updated"] = len(touched)
    report["_touched"] = touched


def _load_reference(report, drop, warn, path, source):
    """topic_mastery.csv -> reference_mastery only (evaluation); computed mastery is not touched."""

    resolve = TopicResolver(store.topics())
    latest = {}
    for number, row in enumerate(read_records(path), 1):
        sid, topic_id = field(row, "student_id"), resolve(field(row, "topic_id"))
        level = _number(field(row, "mastery_level"))
        if not sid:
            drop("topic_mastery: missing student_id", path, number)
        elif topic_id is None:
            drop("topic_mastery: unknown topic", path, number)
        elif level is None or not 0 <= level <= 1:
            drop("topic_mastery: mastery_level missing or outside 0-1", path, number)
        else:
            when = parse_time(field(row, "last_updated"))
            key = (sid, topic_id)
            if key in latest:
                warn("topic_mastery: repeated student and topic (latest kept)")
                if (latest[key][3] or "") > (when or ""):
                    continue
            latest[key] = (sid, topic_id, level, when)
    report["loaded"]["topic_mastery"] = store.save_reference_mastery(list(latest.values()), source)
