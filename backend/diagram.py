# ============================================================
# NEXORA - DIAGRAMS FOR THE VISUAL STYLE
# ============================================================
#
# When the reader chooses the Visual explanation style, every learning
# level's final answer (after self-correction) is turned into a diagram:
#
#   - a flowchart for processes, algorithms and sequences of steps
#   - a concept map for ideas, their parts and how they relate
#
# The kind is chosen from the question and the answer (choose_kind).
# Two ways to build the diagram, both from the answer itself:
#
#   1. the local model that wrote the answer drafts it as JSON
#      (constrained by DRAFT_SCHEMAS), then normalise() makes the draft
#      follow the conventions of its kind;
#   2. otherwise, or when the draft is unusable, deterministic rules
#      read the answer's own structure: numbered steps, arrow chains
#      ("A → B → C"), or sections with bullet points.
#
# Every diagram is validated (unique ids, edges between existing nodes,
# known node types, decisions with two branches) and grounded: a box
# whose wording is not in the answer is removed and its neighbours are
# joined. The diagram is therefore a picture of the answer, never a
# source of new facts. It is not fact-checked on its own: its facts are
# the answer's, which the verification pipeline checks.
#
# Result:
#   {"available": True, "kind", "title", "nodes": [{"id", "label", "type"}],
#    "edges": [{"source", "target", "label"}], "method": "model" | "rules",
#    "basis", "grounding": {"checked", "supported", "removed": [...]},
#    "notes": [...], "error": None, "latency_ms"}
#   or {"available": False, "error", "method", "notes", "latency_ms"}

import json
import re
import time

from llm import LLMUnavailable

KINDS = ("flowchart", "concept")
FLOW_TYPES = ("start", "end", "process", "decision", "input", "output")
NODE_TYPES = FLOW_TYPES + ("concept",)

MIN_NODES = 3          # fewer meaningful boxes is not worth drawing
MAX_NODES = 14         # more is unreadable on a phone
MAX_LABEL_WORDS = 10
MAX_LABEL_CHARS = 72
MAX_EDGE_LABEL_WORDS = 4

# A box is kept when at least this share of its content words occurs in
# the answer (word stems, so "compiles" matches "compiler").
GROUNDING_THRESHOLD = 0.6
# A model draft that loses more than this share of its boxes to the
# grounding check is not trusted; the rules are used instead.
MAX_REMOVED_SHARE = 0.34

STOPWORDS = set("""
a an the of to in on for and or but with by from as at is are was were be been
being it its this that these those into onto than then there their they them
which who whom whose what when where how why can could may might will would
shall should do does did done has have had not no yes each every any all some
your you our we i me my so such if else also just only very more most less
""".split())

# Words that describe the drawing, not the topic, and the action verbs
# a step is phrased with ("Check the target"): they carry no facts.
GENERIC_WORDS = {"start", "end", "begin", "finish", "stop", "yes", "no", "true", "false",
                 "input", "output", "result", "repeat", "loop", "next", "done",
                 "check", "compare", "calculate", "compute", "update", "initialize",
                 "initialise", "set", "get", "return", "define", "create", "use", "apply",
                 "perform", "handle", "find", "store", "read", "write", "step", "process"}


# ------------------------------------------------------------
# TEXT HELPERS
# ------------------------------------------------------------

def _plain(text):
    """Markdown inline syntax removed, whitespace collapsed."""

    text = re.sub(r"`([^`]*)`", r"\1", str(text))
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[*_]{1,3}([^*_]+)[*_]{1,3}", r"\1", text)
    text = re.sub(r"[#>*_|]", " ", text)
    return " ".join(text.split())


def _stem(word):
    word = word.lower()
    # "runs" is "run" ("runs on IP" against "both run on top of IP" was
    # removed as unsupported); "process", "class" keep their "ss"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss") and word.isalpha():
        word = word[:-1]
    return word[:5] if len(word) > 5 else word


