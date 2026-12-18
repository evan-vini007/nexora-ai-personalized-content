"""
PS2 evaluation: hallucination detection on whole responses, through the
same code as POST /api/v1/verify (trust.verify_text).

    python tools/eval_ps2.py                       # tests/data/ps2_responses_v1.json
    python tools/eval_ps2.py --data other.json     # e.g. the official benchmark, same format
    python tools/eval_ps2.py --no-kb               # source_context only

Reports, against hand labels:
  response level   precision / recall / F1 / false-positive rate of
                   "contains a hallucination" (verdict misleading or fabricated)
  span level       precision / recall of flagged contradicted spans against
                   the labelled false sentences
  verdict          share of items whose verdict is one of the acceptable ones
  latency          p50 / p95 / max per response (target < 10 s)

Data format: {"items": [{"id", "response_text", "source_context": [str],
"hallucinated": bool, "false_sentences": [substring], "acceptable_verdicts": [str]}]}
"""

import argparse
import json
import os
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

import evidence  # noqa: E402
import trust  # noqa: E402
from nli import get_nli  # noqa: E402

DEFAULT = os.path.join(ROOT, "tests", "data", "ps2_responses_v1.json")
FALSE_TYPES = ("contradicted", "self_contradiction")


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
    return {name: f"{ok}/{n}" for name, (ok, n) in sorted(groups.items())}


