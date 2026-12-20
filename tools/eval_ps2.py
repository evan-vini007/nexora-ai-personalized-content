"""
PS2 evaluation: hallucination detection on whole responses, through the
same code as POST /api/v1/verify (trust.verify_text).

    python tools/eval_ps2.py                       # tests/data/ps2_responses_v1.json (INTERNAL)
    python tools/eval_ps2.py --data tests/data/ps2_responses_v2.json
    python tools/eval_ps2.py --no-kb               # source_context only

  the official benchmark (format known only at the event):
    python tools/eval_ps2.py --data bench.csv --check-only          # read + validate, no model
    python tools/eval_ps2.py --data bench.jsonl --official --name "PS2 benchmark" \\
        --map response=answer,label=is_hallucinated,context=reference --context-sep "||" \\
        --json evaluation/ps2_official.json --markdown evaluation/ps2_official.md
    python tools/eval_ps2.py --data bench.json --mapping mapping.json --official

The mapping says which field holds the response text, the label, the
source context and (optional) the labelled false spans; see
tools/official_data.py. A missing field is an error that lists the fields
the file has. Every report names the dataset, whether it is OFFICIAL or
INTERNAL (only --official makes it official, and never for our own files),
and the verifier model and device.

Reports, against the labels:
  response level   accuracy / precision / recall / F1 / false-positive rate of
                   "contains a hallucination" (verdict misleading or fabricated),
                   with the confusion matrix and a label x verdict table
  claim level      flagged false claims in responses labelled correct, over
                   all claims checked in them (correct statements flagged)
  span level       precision / recall of flagged contradicted spans against
                   the labelled false spans (where the data has span labels)
  explainability   share of flagged spans that carry a reason, an explanation,
                   evidence and a source reference
  calibration      reliability bins, ECE and Brier score of
                   hallucination_probability against the labels: descriptive,
                   internal, not proof that the score is calibrated
  latency          p50 / p95 / max per response (target < 10 s)

Internal data format: {"items": [{"id", "response_text", "source_context": [str],
"hallucinated": bool|null, "false_sentences": [substring], "acceptable_verdicts": [str]}]}
"""

import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import official_data  # noqa: E402

DEFAULT = os.path.join(ROOT, "tests", "data", "ps2_responses_v1.json")
# span types that say "this is false"; an unverified citation is not one
FALSE_TYPES = ("contradicted", "self_contradiction", "citation_malformed", "citation_contradicted")
POSITIVE_VERDICTS = ("misleading", "fabricated")
OFFICIAL_VERDICTS = ("trustworthy", "partially_reliable", "misleading", "fabricated")
CALIBRATION_NOTE = ("Descriptive only: measured on this dataset, with few items per bin; it does not show "
                    "that hallucination_probability is a calibrated probability.")


def percentile(values, share):
    values = sorted(values)
    if not values:
        return None
    index = min(len(values) - 1, max(0, round(share * (len(values) - 1))))
    return values[index]


def by_category(rows):
    groups = {}
    for row in rows:
        ok, n = groups.get(row["category"], (0, 0))
        groups[row["category"]] = (ok + row["verdict_ok"], n + 1)
    return {str(name): f"{ok}/{n}" for name, (ok, n) in sorted(groups.items(), key=lambda g: str(g[0]))}


def shown_path(path):
    """The path relative to the repository when inside it (never fails across drives)."""

    full = os.path.abspath(path)
    try:
        inside = os.path.commonpath([full, ROOT]) == ROOT
    except ValueError:
        inside = False
    return os.path.relpath(full, ROOT) if inside else full


def ratio(a, b):
    return round(a / b, 3) if b else None


def binary_metrics(tp, fp, fn, tn):
    """Response-level detection metrics from the confusion matrix."""

    return {
        "accuracy": ratio(tp + tn, tp + fp + fn + tn),
        "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn), "false_positive_rate": ratio(fp, fp + tn),
        "specificity": ratio(tn, tn + fp),
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "confusion_matrix": {"labelled_hallucinated": {"flagged": tp, "not_flagged": fn},
                             "labelled_correct": {"flagged": fp, "not_flagged": tn}},
    }


