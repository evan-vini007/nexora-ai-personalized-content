# ============================================================
# NEXORA - VISUAL LEARNING SLIDES FOR COURSE LESSONS
# ============================================================
#
# Some lessons are understood better with a picture: a class hierarchy, a
# flowchart of a loop, the layers of an architecture, two things side by
# side. For those, course preparation (course_prep.py) builds a short slide
# deck from the lesson after it was verified; other lessons have none.
#
# Selective: a deck is built only when the lesson yields a structured,
# grounded picture (visuals.build_visual: hierarchy, pipeline, timeline,
# table split, memory, layers, comparison, cycle, journey, flowchart). A
# generic concept map or a "key ideas" card is not enough: that lesson is
# read as text. A deck also needs MIN_SLIDES slides with content.
#
# No new facts: every slide's text is cut from the verified lesson itself
# (its sections, lists, code, tables and summary) or from the curriculum
# (title, objectives); the picture's labels are grounded in the lesson by
# visuals.ground. Each deck stores the hash of the lesson text it came
# from, so a changed lesson makes it stale (course_prep.py).
#
# Slide kinds, used only when the lesson has the material:
#   title, objectives, concept, diagram, steps, example, comparison,
#   application, revision

import hashlib
import re

import visuals

STRUCTURED = ("hierarchy", "pipeline", "timeline", "table_split", "memory", "layers", "comparison", "cycle",
              "journey", "flowchart")
MIN_SLIDES = 4                 # title + diagram + at least two slides of the lesson's own content
MAX_POINTS = 5
MAX_POINT_CHARS = 220

HEADING = re.compile(r"^#{1,4}\s+(.+?)\s*$", re.MULTILINE)
CODE = re.compile(r"```[a-zA-Z0-9+#-]*\n(.*?)```", re.DOTALL)
TABLE = re.compile(r"((?:^\|.*\|\s*$\n?){3,})", re.MULTILINE)
LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.+)$", re.MULTILINE)
NUMBERED = re.compile(r"^\s*\d+[.)]\s+(.+)$", re.MULTILINE)

APPLICATION = re.compile(r"\b(real[- ]world|practical|application|use cases?|where .* used|in practice|uses)\b",
                         re.IGNORECASE)
REVISION = re.compile(r"\b(key takeaways?|summary|recap|revision|remember|in short|conclusion)\b", re.IGNORECASE)
EXAMPLE = re.compile(r"\b(example|code|walkthrough|try it)\b", re.IGNORECASE)
STEPS = re.compile(r"\b(steps?|how .* works|process|procedure|flow|stages?)\b", re.IGNORECASE)
SKIP = re.compile(r"\b(learning guidance|personali[sz]ed connection|your story|visual representation)\b",
                  re.IGNORECASE)


def text_hash(text):
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()[:32]


def _plain(text):
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*|__([^_]+)__", lambda m: m.group(1) or m.group(2), text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _clip(text, limit=MAX_POINT_CHARS):
    text = _plain(text)
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut.rstrip(",;:") + "…"


def sections(lesson):
    """[(heading or "", body)] of a Markdown lesson, the text before the first heading first."""

    parts, last, heading = [], 0, ""
    for match in HEADING.finditer(lesson):
        parts.append((heading, lesson[last:match.start()]))
        heading, last = _plain(match.group(1)), match.end()
    parts.append((heading, lesson[last:]))
    return [(h, b.strip()) for h, b in parts if b.strip()]


def _sentences(body, limit=3):
    prose = CODE.sub(" ", TABLE.sub(" ", body))
    prose = "\n".join(line for line in prose.splitlines() if not LIST_ITEM.match(line))
    found = [s.strip() for s in re.split(r"(?<=[.!?])\s+", _plain(prose)) if len(s.split()) >= 5]
    return [_clip(s) for s in found[:limit]]


def _items(body, pattern=LIST_ITEM, limit=MAX_POINTS):
    return [_clip(item) for item in pattern.findall(CODE.sub(" ", body)) if len(item.split()) >= 2][:limit]


def _table(body):
    match = TABLE.search(body)
    if not match:
        return None
    rows = [[_plain(cell) for cell in line.strip().strip("|").split("|")]
            for line in match.group(1).strip().splitlines()]
    rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in r)]
    if len(rows) < 2 or len(rows[0]) < 2:
        return None
    width = len(rows[0])
    return {"header": rows[0], "rows": [(r + [""] * width)[:width] for r in rows[1:7]]}


