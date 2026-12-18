# ============================================================
# NEXORA - VISUAL EXPLANATIONS
# ============================================================
#
# A picture chosen for the concept, not always a flowchart. For one
# answer:
#
#   1. choose the visual: the local model picks the format that explains
#      THIS answer best, with its reason (choose_type). Without the model,
#      structural cues of the question and answer decide (rules_type):
#      a comparison, a hierarchy, numbered times, a decomposed table...
#      These are cues about the shape of the explanation, never fixed
#      topic-to-picture pairs.
#   2. draft it: the model fills the chosen format's fields (DRAFTS) from
#      the answer, in short labels.
#   3. ground it: every label must be supported by the answer's own words
#      (the same test as diagram.py); a number must appear in the answer.
#      What is not supported is removed; a draft that loses too much is
#      not used. The picture never adds facts: its facts are the answer's,
#      which the verification pipeline checks.
#   4. fall back, never blank: the flowchart or concept map of diagram.py,
#      then a "key ideas" card built from the answer's own headings and
#      highlighted terms.
#
# The pictures are drawn in the browser as SVG (nexora-visual.js), with
# real text labels - readable, searchable, and offered as text too. No
# image-generation model is used (see docs: 4 GB GPU, labels).
#
# Formats: hierarchy, pipeline, timeline, table_split, memory, layers,
# comparison, cycle, journey, plus diagram.py's flowchart and concept.
#
# Bounded: one call to choose, one to draft (each skipped when the
# deadline, config.VISUAL_DEADLINE_S, would be passed); results are cached
# per answer in memory and saved with the answer by the caller.

import copy
import hashlib
import json
import re
import threading
import time
from collections import OrderedDict

import config
import diagram
from diagram import (GROUNDING_THRESHOLD, MAX_REMOVED_SHARE, _answer_stems, _content_words, _plain, _shorten,
                     _stem, _supported)
from llm import LLMUnavailable

DIAGRAM_KINDS = ("flowchart", "concept")
FORMATS = {
    "hierarchy": "a parent and its children, each with its own members (for example a class and its subclasses, "
                 "a category and its kinds)",
    "pipeline": "inputs going into a process and the outputs that come out (for example a function's parameters, "
                "its body and its return value)",
    "timeline": "items placed on a time axis with start and end numbers (for example processes on a CPU over "
                "time); only when the explanation gives the numbers",
    "table_split": "one table split into smaller related tables (for example normalization)",
    "memory": "regions stacked in memory, each with what it holds (for example stack and heap)",
    "layers": "layers of a system from top to bottom (for example frontend, backend, database; network layers)",
    "comparison": "two things side by side with their differences and what they share",
    "cycle": "steps that repeat in a circle (for example a natural cycle or a loop of activity)",
    "journey": "the stages a user goes through, what they do and how they feel",
    "flowchart": "a sequence of steps or decisions (a procedure or an algorithm)",
    "concept": "the main idea connected to its parts and related ideas",
}
TYPES = tuple(FORMATS)
FEELINGS = ("positive", "neutral", "negative")
MAX_LABEL_WORDS = 7
CACHE_SIZE = 128

_cache = OrderedDict()
_cache_lock = threading.Lock()


def _list(value, limit):
    return [v for v in (value if isinstance(value, list) else []) if v not in (None, "")][:limit]


# ------------------------------------------------------------
# 1. CHOOSING THE FORMAT
# ------------------------------------------------------------

CHOOSE_SCHEMA = {
    "type": "object",
    "properties": {"type": {"type": "string", "enum": list(TYPES)}, "reason": {"type": "string"}},
    "required": ["type", "reason"],
}
CHOOSE_SYSTEM = ("You choose the picture that best helps a student understand an explanation. Reply with JSON "
                 "only: {\"type\": ..., \"reason\": ...}. The formats:\n"
                 + "\n".join(f"- {name}: {text}" for name, text in FORMATS.items())
                 + "\nChoose the format that matches how the explanation is organised. reason: one short sentence.")