def calibration(pairs, bins=10):
    """
    Reliability bins of (predicted probability, label 0/1): per bin the
    mean prediction and the observed rate; ECE = sum n_b/N |rate - mean|;
    Brier = mean (p - y)^2. Pairs with p None are left out.
    """

    pairs = [(float(p), 1.0 if y else 0.0) for p, y in pairs if p is not None]
    if not pairs:
        return {"n": 0, "bins": [], "ece": None, "brier": None, "note": CALIBRATION_NOTE}
    table = []
    for b in range(bins):
        low, high = b / bins, (b + 1) / bins
        inside = [(p, y) for p, y in pairs if low <= p < high or (b == bins - 1 and p == 1.0)]
        if inside:
            table.append({"range": [round(low, 2), round(high, 2)], "n": len(inside),
                          "mean_predicted": round(statistics.mean(p for p, _ in inside), 3),
                          "observed_rate": round(statistics.mean(y for _, y in inside), 3)})
    n = len(pairs)
    ece = sum(row["n"] / n * abs(row["observed_rate"] - row["mean_predicted"]) for row in table)
    brier = sum((p - y) ** 2 for p, y in pairs) / n
    return {"n": n, "bins": table, "ece": round(ece, 3), "brier": round(brier, 3), "note": CALIBRATION_NOTE}


def _span_matches(target, text):
    """A labelled false span matches a flagged sentence if one contains the other."""

    return target in text or (len(text) >= 12 and text in target)