def _code(body, language_hint=""):
    match = CODE.search(body)
    if not match:
        return None
    code = match.group(1).rstrip()
    lines = code.splitlines()
    if len(lines) > 24:
        code = "\n".join(lines[:24]) + "\n…"
    return {"code": code, "language": language_hint}


def _language(lesson):
    match = re.search(r"```([a-zA-Z0-9+#-]+)\n", lesson)
    return match.group(1).lower() if match else ""


def build_deck(lesson, title, objectives, question, subject, llm=None, course_title=""):
    """
    The slide deck of one verified lesson, or None when a deck would not
    help (no structured picture, or too little to put on slides). Never
    raises for a bad picture; the caller decides on errors.
    """

    lesson = str(lesson or "")
    if not lesson.strip():
        return None
    visual = visuals.build_visual(lesson, question, subject=subject, llm=llm)
    if not visual.get("available") or visual.get("kind") not in STRUCTURED:
        return None

    parts = [(h, b) for h, b in sections(lesson) if not SKIP.search(h)]
    used = set()

    def take(pattern):
        for index, (heading, body) in enumerate(parts):
            if index not in used and heading and pattern.search(heading):
                used.add(index)
                return heading, body
        return None

    slides = [{"kind": "title", "title": title, "subtitle": course_title}]
    if objectives:
        slides.append({"kind": "objectives", "title": "What you will learn",
                       "points": [_clip(o) for o in objectives[:MAX_POINTS]]})

    concept = next(((i, h, b) for i, (h, b) in enumerate(parts) if _sentences(b)), None)
    if concept:
        used.add(concept[0])
        slides.append({"kind": "concept", "title": concept[1] or title, "points": _sentences(concept[2])})

    slides.append({"kind": "diagram", "title": visual.get("title") or title, "visual": visual,
                   "caption": visual.get("reason") or ""})

    steps = take(STEPS)
    if steps:
        points = _items(steps[1], NUMBERED) or _items(steps[1]) or _sentences(steps[1], MAX_POINTS)
        if points:
            slides.append({"kind": "steps", "title": steps[0], "points": points})

    language = _language(lesson)
    example = take(EXAMPLE)
    code = _code(example[1], language) if example else None
    if example is None or code is None:
        for heading, body in parts:
            code = _code(body, language)
            if code:
                example = (heading or "Example", body)
                break
    if example and code:
        slides.append({"kind": "example", "title": example[0] if EXAMPLE.search(example[0] or "") else "Example",
                       **code, "points": _sentences(example[1], 2)})
    elif example:
        points = _sentences(example[1], 3)
        if points:
            slides.append({"kind": "example", "title": example[0], "points": points})

    for heading, body in parts:
        table = _table(body)
        if table:
            slides.append({"kind": "comparison", "title": heading or "Comparison", "table": table})
            break

    application = take(APPLICATION)
    if application:
        points = _items(application[1]) or _sentences(application[1])
        if points:
            slides.append({"kind": "application", "title": application[0], "points": points})

    revision = take(REVISION)
    if revision:
        points = _items(revision[1]) or _sentences(revision[1], MAX_POINTS)
        if points:
            slides.append({"kind": "revision", "title": "Quick revision", "points": points})

    if len(slides) < MIN_SLIDES:
        return None
    for number, slide in enumerate(slides, 1):
        slide["n"] = number
    return {"version": text_hash(lesson), "count": len(slides), "slides": slides,
            "visual_kind": visual.get("kind"), "visual_method": visual.get("method")}


def lesson_words(lesson):
    return set(re.findall(r"[a-z0-9]+", _plain(CODE.sub(" ", lesson)).lower()))


def unsupported_text(deck, lesson):
    """
    Test aid and safety check: slide text that is not taken from the lesson
    (title/objectives/subtitle slides come from the curriculum and are left
    out). Returns the offending strings.
    """

    text = _plain(lesson)
    found = []
    for slide in deck.get("slides", []):
        if slide["kind"] in ("title", "objectives", "diagram"):
            continue
        for point in slide.get("points", []):
            core = point.rstrip("…").strip()
            if core and core not in text:
                found.append(point)
    return found
