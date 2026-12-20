"""
Adapters for the official hackathon datasets (PS2 and PS4), which are
handed out at the event and whose exact format is not known in advance.

PS2 ("benchmark evaluation datasets", "hallucinated AI responses",
"contradictory response samples"): a JSON, JSONL or CSV file of responses
with a label. load_ps2() maps its fields onto the format of the internal
sets (tests/data/ps2_responses_v*.json):

    {"id", "response_text", "source_context": [str], "hallucinated": bool|None,
     "false_sentences": [substring], "acceptable_verdicts": [str], "category"}

Which field is which comes from a mapping (CLI "--map response=answer,label=is_hall"
or a mapping JSON); fields not mapped are looked up under common names. A
field that cannot be found is an error naming the fields the file has, so
a wrong guess never turns into a silently wrong score.

PS4 (students.csv, content_catalog.csv, assessment_scores.csv,
engagement_logs.csv, topic_mastery.csv): find_ps4_files() finds them in a
folder and load_ps4() loads them through the ingestion pipeline
(backend/ingest.py). topic_mastery.csv is a reference only: it is read
for comparison, never used as the learner's mastery.

Status labels: every report says OFFICIAL, INTERNAL or SYNTHETIC. OFFICIAL
is only ever set by an explicit --official flag, and is refused for files
inside this repository's own test and evaluation folders.
"""

import csv
import inspect
import io
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

OFFICIAL, INTERNAL, SYNTHETIC = "OFFICIAL", "INTERNAL", "SYNTHETIC"

# the internal sets are ours; calling them official would be a false claim
_NEVER_OFFICIAL = [os.path.join(ROOT, "tests"), os.path.join(ROOT, "evaluation"),
                   os.path.join(ROOT, "data", "demo"), os.path.join(ROOT, "data", "eval")]


class DatasetError(ValueError):
    """The dataset cannot be read with the given mapping (message says why)."""


def dataset_status(path, official=False, synthetic=False):
    if synthetic:
        if official:
            raise DatasetError("Synthetic data cannot be labelled official.")
        return SYNTHETIC
    if not official:
        return INTERNAL
    full = os.path.abspath(path)
    for folder in _NEVER_OFFICIAL:
        if os.path.normcase(full).startswith(os.path.normcase(folder) + os.sep):
            raise DatasetError(f"{path} is one of NEXORA's own files; it cannot be labelled official.")
    return OFFICIAL


# ------------------------------------------------------------
# READING ANY TABLE
# ------------------------------------------------------------

def read_table(path, fmt="auto"):
    """Rows of a JSON / JSONL / CSV / TSV file as dicts (keys stripped)."""

    if not os.path.exists(path):
        raise DatasetError(f"File not found: {path}")
    if fmt == "auto":
        ext = os.path.splitext(path)[1].lower()
        fmt = {".jsonl": "jsonl", ".ndjson": "jsonl", ".json": "json", ".tsv": "tsv"}.get(ext, "csv")
    text = open(path, encoding="utf-8-sig").read()
    if fmt == "json":
        try:
            data = json.loads(text)
        except ValueError as error:
            # a .json file that is really one object per line
            try:
                return read_rows_jsonl(text)
            except DatasetError:
                raise DatasetError(f"{path}: not valid JSON ({error})") from None
        rows = _json_rows(data)
    elif fmt == "jsonl":
        rows = read_rows_jsonl(text)
    elif fmt in ("csv", "tsv"):
        delimiter = "\t" if fmt == "tsv" else ","
        if fmt == "csv" and text[:2000].count("\t") > text[:2000].count(","):
            delimiter = "\t"
        rows = list(csv.DictReader(io.StringIO(text), delimiter=delimiter))
    else:
        raise DatasetError(f"Unknown format {fmt!r} (json, jsonl, csv, tsv).")
    if not all(isinstance(r, dict) for r in rows):
        raise DatasetError(f"{path}: every record must be an object / a row with named columns.")
    return [{str(k).strip(): v for k, v in r.items() if k is not None} for r in rows]