def _content_words(text):
    words = re.findall(r"[A-Za-z][A-Za-z0-9+#.']*|\d+(?:\.\d+)?", text.lower())
    words = [w.strip(".'") for w in words]
    return [w for w in words if w and w not in STOPWORDS]


def _answer_stems(answer):
    plain = _plain(answer)
    stems = {_stem(w) for w in _content_words(plain)}
    # two words written as one in a label: "sets up a connection" supports
    # "connection setup", "log in" supports "login"
    words = re.findall(r"[a-z]+", plain.lower())
    stems.update(_stem(_stem(a) + b) for a, b in zip(words, words[1:]))
    return stems


def _shorten(label):
    """A box label: plain text, at most MAX_LABEL_WORDS words."""

    # (a leading dot stays: ".java file")
    label = _plain(label).strip(" ,:;-–—").rstrip(".").strip()
    words = label.split()
    if len(words) > MAX_LABEL_WORDS:
        label = " ".join(words[:MAX_LABEL_WORDS]).rstrip(",;:") + "…"
    if len(label) > MAX_LABEL_CHARS:
        label = label[:MAX_LABEL_CHARS - 1].rsplit(" ", 1)[0] + "…"
    return label


def _items(value):
    """A list from untrusted data (anything else is empty)."""

    return value if isinstance(value, list) else []


def _supported(label, stems):
    """Share of the label's topic words found in the answer (1.0 if none)."""

    words = [w for w in _content_words(label) if w not in GENERIC_WORDS]
    if not words:
        return 1.0
    return sum(1 for w in words if _stem(w) in stems) / len(words)


# ------------------------------------------------------------
# VALIDATION AND GROUNDING
# ------------------------------------------------------------

def validate(raw, answer):
    """
    Cleans a diagram draft: {"kind", "title", "nodes", "edges"} with edges
    as {"source"/"from", "target"/"to", "label"}.

    Returns (diagram, notes); diagram is None when nothing drawable is left.
    """

    notes = []
    if not isinstance(raw, dict):
        return None, ["The diagram data was not an object."]

    kind = raw.get("kind") if raw.get("kind") in KINDS else "flowchart"
    stems = _answer_stems(answer)

    # Nodes: unique ids, known types, short labels.
    nodes, seen_labels, rename = {}, {}, {}
    for item in _items(raw.get("nodes")):
        if not isinstance(item, dict):
            continue
        node_id = str(item.get("id") or "").strip()
        label = _shorten(item.get("label") or "")
        if not node_id or not label or node_id in nodes:
            continue
        key = label.lower()
        if key in seen_labels:
            # The same box twice: keep one, point edges at it.
            rename[node_id] = seen_labels[key]
            continue
        node_type = item.get("type") if item.get("type") in NODE_TYPES else None
        if node_type is None:
            node_type = "concept" if kind == "concept" else "process"
        nodes[node_id] = {"id": node_id, "label": label, "type": node_type}
        seen_labels[key] = node_id

    # Edges: between existing nodes, no self-loops or duplicates.
    edges, seen_edges = [], set()
    for item in _items(raw.get("edges")):
        if not isinstance(item, dict):
            continue
        source = str(item.get("source", item.get("from", "")) or "").strip()
        target = str(item.get("target", item.get("to", "")) or "").strip()
        source, target = rename.get(source, source), rename.get(target, target)
        if source not in nodes or target not in nodes or source == target:
            continue
        if (source, target) in seen_edges:
            continue
        label = _plain(item.get("label") or "")
        if len(label.split()) > MAX_EDGE_LABEL_WORDS:
            label = ""
        seen_edges.add((source, target))
        edges.append({"source": source, "target": target, "label": label})

    # Grounding: boxes whose wording is not in the answer are removed,
    # and the boxes before and after them are joined.
    removed, checked = [], 0
    for node_id in list(nodes):
        node = nodes[node_id]
        if node["type"] in ("start", "end"):
            continue
        checked += 1
        if _supported(node["label"], stems) >= GROUNDING_THRESHOLD:
            continue
        removed.append(node["label"])
        incoming = [e for e in edges if e["target"] == node_id]
        outgoing = [e for e in edges if e["source"] == node_id]
        edges = [e for e in edges if node_id not in (e["source"], e["target"])]
        for before in incoming:
            for after in outgoing:
                pair = (before["source"], after["target"])
                if pair[0] != pair[1] and pair not in {(e["source"], e["target"]) for e in edges}:
                    edges.append({"source": pair[0], "target": pair[1], "label": before["label"]})
        del nodes[node_id]

    # Edge labels must not carry facts either.
    for edge in edges:
        if edge["label"] and _supported(edge["label"], stems) < GROUNDING_THRESHOLD:
            edge["label"] = ""

    if removed:
        notes.append(f"{len(removed)} box{'es' if len(removed) != 1 else ''} not worded in the answer "
                     f"{'were' if len(removed) != 1 else 'was'} left out.")

    # Boxes with no connection add nothing to a diagram.
    linked = {e["source"] for e in edges} | {e["target"] for e in edges}
    nodes = {k: v for k, v in nodes.items() if k in linked}

    # A decision needs two branches; with fewer it is an ordinary step.
    for node in nodes.values():
        if node["type"] == "decision" and sum(1 for e in edges if e["source"] == node["id"]) < 2:
            node["type"] = "process"
            for edge in edges:
                if edge["source"] == node["id"] and edge["label"].lower() in ("yes", "no"):
                    edge["label"] = ""

    meaningful = [n for n in nodes.values() if n["type"] not in ("start", "end")]
    if len(meaningful) < MIN_NODES:
        return None, notes + ["Too few steps or ideas remained to draw a diagram."]

    if len(meaningful) > MAX_NODES:
        keep = {n["id"] for n in nodes.values() if n["type"] in ("start", "end")}
        keep |= {n["id"] for n in meaningful[:MAX_NODES]}
        nodes = {k: v for k, v in nodes.items() if k in keep}
        edges = [e for e in edges if e["source"] in keep and e["target"] in keep]
        notes.append(f"Shortened to the first {MAX_NODES} boxes.")

    return {
        "kind": kind,
        "title": _shorten(raw.get("title") or "") or "Diagram",
        "nodes": list(nodes.values()),
        "edges": edges,
        "grounding": {"checked": checked, "supported": checked - len(removed), "removed": removed},
    }, notes


