"""The learning journey with the real local models, in the browser.

python tools/ui_test/journey_real.py ["first question"]

question -> its learning path (local model) -> recommended next with the
reason -> "Learn Next" -> the topic joins the same path -> Topic Check
unlocked -> cumulative assessment (timed) -> mastery per topic -> the
next recommendation -> My learning journeys. Slow (10-20 minutes).
"""

import asyncio
import json
import os
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, check, nav  # noqa: E402

ANSWERED = "!document.getElementById('quizCard').hidden && document.getElementById('stopBtn').hidden"


async def ask(page, question):
    """Asks through the page; a real answer with its levels can take several minutes."""

    await nav(page, "ask")
    await page.eval(f"""(() => {{ const t = document.getElementById('topic');
        t.value = {question!r}; t.dispatchEvent(new Event('input')); }})()""")
    await page.click("#generateBtn")
    await page.wait_for(ANSWERED, timeout=900)
    await asyncio.sleep(0.5)

PATH_READY = "!!document.querySelector('#journeyBody .jr-progress, #journeyBody .jr-note')"


async def journey(page):
    await page.wait_for(PATH_READY, timeout=400)
    return await page.eval("""(() => ({
        note: (document.querySelector('#journeyBody .jr-note') || {}).textContent || '',
        subject: (document.querySelector('#journeyBody .jr-subject') || {}).textContent || '',
        percent: (document.querySelector('#journeyBody .jr-percent') || {}).textContent || '',
        topics: [...document.querySelectorAll('#journeyBody .jr-topic')].map(li => li.innerText.replace(/\\s+/g, ' ')),
        rec: (document.querySelector('#journeyBody .jr-rec') || {}).innerText || '',
        milestones: [...document.querySelectorAll('#journeyBody .jr-ms')].map(li => li.innerText.replace(/\\s+/g, ' '))
    }))()""")


def show(state):
    print(f"  subject: {state['subject']}  progress: {state['percent']}")
    for topic in state["topics"]:
        print("   ", topic)
    print("  recommendation:", state["rec"].replace("\n", " | "))
    for milestone in state["milestones"]:
        print("   milestone:", milestone)


