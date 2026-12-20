"""Browser tests for the course catalogue: Home, Explore Courses, course pages.

python tools/ui_test/course_scenarios.py

Fast mode (no models). The course database is a throwaway copy; the
catalogue comes from data/courses/*.json as in the app.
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


async def at(page, hash_, ready):
    await page.eval(f"location.hash = {hash_!r}")
    await page.wait_for(ready, timeout=20)
    await asyncio.sleep(0.3)


async def overflow(page):
    return await page.eval("document.documentElement.scrollWidth - innerWidth")


async def run(page):
    errors = len(page.errors)
    _, catalogue = api("/api/v1/courses")

    # ---- default landing: Home --------------------------------------
    await page.goto(BASE)
    await page.wait_for("!!document.querySelector('#homeCourses .crs-card')", timeout=20)
    check("home: a visit without a page lands on Home", await page.eval("location.hash") == "#/home")
    chips = await page.eval("document.querySelectorAll('#homeCategories .crs-chip').length")
    check("home: every category is offered", chips == len(catalogue["categories"]), chips)
    beginner = [c["title"] for c in catalogue["courses"] if c["level"] == "beginner"]
    shown = await page.eval("[...document.querySelectorAll('#homeCourses .crs-card-title > span:last-child')].map(e => e.textContent)")
    check("home: the beginner courses are the beginner courses of the catalogue", shown == beginner, shown)
    check("home: AI Learning is one click away",
          await page.eval("!!document.querySelector('#view-home a[href=\"#/ask\"]')"))
    await page.screenshot(os.path.join(SHOTS, "courses-1-home.png"), full=True)

    # ---- search from Home ---------------------------------------------
    await page.eval("document.getElementById('homeSearch').value = 'recursion'")
    await page.eval("document.getElementById('homeSearchForm').requestSubmit()")
    await page.wait_for("location.hash.startsWith('#/courses') && "
                        "!!document.querySelector('#catalogResults .crs-card')", timeout=20)
    titles = await page.eval("[...document.querySelectorAll('#catalogResults .crs-card-title > span:last-child')].map(e => e.textContent)")
    matches = await page.eval("[...document.querySelectorAll('#catalogResults .crs-matches')].map(e => e.textContent)")
    check("search: 'recursion' finds the courses with a recursion lesson",
          {"Java Programming", "Python Programming", "C Programming"} <= set(titles), titles)
    check("search: the matching lessons are named on the cards", any("Recursion" in m for m in matches), matches)
    await page.screenshot(os.path.join(SHOTS, "courses-2-search.png"), full=True)

    # ---- filters ----------------------------------------------------------
    await at(page, "#/courses?category=Computer%20Science%20Core",
             "document.querySelectorAll('#catalogResults .crs-card').length === 2")
    check("filter: a category shows its courses only",
          await page.eval("[...document.querySelectorAll('#catalogResults .crs-card-title > span:last-child')].map(e => e.textContent)")
          == ["Database Management Systems (DBMS)", "Operating Systems"])
    check("filter: the chosen category is marked",
          await page.eval("document.querySelector('#catalogCategories .crs-chip.active').textContent.trim()")
          == "Computer Science Core")
    await at(page, "#/courses", "document.querySelectorAll('#catalogResults .crs-card').length === 9")
    await page.eval("""(() => { const s = document.getElementById('catalogLevel'); s.value = 'intermediate';
        s.dispatchEvent(new Event('change')); })()""")
    await page.wait_for("document.querySelectorAll('#catalogResults .crs-card').length === "
                        f"{sum(1 for c in catalogue['courses'] if c['level'] == 'intermediate')}", timeout=10)
    check("filter: the level filter narrows the list and the URL", "level=intermediate" in await page.eval("location.hash"))
    await at(page, "#/courses?q=zzzz", "!!document.querySelector('#catalogResults .crs-empty')")
    check("search: no result says so and points to AI Learning",
          await page.eval("!!document.querySelector('#catalogResults .crs-empty a[href=\"#/ask\"]')"))

    # ---- a course page ------------------------------------------------
    await at(page, "#/courses", "document.querySelectorAll('#catalogResults .crs-card').length === 9")
    await page.click("#catalogResults .crs-card-link[href*='java-programming']")
    await page.wait_for("!!document.querySelector('#courseBody .crs-title')", timeout=20)
    _, java = api("/api/v1/courses/java-programming")
    check("course: the card opens the course page", await page.text("#courseBody .crs-title") == "Java Programming")
    check("course: the page title names the course", await page.text("#pageTitle") == "Java Programming")
    modules = await page.eval("document.querySelectorAll('#courseBody .crs-module-head[data-crs=\"toggle\"]').length")
    check("course: every module is listed", modules == len(java["modules_detail"]), modules)
    check("course: the objectives are listed",
          await page.eval("document.querySelectorAll('#courseBody .crs-objectives li').length") == len(java["objectives"]))
    check("course: milestones include Final Assessment Unlocked and Course Completed",
          "Final Assessment Unlocked" in await page.text("#courseBody .crs-milestones")
          and "Course Completed" in await page.text("#courseBody .crs-milestones"))
    await page.click("#courseBody .crs-module-head[data-crs='toggle']")
    lessons = await page.eval("""document.querySelectorAll('#courseBody .crs-module-body:not([hidden]) .crs-lesson-head').length""")
    check("course: opening a module shows its lessons", lessons == len(java["modules_detail"][0]["lessons"]), lessons)
    await page.click("#courseBody [data-crs='expand-all']")
    opened = await page.eval("document.querySelectorAll('#courseBody .crs-module-body:not([hidden])').length")
    check("course: expand all opens every module", opened == modules, opened)
    rules = await page.text("#courseBody #crsRules + .crs-list")
    check("course: the pass marks and attempts come from the course rules",
          f"pass mark {java['rules']['final_assessment']['pass_percent']}%" in rules
          and f"up to {java['rules']['final_assessment']['max_attempts']} attempts" in rules, rules[:200])
    await page.screenshot(os.path.join(SHOTS, "courses-3-course.png"), full=True)

    await at(page, "#/course?c=cpp-programming", "!!document.querySelector('#courseBody .crs-title')")
    check("course: a prerequisite course links to its page",
          await page.eval("!!document.querySelector('#courseBody a[href=\"#/course?c=c-programming\"]')"))
    await at(page, "#/course?c=no-such-course", "!!document.querySelector('#courseBody .crs-empty')")
    check("course: an unknown course says so", "no such course" in await page.text("#courseBody"))

    # ---- the AI pages are still there ------------------------------------
    await at(page, "#/ask", "!document.getElementById('view-ask').hidden")
    check("ai learning: the question page still opens", await page.visible("#topic"))
    check("nav: Home and Explore Courses are in the sidebar",
          await page.eval("!!document.querySelector('.sb-item[data-nav=\"home\"]') && "
                          "!!document.querySelector('.sb-item[data-nav=\"courses\"]')"))

    # ---- phone ---------------------------------------------------------
    await page.viewport(390, 844, mobile=True)
    for hash_, ready, name in [("#/home", "!!document.querySelector('#homeCourses .crs-card')", "home"),
                               ("#/courses", "document.querySelectorAll('#catalogResults .crs-card').length === 9", "catalogue"),
                               ("#/course?c=full-stack-development", "!!document.querySelector('#courseBody .crs-title')", "course")]:
        await at(page, hash_, ready)
        await page.screenshot(os.path.join(SHOTS, f"courses-4-phone-{name}.png"), full=True)
        check(f"phone: the {name} page does not scroll sideways", await overflow(page) <= 0, await overflow(page))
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