# ------------------------------------------------------------
# DETERMINISTIC EXTRACTION
# ------------------------------------------------------------

ARROW = r"(?:→|->|-->|=>|⟶|⇒)"
VERTICAL_ARROW = re.compile(r"^\s*(?:↓|⬇|v|V|\||\|\s*v)\s*$")
STEP_HEADINGS = re.compile(r"step|how .*work|process|procedure|stages?|phases?|algorithm|lifecycle|flow",
                           re.IGNORECASE)
SKIP_SECTIONS = re.compile(r"story|summary|takeaway|conclusion|example|code|mistake|misconception|"
                           r"visual|diagram|table|practical|note|tip|analogy", re.IGNORECASE)
REPEATS = re.compile(r"\b(repeat|repeated|iterat\w*|until|each epoch|again|loop)\b", re.IGNORECASE)


def _flow(title, labels, basis, loop_back=False):
    """Start -> each label -> End."""

    nodes = [{"id": "start", "label": "Start", "type": "start"}]
    nodes += [{"id": f"s{i}", "label": label, "type": "process"} for i, label in enumerate(labels, 1)]
    nodes.append({"id": "end", "label": "End", "type": "end"})
    edges = [{"source": a["id"], "target": b["id"], "label": ""} for a, b in zip(nodes, nodes[1:])]
    if loop_back and len(labels) >= 3:
        edges.append({"source": f"s{len(labels)}", "target": "s1", "label": "Repeat"})
    return {"kind": "flowchart", "title": title, "nodes": nodes, "edges": edges, "basis": basis}


