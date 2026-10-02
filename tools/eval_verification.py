"""
Measure claim verification against hand-labelled claims.

    python tools/eval_verification.py            # real NLI model + index
    python tools/eval_verification.py --verbose  # show every claim
    python tools/eval_verification.py --set holdout  # untuned claims

Reports accuracy, a confusion matrix, and the two error types that
matter most for a reliability system:

  * false claims marked SUPPORTED / LIKELY_SUPPORTED (dangerous), and
  * true claims marked CONTRADICTED (erodes trust).
"""

import argparse
import json
import os
import sys
import time
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

import evidence  # noqa: E402
from nli import get_nli  # noqa: E402
from verification import STATUSES, verify_claims  # noqa: E402

SETS = {
    "dev": os.path.join(ROOT, "tests", "data", "verification_dev.json"),
    "holdout": os.path.join(ROOT, "tests", "data", "verification_holdout.json"),
    "holdout_v2": os.path.join(ROOT, "tests", "data", "verification_holdout_v2.json"),
}

POSITIVE = {"SUPPORTED", "LIKELY_SUPPORTED"}


def main():

    parser = argparse.ArgumentParser()
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--set", choices=sorted(SETS), default="dev",
                        help="dev: used for tuning; holdout*: for reporting")
    parser.add_argument("--json", metavar="PATH",
                        help="also write per-claim results and metrics to PATH")
    args = parser.parse_args()

    with open(SETS[args.set], encoding="utf-8") as handle:
        items = json.load(handle)["items"]

    nli = get_nli()
    if nli is None or not nli.is_installed():
        sys.exit("NLI model is not installed; see models/README.md.")

    evidence.get_store()  # sync knowledge/ into the index first

    claim_data = {"claims": [
        {"id": f"d{i}", "text": item["claim"]} for i, item in enumerate(items)
    ]}

    started = time.time()
    summary = verify_claims(claim_data, [], nli)
    elapsed = time.time() - started

    confusion = Counter()
    exact = acceptable = 0
    dangerous = []
    distrust = []

    for item, claim in zip(items, claim_data["claims"]):
        expected = item["expected"]
        got = claim["status"]
        ok = {expected, *item.get("acceptable", [])}

        confusion[(expected, got)] += 1
        exact += got == expected
        acceptable += got in ok

        if expected == "CONTRADICTED" and got in POSITIVE:
            dangerous.append((item["claim"], got, claim))
        if expected in POSITIVE and got == "CONTRADICTED":
            distrust.append((item["claim"], got, claim))

        if args.verbose or got not in ok:
            mark = "ok " if got in ok else "XX "
            print(f"{mark}{expected:>16} -> {got:<16} "
                  f"sup={claim.get('support_score')} con={claim.get('contradiction_score')}"
                  f"  {item['claim']}")
            if got not in ok and claim.get("evidence"):
                print(f"{'':22}premise: {claim['evidence']['text'][:140]}")

    n = len(items)
    print(f"\n{n} claims, model {summary['model']} on {summary['device']}, "
          f"{summary.get('pairs_scored')} pairs in {elapsed:.1f} s "
          f"(first call includes model load)")
    print(f"exact match:      {exact}/{n} = {exact / n:.0%}")
    print(f"acceptable match: {acceptable}/{n} = {acceptable / n:.0%}")
    print(f"false claims marked supported: {len(dangerous)}")
    print(f"true claims marked contradicted: {len(distrust)}")

    # Precision / recall per verdict family. "Supported" counts
    # SUPPORTED and LIKELY_SUPPORTED together: both tell the reader the
    # evidence backs the claim.
    def family(status):
        return "SUPPORTED" if status in POSITIVE else status

    metrics = {}
    print("\nper verdict (supported = supported or likely supported)")
    for verdict in ("SUPPORTED", "CONTRADICTED", "NOT_VERIFIED"):
        predicted = [i for i, c in enumerate(claim_data["claims"]) if family(c["status"]) == verdict]
        actual = [i for i, item in enumerate(items) if family(item["expected"]) == verdict]
        hits = len(set(predicted) & set(actual))
        precision = hits / len(predicted) if predicted else None
        recall = hits / len(actual) if actual else None
        metrics[verdict] = {"predicted": len(predicted), "actual": len(actual),
                            "correct": hits, "precision": precision, "recall": recall}
        fmt = lambda v: "n/a" if v is None else f"{v:.0%}"  # noqa: E731
        print(f"  {verdict:13} precision {fmt(precision):>4} ({hits}/{len(predicted)})"
              f"   recall {fmt(recall):>4} ({hits}/{len(actual)})")

    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump({
                "set": args.set, "claims": n, "exact": exact, "acceptable": acceptable,
                "false_marked_supported": len(dangerous),
                "true_marked_contradicted": len(distrust),
                "metrics": metrics,
                "model": summary["model"], "seconds": round(elapsed, 1),
                "confusion": {f"{e}->{g}": v for (e, g), v in confusion.items()},
                "items": [
                    {"claim": item["claim"], "expected": item["expected"],
                     "acceptable": item.get("acceptable", []), "got": c["status"],
                     "support": c.get("support_score"),
                     "contradiction": c.get("contradiction_score"),
                     "premise": (c.get("evidence") or {}).get("text")}
                    for item, c in zip(items, claim_data["claims"])
                ],
            }, handle, indent=2, ensure_ascii=False)
        print(f"\nwrote {args.json}")

    print("\nconfusion (rows = expected, columns = predicted)")
    short = {s: s[:9] for s in STATUSES}
    print(f"{'':17}" + "".join(f"{short[s]:>11}" for s in STATUSES))
    for row in STATUSES:
        if any(confusion[(row, col)] for col in STATUSES):
            print(f"{row:17}" + "".join(f"{confusion[(row, col)]:>11}" for col in STATUSES))


if __name__ == "__main__":
    main()