CUES = [
    ("comparison", r"\b(vs\.?|versus|differ(s|ent|ence|ences)?|compared? (to|with)|comparison|contrast)\b"),
    ("timeline", r"\b(gantt|time quantum|burst time|arrival time|round robin|fcfs|sjf|timeline|chronolog\w*)\b"),
    ("table_split", r"\b(normali[sz]\w*|[123]nf|bcnf|decompos\w*|split (the|a|into) tables?)\b"),
    ("hierarchy", r"\b(inherit\w*|subclass\w*|superclass\w*|extends|parent class|child class|taxonom\w*|hierarch\w*)\b"),
    ("memory", r"\b(stack and (the )?heap|heap memory|stack memory|address space|memory layout|virtual memory|paging)\b"),
    ("layers", r"\b(layers?|tiers?|front-?end.*back-?end|osi model|architecture)\b"),
    ("journey", r"\b(user journey|journey map|personas?|usability test\w*|user flow)\b"),
    ("cycle", r"\b(cycle|cyclic|repeats? (again|continuously)|loop back)\b"),
    ("pipeline", r"\b(parameters?|arguments?|returns?|input.{0,30}output|takes .{0,40} and (gives|produces))\b"),
]


def cue_type(question, answer):
    """A specific format a structural cue of the question (then the answer) points to, or None."""

    for text in (question, answer[:1500]):
        for kind, pattern in CUES:
            if re.search(pattern, text or "", re.IGNORECASE):
                return kind
    return None


def rules_type(question, answer, understanding=None):
    """A format from structural cues; without one, diagram.py's flowchart or concept map."""

    cue = cue_type(question, answer)
    if cue:
        return cue, "chosen from how the question and answer are organised"
    return diagram.choose_kind(question, answer, understanding), "chosen from how the answer is organised"


def _chat(llm, messages, deadline_s, **kwargs):
    """A model call limited to the visual's remaining time (when the backend supports it)."""

    try:
        return llm.chat(messages, deadline_s=deadline_s, **kwargs)
    except TypeError as error:
        if "deadline_s" not in str(error):
            raise
        return llm.chat(messages, **kwargs)


class _Limited:
    """The model with every call limited to the time left before `until`."""

    def __init__(self, llm, until):
        self._llm, self._until = llm, until
        self.name, self.model = getattr(llm, "name", ""), getattr(llm, "model", "")

    def __getattr__(self, attr):
        return getattr(self._llm, attr)

    def chat(self, messages, **kwargs):
        return _chat(self._llm, messages, max(1.0, self._until - time.perf_counter()), **kwargs)


def _clip(text, limit):
    """At most `limit` characters, cut at a word and marked with an ellipsis."""

    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _words(text):
    return re.findall(r"[a-z0-9+#]+", (text or "").lower())


def topic_parent(visual, question, subject, answer):
    """The name of a hierarchy's parent when it is the topic itself, not a class or category in it."""

    name = (visual or {}).get("parent", {}).get("name", "")
    words = _words(name)
    if not words:
        return None
    heading = re.search(r"^#{1,4}\s+(.+)$", answer, re.MULTILINE)
    same = {" ".join(_words(subject)), " ".join(_words(heading.group(1) if heading else ""))}
    from_question = len(words) >= 2 and set(words) <= set(_words(question)) | set(_words(subject))
    return name if " ".join(words) in same or from_question else None


def named_things(answer, topic):
    """Names the explanation uses for things (classes, categories): capitalised mid-sentence words and code names."""

    text = re.sub(r"```.*?```", " ", answer, flags=re.DOTALL)
    found = re.findall(r"(?<=[a-z0-9,;:)*] )([A-Z][A-Za-z0-9_]{1,30})\b", text)
    found += re.findall(r"`([A-Za-z_][A-Za-z0-9_]{1,30})`", text)
    skip = set(_words(topic)) | {"i", "a", "an", "the", "it", "this", "that", "these", "every", "each"}
    names, seen = [], set()
    for name in found:
        if name.lower() not in skip and name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    return names[:12]


def rebase(visual, question, subject, answer, llm, deadline_s=None):
    """A hierarchy drafted again with its names limited to the things the explanation names (or None)."""

    topic = topic_parent(visual, question, subject, answer) or ""
    names = named_things(answer, topic)
    if len(names) < 3:
        return None
    schema = copy.deepcopy(DRAFTS["hierarchy"][0])
    schema["properties"]["parent"]["properties"]["name"]["enum"] = names
    schema["properties"]["children"]["items"]["properties"]["name"]["enum"] = names
    try:
        data = draft("hierarchy", question, answer, llm, deadline_s=deadline_s, schema=schema)
    except Exception:  # noqa: BLE001 - no rebuild, the simpler picture follows
        return None
    rebuilt, grounding = ground("hierarchy", data, answer)
    if rebuilt is None or topic_parent(rebuilt, question, subject, answer):
        return None
    return rebuilt, grounding