def _hub(title, labels, basis):
    """A concept map: the topic in the middle, one box per item."""

    nodes = [{"id": "root", "label": title, "type": "concept"}]
    nodes += [{"id": f"c{i}", "label": label, "type": "concept"} for i, label in enumerate(labels, 1)]
    edges = [{"source": "root", "target": f"c{i}", "label": ""} for i in range(1, len(labels) + 1)]
    return {"kind": "concept", "title": title, "nodes": nodes, "edges": edges, "basis": basis}


def _arrow_chains(answer):
    """Lines like "A → B → C", and text blocks with one step per line
    joined by vertical arrows. Returns the longest chain's labels."""

    chains = []
    for line in answer.splitlines():
        if not re.search(ARROW, line):
            continue
        labels = [_shorten(p) for p in re.split(ARROW, line)]
        labels = [l for l in labels if l and not re.fullmatch(r"[.…\s]+", l)]
        if len(labels) >= 2:
            chains.append(labels)

    # Vertical layout inside code blocks: label / ↓ / label / ↓ / label
    for block in re.findall(r"```[^\n]*\n(.*?)```", answer, re.DOTALL):
        labels, expect_label = [], True
        for line in (l for l in block.splitlines() if l.strip()):
            if VERTICAL_ARROW.match(line):
                expect_label = True
            elif expect_label and not re.search(ARROW, line):
                label = _shorten(re.sub(r"[\[\]{}()+=|]", " ", line))
                if label:
                    labels.append(label)
                expect_label = False
        if len(labels) >= 3:
            chains.append(labels)

    if not chains:
        return None
    best = max(chains, key=len)
    return best if len(best) >= MIN_NODES else None


def _step_label(item):
    """A short label for one list item: its bold lead, else its first clause."""

    bold = re.match(r"\s*\*\*([^*]{2,80})\*\*", item)
    if bold:
        return _shorten(bold.group(1))
    lead = re.split(r"(?<=[a-z0-9)])[.:;](?:\s|$)|\s[–—-]\s", _plain(item), maxsplit=1)[0]
    return _shorten(lead)


def _numbered_lists(answer):
    """[(heading, [items])] for every numbered list in the answer."""

    lists, heading, current = [], "", None
    for line in answer.splitlines():
        if re.match(r"^\s*#{1,6}\s", line):
            heading = _plain(line)
            current = None
            continue
        match = re.match(r"^\s{0,3}(\d+)[.)]\s+(.*)", line)
        if match:
            if current is None:
                current = (heading, [])
                lists.append(current)
            current[1].append(match.group(2))
        elif line.strip() and not line.startswith((" ", "\t")) and current is not None:
            current = None
    return lists


def _best_list(answer):
    """The numbered list most likely to be the steps: (heading, items) or None."""

    lists = [(h, items) for h, items in _numbered_lists(answer) if len(items) >= MIN_NODES]
    if not lists:
        return None
    # Prefer a list under a heading about steps or a process.
    return max(lists, key=lambda l: (bool(STEP_HEADINGS.search(l[0])), len(l[1])))


def _concept_map(answer, subject):
    """The topic in the middle, its sections around it, and up to three
    bold terms or list leads under each section."""

    sections, current = [], None
    for line in answer.splitlines():
        heading = re.match(r"^\s*#{2,6}\s+(.*)", line)
        if heading:
            title = _plain(heading.group(1))
            current = None if SKIP_SECTIONS.search(title) else (title, [])
            if current:
                sections.append(current)
            continue
        item = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)", line)
        if current is not None and item and len(current[1]) < 3:
            label = _step_label(item.group(1))
            if label:
                current[1].append(label)

    sections = [s for s in sections if s[1]]
    if not sections or sum(1 + len(items) for _, items in sections) < MIN_NODES:
        return None

    root = _shorten(subject) or "Topic"
    nodes = [{"id": "root", "label": root, "type": "concept"}]
    edges = []
    for i, (title, items) in enumerate(sections[:5], 1):
        nodes.append({"id": f"c{i}", "label": _shorten(title), "type": "concept"})
        edges.append({"source": "root", "target": f"c{i}", "label": ""})
        for j, item in enumerate(items, 1):
            nodes.append({"id": f"c{i}_{j}", "label": item, "type": "concept"})
            edges.append({"source": f"c{i}", "target": f"c{i}_{j}", "label": ""})
    return {"kind": "concept", "title": root, "nodes": nodes, "edges": edges, "basis": "sections"}


