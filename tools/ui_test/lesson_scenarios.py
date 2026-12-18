"""Browser tests for the lesson page: a course lesson written by the AI engine,
completed, the next lesson, leaving and coming back, Stop.

python tools/ui_test/lesson_scenarios.py

Fast mode (no models): the OOP course's first lessons are covered by the
offline notes. Each pipeline stage waits a little (NEXORA_TEST_STAGE_DELAY)
so a running generation can be left and stopped.
"""

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from learning_scenarios import api  # noqa: E402
from scenarios import RESULTS, check  # noqa: E402

COURSE = "object-oriented-programming"
CONTENT = "!!document.querySelector('#lessonContent .ls-body:not(.ls-streaming)')"


async def at(page, hash_, ready, timeout=30):
    await page.eval(f"location.hash = {hash_!r}")
    await page.wait_for(ready, timeout=timeout)
    await asyncio.sleep(0.3)


async def run(page):
    errors = len(page.errors)
    await page.goto(BASE + f"#/course?c={COURSE}")
    await page.wait_for("!!document.querySelector('#courseBody [data-crs=\"enroll\"]')", timeout=20)
    await page.click("#courseBody [data-crs='enroll']")
    await page.wait_for("!!document.querySelector('#courseBody .crs-progress [data-crs=\"start\"]')", timeout=20)

    # ---- lesson 1 written on the lesson page ---------------------------
    await page.click("#courseBody .crs-progress [data-crs='start']")
    await page.wait_for("location.hash.startsWith('#/lesson') && !!document.querySelector('#lessonPage .ls-title')", timeout=20)
    check("lesson: Start opens the lesson page", "Why object-oriented programming" in await page.text("#lessonPage .ls-title"))
    check("lesson: the objectives are shown", await page.eval("document.querySelectorAll('#lessonPage .crs-objectives li').length") == 2)
    await page.wait_for("!!document.querySelector('#lessonContent .ls-progress')", timeout=20)
    check("lesson: the lesson is written with live progress and a Stop button",
          await page.eval("!!document.querySelector('#lessonContent [data-ls=\"stop\"]')"))
    await page.screenshot(os.path.join(SHOTS, "lesson-1-writing.png"))
    await page.wait_for(CONTENT, timeout=180)
    body = await page.text("#lessonContent .ls-body")
    check("lesson: the written lesson is shown", len(body) > 200, len(body))
    check("lesson: its verification status is shown", await page.visible("#lessonContent .ls-check"))
    check("lesson: level tabs are offered", await page.eval("document.querySelectorAll('#lessonContent .ls-level').length") == 3)
    await page.wait_for("!!document.querySelector('#lessonFoot [data-ls=\"complete\"]')", timeout=30)
    _, view = api(f"/api/v1/courses/{COURSE}/progress")
    check("lesson: it is linked to your progress (in progress)", view["modules"][0]["lessons"][0]["status"] == "in_progress")
    await page.screenshot(os.path.join(SHOTS, "lesson-2-lesson.png"), full=True)

    # ---- a visual explanation on demand ------------------------------------
    check("visual: the lesson offers a visual explanation",
          await page.eval("!!document.querySelector('#lessonContent [data-ls=\"visual\"]')"))
    await page.click("#lessonContent [data-ls='visual']")
    await page.wait_for("!!document.querySelector('#lessonContent .ls-visual-body svg, #lessonContent .ls-error')",
                        timeout=60)
    check("visual: a picture is drawn from the lesson",
          await page.eval("!!document.querySelector('#lessonContent .ls-visual-body .vz-figure svg')"))
    check("visual: a text version and a grounding note come with it",
          await page.eval("!!document.querySelector('#lessonContent .ls-visual-body details') && "
                          "/wording from this answer|own headings/.test("
                          "document.querySelector('#lessonContent .ls-visual-body figcaption').textContent)"))
    check("visual: the button is gone once the picture is shown",
          not await page.eval("!!document.querySelector('#lessonContent [data-ls=\"visual\"]')"))
    shown = await page.eval("JSON.stringify([...document.querySelectorAll('#lessonContent .ls-level')]"
                            ".find(b => b.classList.contains('active') || b.getAttribute('aria-pressed') === 'true')"
                            "?.dataset.lsLevel || '')")
    _, items = api("/history?limit=5")
    first = items["items"][0]["id"]
    _, stored = api(f"/history/{first}")
    level = stored.get("selected_level")
    check("visual: it is saved with the lesson",
          bool(((stored.get("variants") or {}).get(level) or {}).get("diagram", {}).get("available")), (shown, level))
    await page.eval("document.querySelector('#lessonContent .ls-visual').scrollIntoView()")
    await page.screenshot(os.path.join(SHOTS, "lesson-2b-visual.png"))

    # ---- complete, then the next lesson -----------------------------------
    await page.click("#lessonFoot [data-ls='complete']")
    await page.wait_for("!!document.querySelector('#lessonFoot .lb-done')", timeout=20)
    check("complete: the lesson is marked completed", "Lesson completed" in await page.text("#lessonFoot"))
    nxt = await page.eval("(document.querySelector('#lessonFoot .ls-right a') || {}).getAttribute ? "
                          "document.querySelector('#lessonFoot .ls-right a').getAttribute('href') : ''")
    check("complete: the next lesson is offered", "l=classes-objects" in (nxt or ""), nxt)

    # ---- leave while it is written, come back -----------------------------
    await page.click("#lessonFoot .ls-right a")
    await page.wait_for("!!document.querySelector('#lessonContent .ls-progress')", timeout=20)
    await at(page, "#/home", "!!document.querySelector('#homeCourses .crs-card')")
    check("leave: other pages work while the lesson is written", await page.visible("#view-home"))
    await at(page, f"#/lesson?c={COURSE}&m=classes-objects&l=classes-objects",
             "!!document.querySelector('#lessonContent .ls-progress, #lessonContent .ls-body')")
    check("come back: the running lesson is shown again, not started twice",
          await page.eval("!!document.querySelector('#lessonContent .ls-progress, #lessonContent .ls-body')"))
    await page.wait_for(CONTENT, timeout=180)
    _, items = api("/history?limit=20")
    second = [i for i in items["items"] if "Classes, objects, fields and methods" in i["question"]]
    check("come back: one lesson was written, not two", len(second) == 1, len(second))

    # ---- your earlier lesson comes back at once -------------------------------
    await at(page, f"#/lesson?c={COURSE}&m=classes-objects&l=why-oop", CONTENT, timeout=20)
    check("reopen: your earlier lesson is shown without writing it again",
          not await page.eval("!!document.querySelector('#lessonContent .ls-progress')"))

    # ---- Stop ---------------------------------------------------------------
    _, before = api("/history?limit=50")
    await page.eval("""(async () => {
        await fetch('/api/v1/courses/object-oriented-programming/lessons/classes-objects/classes-objects/complete', {method: 'POST'});
    })()""")
    await asyncio.sleep(0.5)
    await at(page, f"#/course?c={COURSE}", "!!document.querySelector('#courseBody .crs-progress')")
    await page.eval("document.getElementById('courseBody').innerHTML = ''")
    await at(page, f"#/lesson?c={COURSE}&m=constructors&l=constructors",
             "!!document.querySelector('#lessonContent .ls-progress, #lessonContent .ls-locked, #lessonContent .ls-error')")
    locked = await page.eval("!!document.querySelector('#lessonContent .ls-locked')")
    check("locked: a lesson of a locked module says so", locked)
    await at(page, f"#/lesson?c={COURSE}&m=classes-objects&l=classes-objects", CONTENT)
    check("phone check follows; history unchanged by reopening", len(api("/history?limit=50")[1]["items"]) == len(before["items"]))

    await page.viewport(390, 844, mobile=True)
    await page.screenshot(os.path.join(SHOTS, "lesson-3-phone.png"), full=True)
    check("phone: the lesson page does not scroll sideways",
          await page.eval("document.documentElement.scrollWidth - innerWidth") <= 0)
    await page.viewport(1400, 900)

    new = page.errors[errors:]
    check("no JavaScript errors", not new, new)


