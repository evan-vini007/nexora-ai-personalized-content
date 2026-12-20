# ============================================================
# NEXORA - CURATED LESSONS AND LEARNING ACTIVITIES (event mode)
# ============================================================
#
# Concise lessons written and reviewed by the NEXORA team, stored in
# data/curated/<course_id>.json, so a course can be studied without the
# language model: opening one makes no model call. They are NOT checked
# by NEXORA's verifier, and every place that shows them says so
# (source "curated", verification "not_verified"); prepared lessons
# (course_prep.py, written and verified by the pipeline) are preferred
# where they exist.
#
# File format (one per course):
#   {"course_id": ..., "lessons": [
#      {"module_id", "lesson_id", "title", "intro", "objectives": [...],
#       "explanation": markdown, "key_points": [...],
#       "examples": [{"title", "text", "code"?, "language"?}],
#       "application", "summary": [...],
#       "activity": {"question", "options": [...], "answer_index", "explanation"},
#       "slides": [slide, ...]   optional, same kinds as slides.py
#      },
#      {"module_id", "lesson_id", "activity": {...}}   an activity only, for a
#                                                      prepared lesson without one
#   ]}
#
# Learning activity of a lesson: its curated activity, else the first
# question of its prepared (verified) quiz. A lesson with an activity is
# completed only after the activity was answered correctly.

import glob
import json
import os

import slides as slide_tools

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CURATED_DIR = os.environ.get("NEXORA_CURATED_DIR", os.path.join(ROOT, "data", "curated"))
CURATED_PREFIX = "curated:"

_cache = {"key": None, "lessons": {}}


def _files_key():
    files = sorted(glob.glob(os.path.join(CURATED_DIR, "*.json")))
    return tuple((f, os.path.getmtime(f)) for f in files)


def _load():
    key = _files_key()
    if _cache["key"] == key:
        return _cache["lessons"]
    lessons = {}
    for path, _ in key:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        course_id = data["course_id"]
        for item in data.get("lessons", []):
            lessons[(course_id, item["module_id"], item["lesson_id"])] = item
    _cache.update(key=key, lessons=lessons)
    return lessons


def lesson(course_id, module_id, lesson_id):
    """The curated lesson (with content), or None."""
    item = _load().get((course_id, module_id, lesson_id))
    return item if item and item.get("explanation") else None


def course_lessons(course_id):
    """{(module_id, lesson_id)} of the course's curated lessons with content."""
    return {(m, l) for (c, m, l), item in _load().items() if c == course_id and item.get("explanation")}


def markdown(item):
    """The lesson as one Markdown text, in the order of the event lesson format."""
    parts = [f"## {item['title']}", item.get("intro", "")]
    if item.get("objectives"):
        parts.append("### Learning objectives\n" + "\n".join(f"- {o}" for o in item["objectives"]))
    parts.append("### Explanation\n" + item["explanation"])
    if item.get("key_points"):
        parts.append("### Key points\n" + "\n".join(f"- {p}" for p in item["key_points"]))
    for example in item.get("examples", []):
        block = f"### Example: {example['title']}\n{example.get('text', '')}"
        if example.get("code"):
            block += f"\n\n```{example.get('language', '')}\n{example['code'].rstrip()}\n```"
        parts.append(block)
    if item.get("application"):
        parts.append("### Where it is used\n" + item["application"])
    if item.get("summary"):
        parts.append("### Quick revision\n" + "\n".join(f"- {s}" for s in item["summary"]))
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


def interaction_id(course_id, module_id, lesson_id):
    return f"{CURATED_PREFIX}{course_id}:{module_id}:{lesson_id}"


def parse_id(value):
    """(course_id, module_id, lesson_id) of a curated interaction id, or None."""
    if not isinstance(value, str) or not value.startswith(CURATED_PREFIX):
        return None
    parts = value[len(CURATED_PREFIX):].split(":")
    return tuple(parts) if len(parts) == 3 else None


def interaction(course_id, module_id, lesson_id):
    """
    The lesson in the shape the lesson page renders (one level, no
    verification report), or None. Not saved to the learner's history: the
    curated file is its permanent record.
    """
    item = lesson(course_id, module_id, lesson_id)
    if item is None:
        return None
    text = markdown(item)
    return {
        "interaction_id": interaction_id(course_id, module_id, lesson_id),
        "topic": item["title"], "status": "success", "levels": ["beginner"], "selected_level": "beginner",
        "variants": {"beginner": {"status": "ready", "content": {"success": True, "content": text}}},
        "curated_lesson": {"course_id": course_id, "module_id": module_id, "lesson_id": lesson_id,
                           "source": "curated", "verification": "not_verified",
                           "note": "Written and reviewed by the NEXORA team; not checked by NEXORA's verifier."},
    }


def deck(course_id, module_id, lesson_id, course_title=""):
    """The curated slide deck of a lesson ({version, count, slides}), or None."""
    item = lesson(course_id, module_id, lesson_id)
    if not item or not item.get("slides"):
        return None
    slides = []
    for n, slide in enumerate(item["slides"], 1):
        slide = dict(slide)
        if slide.get("kind") == "title" and not slide.get("subtitle"):
            slide["subtitle"] = course_title
        if slide.get("kind") == "diagram" and slide.get("visual"):
            slide["visual"] = {"available": True, "title": slide.get("title"), **slide["visual"]}
        slide["n"] = n
        slides.append(slide)
    return {"version": slide_tools.text_hash(json.dumps(slides, sort_keys=True)), "count": len(slides),
            "slides": slides, "source": "curated"}


def activity(course_id, module_id, lesson_id, prepared_quiz=None):
    """
    The lesson's learning activity {question, options, answer_index,
    explanation, source} or None: the curated one, else the first question
    of the prepared, verified quiz.
    """
    item = _load().get((course_id, module_id, lesson_id))
    if item and item.get("activity"):
        return {**item["activity"], "source": "curated"}
    for question in (prepared_quiz or {}).get("questions", []):
        if question.get("options") and isinstance(question.get("answer_index"), int):
            return {"question": question["question"], "options": question["options"],
                    "answer_index": question["answer_index"], "explanation": question.get("explanation", ""),
                    "source": "prepared_quiz"}
    return None


def public(found):
    """An activity without its answer (sent before the learner answers)."""
    return None if found is None else {k: v for k, v in found.items() if k not in ("answer_index", "explanation")}