def from_answer(answer, subject="", kind="flowchart"):
    """A diagram draft of the given kind from the answer's own structure, or None."""

    title = _shorten(subject) or "Diagram"

    listed = _best_list(answer)
    steps = None
    if listed:
        labels = [l for l in (_step_label(i) for i in listed[1]) if l]
        steps = labels if len(labels) >= MIN_NODES else None

    if kind == "flowchart":
        chain = _arrow_chains(answer)
        if steps and (chain is None or len(steps) >= len(chain)):
            return _flow(title, steps, "numbered steps", loop_back=bool(REPEATS.search(listed[1][-1])))
        if chain:
            return _flow(title, chain, "arrow chain")

    concept = _concept_map(answer, subject)
    if concept is not None and (not steps or len(concept["nodes"]) > len(steps) + 1):
        return concept
    if steps:
        return _hub(title, steps, "numbered list")
    return concept


# ------------------------------------------------------------
# DIAGRAM KIND
# ------------------------------------------------------------

# Processes, algorithms and procedures read best as flowcharts; ideas,
# definitions, comparisons and causes as concept maps.
FLOW_INTENTS = {"procedure", "how", "coding", "mathematics", "troubleshooting"}
FLOW_WORDS = re.compile(
    r"\b(steps?|process(es|ing)?|procedure|lifecycle|life cycle|algorithm|workflow|pipeline|"
    r"execut\w*|compil\w*|runs?|running|works?|happens when|train(s|ing)?|learns?|"
    r"sort(s|ing)?|search(es|ing)?|schedul\w*|handshake|cycle|flow)\b",
    re.IGNORECASE)


def choose_kind(question, answer, understanding=None):
    """"flowchart" or "concept" for this question and answer."""

    understanding = understanding or {}
    if understanding.get("intent") in FLOW_INTENTS or understanding.get("requires_steps"):
        return "flowchart"
    if FLOW_WORDS.search(question):
        return "flowchart"
    if any(STEP_HEADINGS.search(heading) and len(items) >= MIN_NODES
           for heading, items in _numbered_lists(answer)):
        return "flowchart"
    return "concept"


# ------------------------------------------------------------
# MODEL DRAFT
# ------------------------------------------------------------

def _schema(node_types):
    return {
        "type": "object",
        "properties": {
            "nodes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "label": {"type": "string"},
                        "type": {"type": "string", "enum": list(node_types)},
                    },
                    "required": ["id", "label", "type"],
                },
            },
            "edges": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "from": {"type": "string"},
                        "to": {"type": "string"},
                        "label": {"type": "string"},
                    },
                    "required": ["from", "to", "label"],
                },
            },
        },
        "required": ["nodes", "edges"],
    }


DRAFT_SCHEMAS = {
    "flowchart": _schema(FLOW_TYPES),
    "concept": _schema(("concept",)),
}

COMMON_RULES = """- Use only the steps, parts and relationships stated in the explanation. Do not add anything it does not say.
- Each label is 2 to 6 words, using the explanation's own words.
- Use 5 to 12 nodes. Every node is connected by at least one edge."""

DRAFT_SYSTEM = {
    "flowchart": """You turn an explanation into a flowchart for a student. Reply with JSON only.

Rules:
""" + COMMON_RULES + """
- The first node has type "start" and label "Start"; the last has type "end" and label "End".
- Steps are "process". Data that goes in is "input"; a result that comes out is "output".
- A yes/no question in the explanation is a "decision" whose label is the question. It has exactly two outgoing edges, labelled "Yes" and "No".
- If the explanation says the steps repeat, add one edge back to the step where the repetition starts, labelled "Repeat".
- Other edges have an empty label.""",
    "concept": """You turn an explanation into a concept map for a student. Reply with JSON only.

Rules:
""" + COMMON_RULES + """
- The first node is the main idea. The other nodes are its parts, kinds, properties, causes or examples.
- Every edge label says how the two ideas relate, in 1 to 3 words, such as "has", "uses", "is a", "causes" or "example".""",
}

