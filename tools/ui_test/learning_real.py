"""The learning loop with the real local models (Ollama + NLI), in the browser.

python tools/ui_test/learning_real.py ["question"]

Slow (several minutes): the answer, its verification and a real quiz.
Prints the quiz the model wrote, so its questions can be judged by eye.
"""

import asyncio
import json
import os
import sqlite3
import sys
import tempfile
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")      # quiz text may hold arrows etc.
sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, check, nav  # noqa: E402
from learning_scenarios import answer_all, api, ask, learning_page  # noqa: E402


async def main():
    question = sys.argv[1] if len(sys.argv) > 1 else "Explain inheritance in Java"
    db = os.path.join(tempfile.mkdtemp(), "history.db")
    server = start_server(db, real=True)
    browser = Browser()
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await page.eval("localStorage.clear()")

        started = time.time()
        await ask(page, question, timeout=900)          # every level with the real model: minutes
        print(f"answer and all levels: {time.time() - started:.0f} s")
        summary = await page.text("#askSummaryBody")
        check("real: the answer has its reliability analysis", "%" in summary or "claims" in summary.lower(),
              summary[:200])

        started = time.time()
        await page.click('#quizBody [data-quiz="start"]')
        await page.wait_for("!!document.querySelector('#quizBody .quiz-question, #quizBody .quiz-error')",
                            timeout=400)
        error = await page.eval("(document.querySelector('#quizBody .quiz-error') || {}).textContent || ''")
        print(f"quiz: {time.time() - started:.0f} s")
        check("real: the local model wrote a checked quiz", not error, error.strip())
        if error:
            return
        await page.screenshot(os.path.join(SHOTS, "real-quiz.png"))

        await answer_all(page, db, wrong=1)
        with sqlite3.connect(db) as connection:
            stored = json.loads(connection.execute("SELECT quiz FROM quizzes").fetchone()[0])
        print(json.dumps({k: stored[k] for k in ("topic", "domain", "area", "next_topics")}, indent=1))
        print("generator:", json.dumps(stored["generator"], indent=1))
        for q in stored["questions"]:
            print(f"- [{q['difficulty']}/{q['type']}] {q['question']}")
            for i, option in enumerate(q["options"]):
                print("    ", "*" if i == q["answer_index"] else " ", option)
            print("     source:", q["source"])
        result = await page.text("#quizBody .quiz-result-head")
        print("result:", result.replace("\n", " | "))
        await page.screenshot(os.path.join(SHOTS, "real-result.png"), full=True)

        _, snap = api("/learning")
        n = len(stored["questions"])
        check("real: the profile counts the quiz", snap["profile"]["answers"] == {"correct": n - 1, "total": n},
              snap["profile"]["answers"])
        await learning_page(page)
        await page.screenshot(os.path.join(SHOTS, "real-learning.png"), full=True)
        check("real: no JavaScript errors", not page.errors, page.errors)
    finally:
        browser.stop()
        server.terminate()

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")


if __name__ == "__main__":
    asyncio.run(main())