def choose_type(question, answer, llm, deadline_s=None):
    result = _chat(llm, [{"role": "system", "content": CHOOSE_SYSTEM},
                         {"role": "user", "content": f"Question: {question}\n\nExplanation:\n{answer[:2500]}"}],
                   deadline_s, temperature=0.0, max_tokens=120, json_schema=CHOOSE_SCHEMA)
    data = json.loads(result.text)
    kind = data.get("type")
    if kind not in TYPES:
        raise LLMUnavailable("the model chose an unknown format")
    return kind, _clip(_plain(data.get("reason") or ""), 160)


# ------------------------------------------------------------
# 2. DRAFTING THE FORMAT
# ------------------------------------------------------------

def _str_list(max_items):
    return {"type": "array", "items": {"type": "string"}, "maxItems": max_items}


def _named(max_items, field="members"):
    return {"type": "object", "properties": {"name": {"type": "string"}, field: _str_list(max_items)},
            "required": ["name", field]}


DRAFTS = {
    "hierarchy": ({"type": "object", "properties": {"parent": _named(5), "children": {"type": "array", "items": _named(4),
                   "maxItems": 5}}, "required": ["parent", "children"]},
                  "parent: the general thing (name, and its members: fields, methods or properties it has); "
                  "children: the more specific things that come from it, each with its own extra members."),
    "pipeline": ({"type": "object", "properties": {"inputs": _str_list(4), "steps": _str_list(5),
                  "outputs": _str_list(3)}, "required": ["inputs", "steps", "outputs"]},
                 "inputs: what goes in; steps: what happens to it, in order; outputs: what comes out."),
    "timeline": ({"type": "object", "properties": {"unit": {"type": "string"}, "rows": {"type": "array", "maxItems": 10,
                  "items": {"type": "object", "properties": {"label": {"type": "string"}, "start": {"type": "number"},
                                                             "end": {"type": "number"}},
                            "required": ["label", "start", "end"]}}}, "required": ["unit", "rows"]},
                 "rows: each item on the time axis with its start and end, using only numbers written in the "
                 "explanation; unit: the time unit (for example ms)."),
    "table_split": ({"type": "object", "properties": {"before": _named(8, "columns"), "after": {"type": "array",
                     "items": _named(6, "columns"), "maxItems": 4}}, "required": ["before", "after"]},
                    "before: the original table (name and its columns); after: the smaller tables it is split into."),
    "memory": ({"type": "object", "properties": {"regions": {"type": "array", "items": _named(4, "items"),
                "maxItems": 6}}, "required": ["regions"]},
               "regions: the memory areas from top to bottom, each with what it holds."),
    "layers": ({"type": "object", "properties": {"layers": {"type": "array", "maxItems": 7, "items": {"type": "object",
                "properties": {"name": {"type": "string"}, "detail": {"type": "string"}},
                "required": ["name", "detail"]}}}, "required": ["layers"]},
               "layers: from top (closest to the user) to bottom, each with a short detail of what it does."),
    "comparison": ({"type": "object", "properties": {"left": _named(5, "points"), "right": _named(5, "points"),
                    "shared": _str_list(4)}, "required": ["left", "right", "shared"]},
                   "left and right: the two things, each with the points where it differs; shared: what both have."),
    "cycle": ({"type": "object", "properties": {"steps": _str_list(8)}, "required": ["steps"]},
              "steps: the stages of the cycle in order (the last leads back to the first)."),
    "journey": ({"type": "object", "properties": {"stages": {"type": "array", "maxItems": 7, "items": {"type": "object",
                 "properties": {"name": {"type": "string"}, "action": {"type": "string"},
                                "feeling": {"type": "string", "enum": list(FEELINGS)}},
                 "required": ["name", "action", "feeling"]}}}, "required": ["stages"]},
                "stages: in order, each with what the user does and whether it feels positive, neutral or negative."),
}


