# ============================================================
# NEXORA - LEARNER DATA INGESTION AND PREPROCESSING (PS4)
# ============================================================
#
# Loads learner, assessment, engagement and content data (CSV or JSON
# lists of records) into the learner store, with preprocessing:
#
#   - column names are matched case-insensitively, with common aliases
#     (e.g. "learner_id" for student_id, "obtained" for score)
#   - timestamps: ISO-8601, "YYYY-MM-DD HH:MM[:SS]", dates, or Unix seconds
#   - scores clamped to [0, max_score]; rows with max_score <= 0 dropped
#   - an assessment without topic_id gets its content's topic
#   - exact duplicate rows are loaded once (a ref from the row's values)
#   - rows referring to unknown topics or content are reported, not guessed
#
# Every dropped row is counted with its reason in the returned report.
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
    "time_spent_s": ("time_spent_s", "time_spent", "duration_s", "seconds"),
    "kind": ("kind", "assessment_type", "source_type"),
}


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


def ingest(students=None, assessments=None, engagement=None, content=None, topics=None,
           source="dataset", recompute=True):
    """
    Loads the given files (paths; any may be None). Returns a report:
    {"loaded": {table: n}, "dropped": {reason: n}, "students_updated": n}
    """

    report = {"loaded": {}, "dropped": {}}

    def drop(reason):
        report["dropped"][reason] = report["dropped"].get(reason, 0) + 1

    if topics or content:
        catalog = {"topics": [], "content": []}
        for row in read_records(topics) if topics else []:
            prereqs = row.get("prerequisites") or ""
            catalog["topics"].append({
                "topic_id": field(row, "topic_id"), "name": row.get("name") or field(row, "topic_id"),
                "subject": row.get("subject"),
                "prerequisites": json.loads(prereqs) if prereqs.startswith("[") else
                [p.strip() for p in prereqs.replace(";", ",").split(",") if p.strip()],
                "aliases": [], "outcome": row.get("outcome") or row.get("learning_outcome"), "source": source})
        for row in read_records(content) if content else []:
            difficulty = _number(row.get("difficulty"))
            if not field(row, "content_id") or not field(row, "topic_id") or difficulty is None:
                drop("content: missing id, topic or difficulty")
                continue
            if difficulty > 1:          # 1-5 or 1-10 scales -> 0-1
                difficulty = difficulty / (5 if difficulty <= 5 else 10)
            prereqs = row.get("prerequisites") or ""
            catalog["content"].append({
                "content_id": field(row, "content_id"), "title": row.get("title") or field(row, "content_id"),
                "topic_id": field(row, "topic_id"), "subtopic": row.get("subtopic"),
                "difficulty": max(0.0, min(1.0, difficulty)), "format": row.get("format"),
                "duration_min": int(_number(row.get("duration_min") or row.get("duration")) or 0) or None,
                "learning_outcome": row.get("learning_outcome"),
                "prerequisites": [p.strip() for p in prereqs.replace(";", ",").split(",") if p.strip()],
                "source": source})
        known = set(store.topics()) | {t["topic_id"] for t in catalog["topics"]}
        for item in catalog["content"]:
            if item["topic_id"] not in known:
                catalog["topics"].append({"topic_id": item["topic_id"], "name": item["topic_id"],
                                          "prerequisites": [], "aliases": [], "source": source})
                known.add(item["topic_id"])
        store.load_catalog(catalog, source=source)
        report["loaded"]["topics"] = len(catalog["topics"])
        report["loaded"]["content"] = len(catalog["content"])

    store.ensure_catalog()
    with store.bulk():
        _load_events(report, drop, students, assessments, engagement, source)
    if recompute:
        for sid in report.pop("_touched"):
            mastery.refresh(sid)
    else:
        report["students_updated"] = len(report.pop("_touched"))
    return report


def _load_events(report, drop, students, assessments, engagement, source):
    topic_ids = set(store.topics())
    content_topics = {c["content_id"]: c["topic_id"] for c in store.content()}
    touched = set()

    if students:
        n = 0
        for row in read_records(students):
            sid = field(row, "student_id")
            if not sid:
                drop("student: missing student_id")
                continue
            store.upsert_student(sid, cohort=row.get("cohort"), grade=row.get("grade"),
                                 enrolled_at=parse_time(row.get("enrolled_at") or row.get("enrollment_date")),
                                 level=row.get("level"), preferred_format=row.get("preferred_format"),
                                 learning_style=row.get("learning_style"),
                                 minutes_per_day=int(_number(row.get("minutes_per_day")) or 0) or None,
                                 source=source)
            n += 1
        report["loaded"]["students"] = n

    if assessments:
        n = 0
        for row in read_records(assessments):
            sid, score, top = field(row, "student_id"), _number(field(row, "score")), _number(field(row, "max_score"))
            topic_id = field(row, "topic_id") or content_topics.get(field(row, "content_id"))
            when = parse_time(field(row, "timestamp"))
            if not sid:
                drop("assessment: missing student_id")
            elif score is None or top is None or top <= 0:
                drop("assessment: missing or invalid score / max_score")
            elif topic_id not in topic_ids:
                drop("assessment: unknown topic")
            elif when is None:
                drop("assessment: missing or unreadable timestamp")
            else:
                store.upsert_student(sid, source=source)
                added = store.add_assessment(
                    sid, topic_id, score, top, kind=field(row, "kind", "quiz"),
                    content_id=field(row, "content_id"), attempt=int(_number(field(row, "attempt")) or 0) or None,
                    taken_at=when, source=source, ref=_ref(source, "assessment", row))
                if added is None:
                    drop("assessment: duplicate row")
                else:
                    n += 1
                    touched.add(sid)
        report["loaded"]["assessments"] = n

    if engagement:
        n = 0
        for row in read_records(engagement):
            sid, event = field(row, "student_id"), str(field(row, "event_type", "")).lower()
            cid = field(row, "content_id")
            when = parse_time(field(row, "timestamp"))
            if not sid or event not in store.EVENT_TYPES:
                drop("engagement: missing student_id or unknown event_type")
            elif cid and cid not in content_topics:
                drop("engagement: unknown content")
            elif when is None:
                drop("engagement: missing or unreadable timestamp")
            else:
                store.upsert_student(sid, source=source)
                added = store.add_engagement(
                    sid, event, content_id=cid, topic_id=content_topics.get(cid) or field(row, "topic_id"),
                    time_spent_s=_number(field(row, "time_spent_s")), at=when, source=source,
                    ref=_ref(source, "engagement", row))
                if added is None:
                    drop("engagement: duplicate row")
                else:
                    n += 1
        report["loaded"]["engagement"] = n

    report["students_updated"] = len(touched)
    report["_touched"] = touched
