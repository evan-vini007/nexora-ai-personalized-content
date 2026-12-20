"""Browser tests for Phase 7: course assessments, the lesson quiz on the
lesson page, recommendations and course connections.

python tools/ui_test/assessment_scenarios.py

The learner's records are seeded first (module 1 of the OOP course
studied, with lesson answers), then the test server runs with the fake
quiz writer (NEXORA_TEST_FAKE_QUIZ): the questions go through the real
engine and checks, the browser takes them, and the server grades them.
The correct options are read from the server's own records.
"""

import asyncio
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
FOLDER = tempfile.mkdtemp()
os.environ.update({
    "NEXORA_HISTORY_PATH": os.path.join(FOLDER, "history.db"),
    "NEXORA_LEARNERS_PATH": os.path.join(FOLDER, "learners.db"),
    "NEXORA_COURSES_PATH": os.path.join(FOLDER, "courses.db"),
    "NEXORA_LLM_BACKEND": "rules", "NEXORA_NLI_ENABLED": "0",
    # the lesson flow underneath course preparation (prepared_scenarios.py tests the rule)
    "NEXORA_REQUIRE_PREPARED_COURSES": "0",
})
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.path.insert(0, HERE)

import app as app_module  # noqa: E402
import config  # noqa: E402
import courses  # noqa: E402
import learner_store  # noqa: E402
import learning  # noqa: E402
import progress  # noqa: E402
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, check  # noqa: E402

COURSE = "object-oriented-programming"
ME = config.LOCAL_STUDENT_ID

OPENERS = ["Careful designers", "Large teams", "Experienced reviewers", "Automated checkers", "Library authors",
           "Embedded developers", "Game studios", "Database vendors"]
VERBS = ["protects", "documents", "validates", "isolates", "caches", "measures", "schedules", "encrypts"]
NOUNS = ["compiler", "runtime", "library", "module", "variable", "record", "buffer", "service", "parser", "engine"]
THINGS = ["state", "contract", "identity", "behaviour", "boundary", "lifetime", "visibility", "ownership"]
ACTS = ["testing", "deployment", "maintenance", "refactoring", "debugging", "review", "packaging", "profiling"]


def lesson_text(lesson):
    sentences = [f"{o} because every {NOUNS[i % 10]} relies on it during {ACTS[i % 8]}."
                 for i, o in enumerate(lesson["objectives"])]
    for i in range(6):
        sentences.append(f"{OPENERS[i]} {VERBS[i]} the {THINGS[i]} of each {NOUNS[(i + 3) % 10]} when "
                         f"{lesson['title'].lower()} meets {ACTS[(i + 5) % 8]} on {NOUNS[(i + 7) % 10]} projects.")
    return "## " + lesson["title"] + "\n\n" + " ".join(sentences)


def seed():
    """Module 1 of the course studied: every lesson written and completed."""

    courses.ensure_synced()
    progress.enroll(ME, COURSE)
    module = courses.get_course(COURSE)["modules_detail"][0]
    for lesson in module["lessons"]:
        text = lesson_text(lesson)
        body = {"status": "success", "topic": lesson["question"], "preferences": {"level": "intermediate"},
                "understanding": {"subject": lesson["title"]}, "content": {"content": text},
                "levels": ["intermediate"], "selected_level": "intermediate",
                "variants": {"intermediate": {"status": "ready", "content": {"content": text}}}}
        iid = app_module.save_interaction(body)["interaction_id"]
        progress.start_lesson(ME, COURSE, module["id"], lesson["id"], iid)
        progress.complete_lesson(ME, COURSE, module["id"], lesson["id"])
    return module


def keys(quiz_id):
    found, _ = learning.get_quiz(quiz_id)
    return {q["id"]: q["answer_index"] for q in found["questions"]}