MAX_ANSWER_CHARS = 4500
MAX_CODE_LINES = 25


def _answer_for_prompt(answer):
    """The answer with long code blocks shortened, within the context budget."""

    def shorten_block(match):
        lines = match.group(0).splitlines()
        if len(lines) <= MAX_CODE_LINES + 2:
            return match.group(0)
        return "\n".join(lines[:MAX_CODE_LINES + 1] + ["    ...", lines[-1]])

    text = re.sub(r"```.*?```", shorten_block, answer, flags=re.DOTALL)
    return text[:MAX_ANSWER_CHARS]


def from_model(answer, question, subject, kind, llm):
    """The model's diagram draft of the given kind. Raises LLMUnavailable."""

    messages = [
        {"role": "system", "content": DRAFT_SYSTEM[kind]},
        {"role": "user", "content": f"Question: {question}\nTopic: {subject or question}\n\n"
                                    f"Explanation:\n{_answer_for_prompt(answer)}"},
    ]
    # Invalid JSON is usually a draft cut off at the token limit: one
    # more attempt, deterministic and with more room.
    for temperature, max_tokens in ((0.1, 900), (0.0, 1300)):
        result = llm.chat(messages, temperature=temperature, max_tokens=max_tokens,
                          json_schema=DRAFT_SCHEMAS[kind])
        try:
            draft = json.loads(result.text)
        except ValueError:
            continue
        if isinstance(draft, dict):
            return {**draft, "kind": kind}
    raise LLMUnavailable("the model returned invalid diagram JSON twice")


# ------------------------------------------------------------
# NORMALISATION
# ------------------------------------------------------------

START_LABELS = {"start", "begin"}
END_LABELS = {"end", "stop", "finish"}
LOOP_LABEL = re.compile(r"^(repeat|loop|iterate|repeat (the )?(steps|process)|go back|again)$", re.IGNORECASE)
QUESTION_LABEL = re.compile(r"^(is|are|does|do|has|have|can|check|compare|if|whether)\b|\?$", re.IGNORECASE)
# "Input: .java file", "Step 2 - Compile": the type belongs to the shape.
TYPE_PREFIX = re.compile(r"^(input|output|process|decision|step\s*\d*|stage\s*\d*)\s*[:\-–—]\s*", re.IGNORECASE)
# Boxes that say nothing about the topic.
EMPTY_LABELS = {"yes", "no", "true", "false", "input", "output", "result", "process", "step", "next"}
FLOW_EDGE_LABELS = {"yes", "no", "true", "false", "repeat", "loop", "again", "otherwise", "else"}
TYPE_WORDS = {"process", "input", "output", "start", "end", "decision", "concept", "step", "next"}


