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

    for item in items:
        started = time.perf_counter()
        result = trust.verify_text(item["response_text"], item.get("source_context") or [],
                                   use_knowledge_base=not args.no_kb, nli=nli)
        seconds = time.perf_counter() - started
        latencies.append(seconds)

        predicted = result["verdict"] in ("misleading", "fabricated")
        actual = bool(item["hallucinated"])
        tp += predicted and actual
        fp += predicted and not actual
        fn += actual and not predicted
        tn += not predicted and not actual

        flagged = [s for s in result["flagged_spans"] if s["type"] in FALSE_TYPES]
        targets = [t.lower() for t in item.get("false_sentences", [])]
        found = set()
        for span in flagged:
            text = (span.get("sentence") or span.get("text") or "").lower()
            hits = [t for t in targets if t in text]
            if hits:
                span_tp += 1
                found.update(hits)
            else:
                span_fp += 1
        labelled += len(targets)
        labelled_found += len(found)

        ok = result["verdict"] in item.get("acceptable_verdicts", [])
        verdict_ok += ok
        rows.append({
            "id": item["id"], "category": item.get("category"), "hallucinated": actual,
            "verdict": result["verdict"], "verdict_ok": ok, "decision": result["decision"],
            "reliability_score": result["reliability_score"],
            "hallucination_probability": result["hallucination_probability"],
            "flagged": [(s["type"], s["text"]) for s in result["flagged_spans"]],
            "false_sentences_found": sorted(found), "false_sentences": targets,
            "seconds": round(seconds, 2),
        })
        print(f"{item['id']:<11} {'HALL' if actual else 'ok  '} -> {result['verdict']:<18} "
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
            f"| Latency p50 / p95 / max (s) | {l['p50']} / {l['p95']} / {l['max']} |", "",
            "| Item | Labelled | Verdict | OK | p(hallucination) | Reliability | s |",
            "|---|---|---|---|---|---|---|",
        ] + [f"| {x['id']} | {'hallucinated' if x['hallucinated'] else 'correct'} | {x['verdict']} | "
             f"{'yes' if x['verdict_ok'] else 'no'} | {x['hallucination_probability']} | "
             f"{x['reliability_score']} | {x['seconds']} |" for x in rows]
        open(args.markdown, "w", encoding="utf-8").write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