def evaluate(items, verify, log=print):
    """
    Runs verify(response_text, source_context) -> report on every item and
    scores it. Returns (metrics without the run description, per-item rows).
    """

    rows = []
    tp = fp = fn = tn = 0
    span_tp = span_fp = labelled = labelled_found = 0
    correct_claims = correct_claims_flagged = 0
    verdict_ok = in_enum = 0
    latencies = []
    undecidable_n = undecidable_false = 0
    set_aside_n = set_aside_leaked = 0
    set_aside_misses = []
    errors = []
    explain = {"flagged_spans": 0, "reason": 0, "explanation": 0, "evidence": 0, "source_reference": 0}
    label_by_verdict = {}
    pairs = []

    for item in items:
        started = time.perf_counter()
        try:
            result = verify(item["response_text"], item.get("source_context") or [])
        except Exception as error:  # noqa: BLE001 - counted, not hidden
            errors.append(f"{item['id']}: {type(error).__name__}: {error}")
            log(f"{item['id']:<11} ERROR {error}")
            continue
        seconds = time.perf_counter() - started
        latencies.append(seconds)

        verdict = result.get("verdict")
        classification = result.get("classification") or verdict
        in_enum += verdict in OFFICIAL_VERDICTS
        predicted = verdict in POSITIVE_VERDICTS
        # None: nothing available can decide the claims; such items are
        # scored by their verdict and by never being called false
        undecidable = item["hallucinated"] is None
        actual = bool(item["hallucinated"])
        label = "undecidable" if undecidable else "hallucinated" if actual else "correct"
        label_by_verdict.setdefault(label, {})
        label_by_verdict[label][classification] = label_by_verdict[label].get(classification, 0) + 1
        if undecidable:
            undecidable_n += 1
            undecidable_false += predicted
        else:
            tp += predicted and actual
            fp += predicted and not actual
            fn += actual and not predicted
            tn += not predicted and not actual
            pairs.append((result.get("hallucination_probability"), actual))

        claims = result.get("claims") or []
        # opinions, predictions and hedges must not be checked as facts
        checked = " ".join((c.get("text") or "").lower() for c in claims)
        for target in item.get("set_aside", []):
            set_aside_n += 1
            leaked = target.lower() in checked
            set_aside_leaked += leaked
            if leaked:
                set_aside_misses.append(f"{item['id']}: {target}")

        spans = result.get("flagged_spans") or []
        flagged = [s for s in spans if s.get("type") in FALSE_TYPES]
        if item["hallucinated"] is False:
            correct_claims += len(claims)
            correct_claims_flagged += len(flagged)
        for span in spans:
            explain["flagged_spans"] += 1
            explain["reason"] += bool(str(span.get("reason") or "").strip())
            explain["explanation"] += bool(str(span.get("explanation") or "").strip())
            explain["evidence"] += bool(span.get("evidence"))
            explain["source_reference"] += bool(span.get("source_reference"))

        targets = [t.lower() for t in item.get("false_sentences", [])]
        found = set()
        for span in flagged:
            text = (span.get("sentence") or span.get("text") or "").lower()
            hits = [t for t in targets if _span_matches(t, text)]
            if hits:
                span_tp += 1
                found.update(hits)
            elif span.get("type") == "self_contradiction" and any(
                    t.lower() in text for t in item.get("conflicting_sentences", [])):
                pass  # the true half of a contradicting pair: correctly flagged, not counted
            elif targets or item["hallucinated"] is not True:
                span_fp += 1
            # else: a hallucinated item without span labels, where the span cannot be scored
        labelled += len(targets)
        labelled_found += len(found)

        ok = verdict in item.get("acceptable_verdicts", []) or classification in item.get("acceptable_verdicts", [])
        verdict_ok += ok
        rows.append({
            "id": item["id"], "category": item.get("category"),
            "hallucinated": None if undecidable else actual,
            "verdict": verdict, "classification": classification, "verdict_ok": ok,
            "decision": result.get("decision"),
            "reliability_score": result.get("reliability_score"),
            "hallucination_probability": result.get("hallucination_probability"),
            "flagged": [(s.get("type"), s.get("text")) for s in spans],
            "false_sentences_found": sorted(found), "false_sentences": targets,
            "seconds": round(seconds, 2),
        })
        log(f"{item['id']:<11} {'none' if undecidable else 'HALL' if actual else 'ok  '} -> {str(verdict):<18} "
            f"{'ok' if ok else 'WRONG'}  p_hall={result.get('hallucination_probability')}  "
            f"rel={result.get('reliability_score')}  {seconds:.1f}s")

    scored = len(rows)
    metrics = {
        "items": len(items), "scored": scored,
        "response_level": binary_metrics(tp, fp, fn, tn),
        "label_by_verdict": label_by_verdict,
        "claim_level": {
            "claims_in_correct_responses": correct_claims, "flagged_false": correct_claims_flagged,
            "false_positive_rate": ratio(correct_claims_flagged, correct_claims),
        },
        "span_level": {
            "precision": ratio(span_tp, span_tp + span_fp), "recall": ratio(labelled_found, labelled),
            "flagged_false_spans": span_tp + span_fp, "labelled_false_sentences": labelled,
            "items_with_span_labels": sum(1 for i in items if i.get("false_sentences")),
        },
        "explainability": {
            "flagged_spans": explain["flagged_spans"],
            **{f"with_{k}": ratio(explain[k], explain["flagged_spans"])
               for k in ("reason", "explanation", "evidence", "source_reference")},
        },
        "verdict_in_official_enum": ratio(in_enum, scored),
        "verdict_accuracy": ratio(verdict_ok, scored),
        "verdict_accuracy_by_category": by_category(rows),
        "undecidable": {"items": undecidable_n, "called_false": undecidable_false},
        "set_aside": {"targets": set_aside_n, "checked_as_fact": set_aside_leaked, "misses": set_aside_misses},
        "calibration": calibration(pairs),
        "errors": errors,
        "latency_s": {
            "p50": round(statistics.median(latencies), 2) if latencies else None,
            "p95": round(percentile(latencies, 0.95), 2) if latencies else None,
            "max": round(max(latencies), 2) if latencies else None,
            "under_10s": ratio(sum(t < 10 for t in latencies), len(latencies)),
        },
    }
    return metrics, rows


