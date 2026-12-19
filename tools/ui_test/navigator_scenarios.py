"""Browser test: the learning-path checklist as a navigator.

python tools/ui_test/navigator_scenarios.py

A path is seeded into throwaway databases (no model needed): two topics
learned with saved answers, one learned through a combined quiz (a stored
lesson, no answer), one whose saved answer was deleted, the rest not
learned. Then, through the FastAPI server: open completed topics, refresh,
back/forward, move between them, return to the current topic, open the
stored lesson, the "Ask again" case, "Learn this" on an incomplete topic,
and no progress written or duplicated by any of it.
"""

import asyncio
import json
import os
import sqlite3
import sys
import tempfile

FOLDER = tempfile.mkdtemp()
HISTORY_DB = os.path.join(FOLDER, "history.db")
LEARNERS_DB = os.path.join(FOLDER, "learners.db")
os.environ.update(NEXORA_HISTORY_PATH=HISTORY_DB, NEXORA_LEARNERS_PATH=LEARNERS_DB,
                  NEXORA_TEST_SERVER="fastapi")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.path.insert(0, os.path.dirname(__file__))

import config  # noqa: E402
import history  # noqa: E402
import paths  # noqa: E402
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, check  # noqa: E402

PATH = {"subject": "Java Programming", "topics": [
    {"id": "variables", "name": "Variables and Types", "summary": "", "prerequisites": [], "kind": "core", "connection": ""},
    {"id": "conditions", "name": "Conditional Statements", "summary": "", "prerequisites": ["variables"], "kind": "core",
     "connection": ""},
    {"id": "loops", "name": "Loops", "summary": "", "prerequisites": ["conditions"], "kind": "core", "connection": ""},
    {"id": "methods", "name": "Methods", "summary": "", "prerequisites": ["loops"], "kind": "core", "connection": ""},
    {"id": "recursion", "name": "Recursion", "summary": "", "prerequisites": ["methods"], "kind": "core",
     "connection": "Recursion is a method that calls itself."},
    {"id": "arrays", "name": "Arrays", "summary": "", "prerequisites": ["loops"], "kind": "core", "connection": ""},
]}
LESSONS = {
    "variables": "A variable in Java stores a value of a declared type. The int type holds whole numbers.",
    "conditions": "An if statement runs its block only when its condition is true. An else block runs otherwise.",
    "methods": "A method is a named block of code that can be called with arguments.",
}


def answer(topic_id, name):
    text = LESSONS[topic_id]
    body = {"status": "success", "topic": f"Explain {name} in Java Programming.",
            "preferences": {"level": "beginner", "style": "simple", "interests": []},
            "understanding": {"subject": name, "domain": "Computer Science", "intent": "explanation"},
            "content": {"content": text}, "levels": ["beginner"], "selected_level": "beginner",
            "variants": {"beginner": {"status": "ready", "content": {"content": text}}}}
    return history.save(body)["id"]


def seed():
    """The path, as the local learner (the test server's single learner)."""
    path_id = paths.save_path(config.LOCAL_STUDENT_ID, PATH, "Explain variables in Java", "beginner")
    ids = {}
    for topic_id, name in (("variables", "Variables and Types"), ("conditions", "Conditional Statements"),
                           ("methods", "Methods")):
        ids[topic_id] = answer(topic_id, name)
    paths.mark_learned(path_id, "variables", ids["variables"], "beginner")
    paths.mark_learned(path_id, "loops")                                     # through a combined quiz
    paths.save_lesson(path_id, "loops", "A for loop repeats a block a counted number of times.\n\n"
                                        "A while loop checks its condition before every pass.", "connected")
    paths.mark_learned(path_id, "methods", ids["methods"], "beginner")
    history.delete(ids["methods"])                                           # its answer was deleted later
    paths.mark_learned(path_id, "conditions", ids["conditions"], "beginner")  # the latest: the current topic
    return path_id, ids


def progress_rows(path_id):
    with sqlite3.connect(LEARNERS_DB) as db:
        return db.execute("SELECT topic_id, interaction_id, level, learned_at FROM path_progress WHERE path_id = ? "
                          "ORDER BY topic_id", (path_id,)).fetchall()


async def topic_link(page, name):
    return f"[...document.querySelectorAll('#jrPaths .jr-topic-link')].find(b => b.textContent.trim() === {json.dumps(name)})"


async def click_topic(page, name):
    await page.eval(f"({await topic_link(page, name)}).click()")


async def answer_shown(page, text):
    await page.wait_for(f"!document.getElementById('view-ask').hidden && "
                        f"document.getElementById('answerBody').innerText.includes({json.dumps(text)})", timeout=20)


