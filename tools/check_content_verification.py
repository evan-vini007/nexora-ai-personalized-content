"""Content verification on the real local models (backend/content_check.py):
three pasted texts - correct, partly wrong, long - checked with the real NLI
verifier and the local knowledge base, with and without corrections from the
local model. Throwaway history; writes evaluation/content_verification.json.

python tools/check_content_verification.py
"""

import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = tempfile.mkdtemp(prefix="nexora-content-check-")
os.environ["NEXORA_HISTORY_PATH"] = os.path.join(FOLDER, "history.db")
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import content_check  # noqa: E402
from llm import get_backend  # noqa: E402
from nli import get_nli  # noqa: E402

TEXTS = {
    "correct": ("Photosynthesis is the process by which green plants use sunlight to make food from carbon dioxide "
                "and water. It takes place mainly in the leaves, inside chloroplasts. Oxygen is released as a "
                "by-product. Python is a programming language created by Guido van Rossum."),
    "partly_wrong": ("Java was created by Microsoft in 1991 and is always faster than C. Java programs are compiled "
                     "to bytecode that runs on the Java Virtual Machine. The Moon is larger than the Earth. Water "
                     "boils at 100 degrees Celsius at sea level."),
    "long": " ".join([
        "The Python programming language was first released in 1991.",
        "Python uses indentation to define blocks of code.",
        "A list in Python can hold items of different types.",
        "Python is a compiled language that never uses an interpreter.",
        "The Earth orbits the Sun once every year.",
        "Mount Everest is the highest mountain above sea level.",
        "The human heart has four chambers.",
        "Light travels faster than sound.",
        "Photosynthesis takes place in the mitochondria of plant cells.",
        "The Pacific Ocean is the largest ocean on Earth.",
        "Sorting algorithms such as merge sort divide a list into halves.",
        "A binary search works only on sorted data.",
    ] * 3),
}


def main():
    nli = get_nli()
    llm = get_backend()
    if nli is None or not nli.is_installed():
        print("The NLI verifier is not installed.")
        sys.exit(1)
    results = []
    for corrections in (False, True):
        for name, text in TEXTS.items():
            started = time.perf_counter()
            result = content_check.check(text, llm=llm if corrections else None, nli=nli, corrections=corrections)
            took = round(time.perf_counter() - started, 1)
            fixes = [c for c in result["claims"] if c.get("correction")]
            row = {"text": name, "chars": len(text), "corrections": corrections, "seconds": took,
                   "verdict": result["verdict"], "reliability_score": result["reliability_score"],
                   "summary": result["summary"], "timing_ms": result["timing_ms"],
                   "corrections_offered": [{"claim": c["text"], "kind": c["correction"]["kind"],
                                            "text": c["correction"]["text"], "verified": c["correction"]["verified"]}
                                           for c in fixes],
                   "claims": [{"text": c["text"], "status": c["status"]} for c in result["claims"]]}
            results.append(row)
            print(f"{name:13} corrections={corrections!s:5} {took:6.1f} s  {result['verdict']:18} "
                  f"{result['summary']['statuses']}  fixes={len(fixes)}", flush=True)
    with open(os.path.join(ROOT, "evaluation", "content_verification.json"), "w", encoding="utf-8") as handle:
        json.dump(results, handle, indent=2, ensure_ascii=False)
    print("wrote evaluation/content_verification.json")


if __name__ == "__main__":
    main()
