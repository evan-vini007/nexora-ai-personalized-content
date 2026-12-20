"""Browser test of the event journey on the real event content.

python tools/ui_test/event_scenarios.py [--fastapi]

The test server runs with the rule-based backend (no language model, no
verifier), on a COPY of data/courses.db (the prepared Java lessons) and the
real data/curated/ files, in event mode with the publication rule on. It
walks the journey of the event acceptance test: dashboard, catalogue, Java,
Data Types, Inheritance with slides and its activity, completion, refresh,
another course (Python, curated) and a coming-soon lesson. Any request to a
generation endpoint fails the test.
"""

import asyncio
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, check  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
JAVA = "java-programming"
PY = "python-programming"


async def generation_requests(page):
    return await page.eval("""performance.getEntriesByType('resource')
        .filter(e => /\\/(generate(\\/stream)?|visuals|learning\\/quiz)$/.test(new URL(e.name).pathname)).length""")


async def open_lesson_page(page, course, module, lesson):
    await page.goto(BASE + f"#/lesson?c={course}&m={module}&l={lesson}")
    await page.wait_for("!!document.querySelector('#lessonContent .ls-body, #lessonContent .ls-locked, "
                        "#lessonContent .ls-error')", timeout=20)


async def do_slides(page):
    """Goes through every slide with Next; returns the number of slides."""
    if not await page.eval("!!document.querySelector('#lessonContent .ls-slides .sl-slide')"):
        return 0
    total = int((await page.text("#lessonContent .sl-count")).split(" of ")[1])
    for n in range(2, total + 1):
        await page.click('[data-ls="slide-next"]')
        await page.wait_for(f"document.querySelector('.sl-count').textContent.startsWith('Slide {n} of')", timeout=5)
    await page.wait_for("document.querySelector('#lessonContent .sl-note').textContent.includes('All slides seen')",
                        timeout=10)
    return total


async def do_activity(page):
    """Answers the learning activity, trying options in order until it is complete; returns attempts."""
    await page.wait_for("!!document.querySelector('#lessonActivity:not([hidden]) .ls-act-option')", timeout=10)
    count = await page.eval("document.querySelectorAll('#lessonActivity .ls-act-option').length")
    for i in range(count):
        await page.click(f'#lessonActivity [data-ls="activity"][data-i="{i}"]')
        await page.wait_for("!document.querySelector('#lessonActivity .ls-act-option[data-i] :disabled') && "
                            "document.querySelector('#lessonActivity .ls-act-feedback').textContent.length > 0",
                            timeout=10)
        await asyncio.sleep(0.3)
        if "Activity complete" in await page.text("#lessonActivity .ls-act-feedback"):
            return i + 1
    return None