def draft(kind, question, answer, llm, deadline_s=None, schema=None):
    schema, guide = schema or DRAFTS[kind][0], DRAFTS[kind][1]
    system = (f"You turn an explanation into a {kind.replace('_', ' ')} picture for a student. Reply with JSON only. "
              f"{guide} Every label at most {MAX_LABEL_WORDS} words, taken from the explanation's own wording. "
              "Do not add anything the explanation does not say.")
    result = _chat(llm, [{"role": "system", "content": system},
                         {"role": "user", "content": f"Question: {question}\n\nExplanation:\n{answer[:3500]}"}],
                   deadline_s, temperature=0.1, max_tokens=700, json_schema=schema)
    data = json.loads(result.text)
    if not isinstance(data, dict):
        raise LLMUnavailable("the draft was not an object")
    return data


# ------------------------------------------------------------
# 3. GROUNDING
# ------------------------------------------------------------

class _Grounder:
    """Keeps labels the answer supports; counts what it removes."""

    def __init__(self, answer):
        # snake_case names are words here: the Markdown cleaner would read
        # "order_id, customer_name" as italics and merge the words
        answer = str(answer or "").replace("_", " ")
        self.stems = _answer_stems(answer)
        self.numbers = set(re.findall(r"\d+(?:\.\d+)?", _plain(answer)))
        self.checked = 0
        self.removed = []

    def label(self, text):
        label = _shorten(" ".join(str(text or "").split()[:MAX_LABEL_WORDS + 3]))
        if not label:
            return None
        self.checked += 1
        if _supported(label.replace("_", " "), self.stems) >= GROUNDING_THRESHOLD:
            return label
        self.removed.append(label)
        return None

    def labels(self, values, limit):
        return [x for x in (self.label(v) for v in _list(values, limit)) if x]

    def number(self, value):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        text = str(int(number)) if number == int(number) else str(number)
        return number if text in self.numbers else None


def _named_group(g, item, field, limit):
    if not isinstance(item, dict):
        return None
    name = g.label(item.get("name"))
    return {"name": name, field: g.labels(item.get(field), limit)} if name else None


NEGATION = re.compile(r"\b(?:no|not|without|never|cannot|non)\b|n't\b", re.IGNORECASE)


def _point_key(label):
    """
    A comparison point's words, "both" aside, and whether it is negated
    ("no connection setup" is the opposite of "connection setup", not the
    same point).
    """

    return (frozenset(_stem(w) for w in _content_words(label) if w != "both"),
            bool(NEGATION.search(label)))


def _same_point(point, shared):
    """A side's point says what a shared point says ("runs on IP", "both run on top of IP")."""

    (a, negated_a), (b, negated_b) = _point_key(point), _point_key(shared)
    return negated_a == negated_b and bool(a) and (a <= b or b <= a)