async def run_stop(page):
    """A second course: start a lesson and stop it."""
    await page.goto(BASE + "#/course?c=java-programming")
    await page.wait_for("!!document.querySelector('#courseBody [data-crs=\"enroll\"]')", timeout=20)
    await page.click("#courseBody [data-crs='enroll']")
    await page.wait_for("!!document.querySelector('#courseBody .crs-progress [data-crs=\"start\"]')", timeout=20)
    await page.click("#courseBody .crs-progress [data-crs='start']")
    await page.wait_for("!!document.querySelector('#lessonContent [data-ls=\"stop\"]')", timeout=20)
    await page.click("#lessonContent [data-ls='stop']")
    await page.wait_for("!!document.querySelector('#lessonContent [data-ls=\"retry\"]')", timeout=30)
    text = await page.text("#lessonContent")
    check("stop: the lesson stops and can be written again", "Stopped" in text or "not written" in text, text[:120])


async def main():
    folder = tempfile.mkdtemp()
    server = start_server(os.path.join(folder, "history.db"),
                          env={"NEXORA_COURSES_PATH": os.path.join(folder, "courses.db"),
                               "NEXORA_TEST_STAGE_DELAY": "0.8"})
    browser = Browser()
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await run(page)
        await run_stop(page)
    finally:
        browser.stop()
        server.terminate()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
