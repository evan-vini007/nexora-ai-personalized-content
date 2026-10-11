"""Course assessments with the real local models.

python tools/check_course_assessments.py [--course object-oriented-programming] [--final] [--out results.json]

In a throwaway database: the local model writes a short lesson for every
lesson of the course (from its title and objectives; the full answer
pipeline is not run, so this measures the assessment step), the lessons
are marked studied, and then each module assessment (and with --final the
final assessment) is prepared by course_assessments.build with the
configured model and NLI verifier. Prints the time, how many questions
were accepted, why others were dropped and a few sample questions.
"""

import argparse
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = tempfile.mkdtemp()
os.environ.update({"NEXORA_HISTORY_PATH": os.path.join(FOLDER, "history.db"),
                   "NEXORA_LEARNERS_PATH": os.path.join(FOLDER, "learners.db"),
                   "NEXORA_COURSES_PATH": os.path.join(FOLDER, "courses.db")})
sys.path.insert(0, os.path.join(ROOT, "backend"))

import app as app_module  # noqa: E402
import config  # noqa: E402
import course_assessments as ca  # noqa: E402
import courses  # noqa: E402
import progress  # noqa: E402
from llm import get_backend  # noqa: E402
from nli import get_nli  # noqa: E402

ME = config.LOCAL_STUDENT_ID


def write_lesson(llm, course, module, lesson):
    prompt = (f"Write a short lesson (about 250 words, plain Markdown, no code) for the course {course['title']}, "
              f"module {module['title']}: \"{lesson['title']}\". It must teach: "
              + "; ".join(lesson["objectives"]) + ". Use clear factual sentences.")
    return llm.chat([{"role": "user", "content": prompt}], temperature=0.3, max_tokens=520).text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--course", default="object-oriented-programming")
    parser.add_argument("--final", action="store_true")
    parser.add_argument("--modules", type=int, default=0, help="only the first N module assessments (0: all)")
    parser.add_argument("--out")
    args = parser.parse_args()

    llm, nli = get_backend(), get_nli()
    print("model:", getattr(llm, "model", None), "· NLI:", "on" if nli else "off")
    courses.ensure_synced()
    course = courses.get_course(args.course)
    progress.enroll(ME, args.course)
    written = {"lessons": 0, "seconds": 0.0}

    def study(module):
        """The module's lessons written by the model, then studied and completed."""
        t = time.time()
        for lesson in module["lessons"]:
            text = write_lesson(llm, course, module, lesson)
            body = {"status": "success", "topic": lesson["question"], "preferences": {"level": "intermediate"},
                    "understanding": {"subject": lesson["title"]}, "content": {"content": text},
                    "levels": ["intermediate"], "selected_level": "intermediate",
                    "variants": {"intermediate": {"status": "ready", "content": {"content": text}}}}
            iid = app_module.save_interaction(body)["interaction_id"]
            progress.start_lesson(ME, args.course, module["id"], lesson["id"], iid)
            progress.complete_lesson(ME, args.course, module["id"], lesson["id"])
        written["lessons"] += len(module["lessons"])
        written["seconds"] += time.time() - t

    results = []

    def run(kind, module_id=None):
        record = {"assessment_id": f"check-{kind}-{module_id}", "learner_id": ME, "course_id": args.course,
                  "kind": kind, "module_id": module_id}
        with ca.store.connect() as db:
            db.execute("INSERT OR REPLACE INTO course_assessments (assessment_id, learner_id, course_id, kind, module_id, "
                       "status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'preparing', ?, ?)",
                       (record["assessment_id"], ME, args.course, kind, module_id, ca.now(), ca.now()))
        view = progress.course_view(ME, args.course)
        t = time.time()
        try:
            made = ca.build(record, course, view, llm, nli)
            gen = made["generator"]
            out = {"kind": kind, "module": module_id, "ok": True, "seconds": round(time.time() - t, 1),
                   "questions": len(made["questions"]), "planned": gen["planned"], "calls": gen["model_calls"],
                   "dropped": gen["dropped"], "lessons": sorted({q["concept"] for q in made["questions"]}),
                   "samples": [{"q": q["question"], "options": q["options"], "key": q["answer_index"]}
                               for q in made["questions"][:2]]}
        except ca.AssessmentError as error:
            out = {"kind": kind, "module": module_id, "ok": False, "seconds": round(time.time() - t, 1),
                   "error": str(error)}
        print(f"\n{kind} {module_id or ''}: {'OK' if out['ok'] else 'FAILED'} in {out['seconds']} s"
              + (f" · {out['questions']}/{out['planned']} planned · {out['calls']} model calls · "
                 f"{len(out['dropped'])} dropped" if out["ok"] else f" · {out['error']}"))
        for why in out.get("dropped", [])[:5]:
            print("   dropped:", why[:140])
        for sample in out.get("samples", []):
            print("   Q:", sample["q"], "| key:", sample["options"][sample["key"]][:90])
        results.append(out)

    # module by module, as a learner goes: the next module opens when this one is passed
    for number, module in enumerate(course["modules_detail"]):
        if not args.final and args.modules and number >= args.modules:
            break
        study(module)
        if not args.modules or number < args.modules:
            run("module", module["id"])
        progress.record_attempt(ME, args.course, "module", 1, 1, module_id=module["id"], ref=f"pass-{module['id']}")
    print(f"\n{written['lessons']} lessons written by the model in {written['seconds']:.0f} s")
    if args.final:
        run("final")

    ok = [r for r in results if r["ok"]]
    times = sorted(r["seconds"] for r in ok)
    print(f"\n{len(ok)}/{len(results)} assessments prepared"
          + (f" · median {times[len(times) // 2]} s · max {times[-1]} s" if times else ""))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(results, handle, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
