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
}

POSITIVE = {"SUPPORTED", "LIKELY_SUPPORTED"}


def main():

    parser = argparse.ArgumentParser()
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--set", choices=sorted(SETS), default="dev",
                        help="dev: used for tuning; holdout: for reporting")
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

    print("\nconfusion (rows = expected, columns = predicted)")
    short = {s: s[:9] for s in STATUSES}
    print(f"{'':17}" + "".join(f"{short[s]:>11}" for s in STATUSES))
    for row in STATUSES:
        if any(confusion[(row, col)] for col in STATUSES):
            print(f"{row:17}" + "".join(f"{confusion[(row, col)]:>11}" for col in STATUSES))


if __name__ == "__main__":
    main()