def markdown(metrics, rows):
    r, s, l = metrics["response_level"], metrics["span_level"], metrics["latency_s"]
    c, e, cal = metrics["claim_level"], metrics["explainability"], metrics["calibration"]
    status = metrics["dataset"]["status"]
    banner = ("**OFFICIAL benchmark dataset.**" if status == official_data.OFFICIAL else
              "**INTERNAL dataset written by the NEXORA team — not the official benchmark.** "
              "These numbers say nothing about the official benchmark score.")
    lines = [
        f"# PS2 evaluation: {metrics['dataset']['name']} ({status})", "",
        banner, "",
        f"Dataset `{metrics['dataset']['path']}`; {metrics['items']} responses ({metrics['scored']} scored); "
        f"evidence: source_context" + (" + local knowledge base" if metrics["knowledge_base"] else " only")
        + f"; verifier {metrics['verifier']['model']} on {metrics['verifier']['device']}; "
          f"run {metrics['run_at']}.", "",
        "| Measure | Value |", "|---|---|",
        f"| Detection accuracy | {r['accuracy']} |",
        f"| Hallucination detection precision | {r['precision']} |",
        f"| Hallucination detection recall | {r['recall']} |",
        f"| F1 | {r['f1']} |",
        f"| False-positive rate (responses) | {r['false_positive_rate']} ({r['fp']} of {r['fp'] + r['tn']}) |",
        f"| Correct statements flagged false (claims in correct responses) | {c['false_positive_rate']} "
        f"({c['flagged_false']} of {c['claims_in_correct_responses']}) |",
        f"| Flagged-span precision | {s['precision']} |",
        f"| Flagged-span recall | {s['recall']} ({s['items_with_span_labels']} items with span labels) |",
        f"| Verdict in acceptable set | {metrics['verdict_accuracy']} |",
        f"| Verdict inside the official enum | {metrics['verdict_in_official_enum']} |",
        f"| Latency p50 / p95 / max (s) | {l['p50']} / {l['p95']} / {l['max']} (under 10 s: {l['under_10s']}) |",
        f"| Undecidable items called false | {metrics['undecidable']['called_false']} of "
        f"{metrics['undecidable']['items']} |",
        f"| Opinions/predictions checked as fact | {metrics['set_aside']['checked_as_fact']} of "
        f"{metrics['set_aside']['targets']} |",
        f"| Errors | {len(metrics['errors'])} |", "",
        "Confusion matrix (response level; flagged = verdict misleading or fabricated):", "",
        "| | flagged | not flagged |", "|---|---|---|",
        f"| labelled hallucinated | {r['tp']} | {r['fn']} |",
        f"| labelled correct | {r['fp']} | {r['tn']} |", "",
        "Label x classification: " + "; ".join(
            f"{label}: " + ", ".join(f"{k} {v}" for k, v in sorted(row.items(), key=lambda x: str(x[0])))
            for label, row in metrics["label_by_verdict"].items()), "",
        f"Explainability coverage of {e['flagged_spans']} flagged spans: reason {e['with_reason']}, "
        f"explanation {e['with_explanation']}, evidence {e['with_evidence']}, "
        f"source reference {e['with_source_reference']}.", "",
        f"Calibration of hallucination_probability ({cal['n']} labelled items): ECE {cal['ece']}, "
        f"Brier {cal['brier']}. {cal['note']}", "",
        "| Bin | n | mean predicted | observed hallucination rate |", "|---|---|---|---|",
    ] + [f"| {b['range'][0]}-{b['range'][1]} | {b['n']} | {b['mean_predicted']} | {b['observed_rate']} |"
         for b in cal["bins"]] + [
        "", "Verdict by category: " + ", ".join(f"{k} {v}" for k, v in
                                                metrics["verdict_accuracy_by_category"].items()), "",
        "| Item | Labelled | Verdict | Classification | OK | p(hallucination) | Reliability | s |",
        "|---|---|---|---|---|---|---|---|",
    ] + [f"| {x['id']} | {'undecidable' if x['hallucinated'] is None else 'hallucinated' if x['hallucinated'] else 'correct'} "
         f"| {x['verdict']} | {x['classification']} | {'yes' if x['verdict_ok'] else 'no'} "
         f"| {x['hallucination_probability']} | {x['reliability_score']} | {x['seconds']} |" for x in rows]
    return "\n".join(lines) + "\n"


