"""Does the answer really change with the learner's preferences? Measured
with the real local model (Ollama), not assumed.

python tools/check_personalization.py

One question, asked
  - at the three levels (one generation, all levels)
  - in each style (beginner)
  - with no interest and with four interests (beginner, simple style)
and measured: words, sentence length, code blocks, a diagram, story cues,
and how often each interest's vocabulary occurs compared with the answer
without an interest. Throwaway databases. Writes
evaluation/personalization_checks.json and .md.
"""

import json
import os
import re
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
folder = tempfile.mkdtemp(prefix="nexora-personalization-")
os.environ.update(NEXORA_HISTORY_PATH=os.path.join(folder, "history.db"),
                  NEXORA_LEARNERS_PATH=os.path.join(folder, "learners.db"),
                  NEXORA_COURSES_PATH=os.path.join(folder, "courses.db"))
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import app  # noqa: E402

QUESTION = "What is recursion in programming?"
STORY_CUES = re.compile(r"\b(imagine|once upon|story|meet|named|one day|picture this|let's say)\b", re.IGNORECASE)
VOCABULARY = {
    "Artificial Intelligence": r"\b(ai|artificial intelligence|machine learning|neural|model|chatbot|robot|training)\b",
    "Cybersecurity": r"\b(security|secure|attack|attacker|hacker|password|malware|firewall|encrypt\w*|threat|virus)\b",
    "Software Development": r"\b(software|developer|app|application|codebase|project|bug|feature|team)\b",
    "Sports & Fitness": r"\b(sport\w*|team|player|game|match|score|coach|tournament|football|cricket|training)\b",
}
ROWS = []


def text_of(variant):
    return str((variant.get("content") or {}).get("content") or "")


def measure(variant):
    text = text_of(variant)
    prose = re.sub(r"```.*?```", "", text, flags=re.S)
    words = re.findall(r"[A-Za-z']+", prose)
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", prose) if s.strip()]
    return {"words": len(words), "avg_sentence_words": round(len(words) / max(1, len(sentences)), 1),
            "code_blocks": text.count("```") // 2, "diagram": bool((variant.get("diagram") or {}).get("available")),
            "story_cues": len(STORY_CUES.findall(prose)),
            "vocabulary": {k: len(re.findall(v, prose, re.IGNORECASE)) for k, v in VOCABULARY.items()},
            "generator": (variant.get("generator") or {}).get("backend"),
            "start": prose.strip()[:160].replace("\n", " ")}


def generate(preferences, levels=None):
    started = time.time()
    body = app.process_generation(QUESTION, {**{"level": "beginner", "style": "simple", "interests": []}, **preferences},
                                  levels=levels)
    return body, round(time.time() - started)


def main():
    print(f"model: {app.get_backend().model if app.get_backend() else 'rules'}", flush=True)

    body, seconds = generate({}, levels=None)
    for level in ("beginner", "intermediate", "advanced"):
        ROWS.append({"group": "level", "case": level, "seconds": seconds, **measure(body["variants"][level])})
        print("level", level, ROWS[-1]["words"], "words", flush=True)

    for style in ("simple", "story-based", "practical", "visual"):
        body, seconds = generate({"style": style}, levels=["beginner"])
        ROWS.append({"group": "style", "case": style, "seconds": seconds, **measure(body["variants"]["beginner"])})
        print("style", style, ROWS[-1]["story_cues"], "story cues", ROWS[-1]["code_blocks"], "code", flush=True)

    baseline = next(r for r in ROWS if r["group"] == "style" and r["case"] == "simple")
    for interest in VOCABULARY:
        body, seconds = generate({"interests": [interest]}, levels=["beginner"])
        row = {"group": "interest", "case": interest, "seconds": seconds, **measure(body["variants"]["beginner"])}
        row["vocabulary_vs_no_interest"] = (row["vocabulary"][interest], baseline["vocabulary"][interest])
        ROWS.append(row)
        print("interest", interest, row["vocabulary_vs_no_interest"], flush=True)

    write_report()


def write_report():
    with open(os.path.join(ROOT, "evaluation", "personalization_checks.json"), "w", encoding="utf-8") as handle:
        json.dump(ROWS, handle, indent=2, ensure_ascii=False)
    levels = [r for r in ROWS if r["group"] == "level"]
    styles = [r for r in ROWS if r["group"] == "style"]
    interests = [r for r in ROWS if r["group"] == "interest"]
    lines = [f"# Personalization with the real model ({time.strftime('%Y-%m-%d')})", "",
             f"`python tools/check_personalization.py`, question: *{QUESTION}*", "",
             "## Levels (one generation)", "", "| Level | Words | Words per sentence | Code blocks |", "|---|---|---|---|"]
    lines += [f"| {r['case']} | {r['words']} | {r['avg_sentence_words']} | {r['code_blocks']} |" for r in levels]
    lines += ["", "## Styles (beginner)", "", "| Style | Words | Story cues | Code blocks | Diagram | Opening |",
              "|---|---|---|---|---|---|"]
    lines += [f"| {r['case']} | {r['words']} | {r['story_cues']} | {r['code_blocks']} | {'yes' if r['diagram'] else 'no'} "
              f"| {r['start'][:90]} |" for r in styles]
    lines += ["", "## Interests (beginner, simple)", "",
              "| Interest | Its vocabulary in the answer | Same vocabulary without an interest | Opening |", "|---|---|---|---|"]
    lines += [f"| {r['case']} | {r['vocabulary_vs_no_interest'][0]} | {r['vocabulary_vs_no_interest'][1]} "
              f"| {r['start'][:90]} |" for r in interests]
    lines += ["", "Vocabulary counts are word matches (e.g. Cybersecurity: security, attack, password, malware, ...), "
              "a rough measure: they show whether the examples moved to the learner's field, not how well."]
    with open(os.path.join(ROOT, "evaluation", "personalization_checks.md"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print("wrote evaluation/personalization_checks.json and .md")


if __name__ == "__main__":
    main()