def normalise(draft):
    """
    Makes a draft follow the conventions of its kind, whatever the model
    chose: Start/End recognised by their label, a generic "Repeat" box
    turned into an edge back, decisions found by their branches, and
    edge labels that only repeat a type or a box name dropped.
    """

    kind = draft.get("kind") if draft.get("kind") in KINDS else "flowchart"
    nodes = [dict(n, id=str(n.get("id") or "")) for n in _items(draft.get("nodes")) if isinstance(n, dict)]
    edges = [{"source": str(e.get("source", e.get("from", "")) or ""),
              "target": str(e.get("target", e.get("to", "")) or ""),
              "label": _plain(e.get("label") or "")}
             for e in _items(draft.get("edges")) if isinstance(e, dict)]

    for node in nodes:
        node["label"] = TYPE_PREFIX.sub("", _plain(node.get("label") or "")) or node.get("label")
        label = node["label"].lower()
        if label in START_LABELS:
            node["type"] = "start"
        elif label in END_LABELS:
            node["type"] = "end"

    named_start = {n["id"] for n in nodes if n["label"].lower() in START_LABELS}
    named_end = {n["id"] for n in nodes if n["label"].lower() in END_LABELS}
    edges = [e for e in edges if e["source"] not in named_end and e["target"] not in named_start]

    if kind == "concept":
        # A concept map has no beginning or end.
        drop = {n["id"] for n in nodes if n.get("type") in ("start", "end")}
        nodes = [dict(n, type="concept") for n in nodes if n["id"] not in drop]
        edges = [e for e in edges if e["source"] not in drop and e["target"] not in drop]
        for edge in edges:
            if edge["label"].lower() in TYPE_WORDS:
                edge["label"] = ""
        return {**draft, "kind": kind, "nodes": nodes, "edges": edges}

    for node in nodes:
        if node.get("type") not in FLOW_TYPES:
            node["type"] = "process"

    # Start has no way in and End no way out; otherwise they are steps
    # ("End while loop" is not the end of the flowchart).
    for node in nodes:
        if node["type"] == "start" and any(e["target"] == node["id"] for e in edges):
            node["type"] = "process"
        elif node["type"] == "end" and any(e["source"] == node["id"] for e in edges):
            node["type"] = "process"

    # A "Yes", "No" or "Output" box is folded into the edges around it.
    for empty in [n for n in nodes if _plain(n.get("label") or "").lower() in EMPTY_LABELS]:
        before = [e for e in edges if e["target"] == empty["id"]]
        after = [e["target"] for e in edges if e["source"] == empty["id"]]
        edges = [e for e in edges if empty["id"] not in (e["source"], e["target"])]
        nodes = [n for n in nodes if n["id"] != empty["id"]]
        word = _plain(empty.get("label") or "").capitalize()
        for edge in before:
            edges += [{"source": edge["source"], "target": target,
                       "label": word if word in ("Yes", "No") else edge["label"]} for target in after]

    # "... -> Repeat -> End" becomes "... -> End" plus an edge back.
    for loop in [n for n in nodes if LOOP_LABEL.match(_plain(n.get("label") or ""))]:
        before = [e["source"] for e in edges if e["target"] == loop["id"]]
        after = [e["target"] for e in edges if e["source"] == loop["id"]]
        edges = [e for e in edges if loop["id"] not in (e["source"], e["target"])]
        nodes = [n for n in nodes if n["id"] != loop["id"]]
        steps = [n["id"] for n in nodes if n.get("type") == "process"]
        for source in before:
            edges += [{"source": source, "target": target, "label": ""} for target in after]
            if steps and source != steps[0]:
                edges.append({"source": source, "target": steps[0], "label": "Repeat"})

    # Decisions: a question with two or more ways out.
    for node in nodes:
        outgoing = sum(1 for e in edges if e["source"] == node["id"])
        if outgoing >= 2 and QUESTION_LABEL.search(_plain(node.get("label") or "")):
            node["type"] = "decision"

    first_words = {n["id"]: (_plain(n.get("label") or "").lower().split() or [""])[0] for n in nodes}
    for edge in edges:
        text = edge["label"].lower()
        if text in FLOW_EDGE_LABELS:
            edge["label"] = edge["label"].capitalize()
        elif (text in TYPE_WORDS or text.split()[:1] == [first_words.get(edge["target"])]
              or text.split()[:1] == [first_words.get(edge["source"])]):
            edge["label"] = ""

    # Yes / No only leave a decision.
    decisions = {n["id"] for n in nodes if n.get("type") == "decision"}
    for edge in edges:
        if edge["label"] in ("Yes", "No") and edge["source"] not in decisions:
            edge["label"] = ""

    # Start goes to the steps, not straight to End.
    ends = {n["id"] for n in nodes if n.get("type") == "end"}
    starts = {n["id"] for n in nodes if n.get("type") == "start"}
    if len(nodes) > len(ends) + len(starts):
        edges = [e for e in edges if not (e["source"] in starts and e["target"] in ends)]

    # Every flowchart begins and ends.
    ids = [n["id"] for n in nodes]
    if nodes and not any(n.get("type") == "start" for n in nodes):
        # The first box with no way in, else the first box (its only way
        # in may be a loop back).
        heads = [i for i in ids if not any(e["target"] == i for e in edges)] or ids
        nodes.insert(0, {"id": "__start", "label": "Start", "type": "start"})
        edges.append({"source": "__start", "target": heads[0], "label": ""})
    # Every chain is reached from Start (the model sometimes leaves Start
    # unconnected, or draws two chains).
    if starts:
        start = next(iter(starts))
        heads = [i for i in ids if i not in starts and i not in ends
                 and not any(e["target"] == i for e in edges)]
        if not any(e["source"] == start for e in edges) and not heads:
            heads = [i for i in ids if i not in starts and i not in ends][:1]
        edges += [{"source": start, "target": h, "label": ""} for h in heads[:3]]

    if nodes and not any(n.get("type") == "end" for n in nodes):
        # boxes with no way out, else the last box (a flow ending in a loop)
        tails = [i for i in ids if not any(e["source"] == i for e in edges)] or \
                [n["id"] for n in nodes if n.get("type") != "start"][-1:]
        nodes.append({"id": "__end", "label": "End", "type": "end"})
        edges += [{"source": t, "target": "__end", "label": ""} for t in tails]

    return {**draft, "kind": kind, "nodes": nodes, "edges": edges}