def ratio(a, b):
    return round(a / b, 3) if b else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default=DEFAULT)
    parser.add_argument("--no-kb", action="store_true", help="verify against source_context only")
    parser.add_argument("--json", metavar="PATH", help="write per-item results and metrics")
    parser.add_argument("--markdown", metavar="PATH", help="write a short report")
    args = parser.parse_args()

    items = json.load(open(args.data, encoding="utf-8"))["items"]
    nli = get_nli()
    if nli is None or not nli.is_installed():
        sys.exit("The NLI model is not installed; see models/README.md.")
    nli.warm_up()
    evidence.get_store()

    rows = []
    tp = fp = fn = tn = 0
    span_tp = span_fp = labelled = labelled_found = 0
    verdict_ok = 0
    latencies = []
    undecidable_n = undecidable_false = 0
    set_aside_n = set_aside_leaked = 0
    set_aside_misses = []
    errors = []

    for item in items:
        started = time.perf_counter()
        try:
            result = trust.verify_text(item["response_text"], item.get("source_context") or [],
                                       use_knowledge_base=not args.no_kb, nli=nli)
        except Exception as error:  # noqa: BLE001 - counted, not hidden
            errors.append(f"{item['id']}: {type(error).__name__}: {error}")
            print(f"{item['id']:<11} ERROR {error}", flush=True)
            continue
        seconds = time.perf_counter() - started
        latencies.append(seconds)

        predicted = result["verdict"] in ("misleading", "fabricated")
        # None: nothing available can decide the claims; such items are
        # scored by their verdict and by never being called false
        undecidable = item["hallucinated"] is None
        actual = bool(item["hallucinated"])
        if undecidable:
            undecidable_n += 1
            undecidable_false += predicted
        else:
            tp += predicted and actual
            fp += predicted and not actual
            fn += actual and not predicted
            tn += not predicted and not actual

        # opinions, predictions and hedges must not be checked as facts
        checked = " ".join((c.get("text") or "").lower() for c in result["claims"])
        for target in item.get("set_aside", []):
            set_aside_n += 1
            leaked = target.lower() in checked
            set_aside_leaked += leaked
            if leaked:
                set_aside_misses.append(f"{item['id']}: {target}")

        flagged = [s for s in result["flagged_spans"] if s["type"] in FALSE_TYPES]
        targets = [t.lower() for t in item.get("false_sentences", [])]
        found = set()
        for span in flagged:
            text = (span.get("sentence") or span.get("text") or "").lower()
            hits = [t for t in targets if t in text]
            if hits:
                span_tp += 1
                found.update(hits)
            elif span["type"] == "self_contradiction" and any(
                    t.lower() in text for t in item.get("conflicting_sentences", [])):
                pass  # the true half of a contradicting pair: correctly flagged, not counted
            else:
                span_fp += 1
        labelled += len(targets)
        labelled_found += len(found)

        ok = result["verdict"] in item.get("acceptable_verdicts", [])
        verdict_ok += ok
        rows.append({
            "id": item["id"], "category": item.get("category"),
            "hallucinated": None if undecidable else actual,
            "verdict": result["verdict"], "verdict_ok": ok, "decision": result["decision"],
            "reliability_score": result["reliability_score"],
            "hallucination_probability": result["hallucination_probability"],
            "flagged": [(s["type"], s["text"]) for s in result["flagged_spans"]],
            "false_sentences_found": sorted(found), "false_sentences": targets,
            "seconds": round(seconds, 2),
        })
        print(f"{item['id']:<11} {'none' if undecidable else 'HALL' if actual else 'ok  '} -> {result['verdict']:<18} "
              f"{'ok' if ok else 'WRONG'}  p_hall={result['hallucination_probability']}  "
              f"rel={result['reliability_score']}  {seconds:.1f}s", flush=True)

    metrics = {
        "data": os.path.relpath(args.data, ROOT), "items": len(items),
        "knowledge_base": not args.no_kb,
        "response_level": {
            "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
            "f1": ratio(2 * tp, 2 * tp + fp + fn), "false_positive_rate": ratio(fp, fp + tn),
            "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        },
        "span_level": {
            "precision": ratio(span_tp, span_tp + span_fp), "recall": ratio(labelled_found, labelled),
            "flagged_false_spans": span_tp + span_fp, "labelled_false_sentences": labelled,
        },
        "verdict_accuracy": ratio(verdict_ok, len(items)),
        "verdict_accuracy_by_category": by_category(rows),
        "undecidable": {"items": undecidable_n, "called_false": undecidable_false},
        "set_aside": {"targets": set_aside_n, "checked_as_fact": set_aside_leaked,
                      "misses": set_aside_misses},
        "errors": errors,
        "latency_s": {
            "p50": round(statistics.median(latencies), 2), "p95": round(percentile(latencies, 0.95), 2),
            "max": round(max(latencies), 2), "under_10s": ratio(sum(t < 10 for t in latencies), len(latencies)),
        },
        "verifier": {"model": nli.model_name, "device": nli.device},
    }
    print(json.dumps(metrics, indent=2))

    if args.json:
        json.dump({"metrics": metrics, "items": rows}, open(args.json, "w", encoding="utf-8"), indent=1)
    if args.markdown:
        r, s, l = metrics["response_level"], metrics["span_level"], metrics["latency_s"]
        lines = [
            f"# PS2 evaluation: {metrics['data']}", "",
            f"{len(items)} responses; evidence: source_context"
            + (" + local knowledge base" if metrics["knowledge_base"] else " only")
            + f"; verifier {metrics['verifier']['model']} on {metrics['verifier']['device']}.", "",
            "| Measure | Value |", "|---|---|",
            f"| Hallucination detection precision | {r['precision']} |",
            f"| Hallucination detection recall | {r['recall']} |",
            f"| F1 | {r['f1']} |",
            f"| False-positive rate | {r['false_positive_rate']} |",
            f"| Flagged-span precision | {s['precision']} |",
            f"| Flagged-span recall | {s['recall']} |",
            f"| Verdict in acceptable set | {metrics['verdict_accuracy']} |",
            f"| Latency p50 / p95 / max (s) | {l['p50']} / {l['p95']} / {l['max']} |",
            f"| Undecidable items called false | {metrics['undecidable']['called_false']} of "
            f"{metrics['undecidable']['items']} |",
            f"| Opinions/predictions checked as fact | {metrics['set_aside']['checked_as_fact']} of "
            f"{metrics['set_aside']['targets']} |",
            f"| Errors | {len(errors)} |", "",
            "Verdict by category: " + ", ".join(f"{k} {v}" for k, v in
                                                metrics["verdict_accuracy_by_category"].items()), "",
            "| Item | Labelled | Verdict | OK | p(hallucination) | Reliability | s |",
            "|---|---|---|---|---|---|---|",
        ] + [f"| {x['id']} | {'undecidable' if x['hallucinated'] is None else 'hallucinated' if x['hallucinated'] else 'correct'} | {x['verdict']} | "
             f"{'yes' if x['verdict_ok'] else 'no'} | {x['hallucination_probability']} | "
             f"{x['reliability_score']} | {x['seconds']} |" for x in rows]
        open(args.markdown, "w", encoding="utf-8").write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