def ground(kind, data, answer):
    """(visual, notes) or (None, notes) when too little survives (see the header)."""

    g = _Grounder(answer)
    visual = None
    if kind == "hierarchy":
        parent = _named_group(g, data.get("parent"), "members", 5)
        children = [c for c in (_named_group(g, c, "members", 4) for c in _list(data.get("children"), 5)) if c]
        if parent:
            # a child listed among the parent's members is a child, not a member
            names = {c["name"].lower() for c in children}
            parent["members"] = [m for m in parent["members"] if m.lower() not in names]
            children = [c for c in children if c["name"].lower() != parent["name"].lower()]
        if parent and children:
            visual = {"parent": parent, "children": children}
    elif kind == "pipeline":
        inputs, steps, outputs = (g.labels(data.get("inputs"), 4), g.labels(data.get("steps"), 5),
                                  g.labels(data.get("outputs"), 3))
        if steps and (inputs or outputs):
            visual = {"inputs": inputs, "steps": steps, "outputs": outputs}
    elif kind == "timeline":
        rows = []
        for row in _list(data.get("rows"), 12):
            if not isinstance(row, dict):
                continue
            # a time mark ("5", from 5 to 5) is drawn by the axis anyway: ignored, not a fact
            if re.fullmatch(r"\s*[\d.]+\s*", str(row.get("label") or "")) or row.get("start") == row.get("end"):
                continue
            label, start, end = g.label(row.get("label")), g.number(row.get("start")), g.number(row.get("end"))
            if label and start is not None and end is not None and end > start:
                rows.append({"label": label, "start": start, "end": end})
            elif label:
                g.removed.append(f"{label} (times not in the answer)")
        unit = _shorten(str(data.get("unit") or ""))[:12]
        if len(rows) >= 2:
            visual = {"unit": unit, "rows": rows}
    elif kind == "table_split":
        before = _named_group(g, data.get("before"), "columns", 8)
        after = [t for t in (_named_group(g, t, "columns", 6) for t in _list(data.get("after"), 4)) if t and t["columns"]]
        if before and len(before["columns"]) >= 2 and len(after) >= 2:
            visual = {"before": before, "after": after}
    elif kind == "memory":
        regions = [r for r in (_named_group(g, r, "items", 4) for r in _list(data.get("regions"), 6)) if r]
        if len(regions) >= 2:
            visual = {"regions": regions}
    elif kind == "layers":
        layers = []
        for layer in _list(data.get("layers"), 7):
            name = g.label(layer.get("name")) if isinstance(layer, dict) else None
            if name:
                layers.append({"name": name, "detail": g.label(layer.get("detail")) or ""})
        if len(layers) >= 2:
            visual = {"layers": layers}
    elif kind == "comparison":
        left = _named_group(g, data.get("left"), "points", 5)
        right = _named_group(g, data.get("right"), "points", 5)
        if left and right:
            shared = g.labels(data.get("shared"), 4)
            # a point on both sides is shared, and drawn once ("uses port
            # numbers" stood under TCP, under UDP and, as "both use port
            # numbers", in the middle)
            right_keys = [_point_key(p) for p in right["points"]]
            shared += [p for p in left["points"] if _point_key(p) in right_keys
                       and not any(_same_point(p, x) for x in shared)]
            left["points"] = [p for p in left["points"] if not any(_same_point(p, x) for x in shared)]
            right["points"] = [p for p in right["points"] if not any(_same_point(p, x) for x in shared)]
            if left["points"] or right["points"]:
                visual = {"left": left, "right": right, "shared": shared[:4]}
    elif kind == "cycle":
        steps = g.labels(data.get("steps"), 8)
        if len(steps) >= 3:
            visual = {"steps": steps}
    elif kind == "journey":
        stages = []
        for stage in _list(data.get("stages"), 7):
            name = g.label(stage.get("name")) if isinstance(stage, dict) else None
            if name:
                stages.append({"name": name, "action": g.label(stage.get("action")) or "",
                               "feeling": stage.get("feeling") if stage.get("feeling") in FEELINGS else "neutral"})
        if len(stages) >= 3:
            visual = {"stages": stages}

    grounding = {"checked": g.checked, "supported": g.checked - len(g.removed), "removed": g.removed}
    if visual is None:
        return None, grounding
    if g.checked and len(g.removed) / g.checked > MAX_REMOVED_SHARE:
        return None, grounding
    return visual, grounding


# ------------------------------------------------------------
# 4. FALLBACK: THE ANSWER'S KEY IDEAS
# ------------------------------------------------------------

def key_ideas(answer, subject):
    """The answer's own headings and highlighted terms (always something to show)."""

    headings = [_shorten(h) for h in re.findall(r"^#{2,4}\s+(.+)$", answer, re.MULTILINE)]
    terms = [_shorten(t) for t in re.findall(r"\*\*([^*]{2,60})\*\*", answer)]
    skip = re.compile(r"^(summary|introduction|overview|example|code example|your story|explanation|key takeaways?|"
                      r"learning guidance|personali[sz]ed connection|visual representation|walkthrough|steps|"
                      r"definition)$", re.IGNORECASE)
    center = _shorten(subject) or "Key ideas"
    ideas, seen = [], {center.lower()}
    for item in terms + headings:
        if item and not skip.match(item) and item.lower() not in seen:
            seen.add(item.lower())
            ideas.append(item)
    if len(ideas) < 3:
        sentences = re.split(r"(?<=[.!?])\s+", _plain(re.sub(r"```.*?```", " ", answer, flags=re.DOTALL)))
        ideas += [_shorten(s) for s in sentences if 5 <= len(s.split()) <= 18][:6 - len(ideas)]
    return {"center": center, "ideas": ideas[:8]}


# ------------------------------------------------------------
# ENTRY POINT
# ------------------------------------------------------------

def _key(question, answer):
    return hashlib.sha256(f"{question}\n{answer}".encode("utf-8")).hexdigest()