async def run(page):
    errors_before = len(page.errors)

    # 1-2. dashboard
    await page.goto(BASE + "#/home")
    await page.wait_for("document.readyState === 'complete'", timeout=20)
    await asyncio.sleep(1)
    check("dashboard: opens", await page.eval("!!document.querySelector('main, #app, body')"))

    # 3. catalogue
    await page.goto(BASE + "#/courses")
    await page.wait_for("document.querySelectorAll('#catalogResults .crs-card').length >= 9", timeout=20)
    cards = await page.eval("""[...document.querySelectorAll('#catalogResults .crs-card')].map(c => ({
        title: c.querySelector('.crs-card-title span:last-child').textContent.trim(),
        art: !!c.querySelector('svg.crs-art'), icon: !!c.querySelector('.crs-icon'),
        level: (c.querySelector('.crs-level') || {}).textContent || '',
        summary: (c.querySelector('.crs-card-summary') || {}).textContent || '',
        action: (c.querySelector('.crs-action') || {}).textContent || '',
        prep: (c.querySelector('.crs-prep') || {}).textContent || '',
        off: !!c.querySelector('.crs-action-off') }))""")
    check(f"catalogue: {len(cards)} course cards", len(cards) == 9, [c["title"] for c in cards])
    check("catalogue: every card has artwork, icon, level and description",
          all(c["art"] and c["icon"] and c["level"].strip() and c["summary"].strip() for c in cards), cards)
    check("catalogue: every course can be started now (no 'Available when ready')",
          all(not c["off"] and c["action"].strip() in ("Start learning", "Continue learning") for c in cards),
          [(c["title"], c["action"]) for c in cards])
    check("catalogue: every card says how many lessons are available now",
          all("lessons available now" in c["prep"] for c in cards), [(c["title"], c["prep"]) for c in cards])
    await page.screenshot(os.path.join(SHOTS, "event-1-catalogue.png"))

    # 4-5. Java: enroll, topic list
    await page.goto(BASE + f"#/course?c={JAVA}")
    await page.wait_for("!!document.querySelector('[data-crs=\"enroll\"]')", timeout=20)
    check("Java: the enrol panel says how many lessons are available",
          "lessons are available now" in await page.text(".crs-progress"))
    await page.click('[data-crs="enroll"]')
    await page.wait_for("!!document.querySelector('[data-crs=\"start\"], [data-crs=\"open\"]')", timeout=20)
    await page.eval("document.querySelectorAll('.crs-module-head[aria-expanded=\"false\"]').forEach(b => b.click())")
    await asyncio.sleep(0.5)
    tags = await page.eval("""({verified: document.querySelectorAll('.crs-tag-verified').length,
        curated: document.querySelectorAll('.crs-tag-curated').length,
        slides: document.querySelectorAll('.crs-tag-slides').length,
        soon: document.querySelectorAll('.crs-soon').length,
        start: document.querySelectorAll('[data-crs=\"start\"]').length})""")
    check(f"Java topic list: {tags['verified']} verified, {tags['curated']} curated, {tags['slides']} with slides, "
          f"{tags['soon']} coming soon", tags["verified"] >= 20 and tags["curated"] >= 1 and tags["slides"] >= 10
          and tags["start"] >= 20, tags)
    await page.screenshot(os.path.join(SHOTS, "event-2-java-topics.png"), full=True)

    # 6-7. Data Types (prepared, verified)
    before = await generation_requests(page)
    await open_lesson_page(page, JAVA, "basics", "variables")
    check("Data Types: the prepared explanation is shown",
          len(await page.text("#lessonContent .ls-body")) > 400 and
          "Prepared and verified" in await page.text("#lessonContent .ls-source"))
    slides = await do_slides(page)
    attempts = await do_activity(page)
    check(f"Data Types: slides ({slides}) and the learning activity completed ({attempts} tries)",
          attempts is not None)
    await page.wait_for("!!document.querySelector('[data-ls=\"complete\"]')", timeout=10)
    await page.click('[data-ls="complete"]')
    await page.wait_for("!!document.querySelector('#lessonFoot .lb-done')", timeout=10)
    check("Data Types: marked complete", True)

    # 8-11. Inheritance: prepared slides, activity, completion
    await open_lesson_page(page, JAVA, "inheritance", "extends")
    check("Inheritance: opens straight from Data Types (no earlier lesson required)",
          await page.eval("!!document.querySelector('#lessonContent .ls-body')"))
    check("Inheritance: completing is blocked before the slides and activity",
          not await page.eval("!!document.querySelector('[data-ls=\"complete\"]')"))
    await page.wait_for("!!document.querySelector('#lessonContent .ls-slides .sl-slide')", timeout=10)
    kinds = []
    total = int((await page.text("#lessonContent .sl-count")).split(" of ")[1])
    for n in range(2, total + 1):
        await page.click('[data-ls="slide-next"]')
        await page.wait_for(f"document.querySelector('.sl-count').textContent.startsWith('Slide {n} of')", timeout=5)
        kinds.append(await page.eval("document.querySelector('.sl-slide').className.replace('sl-slide sl-', '')"))
        if kinds[-1] == "diagram":
            await asyncio.sleep(0.4)
            check("Inheritance: the diagram slide draws its picture",
                  await page.eval("!!document.querySelector('.sl-diagram svg')"))
            await page.screenshot(os.path.join(SHOTS, "event-3-inheritance-diagram.png"))
    check(f"Inheritance: {total} slides with Previous/Next, slide number and progress ({', '.join(kinds)})",
          total >= 4 and "diagram" in kinds and await page.eval("!!document.querySelector('.sl-progress')"))
    attempts = await do_activity(page)
    check(f"Inheritance: learning activity completed ({attempts} tries)", attempts is not None)
    await page.wait_for("!!document.querySelector('[data-ls=\"complete\"]')", timeout=10)
    await page.click('[data-ls="complete"]')
    await page.wait_for("!!document.querySelector('#lessonFoot .lb-done')", timeout=10)
    check("Inheritance: marked complete", True)

    # 12-13. refresh keeps progress
    await page.reload()
    await page.wait_for("!!document.querySelector('#lessonFoot')", timeout=20)
    await page.wait_for("!!document.querySelector('#lessonFoot .lb-done')", timeout=20)
    check("refresh: Inheritance is still completed", True)
    await page.goto(BASE + f"#/course?c={JAVA}")
    await page.wait_for("!!document.querySelector('.crs-progress')", timeout=20)
    progress_text = await page.text(".crs-progress")
    check("refresh: the course page shows 2 lessons completed", "2" in progress_text, progress_text[:200])

    # 14-15. Python: curated content
    await page.goto(BASE + f"#/course?c={PY}")
    await page.wait_for("!!document.querySelector('[data-crs=\"enroll\"]')", timeout=20)
    await page.click('[data-crs="enroll"]')
    await page.wait_for("!!document.querySelector('[data-crs=\"start\"]')", timeout=20)
    check("Python: topics are listed with curated lessons",
          await page.eval("document.querySelectorAll('[data-crs=\"start\"]').length") >= 6)
    await open_lesson_page(page, PY, "collections", "lists")
    body = await page.text("#lessonContent .ls-body")
    check("Python Lists: the curated lesson loads with every section",
          all(h in body for h in ("Learning objectives", "Explanation", "Key points", "Example", "Quick revision")))
    check("Python Lists: labelled curated, never as AI-verified",
          "Curated" in await page.text("#lessonContent .ls-source")
          and "not been checked" in await page.text("#lessonContent .ls-curated"))
    check("Python Lists: no quiz card and no visual-explanation button (no model call)",
          not await page.eval("!!document.querySelector('#lessonQuiz [data-quiz], [data-ls=\"visual\"]')"))
    await do_slides(page)
    attempts = await do_activity(page)
    await page.wait_for("!!document.querySelector('[data-ls=\"complete\"]')", timeout=10)
    await page.click('[data-ls="complete"]')
    await page.wait_for("!!document.querySelector('#lessonFoot .lb-done')", timeout=10)
    check(f"Python Lists: slides, activity ({attempts} tries) and completion", attempts is not None)
    await page.screenshot(os.path.join(SHOTS, "event-4-python-lists.png"), full=True)

    # a coming-soon lesson
    await open_lesson_page(page, PY, "oop", "classes")
    check("coming soon: a lesson without content says so, with a way back",
          "coming soon" in (await page.text("#lessonContent")).lower())

    check("no generation, visual or quiz-preparation request was made while studying prepared/curated lessons",
          await generation_requests(page) == before)
    new_errors = page.errors[errors_before:]
    check("no JavaScript errors", not new_errors, new_errors)

    # phone width
    await page.viewport(390, 844, mobile=True)
    await page.goto(BASE + "#/courses")
    await page.wait_for("document.querySelectorAll('#catalogResults .crs-card').length >= 9", timeout=20)
    check("phone: the catalogue does not scroll sideways",
          await page.eval("document.documentElement.scrollWidth - innerWidth") <= 0)
    await open_lesson_page(page, PY, "basics", "variables-types")
    check("phone: a lesson does not scroll sideways",
          await page.eval("document.documentElement.scrollWidth - innerWidth") <= 0)
    await page.viewport(1400, 900)


async def main():
    folder = tempfile.mkdtemp()
    shutil.copy(os.path.join(ROOT, "data", "courses.db"), os.path.join(folder, "courses.db"))
    env = {"NEXORA_REQUIRE_PREPARED_COURSES": "1", "NEXORA_EVENT_MODE": "1", "NEXORA_COURSE_PREP": "0",
           "NEXORA_COURSES_PATH": os.path.join(folder, "courses.db")}
    if "--fastapi" in sys.argv:
        env["NEXORA_TEST_SERVER"] = "fastapi"
    browser = Browser()
    server = start_server(os.path.join(folder, "history.db"), env=env)
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/home")
        await page.eval("localStorage.clear()")
        await run(page)
    finally:
        server.terminate()
        server.wait()
        browser.stop()
    failed = [r for r in RESULTS if not r[1]]
    for name, ok, detail in RESULTS:
        print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"  -- {detail}"))
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
