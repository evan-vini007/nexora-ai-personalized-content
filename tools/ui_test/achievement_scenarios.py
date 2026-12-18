"""Browser tests for Phase 8: the learning streak and achievements.

python tools/ui_test/achievement_scenarios.py

Seeded first: two Java lessons completed on the two days before today
(a 2-day streak that ends tonight unless the learner does something), a
third lesson studied but not yet completed. In the browser: the streak
chip and the Achievements page show it; opening pages changes nothing;
completing the lesson on the lesson page makes today count, extends the
streak to 3 days and earns the 3-day badge, from the server's records.
"""

import asyncio
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
FOLDER = tempfile.mkdtemp()
os.environ.update({
    "NEXORA_HISTORY_PATH": os.path.join(FOLDER, "history.db"),
    "NEXORA_LEARNERS_PATH": os.path.join(FOLDER, "learners.db"),
    "NEXORA_COURSES_PATH": os.path.join(FOLDER, "courses.db"),
    "NEXORA_LLM_BACKEND": "rules", "NEXORA_NLI_ENABLED": "0",
})
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.path.insert(0, HERE)

import app as app_module  # noqa: E402
import config  # noqa: E402
import courses  # noqa: E402
import learner_store  # noqa: E402
import progress  # noqa: E402
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, api, check  # noqa: E402

COURSE = "java-programming"
ME = config.LOCAL_STUDENT_ID


def seed():
    courses.ensure_synced()
    progress.enroll(ME, COURSE)
    module = courses.get_course(COURSE)["modules_detail"][0]
    noon = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    for index, lesson in enumerate(module["lessons"][:3]):
        text = f"## {lesson['title']}\n\n" + " ".join(f"{o}." for o in lesson["objectives"]) * 3
        body = {"status": "success", "topic": lesson["question"], "preferences": {"level": "beginner"},
                "understanding": {"subject": lesson["title"]}, "content": {"content": text},
                "levels": ["beginner"], "selected_level": "beginner",
                "variants": {"beginner": {"status": "ready", "content": {"content": text}}}}
        iid = app_module.save_interaction(body)["interaction_id"]
        progress.start_lesson(ME, COURSE, module["id"], lesson["id"], iid)
        if index < 2:
            progress.complete_lesson(ME, COURSE, module["id"], lesson["id"])
            when = (noon - timedelta(days=2 - index)).isoformat(timespec="seconds")
            with learner_store.connect() as db:
                db.execute("UPDATE lesson_progress SET completed_at = ?, started_at = ? WHERE learner_id = ? "
                           "AND lesson_id = ?", (when, when, ME, lesson["id"]))
    return module


async def chip(page):
    return await page.eval("""(() => { const c = document.getElementById('streakChip');
        return { hidden: c.hidden, count: document.getElementById('streakChipCount').textContent,
                 active: c.classList.contains('is-active'), risk: c.classList.contains('is-risk'), title: c.title }; })()""")