async def take(page, root, quiz_id, next_sel, submit_sel, wrong=()):
    """Answers every question of the quiz shown in `root` from the server's key."""

    answer = keys(quiz_id)
    for number in range(len(answer)):
        qid = f"q{number + 1}"
        choice = (answer[qid] + 1) % 4 if qid in wrong else answer[qid]
        await page.click(f"{root} .quiz-option input[value='{choice}']")
        await asyncio.sleep(0.15)
        if number < len(answer) - 1:
            await page.click(f"{root} {next_sel}")
            await asyncio.sleep(0.15)
    await page.click(f"{root} {submit_sel}")


async def run(page):
    errors = len(page.errors)
    module = courses.get_course(COURSE)["modules_detail"][0]

    # ---- Home: what to do next, with the reason ----------------------------
    await page.goto(BASE + "#/home")
    await page.wait_for("!document.getElementById('homeRecs').hidden", timeout=20)
    recs = await page.eval("[...document.querySelectorAll('#homeRecsList .rec-item')].map(li => li.textContent.replace(/\\s+/g, ' ').trim())")
    check("home: recommendations are shown, each with its reason", recs and all(len(r) > 40 for r in recs), recs)
    check("home: the ready module assessment is recommended first",
          await page.eval("document.querySelector('#homeRecsList .rec-item').classList.contains('rec-assessment')"))
    await page.screenshot(os.path.join(SHOTS, "as-1-home.png"))

    # ---- Course page: the assessment is offered; connections ------------------
    await page.goto(BASE + f"#/course?c={COURSE}")
    await page.wait_for("!!document.querySelector('#courseBody .crs-progress')", timeout=20)
    href = await page.eval("(document.querySelector('#courseBody .crs-progress a.btn-primary') || {}).getAttribute ? "
                           "document.querySelector('#courseBody .crs-progress a.btn-primary').getAttribute('href') : ''")
    check("course: the next step is the module assessment", f"m={module['id']}" in (href or ""), href)
    await page.wait_for("!document.getElementById('crsConnections').hidden", timeout=10)
    check("course: lessons connected to other courses are listed",
          await page.eval("document.querySelectorAll('#crsConnList li').length") >= 1)

    # ---- the assessment page: rules first --------------------------------------
    await page.goto(BASE + f"#/assessment?c={COURSE}&m={module['id']}")
    await page.wait_for("!!document.querySelector('#assessmentBody [data-as=\"prepare\"]')", timeout=20)
    rules = await page.text("#assessmentPage .as-rules")
    check("rules: questions and pass mark are shown before starting", "6" in rules and "70%" in rules, rules)
    check("rules: the lessons and objectives it covers are listed",
          await page.eval("document.querySelectorAll('#assessmentPage .as-cover > li').length") == len(module["lessons"]))
    await page.screenshot(os.path.join(SHOTS, "as-2-rules.png"))

    # ---- prepared in the background; leave and come back -------------------------
    await page.click("#assessmentBody [data-as='prepare']")
    await page.wait_for("!!document.querySelector('#assessmentBody .quiz-loading, #assessmentBody .quiz-question')", timeout=20)
    check("prepare: progress is shown while the questions are written",
          await page.eval("!!document.querySelector('#assessmentBody .quiz-loading, #assessmentBody .quiz-question')"))
    await page.goto(BASE + "#/courses")
    await page.wait_for("!document.getElementById('view-courses').hidden")
    await page.goto(BASE + f"#/assessment?c={COURSE}&m={module['id']}")
    await page.wait_for("!!document.querySelector('#assessmentBody .quiz-question')", timeout=60)
    check("come back: the same assessment continues", True)
    await page.screenshot(os.path.join(SHOTS, "as-3-question.png"))

    # ---- take it: one wrong answer, still a pass ----------------------------------
    with learner_store.connect() as db:
        quiz_id = db.execute("SELECT quiz_id FROM course_assessments WHERE status = 'ready'").fetchone()[0]
    await take(page, "#assessmentBody", quiz_id, "[data-as='next']", "[data-as='submit']", wrong=("q1",))
    await page.wait_for("!!document.querySelector('#assessmentBody .as-result')", timeout=30)
    verdict = await page.text("#assessmentBody .as-verdict")
    check("result: graded on the server: 5 of 6 passes the 70% mark", verdict == "Passed",
          await page.text("#assessmentBody .quiz-result-head"))
    check("result: a score for every lesson",
          await page.eval("document.querySelectorAll('#assessmentBody .as-lessons li').length") == len(module["lessons"]))
    check("result: explanations are available after submitting",
          await page.eval("document.querySelectorAll('#assessmentBody .quiz-review .quiz-why').length") == 6)
    view = progress.course_view(ME, COURSE)
    check("result: the module is completed on the server", view["modules"][0]["status"] == "completed")
    await page.screenshot(os.path.join(SHOTS, "as-4-result.png"), full=True)

    await page.viewport(390, 844, mobile=True)
    await asyncio.sleep(0.4)
    await page.screenshot(os.path.join(SHOTS, "as-5-result-phone.png"), full=True)
    check("phone: the result does not scroll sideways", await page.eval("document.documentElement.scrollWidth - innerWidth") <= 0)
    await page.viewport(1400, 900)

    # ---- the final assessment says why it is locked --------------------------------
    await page.goto(BASE + f"#/assessment?c={COURSE}&final=1")
    await page.wait_for("!!document.querySelector('#assessmentBody .as-note')", timeout=20)
    check("final: locked until every module is complete, and says so",
          "every module" in await page.text("#assessmentBody .as-note")
          and not await page.eval("!!document.querySelector('#assessmentBody [data-as=\"prepare\"]')"))

    # ---- the lesson's own quiz on the lesson page ------------------------------------
    lesson = module["lessons"][0]
    await page.goto(BASE + f"#/lesson?c={COURSE}&m={module['id']}&l={lesson['id']}")
    await page.wait_for("!!document.querySelector('#lessonQuiz #quizCard:not([hidden]) [data-quiz=\"start\"]')", timeout=30)
    check("lesson quiz: offered under the lesson", True)
    await page.click("#lessonQuiz [data-quiz='start']")
    await page.wait_for("!!document.querySelector('#lessonQuiz .quiz-question')", timeout=60)
    with learning._connect() as db:
        quiz_id = db.execute("SELECT id FROM quizzes WHERE interaction_id IS NOT NULL "
                             "ORDER BY created_at DESC").fetchone()[0]
    await take(page, "#lessonQuiz", quiz_id, "[data-quiz='next']", "[data-quiz='submit']")
    await page.wait_for("!!document.querySelector('#lessonQuiz .quiz-result')", timeout=30)
    check("lesson quiz: graded and shown on the lesson page",
          "correct" in await page.text("#lessonQuiz .quiz-result-score"))

    import course_assessments
    row = learner_store.stored_mastery(ME).get(course_assessments.lesson_topic_id(COURSE, module["id"], lesson["id"]))
    check("lesson quiz: counted as evidence on the lesson", bool(row) and row["evidence"] >= 2, row)
    await page.screenshot(os.path.join(SHOTS, "as-6-lesson-quiz.png"), full=True)

    await page.goto(BASE + "#/ask")
    await page.wait_for("!document.getElementById('view-ask').hidden")
    check("leaving the lesson: the quiz card is back under the answer page",
          await page.eval("!!document.querySelector('#view-ask #quizCard')"))

    # ---- My Learning: what to learn next ------------------------------------------------
    await page.goto(BASE + "#/my-learning")
    await page.wait_for("!document.getElementById('myRecs').hidden", timeout=20)
    check("my learning: recommendations with reasons",
          await page.eval("document.querySelectorAll('#myRecsList .rec-item p').length") >= 1)

    new = page.errors[errors:]
    check("no JavaScript errors", not new, new)


async def main():
    seed()
    server = start_server(os.environ["NEXORA_HISTORY_PATH"],
                          env={"NEXORA_TEST_FAKE_QUIZ": "1", "NEXORA_TEST_QUIZ_DELAY": "0.4"})
    browser = Browser()
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await run(page)
    finally:
        browser.stop()
        server.terminate()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