def read_rows_jsonl(text):
    rows = []
    for number, line in enumerate(text.splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError as error:
                raise DatasetError(f"line {number}: not valid JSON ({error})") from None
    return rows


def _json_rows(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("items", "records", "data", "examples", "samples", "rows", "responses", "test"):
            if isinstance(data.get(key), list):
                return data[key]
        # {"col": [..], "col2": [..]} (column-oriented)
        lists = {k: v for k, v in data.items() if isinstance(v, list)}
        if lists and len({len(v) for v in lists.values()}) == 1:
            n = len(next(iter(lists.values())))
            return [{k: v[i] for k, v in lists.items()} for i in range(n)]
    raise DatasetError("JSON must be a list of records or an object holding one "
                       "(items / records / data / examples / samples).")


# ------------------------------------------------------------
# PS2: RESPONSES WITH HALLUCINATION LABELS
# ------------------------------------------------------------

PS2_FIELDS = {
    "id": ("id", "item_id", "sample_id", "uid", "qid", "example_id", "response_id"),
    "response": ("response_text", "response", "ai_response", "answer", "generated_answer", "output",
                 "model_output", "generated_text", "completion", "text", "claim", "statement"),
    "label": ("hallucinated", "is_hallucinated", "hallucination", "is_hallucination", "label",
              "gold_label", "ground_truth", "verdict", "class", "category_label", "is_correct", "correct"),
    "context": ("source_context", "context", "source", "sources", "reference", "references",
                "knowledge", "evidence", "passage", "passages", "documents", "source_text",
                "verified_knowledge"),
    "spans": ("false_sentences", "hallucinated_spans", "false_spans", "spans", "flagged_spans",
              "hallucination_spans", "incorrect_spans"),
    "category": ("category", "type", "subset", "split_name", "kind"),
    "acceptable_verdicts": ("acceptable_verdicts",),
}
OPTIONAL = ("id", "context", "spans", "category", "acceptable_verdicts")

# strings that settle the label whatever --label-means says
HALLUCINATED_WORDS = {"hallucinated", "hallucination", "fabricated", "misleading", "contradictory",
                      "contradiction", "contradicted", "incorrect", "wrong", "unfaithful", "unsupported",
                      "nonfactual", "non-factual", "not factual", "hallucinatory", "fake"}
CORRECT_WORDS = {"correct", "factual", "faithful", "supported", "verified", "trustworthy", "accurate",
                 "not hallucinated", "no hallucination", "non-hallucinated", "grounded", "consistent"}
UNDECIDABLE_WORDS = {"unverifiable", "undecidable", "unknown", "not enough info", "nei", "insufficient"}
TRUE_WORDS = {"1", "true", "yes", "y", "t"}
FALSE_WORDS = {"0", "false", "no", "n", "f"}

OK = ["trustworthy", "partially_reliable"]
BAD = ["misleading", "fabricated"]
UNSURE = ["unverifiable", "partially_reliable"]


def parse_mapping(pairs=None, mapping_file=None):
    """{"response": "answer", ...} from "a=b,c=d" strings and/or a JSON file."""

    mapping = {}
    if mapping_file:
        data = json.load(open(mapping_file, encoding="utf-8"))
        if not isinstance(data, dict):
            raise DatasetError("The mapping file must be a JSON object, e.g. {\"response\": \"answer\"}.")
        mapping.update(data)
    for chunk in pairs or []:
        for pair in str(chunk).split(","):
            if not pair.strip():
                continue
            if "=" not in pair:
                raise DatasetError(f"Mapping {pair!r} must look like role=field (e.g. response=answer).")
            role, name = (p.strip() for p in pair.split("=", 1))
            mapping[role] = name
    unknown = set(mapping) - set(PS2_FIELDS) - {"label_means", "positive_labels", "negative_labels",
                                                "context_separator", "format", "name"}
    if unknown:
        raise DatasetError(f"Unknown mapping role(s) {sorted(unknown)}; roles are {sorted(PS2_FIELDS)}.")
    return mapping


def _find(row_keys, role, mapping):
    """The field name for a role: mapped (must exist) or the first known alias."""

    if role in mapping:
        name = mapping[role]
        return name if name in row_keys else _missing(role, name, row_keys)
    lower = {k.lower(): k for k in row_keys}
    for alias in PS2_FIELDS[role]:
        if alias in lower:
            return lower[alias]
    return None


def _missing(role, name, row_keys):
    raise DatasetError(f"Mapped field {name!r} for {role!r} is not in the data. "
                       f"Fields present: {sorted(row_keys)}.")


def normalize_label(value, label_means="hallucinated", positive=(), negative=()):
    """
    True (hallucinated), False (correct) or None (labelled undecidable).
    label_means says what a bare true/1/yes means: "hallucinated" (the field
    is is_hallucinated) or "correct" (the field is is_correct). Raises on
    a value it cannot read rather than guessing.
    """

    if value is None:
        return None     # JSON null: the internal sets' "nothing can decide this"
    if isinstance(value, str) and not value.strip():
        raise DatasetError("empty label")   # an empty CSV cell is missing, not undecidable
    if isinstance(value, bool):
        truth = value
    elif isinstance(value, (int, float)):
        if value not in (0, 1):
            raise DatasetError(f"numeric label {value!r} is not 0 or 1")
        truth = bool(value)
    else:
        text = str(value).strip().lower()
        if text in {p.lower() for p in positive}:
            return True
        if text in {n.lower() for n in negative}:
            return False
        if text in ("null", "none", "") or text in UNDECIDABLE_WORDS:
            return None
        if text in HALLUCINATED_WORDS:
            return True
        if text in CORRECT_WORDS:
            return False
        if text in TRUE_WORDS:
            truth = True
        elif text in FALSE_WORDS:
            truth = False
        else:
            raise DatasetError(f"label {value!r} is not recognised; pass --positive-labels / "
                               f"--negative-labels to say which values mean hallucinated / correct")
    if label_means not in ("hallucinated", "correct"):
        raise DatasetError("label_means must be 'hallucinated' or 'correct'")
    return truth if label_means == "hallucinated" else not truth


def _maybe_json(value):
    if isinstance(value, str) and value.strip()[:1] in ("[", "{"):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def parse_context(value, separator=None):
    value = _maybe_json(value)
    if value in (None, ""):
        return []
    if isinstance(value, dict):
        value = value.get("text") or value.get("passages") or list(value.values())
    if isinstance(value, list):
        # list entries are passed on as they are (the verifier cleans them;
        # the internal sets test it with malformed entries on purpose)
        return [part.get("text") or part.get("content") or part.get("passage") or ""
                if isinstance(part, dict) else part for part in value]
    text = str(value)
    if separator:
        return [p.strip() for p in text.split(separator) if p.strip()]
    return [text.strip()] if text.strip() else []


def _string_list(value):
    """A labelled list of strings (JSON list, or a JSON string of one); [] otherwise."""
    value = _maybe_json(value)
    return [str(v) for v in value if isinstance(v, str) and v.strip()] if isinstance(value, list) else []


def parse_spans(value, response_text):
    """Labelled false spans as substrings of the response (offsets are converted)."""

    value = _maybe_json(value)
    if value in (None, ""):
        return []
    if isinstance(value, (str, dict)):
        value = [value]
    spans = []
    for span in value:
        if isinstance(span, dict):
            if span.get("text"):
                spans.append(str(span["text"]))
            elif "start" in span and "end" in span:
                start, end = int(span["start"]), int(span["end"])
                if not 0 <= start < end <= len(response_text):
                    raise DatasetError(f"span offsets {start}-{end} are outside the response")
                spans.append(response_text[start:end])
        elif isinstance(span, (list, tuple)) and len(span) == 2 and all(isinstance(x, int) for x in span):
            spans.append(response_text[span[0]:span[1]])
        elif str(span).strip():
            spans.append(str(span))
    return [s.strip() for s in spans if s.strip()]


def load_ps2(path, mapping=None, fmt="auto", label_means=None, positive=(), negative=(),
             context_separator=None, name=None, official=False, limit=None):
    """
    The dataset in the internal format plus how it was read:
    {"name", "path", "status", "items", "fields", "skipped", "format"}.
    Rows whose label cannot be read are errors (all listed), not skipped.
    """

    mapping = dict(mapping or {})
    fmt = mapping.pop("format", fmt)
    label_means = label_means or mapping.pop("label_means", None)
    positive = tuple(positive or mapping.pop("positive_labels", ()) or ())
    negative = tuple(negative or mapping.pop("negative_labels", ()) or ())
    context_separator = context_separator or mapping.pop("context_separator", None)
    name = name or mapping.pop("name", None)
    status = dataset_status(path, official)
    rows = read_table(path, fmt)
    if not rows:
        raise DatasetError(f"{path}: no records.")
    keys = set().union(*(r.keys() for r in rows))
    fields = {role: _find(keys, role, mapping) for role in PS2_FIELDS}
    for role in ("response", "label"):
        if not fields[role]:
            raise DatasetError(
                f"No {role} field found. Fields present: {sorted(keys)}. "
                f"Map it with --map {role}=<field> (known names: {', '.join(PS2_FIELDS[role][:6])}, ...).")
    if label_means is None:
        # a field called is_correct / correct means the opposite of is_hallucinated
        label_means = "correct" if fields["label"].lower() in ("is_correct", "correct") else "hallucinated"

    items, errors, skipped = [], [], []
    for number, row in enumerate(rows, 1):
        rid = str(row.get(fields["id"]) if fields["id"] and row.get(fields["id"]) not in (None, "")
                  else f"row-{number}")
        text = row.get(fields["response"])
        if text is None:
            skipped.append(f"{rid}: no response text")
            continue
        # an empty response is kept: how the verifier handles it is part of the test
        text = str(text)
        try:
            label = normalize_label(row.get(fields["label"]), label_means, positive, negative)
            spans = parse_spans(row.get(fields["spans"]), text) if fields["spans"] else []
        except DatasetError as error:
            errors.append(f"{rid}: {error}")
            continue
        acceptable = row.get(fields["acceptable_verdicts"]) if fields["acceptable_verdicts"] else None
        acceptable = _maybe_json(acceptable)
        if not isinstance(acceptable, list):
            acceptable = BAD if label else UNSURE if label is None else OK
        items.append({
            "id": rid, "response_text": text,
            "source_context": parse_context(row.get(fields["context"]), context_separator)
            if fields["context"] else [],
            "hallucinated": label, "false_sentences": spans,
            # labelled lists kept when the file has them (our own sets do):
            # pairs that contradict each other, statements not to be judged
            "conflicting_sentences": _string_list(row.get("conflicting_sentences")),
            "set_aside": _string_list(row.get("set_aside")),
            "acceptable_verdicts": acceptable,
            "category": str(row.get(fields["category"]) or "") or None if fields["category"] else None,
        })
        if limit and len(items) >= limit:
            break
    if errors:
        shown = "\n  ".join(errors[:20])
        more = f"\n  ... and {len(errors) - 20} more" if len(errors) > 20 else ""
        raise DatasetError(f"{len(errors)} row(s) have unreadable labels or spans:\n  {shown}{more}")
    if not items:
        raise DatasetError(f"{path}: no usable records ({len(skipped)} skipped).")
    return {"name": name or os.path.splitext(os.path.basename(path))[0], "path": path, "status": status,
            "format": fmt, "fields": fields, "label_means": label_means, "items": items, "skipped": skipped}


def summarize_ps2(dataset):
    items = dataset["items"]
    return {"name": dataset["name"], "status": dataset["status"], "items": len(items),
            "hallucinated": sum(1 for i in items if i["hallucinated"] is True),
            "correct": sum(1 for i in items if i["hallucinated"] is False),
            "undecidable": sum(1 for i in items if i["hallucinated"] is None),
            "with_context": sum(1 for i in items if i["source_context"]),
            "with_span_labels": sum(1 for i in items if i["false_sentences"]),
            "fields": dataset["fields"], "label_means": dataset["label_means"],
            "skipped": dataset["skipped"]}


# ------------------------------------------------------------
# PS4: THE FIVE-FILE LEARNER DATA EXPORT
# ------------------------------------------------------------

PS4_FILES = {
    "students": ("students",),
    "content": ("content_catalog", "content", "catalog"),
    "assessments": ("assessment_scores", "assessments", "scores"),
    "engagement": ("engagement_logs", "engagement", "events"),
    "topic_mastery": ("topic_mastery", "mastery"),
    "topics": ("topics", "topic_graph", "curriculum"),
}
COMPLETE_WORDS = {"complete", "completed", "completion", "finish", "finished", "done"}


def find_ps4_files(directory):
    """{role: path} for the files of the export found in a folder."""

    if not os.path.isdir(directory):
        raise DatasetError(f"Not a folder: {directory}")
    present = {f.lower(): f for f in os.listdir(directory)}
    found = {}
    for role, stems in PS4_FILES.items():
        for stem in stems:
            for ext in (".csv", ".json", ".jsonl"):
                if stem + ext in present:
                    found[role] = os.path.join(directory, present[stem + ext])
                    break
            if role in found:
                break
    return found


def load_ps4(files, source="dataset", recompute=True):
    """
    Loads the files through backend/ingest.py (the caller has pointed the
    learner store at the database to fill). Only the arguments that
    ingest.ingest() accepts are passed; any file it does not take (e.g.
    topic_mastery on an older ingest) is listed in "not_ingested".
    """

    import ingest

    accepted = set(inspect.signature(ingest.ingest).parameters)
    kwargs = {role: path for role, path in files.items() if role in accepted}
    not_ingested = sorted(set(files) - set(kwargs))
    report = ingest.ingest(source=source, recompute=recompute, **kwargs)
    return {"files": {k: os.path.basename(v) for k, v in files.items()}, "ingest_report": report,
            "not_ingested": not_ingested}


def _field(row, *names):
    lower = {k.lower(): v for k, v in row.items()}
    for name in names:
        value = lower.get(name)
        if value not in (None, ""):
            return value.strip() if isinstance(value, str) else value
    return None


def read_events(path):
    """
    A held-out engagement log as [{student_id, content_id, event_type, at}]
    (event_type normalized: complete/view/...; at as ISO-8601 UTC).
    """

    import ingest

    events = []
    for row in read_table(path):
        sid = _field(row, "student_id", "learner_id", "user_id")
        cid = _field(row, "content_id", "item_id", "resource_id")
        event = str(_field(row, "event_type", "event", "action", "type") or "").lower()
        at = ingest.parse_time(_field(row, "timestamp", "at", "time", "date", "created_at"))
        if not sid or not cid or at is None:
            continue
        events.append({"student_id": str(sid), "content_id": str(cid), "at": at,
                       "event_type": "complete" if event in COMPLETE_WORDS else event})
    return events


def read_topic_mastery(path):
    """{(student_id, topic_id): mastery 0-1} from topic_mastery.csv (reference only)."""

    out = {}
    for row in read_table(path):
        sid = _field(row, "student_id", "learner_id", "user_id")
        tid = _field(row, "topic_id", "topic", "skill_id", "skill")
        value = _field(row, "mastery_level", "mastery", "mastery_score", "proficiency", "level")
        try:
            value = float(value)
        except (TypeError, ValueError):
            continue
        if value > 1:
            value = value / 100 if value <= 100 else None
        if sid and tid and value is not None:
            out[(str(sid), str(tid))] = max(0.0, min(1.0, value))
    return out
