"""Browser tests for course progress: enroll, study lessons through the AI
tutor, complete them, unlock the next, My Learning and Continue learning.

python tools/ui_test/progress_scenarios.py

Fast mode (no models): the OOP course's first lessons are covered by
NEXORA's offline notes, so their AI lessons can be generated without the
language model. Throwaway databases.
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


async def at(page, hash_, ready, timeout=20):
    await page.eval(f"location.hash = {hash_!r}")
    await page.wait_for(ready, timeout=timeout)
    await asyncio.sleep(0.3)


async def course_page(page):
    # the previous visit's page is still in the DOM: clear it, so the wait is for a fresh render
    await page.eval("document.getElementById('courseBody').innerHTML = ''")
    await at(page, f"#/course?c={COURSE}", "!!document.querySelector('#courseBody .crs-progress')")


async def lesson_status(page, index):
    return await page.eval(f"""(() => {{
        const l = document.querySelectorAll('#courseBody .crs-module[data-module="classes-objects"] .crs-lesson:not(.crs-module-assessment)')[{index}];
        const m = l && l.querySelector('.crs-mark');
        return m ? m.getAttribute('aria-label') : null; }})()""")


async def study_next(page, number):
    """Start the next lesson from the course page and mark it complete from the answer page."""

    await page.click("#courseBody .crs-progress [data-crs='start']")
    await page.wait_for("!document.getElementById('lessonBanner').hidden && "
                        "!!document.querySelector('#lessonBanner [data-lb=\"complete\"]')", timeout=120)
    await asyncio.sleep(0.5)
    banner = await page.text("#lessonBanner")
    check(f"lesson {number}: the answer page shows which course lesson it is",
          "course lesson" in banner.lower() and "Object-Oriented Programming" in banner, banner[:200])
    question = await page.eval("document.getElementById('topic').value || document.getElementById('resultTopic').textContent")
    check(f"lesson {number}: the tutor was asked the lesson's own question", "Teach me" in question, question[:120])
    if number == 1:
        await page.screenshot(os.path.join(SHOTS, "progress-2-lesson.png"))
    await page.click("#lessonBanner [data-lb='complete']")
    await page.wait_for("!!document.querySelector('#lessonBanner .lb-done')", timeout=20)
    check(f"lesson {number}: marking it complete is confirmed", "Completed" in await page.text("#lessonBanner"))


async def run(page):
    errors = len(page.errors)
    await page.goto(BASE + f"#/course?c={COURSE}")
    await page.wait_for("!!document.querySelector('#courseBody .crs-progress')", timeout=20)

    # ---- before enrolling ----------------------------------------------
    check("course: an Enroll button is offered",
          await page.eval("!!document.querySelector('#courseBody [data-crs=\"enroll\"]')"))
    check("course: before enrolling no lesson can be started",
          not await page.eval("!!document.querySelector('#courseBody [data-crs=\"start\"]')"))
    await at(page, "#/my-learning", "!!document.querySelector('#myCourses .crs-empty')")
    check("my learning: empty before enrolling, with a way to find courses",
          await page.eval("!!document.querySelector('#myCourses .crs-empty a[href=\"#/courses\"]')"))

    # ---- enroll ----------------------------------------------------------
    await course_page(page)
    await page.click("#courseBody [data-crs='enroll']")
    await page.wait_for("!!document.querySelector('#courseBody .crs-progress-pct')", timeout=20)
    check("enroll: progress starts at 0%", (await page.text("#courseBody .crs-progress-pct")).strip() == "0%")
    check("enroll: the first lesson is available, the second locked",
          await lesson_status(page, 0) == "Available" and await lesson_status(page, 1) == "Locked",
          [await lesson_status(page, 0), await lesson_status(page, 1)])
    check("enroll: a locked lesson offers no button",
          await page.eval("""(() => { const l = document.querySelectorAll('#courseBody .crs-l-locked');
              return l.length > 0 && [...l].every(x => !x.querySelector('[data-crs]')); })()"""))
    await page.screenshot(os.path.join(SHOTS, "progress-1-enrolled.png"))

    # ---- lesson 1 through the AI tutor ------------------------------------
    await study_next(page, 1)
    await course_page(page)
    check("lesson 1: back on the course it is completed and the next lesson opens",
          await lesson_status(page, 0) == "Completed" and await lesson_status(page, 1) == "Available",
          [await lesson_status(page, 0), await lesson_status(page, 1)])
    _, view = api(f"/api/v1/courses/{COURSE}/progress")
    check("lesson 1: the page shows the server's progress",
          (await page.text("#courseBody .crs-progress-pct")).strip() == f"{view['progress']['percent']}%")
    check("lesson 1: the completed lesson can be reviewed",
          await page.eval("!!document.querySelector('#courseBody .crs-l-completed [data-crs=\"open\"]')"))

    # ---- lesson 2, then the module assessment is due -----------------------
    await study_next(page, 2)
    await course_page(page)
    _, view = api(f"/api/v1/courses/{COURSE}/progress")
    first = view["modules"][0]
    check("module: every lesson done makes the module assessment ready",
          first["lessons_completed"] == first["lessons_total"] and first["assessment"]["status"] == "available"
          and view["next"]["kind"] == "module_assessment", view["next"])
    check("module: the next module stays locked until the assessment is passed",
          view["modules"][1]["status"] == "locked")
    check("module: the page says what comes next", "assessment" in (await page.text("#courseBody .crs-next")).lower())
    await page.screenshot(os.path.join(SHOTS, "progress-3-module.png"), full=True)

    # ---- My Learning and Continue learning ---------------------------------
    await at(page, "#/my-learning", "!!document.querySelector('#myCourses .ml-card')")
    card = await page.text("#myCourses .ml-card")
    check("my learning: the enrolled course with its progress", "Object-Oriented Programming" in card
          and f"{view['progress']['percent']}%" in card, card[:200])
    await page.screenshot(os.path.join(SHOTS, "progress-4-my-learning.png"))
    await at(page, "#/home", "!document.getElementById('homeContinue').hidden")
    check("home: Continue learning shows the course",
          "Object-Oriented Programming" in await page.text("#homeContinueList"))
    check("nav: My Learning is in the sidebar",
          await page.eval("!!document.querySelector('.sb-item[data-nav=\"my-learning\"]')"))

    # ---- phone -------------------------------------------------------
    await page.viewport(390, 844, mobile=True)
    await course_page(page)
    await page.screenshot(os.path.join(SHOTS, "progress-5-phone.png"), full=True)
    check("phone: the course page does not scroll sideways",
          await page.eval("document.documentElement.scrollWidth - innerWidth") <= 0)
    await page.viewport(1400, 900)

    new = page.errors[errors:]
    check("no JavaScript errors", not new, new)


async def main():
    folder = tempfile.mkdtemp()
    server = start_server(os.path.join(folder, "history.db"),
                          env={"NEXORA_COURSES_PATH": os.path.join(folder, "courses.db")})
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
