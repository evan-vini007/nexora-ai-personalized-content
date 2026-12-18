"""Browser tests for PS4 (Learning Path) and the PS2 validation report.

python tools/ui_test/ps4_scenarios.py

Fast mode: rule-based answers, fake quiz writer, no NLI (so the report
says "unverifiable"); synthetic learners and the demo personas loaded
into the test server's own learner store.
"""

import asyncio
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from learning_scenarios import answer_all, api, ask, start_quiz  # noqa: E402
from scenarios import RESULTS, check, nav  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


async def path_page(page, student=None, topic=""):
    await nav(page, "path")
    await page.wait_for("document.querySelectorAll('#lpStudent option').length > 0", timeout=20)
    if student:
        await page.eval(f"document.getElementById('lpStudent').value = {student!r}")
    await page.eval(f"document.getElementById('lpTopic').value = {topic!r}")
    await page.eval("document.querySelector('#lpTopicForm button').click()")
    await page.wait_for("document.querySelectorAll('#lpRecs .lp-rec').length > 0 && "
                        "document.getElementById('lpStatus').textContent.startsWith('Ranked')", timeout=20)
    await asyncio.sleep(0.3)


async def run(page, db):
    errors = len(page.errors)

    # ---- a new learner -----------------------------------------------
    await path_page(page)
    recs = await page.eval("document.querySelectorAll('#lpRecs .lp-rec').length")
    check("path: a new learner gets ranked recommendations", recs == 6, recs)
    check("path: the new learner is told the estimates come from their level",
          await page.visible("#lpCold"))
    reasons = await page.eval("[...document.querySelectorAll('#lpRecs .lp-reason')].map(e => e.textContent)")
    check("path: every recommendation states its reason", all(r.startswith("Recommended because") for r in reasons),
          reasons[:2])
    check("path: mastery for every catalog topic is shown",
          await page.eval("document.querySelectorAll('#lpMastery .lp-m').length") >= 28)
    await page.screenshot(os.path.join(SHOTS, "ps4-1-new.png"), full=True)

    # ---- a synthetic weak learner ------------------------------------
    await path_page(page, "demo-weak", "recursion")
    first = await page.eval("document.querySelector('#lpRecs .lp-rec').innerText")
    check("path: the weak persona is told to reinforce recursion, with their score",
          "Reinforce" in first and "Recursion" in first and "40%" in first, first)
    steps = await page.eval("[...document.querySelectorAll('#lpPath .lp-step-tag')].map(e => e.textContent)")
    check("path: the learning path ends with recursion as the next step", steps and steps[-1] == "next step", steps)
    await page.screenshot(os.path.join(SHOTS, "ps4-2-weak.png"), full=True)

    # ---- the loop: answer -> quiz -> mastery -> recommendation ----------
    await ask(page, "Explain recursion in Java")
    await start_quiz(page)
    await answer_all(page, db, right=1)
    line = await page.text("#quizBody .quiz-mastery")
    check("loop: the quiz result shows the new mastery", "Recursion mastery is now" in line and "gap" in line, line)
    await nav(page, "ask")
    await path_page(page, "local-learner", "recursion")
    first = await page.eval("document.querySelector('#lpRecs .lp-rec').innerText")
    check("loop: your learning path now reinforces recursion with your quiz score",
          "Reinforce" in first and "Recursion" in first and "last assessment score" in first, first)
    gap = await page.eval("""[...document.querySelectorAll('#lpMastery .lp-m')]
        .filter(e => e.querySelector('.lp-m-name').textContent === 'Recursion').map(e => e.className)[0]""")
    check("loop: recursion is marked as a gap in your mastery", "lp-m-gap" in (gap or ""), gap)
    await page.screenshot(os.path.join(SHOTS, "ps4-3-after-quiz.png"), full=True)

    # ---- PS2 report on the reliability page ------------------------------
    await nav(page, "reliability")
    await asyncio.sleep(0.5)
    verdict = await page.eval("(document.querySelector('#validationCard .vr-verdict') || {}).textContent || ''")
    check("PS2: the reliability page shows the validation verdict and decision",
          await page.visible("#validationCard") and verdict == "Unverifiable"
          and await page.text("#validationCard .vr-decision") == "Review", verdict)
    await page.screenshot(os.path.join(SHOTS, "ps2-1-report.png"))

    # ---- recommendation -> generation ----------------------------------
    await page.eval("document.querySelector('#lpRecs [data-lp-learn]').click()")
    await page.wait_for("!document.getElementById('view-ask').hidden", timeout=10)
    question = await page.eval("document.getElementById('topic').value")
    check("handoff: 'Learn this with NEXORA' puts the resource into the question box",
          question.startswith("Explain Recursion"), question)
    _, events = api("/api/v1/students/local-learner/mastery")
    check("handoff: the opened resource is recorded as engagement", events is not None)

    # ---- phone ---------------------------------------------------------
    await page.viewport(390, 844, mobile=True)
    await path_page(page, "demo-weak", "recursion")
    overflow = await page.eval("document.documentElement.scrollWidth - innerWidth")
    check("phone: the learning path does not scroll sideways", overflow <= 0, overflow)
    await page.screenshot(os.path.join(SHOTS, "ps4-4-phone.png"), full=True)
    await page.viewport(1400, 900)

    new = page.errors[errors:]
    check("no JavaScript errors", not new, new)


async def main():
    folder = tempfile.mkdtemp()
    db = os.path.join(folder, "history.db")
    env = {**os.environ, "NEXORA_LEARNERS_PATH": os.path.join(folder, "learners.db")}
    subprocess.run([sys.executable, os.path.join(ROOT, "tools", "make_demo_learners.py"), "--students", "20",
                    "--out", os.path.join(folder, "csv"), "--load"], check=True, env=env, stdout=subprocess.DEVNULL)
    browser = Browser()
    server = start_server(db, env={"NEXORA_TEST_FAKE_QUIZ": "1"})
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await page.eval("localStorage.clear()")
        await run(page, db)
    finally:
        browser.stop()
        server.terminate()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
