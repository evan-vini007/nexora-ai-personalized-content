"""Browser test: practising weak points from the learning page.

python tools/ui_test/weak_scenarios.py

Fast mode with the fake quiz writer, throwaway databases, through the FastAPI
server: a quiz answered with three questions wrong -> the learning page lists
the topic under "needs practice" with a Practise button -> the button opens a
weak-points quiz in the dialog, on the facts that were answered wrongly.
"""

import asyncio
import json
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
os.environ["NEXORA_TEST_SERVER"] = "fastapi"
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, check  # noqa: E402
from learning_scenarios import answer_all, ask, learning_page, start_quiz  # noqa: E402


def stored(db, sql):
    with sqlite3.connect(db) as connection:
        return connection.execute(sql).fetchall()


async def run(page, db):
    await ask(page, "Explain recursion in Java")
    await start_quiz(page)
    await answer_all(page, db, wrong=3)
    await page.wait_for("!!document.querySelector('#quizBody .quiz-result')", timeout=30)
    check("a quiz with three wrong answers is graded", True)

    await learning_page(page)
    buttons = await page.eval("[...document.querySelectorAll('#lxWeak .lx-practise')].map(b => b.dataset.topic)")
    check("the topic that needs practice has a Practise button", len(buttons) >= 1, buttons)
    await page.screenshot(os.path.join(SHOTS, "weak-1-learning.png"))

    await page.click("#lxWeak .lx-practise")
    await page.wait_for("document.getElementById('assessDialog').open", timeout=10)
    await page.wait_for("!!document.querySelector('#assessDialog .quiz-question, #assessDialog .jr-keep, "
                        "#assessDialog .quiz-error')", timeout=60)
    title = await page.text("#assessTitle")
    sub = await page.text("#assessSub")
    check("the dialog opens a weak-points quiz", title.startswith("Weak points ·"), title)
    check("it says the questions are on what was answered wrongly", "answered wrongly" in sub, sub)
    await page.screenshot(os.path.join(SHOTS, "weak-2-quiz.png"))

    missed = set()
    for (raw_quiz, raw_result) in stored(db, "SELECT q.quiz, a.result FROM quiz_attempts a JOIN quizzes q "
                                             "ON q.id = a.quiz_id"):
        for answer in json.loads(raw_result)["answers"]:
            if not answer["is_correct"]:
                missed.add(answer["source"])
    weak = [json.loads(r[0]) for r in stored(db, "SELECT quiz FROM quizzes") if json.loads(r[0]).get("weak_review")]
    check("one weak-points quiz was made", len(weak) == 1, len(weak))
    sources = [q["source"] for q in weak[0]["questions"]] if weak else []
    check("every question is on a fact that was answered wrongly", sources and set(sources) <= missed,
          (sources, missed))


async def main():
    folder = tempfile.mkdtemp()
    db = os.path.join(folder, "history.db")
    server = start_server(db, env={"NEXORA_TEST_FAKE_QUIZ": "1"})
    browser = Browser()
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await page.eval("localStorage.clear()")
        await run(page, db)
        check("no JavaScript errors", not page.errors, page.errors[:3])
    finally:
        browser.stop()
        server.terminate()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
