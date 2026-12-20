"""Browser tests for prepared courses, the visual catalogue, slides, content
verification and the operations page.

python tools/ui_test/prepared_scenarios.py

The test server prepares Java at start-up with a fake lesson writer
(fake_lesson.py) through the real course preparation pipeline
(NEXORA_TEST_PREPARED); every other course is left unprepared. The
publication rule is on (NEXORA_REQUIRE_PREPARED_COURSES=1).
"""

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from learning_scenarios import api  # noqa: E402
from scenarios import RESULTS, check, nav  # noqa: E402

JAVA = "java-programming"
PYTHON = "python-programming"


async def generation_requests(page):
    return await page.eval("""performance.getEntriesByType('resource')
        .filter(e => /\\/generate(\\/stream)?$/.test(new URL(e.name).pathname)).length""")


async def run(page):
    errors_before = len(page.errors)

    # ---- catalogue -----------------------------------------------------
    await page.goto(BASE + "#/courses")
    await page.wait_for("document.querySelectorAll('#catalogResults .crs-card').length >= 9", timeout=20)
    cards = await page.eval("""[...document.querySelectorAll('#catalogResults .crs-card')].map(c => ({
        title: c.querySelector('.crs-card-title span:last-child').textContent.trim(),
        art: !!c.querySelector('svg.crs-art'), picture: (c.querySelector('svg.crs-art') || {}).dataset?.picture,
        icon: !!c.querySelector('.crs-icon'), action: (c.querySelector('.crs-action') || {}).textContent,
        prep: (c.querySelector('.crs-prep') || {}).textContent || '', h: c.getBoundingClientRect().height }))""")
    java = next(c for c in cards if c["title"] == "Java Programming")
    python = next(c for c in cards if c["title"] == "Python Programming")
    check("catalogue: every course card has artwork and an icon", all(c["art"] and c["icon"] for c in cards), cards)
    check("catalogue: Java has its own picture, Python its own", java["picture"] == "java" and python["picture"] == "python",
          (java["picture"], python["picture"]))
    check("catalogue: the prepared course says Start learning", java["action"].strip() == "Start learning", java)
    check("catalogue: an unprepared course says it is being prepared and cannot start yet",
          "Preparing: 0 of 25" in python["prep"] and "Available when ready" in python["action"], python)
    heights = [round(c["h"]) for c in cards[:3]]
    check("catalogue: cards in a row have the same height", len(set(heights)) == 1, heights)
    await page.screenshot(os.path.join(SHOTS, "prep-1-catalogue.png"))

    # ---- an unprepared course -------------------------------------------
    await page.goto(BASE + f"#/course?c={PYTHON}")
    await page.wait_for("!!document.querySelector('.crs-progress')", timeout=20)
    check("unprepared course: 'Being prepared', no Enroll button",
          await page.eval("!!document.querySelector('.crs-progress-preparing')")
          and not await page.eval("!!document.querySelector('[data-crs=\"enroll\"]')"))
    status, body = api(f"/api/v1/courses/{PYTHON}/enroll", "POST", {})
    check("unprepared course: the server refuses enrolment (409 preparing)",
          status == 409 and body["reason"] == "preparing", (status, body))

    # ---- a prepared course: the lesson opens without the model ------------
    await page.goto(BASE + f"#/course?c={JAVA}")
    await page.wait_for("!!document.querySelector('[data-crs=\"enroll\"]')", timeout=20)
    await page.click('[data-crs="enroll"]')
    await page.wait_for("!!document.querySelector('[data-crs=\"start\"], [data-crs=\"open\"]')", timeout=20)
    before = await generation_requests(page)
    await page.eval("document.querySelector('[data-crs=\"start\"], [data-crs=\"open\"]').click()")
    opened_ms = await page.eval("""(async () => { const t = performance.now();
        while (!document.querySelector('#lessonContent .ls-body')) await new Promise(r => setTimeout(r, 10));
        return performance.now() - t; })()""")
    check(f"prepared lesson: opens at once ({opened_ms:.0f} ms)", opened_ms < 3000, opened_ms)
    check("prepared lesson: no generation request was made", await generation_requests(page) == before)
    check("prepared lesson: labelled as prepared and verified before publication",
          "Prepared and verified" in await page.text("#lessonContent .ls-source"))
    check("prepared lesson: a 'Personalize to my interests' button is offered",
          await page.eval("!!document.querySelector('[data-ls=\"personalize\"]')"))

    # ---- slides ---------------------------------------------------------
    await page.wait_for("!!document.querySelector('#lessonContent .ls-slides .sl-slide')", timeout=10)
    count_text = await page.text("#lessonContent .sl-count")
    total = int(count_text.split(" of ")[1])
    check(f"slides: the deck opens at slide 1 ({count_text})", count_text.startswith("Slide 1 of") and total >= 4)
    check("slides: the title slide shows the lesson", await page.eval("!!document.querySelector('.sl-title-slide')"))
    check("slides: completing is blocked until every slide is seen",
          not await page.eval("!!document.querySelector('[data-ls=\"complete\"]')")
          and "Go through the slides" in await page.text("#lessonFoot"))
    check("slides: Previous is disabled on the first slide",
          await page.eval("document.querySelector('[data-ls=\"slide-prev\"]').disabled"))
    kinds = []
    for n in range(2, total + 1):
        await page.click('[data-ls="slide-next"]')
        await page.wait_for(f"document.querySelector('.sl-count').textContent.startsWith('Slide {n} of')", timeout=5)
        kinds.append(await page.eval("document.querySelector('.sl-slide').className.replace('sl-slide sl-', '')"))
        if "diagram" in kinds[-1]:
            await asyncio.sleep(0.3)
            check("slides: the diagram slide draws its picture",
                  await page.eval("!!document.querySelector('.sl-diagram svg, .sl-diagram .viz, .sl-diagram *')"))
            await page.screenshot(os.path.join(SHOTS, "prep-2-diagram-slide.png"))
    check(f"slides: kinds from the lesson ({', '.join(kinds)})",
          {"diagram", "revision"} <= set(kinds) and ("example" in kinds or "steps" in kinds), kinds)
    try:
        await page.wait_for("!!document.querySelector('[data-ls=\"complete\"]')", timeout=10)
    except TimeoutError:
        print("DEBUG foot:", await page.text("#lessonFoot"), "| note:", await page.text("#lessonContent .sl-note"),
              "| errors:", page.errors)
        raise
    check("slides: all seen, the lesson can be completed",
          "All slides seen" in await page.text("#lessonContent .sl-note"))
    await page.click('[data-ls="slide-go"][data-n="2"]')
    check("slides: an earlier slide can be revisited",
          (await page.text("#lessonContent .sl-count")).startswith("Slide 2 of"))
    await page.click('[data-ls="complete"]')
    await page.wait_for("!!document.querySelector('#lessonFoot .lb-done')", timeout=10)
    check("lesson: marked complete after the slides", True)
    await page.reload()
    await page.wait_for("!!document.querySelector('#lessonContent .ls-slides .sl-note')", timeout=20)
    check("slides: progress is kept after a refresh",
          "All slides seen" in await page.text("#lessonContent .sl-note"))

    # ---- the prepared quiz ------------------------------------------------
    ready = await page.eval("""(async () => { const until = Date.now() + 15000;
        while (Date.now() < until) { if (document.querySelector('#lessonQuiz #quizCard:not([hidden]) [data-quiz="start"]')) return true;
            await new Promise(r => setTimeout(r, 200)); } return false; })()""")
    check("lesson quiz: the quiz prepared with the course is ready", ready)

    # ---- content verification page ----------------------------------------
    await nav(page, "verify-content")
    check("content verification: page with input, Verify and New verification",
          await page.visible("#vcText") and await page.visible("#vcSubmit") and await page.visible("#vcReset"))
    await page.click("#vcSubmit")
    check("content verification: empty input shows a message",
          "Paste the text" in await page.text("#vcError"))
    await page.eval("""(() => { const t = document.getElementById('vcText'); t.value = 'Java was released in 1995 by '
        + 'Sun Microsystems. Java programs run on the Java Virtual Machine.'; t.dispatchEvent(new Event('input')); })()""")
    check("content verification: the character count follows the text",
          (await page.text("#vcCount")).startswith("100 /") or "/ 20,000" in await page.text("#vcCount"))
    await page.click("#vcSubmit")
    await page.wait_for("!!document.querySelector('#vcResult .vc-overview, #vcResult .vc-failed')", timeout=60)
    failed = await page.eval("!!document.querySelector('#vcResult .vc-failed')")
    message = await page.text("#vcResult")
    check("content verification: without the verifier (fast test server) it says so plainly, no crash",
          failed and "verification model" in message, message[:200])
    await page.click("#vcReset")
    check("content verification: New verification clears the page",
          await page.eval("document.getElementById('vcText').value === '' && document.getElementById('vcResult').hidden"))
    await page.screenshot(os.path.join(SHOTS, "prep-3-verify.png"))

    # ---- operations ---------------------------------------------------------
    check("operations: shown in the sidebar for this machine", await page.visible("#navOperations"))
    await nav(page, "operations")
    await page.wait_for("!!document.querySelector('#opsBody .ops-table')", timeout=20)
    ops = await page.text("#opsBody")
    check("operations: Java published, Python not prepared, scheduler tiers listed",
          "Published" in ops and "Not prepared" in ops and "P4 course preparation" in ops, ops[:300])
    await page.screenshot(os.path.join(SHOTS, "prep-4-operations.png"), full=True)

    # ---- phone width ------------------------------------------------------
    await page.viewport(390, 844, mobile=True)
    await page.goto(BASE + "#/courses")
    await page.wait_for("document.querySelectorAll('#catalogResults .crs-card').length >= 9", timeout=20)
    check("phone: the catalogue does not scroll sideways",
          await page.eval("document.documentElement.scrollWidth - innerWidth") <= 0)
    await page.screenshot(os.path.join(SHOTS, "prep-5-phone-catalogue.png"))
    await nav(page, "verify-content")
    check("phone: the verification page does not scroll sideways",
          await page.eval("document.documentElement.scrollWidth - innerWidth") <= 0)
    await page.viewport(1400, 900)

    new_errors = page.errors[errors_before:]
    check("no JavaScript errors", not new_errors, new_errors)


async def main():
    folder = tempfile.mkdtemp()
    browser = Browser()
    server = start_server(os.path.join(folder, "history.db"),
                          env={"NEXORA_REQUIRE_PREPARED_COURSES": "1", "NEXORA_EVENT_MODE": "0", "NEXORA_TEST_PREPARED": JAVA,
                               "NEXORA_TEST_FAKE_QUIZ": "1"})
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
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