def build_visual(answer, question, subject="", understanding=None, llm=None, deadline_s=None):
    """
    The visual of one answer (see the header). Never raises; never empty
    while there is an answer. Flowcharts and concept maps keep diagram.py's
    shape (nodes, edges); the other formats carry "visual".
    """

    answer = str(answer or "")
    if not answer.strip():
        return {"available": False, "error": "There is no answer to draw.", "notes": [], "latency_ms": 0}
    key = _key(question, answer)
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return {**_cache[key], "cached": True}

    started = time.perf_counter()
    deadline = deadline_s if deadline_s is not None else config.VISUAL_DEADLINE_S
    elapsed = lambda: time.perf_counter() - started  # noqa: E731
    title = _shorten(subject or question) or "Visual explanation"
    title = title[:1].upper() + title[1:]
    notes, method, reason = [], "rules", ""

    kind = None
    if llm is not None:
        try:
            # the choice may use at most a third of the time
            kind, reason = choose_type(question, answer, llm, deadline_s=max(1.0, deadline / 3))
            method = "model"
        except Exception as error:  # noqa: BLE001 - the cues still decide
            notes.append(f"The model could not choose a format ({error}); the answer's structure decided.")
    if kind is None:
        kind, reason = rules_type(question, answer, understanding)
    elif kind in DIAGRAM_KINDS:
        # A small model often settles for a generic shape; a clear structural
        # cue for a specific format is tried first, and kept only if it grounds.
        cue = cue_type(question, answer)
        if cue:
            notes.append(f"The model suggested a {'concept map' if kind == 'concept' else kind}; the "
                         f"explanation's structure suggests a {cue.replace('_', ' ')}, which was tried first.")
            fallback_kind, kind = kind, cue
            reason = f"the explanation is organised as a {cue.replace('_', ' ')}"

    result = None
    if kind not in DIAGRAM_KINDS and llm is not None and elapsed() < deadline / 2:
        try:
            visual, grounding = ground(kind, draft(kind, question, answer, llm,
                                                   deadline_s=max(1.0, deadline - 0.5 - elapsed())), answer)
            if kind == "hierarchy" and topic_parent(visual, question, subject, answer):
                # A small model often puts the topic on top of the real classes;
                # asked which of them the others come from, it can set it right.
                rebuilt = rebase(visual, question, subject, answer, llm,
                                 deadline_s=max(1.0, deadline - 0.5 - elapsed()))
                visual, grounding = rebuilt or (None, grounding)
                if visual is None:
                    notes.append("The hierarchy put the topic itself on top; a simpler picture is shown.")
            if visual is not None:
                result = {"available": True, "kind": kind, "title": title, "visual": visual, "reason": reason,
                          "method": method, "grounding": grounding, "notes": notes, "error": None}
            else:
                notes.append(f"The {kind.replace('_', ' ')} draft did not match the answer closely enough; "
                             "a simpler picture is shown.")
        except Exception as error:  # noqa: BLE001 - fall back
            notes.append(f"The {kind.replace('_', ' ')} could not be drafted ({error}); a simpler picture is shown.")
    elif kind not in DIAGRAM_KINDS:
        notes.append(f"A {kind.replace('_', ' ')} needs the local model or more time; a simpler picture is shown.")

    if result is None:
        # the flowchart or concept map of the answer (diagram.py), within the deadline
        use_llm = _Limited(llm, started + deadline - 1) if llm is not None and elapsed() < deadline / 2 else None
        built = diagram.build_diagram(answer, question, subject=subject, understanding=understanding, llm=use_llm)
        if built.get("available"):
            result = {**built, "reason": reason if kind in DIAGRAM_KINDS else
                      "a simpler picture of the answer's structure", "notes": notes + built.get("notes", [])}
        else:
            result = {"available": True, "kind": "key_ideas", "title": title, "visual": key_ideas(answer, subject),
                      "reason": "the answer's own key ideas", "method": "rules",
                      "grounding": {"checked": 0, "supported": 0, "removed": []},
                      "notes": notes + [built.get("error") or "No picture could be drawn from this answer."],
                      "error": None}

    result["latency_ms"] = round(elapsed() * 1000)
    result["deadline_s"] = deadline
    result["within_deadline"] = elapsed() <= deadline
    with _cache_lock:
        _cache[key] = result
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return result