# ------------------------------------------------------------
# ENTRY POINT
# ------------------------------------------------------------

def build_diagram(answer, question, subject="", understanding=None, llm=None):
    """The diagram of one answer (see the module header). Never raises."""

    started = time.perf_counter()
    notes = []

    def finish(result):
        result["latency_ms"] = round((time.perf_counter() - started) * 1000)
        return result

    if not str(answer or "").strip():
        return finish({"available": False, "method": None, "notes": [],
                       "error": "There is no answer to draw."})

    try:
        kind = choose_kind(question, answer, understanding)
    except Exception:  # noqa: BLE001 - a default is enough
        kind = "flowchart"
    title = _shorten(subject or question) or "Diagram"
    title = title[0].upper() + title[1:]
    subject = subject[:1].upper() + subject[1:] if subject else subject

    if llm is not None:
        try:
            draft = normalise(from_model(answer, question, subject, kind, llm))
            diagram, problems = validate({**draft, "title": title}, answer)
            grounding = (diagram or {}).get("grounding") or {}
            removed_share = len(grounding.get("removed", [])) / max(1, grounding.get("checked", 0))
            if diagram is not None and removed_share <= MAX_REMOVED_SHARE:
                return finish({"available": True, **diagram, "method": "model",
                               "basis": "model draft", "notes": problems, "error": None})
            notes.append("The model's draft did not match the answer closely enough, "
                         "so the diagram was built from the answer's structure instead.")
        except Exception as error:  # noqa: BLE001 - the rules still run
            reason = str(error) if isinstance(error, LLMUnavailable) else f"error: {error}"
            notes.append(f"The model could not draft a diagram ({reason}), "
                         "so it was built from the answer's structure instead.")

    try:
        draft = from_answer(answer, subject or question, kind)
    except Exception as error:  # noqa: BLE001 - reported, never raised
        return finish({"available": False, "method": "rules", "notes": notes,
                       "error": f"Diagram extraction failed: {error}"})

    if draft is None:
        return finish({"available": False, "method": "rules", "notes": notes,
                       "error": "The answer has no steps, flow or sections that could be drawn."})

    diagram, problems = validate({**draft, "title": title}, answer)
    if diagram is None:
        return finish({"available": False, "method": "rules", "notes": notes + problems,
                       "error": "The answer's structure was too small to draw."})

    return finish({"available": True, **diagram, "method": "rules", "basis": draft["basis"],
                   "notes": notes + problems, "error": None})