async def main():
    question = sys.argv[1] if len(sys.argv) > 1 else "Explain photosynthesis."
    db = os.path.join(tempfile.mkdtemp(), "history.db")
    server = start_server(db, real=True)
    browser = Browser()
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await page.eval("localStorage.clear()")

        # A: the first question makes the path, with a connected next topic and why
        started = time.time()
        await ask(page, question)
        state = await journey(page)
        print(f"\n[{question}] answer + path: {time.time() - started:.0f} s")
        show(state)
        check("A: the question is placed on a learning path", bool(state["subject"]) and not state["note"],
              state["note"])
        check("A: the recommendation says why", "Why:" in state["rec"], state["rec"][:200])
        await page.screenshot(os.path.join(SHOTS, "journey-1-path.png"), full=True)

        # Learn Next until the Topic Check unlocks (20% of the path, at least 2 topics)
        unlocked = "!!document.querySelector('#journeyBody [data-jr=\"assess\"][data-kind=\"topic_check\"]')"
        previous = state
        for step in range(1, 4):
            if await page.eval(unlocked):
                break
            recommended = await page.eval("document.querySelector('#journeyBody [data-jr=\"learn\"]').dataset.topic")
            started = time.time()
            await page.click('#journeyBody [data-jr="learn"]')
            await page.wait_for("document.getElementById('stopBtn').hidden === false", timeout=30)
            await page.wait_for(ANSWERED, timeout=900)
            await asyncio.sleep(1)
            nxt = await journey(page)
            print(f"\n[Learn Next: {recommended}] answer + path: {time.time() - started:.0f} s")
            show(nxt)
            current = [t for t in nxt["topics"] if t.startswith("→")]
            check(f"Learn Next {step}: the topic is current on the same path",
                  nxt["subject"] == state["subject"] and current and recommended in current[0], current)
            check(f"Learn Next {step}: progress grew", nxt["percent"] != previous["percent"],
                  (previous["percent"], nxt["percent"]))
            await page.screenshot(os.path.join(SHOTS, f"journey-2-next-{step}.png"), full=True)
            previous = nxt

        # D: the Topic Check covers both studied topics
        start = await page.eval(unlocked)
        check("Topic Check is unlocked", start)
        if not start:
            return
        started = time.time()
        await page.click('#journeyBody [data-jr="assess"][data-kind="topic_check"]')
        await page.wait_for("!!document.querySelector('#assessDialog .quiz-question, #assessDialog .quiz-error, "
                            "#assessDialog .jr-keep')", timeout=300)
        seconds = time.time() - started
        failure = await page.eval("(document.querySelector('#assessDialog .quiz-error, #assessDialog .jr-keep') "
                                  "|| {}).innerText || ''")
        print(f"\nassessment: {seconds:.0f} s")
        check("D: the assessment was made", not failure, failure.strip()[:300])
        check("D: made within about 90 s", seconds <= 120, f"{seconds:.0f} s")
        await page.screenshot(os.path.join(SHOTS, "journey-3-assessment.png"))
        if failure:
            return

        with sqlite3.connect(db) as connection:
            rows = connection.execute("SELECT quiz FROM quizzes WHERE interaction_id IS NULL").fetchall()
        stored = json.loads(rows[-1][0])
        print("blueprint:", json.dumps(stored["blueprint"], indent=1))
        print("generator:", json.dumps({k: stored["generator"][k] for k in ("seconds", "planned", "model_calls")}))
        topics = sorted(set(stored["topic_of"].values()))
        check("D: questions on more than one studied topic", len(topics) >= 2, topics)
        for q in stored["questions"]:
            print(f"- [{stored['topic_of'][q['id']]}] {q['question']}")
            for i, option in enumerate(q["options"]):
                print("    ", "*" if i == q["answer_index"] else " ", option)

        # E: answer one topic's questions wrongly -> it is marked for revision
        weak_topic = stored["topic_of"][stored["questions"][0]["id"]]
        count = len(stored["questions"])
        for index in range(count):
            await page.click(f'#assessDialog [data-quiz-goto="{index}"]')
            q_text = await page.eval("document.querySelector('#assessDialog .quiz-q-text').textContent")
            q = next(x for x in stored["questions"] if x["question"] == q_text)
            right = q["options"][q["answer_index"]]
            pick = right if stored["topic_of"][q["id"]] != weak_topic else None
            await page.eval(f"""(() => {{
                const labels = [...document.querySelectorAll('#assessDialog .quiz-option')];
                const want = {json.dumps(pick)};
                const label = want === null
                    ? labels.find(l => l.querySelector('.quiz-option-text').textContent !== {json.dumps(right)})
                    : labels.find(l => l.querySelector('.quiz-option-text').textContent === want);
                label.querySelector('input').click();
            }})()""")
        await page.click('#assessDialog [data-quiz="submit"]')
        await page.wait_for("!!document.querySelector('#assessDialog .quiz-result')", timeout=60)
        result = await page.text("#assessDialog .quiz-result")
        print("\nresult:\n", result[:1500])
        check("E: mastery is shown per topic", "Mastery by topic" in result.upper() or "MASTERY BY TOPIC" in result,
              result[:200])
        check("E: the weak topic is recommended for revision", "Revise" in result or "REVISE" in result,
              result[:600])
        await page.screenshot(os.path.join(SHOTS, "journey-4-result.png"), full=True)

        await page.click('#assessDialog [data-quiz="close"]')
        await nav(page, "path")
        await page.wait_for("!!document.querySelector('#jrPaths .jr-path')", timeout=30)
        await asyncio.sleep(0.5)
        await page.screenshot(os.path.join(SHOTS, "journey-5-page.png"), full=True)
        listed = await page.text("#jrPaths")
        check("My learning journeys lists the path", state["subject"] in listed, listed[:200])
        check("no JavaScript errors", not page.errors, page.errors)
    finally:
        browser.stop()
        server.terminate()

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")


if __name__ == "__main__":
    asyncio.run(main())