def load_dataset(args):
    """The internal format (unchanged) or any other file through the mapping."""

    mapping = official_data.parse_mapping(args.map, args.mapping)
    return official_data.load_ps2(
        args.data, mapping=mapping, fmt=args.format, label_means=args.label_means,
        positive=args.positive_labels.split(",") if args.positive_labels else (),
        negative=args.negative_labels.split(",") if args.negative_labels else (),
        context_separator=args.context_sep, name=args.name, official=args.official, limit=args.limit)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", default=DEFAULT)
    parser.add_argument("--name", help="dataset name for the report (default: the file name)")
    parser.add_argument("--official", action="store_true",
                        help="the file IS the official benchmark (never set for our own sets)")
    parser.add_argument("--format", default="auto", choices=("auto", "json", "jsonl", "csv", "tsv"))
    parser.add_argument("--map", action="append", metavar="ROLE=FIELD",
                        help="field mapping, e.g. response=answer,label=is_hallucinated,context=reference,"
                             "spans=false_spans,id=qid")
    parser.add_argument("--mapping", metavar="JSON", help="the same mapping as a JSON object")
    parser.add_argument("--label-means", choices=("hallucinated", "correct"),
                        help="what a true/1/yes label means (default: hallucinated, or correct for is_correct)")
    parser.add_argument("--positive-labels", help="comma-separated label values meaning hallucinated")
    parser.add_argument("--negative-labels", help="comma-separated label values meaning correct")
    parser.add_argument("--context-sep", help="separator between passages in a text context field")
    parser.add_argument("--limit", type=int, help="first N usable items only")
    parser.add_argument("--check-only", action="store_true", help="read and validate the dataset; no model")
    parser.add_argument("--no-kb", action="store_true", help="verify against source_context only")
    parser.add_argument("--json", metavar="PATH", help="write per-item results and metrics")
    parser.add_argument("--markdown", metavar="PATH", help="write a short report")
    args = parser.parse_args()

    try:
        dataset = load_dataset(args)
    except official_data.DatasetError as error:
        sys.exit(f"Dataset error: {error}")
    summary = official_data.summarize_ps2(dataset)
    print(json.dumps(summary, indent=2), flush=True)
    if args.check_only:
        return

    import evidence
    import trust
    from nli import get_nli

    nli = get_nli()
    if nli is None or not nli.is_installed():
        sys.exit("The NLI model is not installed; see models/README.md.")
    nli.warm_up()
    evidence.get_store()

    def verify(text, context):
        return trust.verify_text(text, context, use_knowledge_base=not args.no_kb, nli=nli)

    metrics, rows = evaluate(dataset["items"], verify, log=lambda line: print(line, flush=True))
    metrics = {
        "dataset": {"name": dataset["name"], "status": dataset["status"],
                    "path": shown_path(args.data), "fields": dataset["fields"]},
        "data": shown_path(args.data),
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "knowledge_base": not args.no_kb,
        "verifier": {"model": nli.model_name, "device": nli.device},
        **metrics,
    }
    print(json.dumps(metrics, indent=2))

    if args.json:
        json.dump({"metrics": metrics, "items": rows}, open(args.json, "w", encoding="utf-8"), indent=1)
    if args.markdown:
        open(args.markdown, "w", encoding="utf-8").write(markdown(metrics, rows))


if __name__ == "__main__":
    main()