async def run(page, module):
    errors = len(page.errors)

    await page.goto(BASE + "#/home")
    await page.wait_for("!document.getElementById('streakChip').hidden", timeout=20)
    c = await chip(page)
    check("chip: a 2-day streak, at risk today", c["count"] == "2" and c["risk"] and not c["active"], c)
    check("chip: says how to keep it", "Learn today" in c["title"], c["title"])
    zone = await page.eval("Intl.DateTimeFormat().resolvedOptions().timeZone")
    body = api("/api/v1/me/streak")
    check("time zone: the browser's zone is the learner's", body["timezone"] == zone, (body["timezone"], zone))

    # ---- the Achievements page -------------------------------------------------
    await page.click('.sb-item[data-nav="achievements"]')
    await page.wait_for("!!document.querySelector('#achievementsBody .ach-top')", timeout=20)
    nums = await page.eval("[...document.querySelectorAll('#achievementsBody .ach-num')].map(n => n.textContent)")
    check("page: current 2, longest 2, 2 active days", nums[:3] == ["2", "2", "2"], nums)
    check("page: today's goal is not met yet",
          not await page.eval("document.querySelector('#achievementsBody .ach-goal').classList.contains('met')"))
    check("page: the feedback says how to keep the streak",
          "continues if you complete" in await page.text("#achievementsBody .ach-feedback"))
    check("page: two active days on the calendar",
          await page.eval("document.querySelectorAll('#achievementsBody .ach-calendar .ach-day:not(.l0)').length") == 2)
    first = await page.eval("""(() => { const b = [...document.querySelectorAll('.ach-badge')]
        .find(x => x.querySelector('strong').textContent === 'First Steps'); return b && b.classList.contains('earned')
        && /Earned/.test(b.textContent); })()""")
    check("badges: First Steps earned, with its date", first)
    locked = await page.eval("""(() => { const b = [...document.querySelectorAll('.ach-badge')]
        .find(x => x.querySelector('strong').textContent === 'Learning Explorer');
        return b && !b.classList.contains('earned') && b.textContent.includes('2 / 10')
        && b.textContent.includes('Complete 10 lessons'); })()""")
    check("badges: a locked badge shows how to earn it and the progress", locked)
    check("recent: the completed lessons are listed",
          await page.eval("document.querySelectorAll('#achievementsBody .ach-recent li').length") == 2)
    await page.screenshot(os.path.join(SHOTS, "ach-1-page.png"), full=True)

    # ---- opening pages does not count ------------------------------------------
    for _ in range(3):
        await page.eval("location.reload()")
        await asyncio.sleep(1.2)
    check("opening and reloading pages changes nothing", api("/api/v1/me/streak")["current"] == 2
          and api("/api/v1/me/streak")["active_today"] is False)

    # ---- a lesson completed today --------------------------------------------------
    lesson = module["lessons"][2]
    await page.goto(BASE + f"#/lesson?c={COURSE}&m={module['id']}&l={lesson['id']}")
    await page.wait_for("!!document.querySelector('#lessonFoot [data-ls=\"complete\"]')", timeout=30)
    await page.click("#lessonFoot [data-ls='complete']")
    await page.wait_for("document.getElementById('streakChip').classList.contains('is-active')", timeout=20)
    c = await chip(page)
    check("after a lesson: today counts and the streak is 3", c["count"] == "3" and c["active"], c)
    await page.click("#streakChip")
    await page.wait_for("!!document.querySelector('#achievementsBody .ach-top')", timeout=20)
    check("after a lesson: today's goal is met",
          await page.eval("document.querySelector('#achievementsBody .ach-goal').classList.contains('met')"))
    earned = await page.eval("""(() => { const b = [...document.querySelectorAll('.ach-badge')]
        .find(x => x.querySelector('strong').textContent === 'Consistent Learner');
        return b && b.classList.contains('earned'); })()""")
    check("badges: the 3-day streak badge is earned", earned)
    check("milestones: 3 days reached",
          await page.eval("document.querySelector('.ach-milestones li').classList.contains('reached')"))

    # ---- the profile shows the achievements ------------------------------------------
    await page.goto(BASE + "#/profile")
    await page.wait_for("!!document.querySelector('#profileBody .acc-badges')", timeout=20)
    check("profile: earned badges are shown",
          await page.eval("document.querySelectorAll('#profileBody .acc-badges li').length") >= 2)

    await page.viewport(390, 844, mobile=True)
    await page.goto(BASE + "#/achievements")
    await page.wait_for("!!document.querySelector('#achievementsBody .ach-top')", timeout=20)
    await asyncio.sleep(0.4)
    await page.screenshot(os.path.join(SHOTS, "ach-2-phone.png"), full=True)
    check("phone: no sideways scroll", await page.eval("document.documentElement.scrollWidth - innerWidth") <= 0)
    outside = await page.eval("[...document.querySelectorAll('#achievementsBody .card')]"
                              ".filter(c => c.getBoundingClientRect().right > innerWidth + 1).length")
    check("phone: every card fits the screen", outside == 0, outside)
    check("phone: the calendar shows the latest weeks",
          await page.eval("(() => { const c = document.querySelector('.ach-calendar'); "
                          "return c.scrollLeft + c.clientWidth >= c.scrollWidth - 2; })()"))
    await page.viewport(1400, 900)

    new = page.errors[errors:]
    check("no JavaScript errors", not new, new)


async def main():
    module = seed()
    server = start_server(os.environ["NEXORA_HISTORY_PATH"])
    browser = Browser()
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await run(page, module)
    finally:
        browser.stop()
        server.terminate()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