async def run(page, path_id, ids):
    before = progress_rows(path_id)
    await page.goto(BASE + "#/path")
    await page.wait_for("document.querySelectorAll('#jrPaths .jr-topic').length >= 6", timeout=30)

    links = await page.eval("[...document.querySelectorAll('#jrPaths .jr-topic-link')].map(b => b.textContent.trim())")
    check("completed and current topics are clickable",
          sorted(links) == ["Conditional Statements", "Loops", "Methods", "Variables and Types"], links)
    learn = await page.eval("[...document.querySelectorAll('#jrPaths .jr-learn-this')].map(b => b.dataset.topic)")
    check("topics not learned keep Learn this", sorted(learn) == ["Arrays", "Recursion"], learn)
    nxt = await page.eval("[...document.querySelectorAll('#jrPaths .jr-recommended')].map(li => li.innerText)")
    check("the recommended topic is marked Next, apart from the completed ones",
          len(nxt) == 1 and "Next" in nxt[0] and "Learn this" in nxt[0], nxt)
    await page.screenshot(os.path.join(SHOTS, "navigator-1-path.png"))

    # open a completed topic
    await click_topic(page, "Variables and Types")
    await answer_shown(page, "stores a value of a declared type")
    check("a completed topic reopens its saved lesson", ids["variables"] in await page.eval("location.hash"))

    # refresh: the same lesson
    await page.eval("location.reload()")
    await asyncio.sleep(1)
    await answer_shown(page, "stores a value of a declared type")
    check("after a refresh the same lesson is shown", True)

    # back to the path, forward to the lesson again
    await page.eval("history.back()")
    await page.wait_for("!document.getElementById('view-path').hidden && "
                        "document.querySelectorAll('#jrPaths .jr-topic-link').length >= 4", timeout=20)
    check("back returns to the learning path", True)
    await page.eval("history.forward()")
    await answer_shown(page, "stores a value of a declared type")
    check("forward reopens the lesson", True)

    # move between completed topics, then return to the current one
    await page.eval("location.hash = '#/path'")
    await page.wait_for("document.querySelectorAll('#jrPaths .jr-topic-link').length >= 4", timeout=20)
    current = await page.eval("(document.querySelector('#jrPaths .jr-current .jr-topic-link') || {}).textContent")
    check("the current topic is the latest one learned", (current or "").strip() == "Conditional Statements", current)
    await click_topic(page, "Conditional Statements")
    await answer_shown(page, "runs its block only when its condition is true")
    check("the current topic opens", ids["conditions"] in await page.eval("location.hash"))
    await page.eval("location.hash = '#/path'")
    await page.wait_for("document.querySelectorAll('#jrPaths .jr-topic-link').length >= 4", timeout=20)
    await click_topic(page, "Variables and Types")
    await answer_shown(page, "stores a value of a declared type")
    await page.eval("location.hash = '#/path'")
    await page.wait_for("document.querySelectorAll('#jrPaths .jr-topic-link').length >= 4", timeout=20)
    await click_topic(page, "Conditional Statements")
    await answer_shown(page, "runs its block only when its condition is true")
    check("moving between completed topics and back to the current one works", True)

    # the stored lesson of a topic learned through a combined quiz
    await page.eval("location.hash = '#/path'")
    await page.wait_for("document.querySelectorAll('#jrPaths .jr-topic-link').length >= 4", timeout=20)
    await click_topic(page, "Loops")
    await page.wait_for("!!document.querySelector('#jrPaths .jr-lesson')", timeout=15)
    panel = await page.text("#jrPaths .jr-lesson")
    check("a topic learned through a combined quiz shows its stored lesson", "while loop checks" in panel, panel[:120])
    await page.screenshot(os.path.join(SHOTS, "navigator-2-stored-lesson.png"))
    await page.click("#jrPaths [data-jr='close-lesson']")
    await asyncio.sleep(0.3)
    check("the stored lesson closes", not await page.eval("!!document.querySelector('#jrPaths .jr-lesson')"))

    # a saved answer that was deleted: Ask again, not an empty page
    await click_topic(page, "Methods")
    await page.wait_for("document.querySelector('#jrPaths').innerText.includes('no longer available')", timeout=15)
    ask_again = await page.eval("[...document.querySelectorAll('#jrPaths [data-jr=\"learn\"]')]"
                                ".some(b => b.textContent.trim() === 'Ask again' && b.dataset.topic === 'Methods')")
    check("a deleted lesson offers Ask again", ask_again)
    check("and stays on the path page", not await page.eval("document.getElementById('view-path').hidden"))

    # nothing above wrote or duplicated progress
    after = progress_rows(path_id)
    check("reopening topics wrote no progress", after == before, (before, after))
    check("no duplicate progress records", len(after) == len({row[0] for row in after}) == 4, after)

    # an incomplete topic: Learn this asks about it
    await page.eval("[...document.querySelectorAll('#jrPaths .jr-learn-this')].find(b => b.dataset.topic === 'Recursion').click()")
    await page.wait_for("!document.getElementById('view-ask').hidden", timeout=20)
    await asyncio.sleep(0.5)
    asked = await page.eval("document.getElementById('topic').value")
    check("Learn this asks about the incomplete topic", asked == "Explain Recursion in Java Programming.", asked)


async def main():
    path_id, ids = seed()
    server = start_server(HISTORY_DB, env={"NEXORA_COURSES_PATH": os.path.join(FOLDER, "courses.db")})
    browser = Browser()
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await run(page, path_id, ids)
        errors = [e for e in page.errors if "generation error" not in str(e)]
        check("no JavaScript errors", not errors, errors[:3])
    finally:
        browser.stop()
        server.terminate()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
