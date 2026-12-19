"""Browser tests for the learning loop: answer -> quiz -> profile -> map -> recommendation.

python tools/ui_test/learning_scenarios.py

Fast mode: the rule-based answer generator and fake_quiz.py (questions
written from the answer's own sentences), so the quiz engine's checks
and every page are real but no model is needed. The answer key is read
from the test database to answer questions right or wrong on purpose;
the page itself never receives it before submission.
"""

import asyncio
import json
import os
import sqlite3
import sys
import tempfile
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, check, nav  # noqa: E402


def api(path, method="GET", body=None):
    request = urllib.request.Request(BASE.rstrip("/") + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def keys(db, quiz_id):
    with sqlite3.connect(db) as connection:
        row = connection.execute("SELECT quiz FROM quizzes WHERE id = ?", (quiz_id,)).fetchone()
    return {q["id"]: q["answer_index"] for q in json.loads(row[0])["questions"]}


async def ask(page, question, timeout=120):
    await nav(page, "ask")
    await page.eval(f"""(() => {{ const t = document.getElementById('topic');
        t.value = {question!r}; t.dispatchEvent(new Event('input')); }})()""")
    await page.click("#generateBtn")
    # the answer is shown (its quiz is prepared in the background: see wait_quiz_ready)
    await page.wait_for("!document.getElementById('generateBtn').disabled && "
                        "document.getElementById('stopBtn').hidden && "
                        "/[?]id=[0-9a-f]{32}/.test(location.hash)", timeout=timeout)
    await asyncio.sleep(0.5)


READY_BUTTON = "!!document.querySelector('#quizCard:not([hidden]) #quizBody [data-quiz=\"%s\"]')"


async def wait_quiz_ready(page, label="start", timeout=90):
    """Until the quiz button appears (a checked quiz is ready); seconds waited."""
    started = asyncio.get_event_loop().time()
    await page.wait_for(READY_BUTTON % label, timeout=timeout)
    return asyncio.get_event_loop().time() - started


async def current_quiz(page):
    return await page.eval("""(() => { const q = document.querySelector('#quizBody .quiz-question');
        return q ? { text: q.querySelector('.quiz-q-text').textContent,
                     count: document.querySelectorAll('#quizBody .quiz-step').length } : null; })()""")


async def start_quiz(page, label="start"):
    await wait_quiz_ready(page, label)
    await page.click(f'#quizBody [data-quiz="{label}"]')
    await page.wait_for("!!document.querySelector('#quizBody .quiz-question, #quizBody .quiz-error')", timeout=60)
    error = await page.eval("(document.querySelector('#quizBody .quiz-error') || {}).textContent || ''")
    if error:
        raise RuntimeError("quiz failed: " + error.strip())


async def answer_all(page, db, wrong=0, submit=True, double=False, right=None):
    """
    Answers every question through the page; the first `wrong` wrongly
    (or, with `right`, all but that many).
    """

    qid = await page.eval("""(() => { const s = Object.keys(localStorage).find(k => k.startsWith('nexora.quizDraft.'));
        return s ? s.slice('nexora.quizDraft.'.length) : null; })()""")
    count = await page.eval("document.querySelectorAll('#quizBody .quiz-step').length")
    if right is not None:
        wrong = count - right
    for index in range(count):
        await page.click(f'#quizBody [data-quiz-goto="{index}"]')
        if qid is None:
            await page.eval("document.querySelector('#quizBody .quiz-option input').click()")
            qid = await page.eval("""(() => { const s = Object.keys(localStorage).find(k => k.startsWith('nexora.quizDraft.'));
                return s ? s.slice('nexora.quizDraft.'.length) : null; })()""")
        key = keys(db, qid)[f"q{index + 1}"]
        options = await page.eval("document.querySelectorAll('#quizBody .quiz-option input').length")
        choice = (key + 1) % options if index < wrong else key
        await page.eval(f"document.querySelectorAll('#quizBody .quiz-option input')[{choice}].click()")
    if submit:
        if double:
            # two clicks in the same moment: one submission
            await page.eval("""(() => { const b = document.querySelector('#quizBody [data-quiz="submit"]');
                b.click(); b.click(); })()""")
        else:
            await page.click('#quizBody [data-quiz="submit"]')
        await page.wait_for("!!document.querySelector('#quizBody .quiz-result')", timeout=30)
        await asyncio.sleep(0.3)
    return qid


async def learning_page(page):
    await nav(page, "learning")
    await page.wait_for("!document.getElementById('learningBody').hidden || "
                        "!document.getElementById('learningEmpty').hidden", timeout=20)
    await asyncio.sleep(0.4)


TALLY = {"correct": 0, "total": 0}
RESULTS_TIMING = {}


async def score_shown(page):
    """The score on the result card, added to the tally."""
    text = (await page.text("#quizBody .quiz-big")).replace(" ", "")
    correct, total = (int(n) for n in text.split("/"))
    TALLY["correct"] += correct
    TALLY["total"] += total
    return correct, total


async def run(page, db):

    errors_before = len(page.errors)

    # ---- TEST 1: a new learner ------------------------------------------
    await learning_page(page)
    check("1. a new learner sees 'Start learning to build your profile', no numbers",
          await page.visible("#learningEmpty") and not await page.visible("#learningBody")
          and "Start learning" in await page.text("#learningEmpty"))
    await page.screenshot(os.path.join(SHOTS, "learn-0-empty.png"))

    await ask(page, "Explain recursion in Java")
    # phase 42: no quiz timer and no spinner while the quiz is prepared; the button just appears
    check("42. while the quiz is prepared, no loading timer is shown",
          not await page.eval("!!document.querySelector('#quizBody .quiz-elapsed, #quizBody .quiz-spinner')"))
    waited = await wait_quiz_ready(page)
    check(f"1. after an answer, 'Test your understanding' appears by itself once ready ({waited:.1f} s)",
          await page.visible('#quizBody [data-quiz="start"]'))
    iid = await page.eval("(location.hash.match(/id=([0-9a-f]{32})/)||[])[1]")
    lvl = await page.eval("new URLSearchParams(location.hash.split('?')[1]).get('level') || 'beginner'")
    _, prep = api(f"/learning/quiz/status?interaction_id={iid}&level={lvl}")
    check("42. the server says the quiz is READY", prep["prep"]["state"] == "READY", prep)
    await page.reload()
    await page.wait_for("!document.getElementById('answerBody').hidden", timeout=20)
    waited = await wait_quiz_ready(page, timeout=20)
    check(f"42. after a refresh the quiz is still ready ({waited:.1f} s)",
          await page.visible('#quizBody [data-quiz="start"]'))
    status, snap = api("/learning")
    check("1. the question is in the profile (1 question, topic Learning)",
          snap["profile"]["questions"] == 1 and snap["map"][0]["areas"][0]["topics"][0]["state"] == "LEARNING",
          snap["profile"])
    await page.screenshot(os.path.join(SHOTS, "learn-1-offer.png"))

    # ---- TEST 2/3/8: a quiz, refresh in the middle, a low score, double submit
    opened = await page.eval("""(async () => { const t = performance.now();
        document.querySelector('#quizBody [data-quiz="start"]').click();
        while (!document.querySelector('#quizBody .quiz-question, #quizBody .quiz-error'))
            await new Promise(r => setTimeout(r, 10));
        return performance.now() - t; })()""")
    check(f"42. clicking it opens the stored quiz at once ({opened:.0f} ms)",
          opened < 1500 and await page.eval("!!document.querySelector('#quizBody .quiz-question')"), opened)
    RESULTS_TIMING["open_ms"] = round(opened)
    q = await current_quiz(page)
    check("2. the quiz has 5 to 8 questions", q and 5 <= q["count"] <= 8, q)
    n = q["count"]
    kinds = await page.eval("[...document.querySelectorAll('#quizBody .quiz-tag')].map(t => t.textContent)")
    check("2. multiple choice only: 4 options, labelled by what the question tests",
          await page.eval("document.querySelectorAll('#quizBody .quiz-option').length") == 4
          and "True or false" not in kinds and kinds[0] in ("Concept", "Understanding", "Application",
                                                             "Scenario", "Cause and effect", "Comparison",
                                                             "Practical use"), kinds)
    # what the page received: no key, no explanation, no source sentence
    shown_id = await page.eval("""(() => { const s = Object.keys(localStorage).find(k => k.startsWith('nexora.quizDraft.'));
        return s ? s.slice('nexora.quizDraft.'.length) : null; })()""")
    iid = await page.eval("new URLSearchParams(location.hash.split('?')[1]).get('id')")
    level = await page.eval("new URLSearchParams(location.hash.split('?')[1]).get('level') || 'beginner'")
    _, latest = api(f"/learning/quiz/latest?interaction_id={iid}&level={level}")
    leaked = {k for q in (latest.get("quiz") or {}).get("questions", []) for k in q} & {
        "answer_index", "explanation", "source", "answer_check", "key_check"}
    check("2. the page receives no answer key, explanation or source before submission",
          latest.get("quiz") and not leaked, (leaked, shown_id))
    await page.screenshot(os.path.join(SHOTS, "learn-2-question.png"))

    qid = await answer_all(page, db, right=2, submit=False)
    await page.click('#quizBody [data-quiz-goto="1"]')
    url = await page.eval("location.href")
    await page.reload()
    await page.wait_for("!!document.querySelector('#quizBody .quiz-question')", timeout=20)
    restored = await page.eval("""(() => ({ step: document.querySelector('.quiz-step.current').textContent.trim(),
        answered: document.querySelector('.quiz-answered').textContent }))()""")
    check("5. a refresh in the middle of a quiz keeps the question and the answers",
          restored == {"step": "2", "answered": f"{n} of {n} answered"}, (restored, url))

    await page.click(f'#quizBody [data-quiz-goto="{n - 1}"]')
    await page.eval("""(() => { const b = document.querySelector('#quizBody [data-quiz="submit"]');
        b.click(); b.click(); })()""")
    await page.wait_for("!!document.querySelector('#quizBody .quiz-result')", timeout=30)
    score = await score_shown(page)
    check(f"2/3. the score is calculated (2 / {n})", score == (2, n), score)
    transition = await page.text("#quizBody .quiz-transition")
    check("3. the topic moves Learning -> Needs practice", "Learning" in transition and "Needs practice" in transition,
          transition)
    weak = await page.eval("document.querySelectorAll('#quizBody .quiz-weak li').length")
    check("3. the missed concepts are listed under Needs practice", weak >= 1, weak)
    check("3. the recommendation is to revise this topic",
          "Revise" in await page.text("#quizBody .quiz-recs"))
    await page.screenshot(os.path.join(SHOTS, "learn-3-low.png"))
    _, snap = api("/learning")
    check("8. a double-clicked submit counts once",
          snap["profile"]["quizzes"] == 1 and snap["profile"]["answers"] == {"correct": 2, "total": n},
          snap["profile"]["answers"])
    status, again = api(f"/learning/quiz/{qid}/submit", "POST", {"answers": {}})
    check("8. submitting the same quiz again is answered from the stored result",
          status == 200 and again["result"]["already_submitted"] and again["result"]["correct"] == 2)

    # ---- TEST 4: high scores make it strong and suggest what is next ---------
    await start_quiz(page, "new")
    await answer_all(page, db, wrong=0)
    middle = await score_shown(page)
    between = await page.text("#quizBody .quiz-transition")
    check(f"4. a perfect second quiz: Needs practice -> Developing ({2 + middle[0]}/{n + middle[1]} in the last two)",
          middle[0] == middle[1] and "Developing" in between, (middle, between))
    await start_quiz(page, "new")
    await answer_all(page, db, wrong=0)
    last = await score_shown(page)
    final = await page.text("#quizBody .quiz-transition")
    check("4. another perfect quiz: the topic is Strong", "Strong" in final, final)
    recs = await page.text("#quizBody .quiz-recs")
    recent = f"{middle[0] + last[0]}/{middle[1] + last[1]}"
    check("4. the next topic is recommended, with the score as the reason",
          "Learn next" in recs and "Related idea one" in recs and recent in recs, (recent, recs))
    check("a third quiz on the same answer still has 5 to 8 questions", 5 <= last[1] <= 8, last)
    await page.screenshot(os.path.join(SHOTS, "learn-4-high.png"), full=True)

    # ---- the learning page reflects all of it --------------------------
    await learning_page(page)
    stats = await page.eval("[...document.querySelectorAll('#lxStats .lx-stat-value')].map(e => e.textContent.trim())")
    expected = f"{round(100 * TALLY['correct'] / TALLY['total'])}%"
    check(f"profile: 1 question, 1 topic studied, accuracy {expected} ({TALLY['correct']}/{TALLY['total']})",
          stats[:3] == ["1", "1", expected], stats)
    topics = await page.eval("""[...document.querySelectorAll('#lxMap .lx-topic')].map(t => ({
        name: t.querySelector('.lx-topic-name').textContent, state: t.querySelector('.lx-state').textContent.trim() }))""")
    check("map: the studied topic is Strong; the suggested topics are Not started",
          any(t["state"].endswith("Strong") for t in topics) and
          sum(t["state"].endswith("Not started") for t in topics) == 2, topics)
    check("map: concepts tested in the quizzes are shown under the topic",
          await page.eval("document.querySelectorAll('#lxMap .lx-concept').length") >= 1)
    rec = await page.text("#lxNextBody")
    check("recommended next step: learn the suggested topic", "Learn next" in rec and "Related idea" in rec, rec)
    await page.screenshot(os.path.join(SHOTS, "learn-5-page.png"), full=True)

    # ---- TEST 5: refresh keeps the learner data -----------------------------
    before = await page.eval("document.getElementById('learningBody').innerText")
    await page.reload()
    await page.wait_for("!document.getElementById('learningBody').hidden", timeout=20)
    await asyncio.sleep(0.4)
    after = await page.eval("document.getElementById('learningBody').innerText")
    check("5. after a refresh the learning page shows the same data", before == after)

    # ---- TEST 9: a second subject stays separate -------------------------
    await ask(page, "What is supervised learning in machine learning?")
    await start_quiz(page)
    await answer_all(page, db, right=1)
    await score_shown(page)
    _, snap = api("/learning")
    states = {t["name"]: t["state"] for d in snap["map"] for a in d["areas"] for t in a["topics"]}
    strong = [n for n, s in states.items() if s == "STRONG"]
    weak = [n for n, s in states.items() if s == "NEEDS_PRACTICE"]
    check("9. two subjects keep their own state (one strong, one needs practice)",
          len(strong) == 1 and len(weak) == 1 and strong != weak, states)
    check(f"9. accuracy combines all quizzes ({TALLY['correct']}/{TALLY['total']})",
          snap["profile"]["answers"] == TALLY
          and snap["profile"]["accuracy"] == round(100 * TALLY["correct"] / TALLY["total"]),
          snap["profile"]["answers"])

    # ---- TEST 6: empty input -------------------------------------------
    await nav(page, "ask")
    await page.eval("(() => { const t = document.getElementById('topic'); t.value = ''; t.dispatchEvent(new Event('input')); })()")
    await page.click("#generateBtn")
    await asyncio.sleep(0.5)
    field = await page.eval("(document.getElementById('topicError') || document.querySelector('.field-error') || {}).textContent || ''")
    check("6. an empty question shows a message and nothing is sent", bool(field.strip()), field)
    status, body = api("/learning/quiz", "POST", {"interaction_id": "", "level": "beginner"})
    check("6. an invalid quiz request is a clean 400", status == 400 and body["status"] == "error", body)

    # ---- the next answer uses the record ----------------------------------
    await ask(page, "What is supervised learning in machine learning? Explain again")
    chip = await page.eval("(() => { const c = document.getElementById('resultLearner'); return c.hidden ? '' : c.title; })()")
    check("loop: a new answer on a weak topic is adapted to the quiz results (header says so)",
          "simpler, with more examples" in chip and "extra care on what you missed" in chip, chip)

    # ---- phone width ---------------------------------------------------
    await page.viewport(390, 844, mobile=True)
    await learning_page(page)
    overflow = await page.eval("document.documentElement.scrollWidth - innerWidth")
    check("phone: the learning page does not scroll sideways", overflow <= 0, overflow)
    await page.screenshot(os.path.join(SHOTS, "learn-6-phone.png"), full=True)
    await nav(page, "ask")
    await page.eval("document.getElementById('quizCard').scrollIntoView()")
    await start_quiz(page, "start")
    overflow = await page.eval("document.documentElement.scrollWidth - innerWidth")
    check("phone: the quiz does not scroll sideways", overflow <= 0, overflow)
    await page.eval("document.getElementById('quizCard').scrollIntoView()")
    await page.screenshot(os.path.join(SHOTS, "learn-7-phone-quiz.png"))
    await page.viewport(1400, 900)

    new_errors = page.errors[errors_before:]
    check("no JavaScript errors", not new_errors, new_errors)


async def run_failure(page):
    """TEST 7: the quiz writer fails; answers keep working."""

    await ask(page, "Explain recursion in Java")
    iid = await page.eval("(location.hash.match(/id=([0-9a-f]{32})/)||[])[1]")
    lvl = await page.eval("new URLSearchParams(location.hash.split('?')[1]).get('level') || 'beginner'")
    await asyncio.sleep(6)
    _, prep = api(f"/learning/quiz/status?interaction_id={iid}&level={lvl}")
    # phase 42: a failed preparation shows nothing: no button, no error, no timer
    check("7. the preparation failed on the server (FAILED, retried later)",
          prep["prep"]["state"] == "FAILED" and prep["prep"]["retrying"], prep)
    check("7. a failed quiz is not an error: no quiz button, no error box, no timer",
          not await page.eval("!!document.querySelector('#quizCard:not([hidden]) [data-quiz=\"start\"], "
                              "#quizBody .quiz-error, #quizBody .quiz-elapsed')"))
    check("7. the answer is still shown", len(await page.text("#answerBody")) > 100)
    await page.screenshot(os.path.join(SHOTS, "learn-8-fail.png"))
    await ask(page, "What is photosynthesis?")
    check("7. the next question is answered normally", len(await page.text("#answerBody")) > 100)
    check("7. no JavaScript errors", not page.errors, page.errors)


async def start_quiz_fail(page):
    await page.click('#quizBody [data-quiz="start"]')
    await page.wait_for("!!document.querySelector('#quizBody .jr-keep, #quizBody .quiz-error')", timeout=60)


async def main():
    folder = tempfile.mkdtemp()
    db = os.path.join(folder, "history.db")
    browser = Browser()
    server = start_server(db, env={"NEXORA_TEST_FAKE_QUIZ": "1"})
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await page.eval("localStorage.clear()")
        await run(page, db)
    finally:
        server.terminate()
        server.wait()

    server = start_server(os.path.join(folder, "fail.db"), env={"NEXORA_TEST_FAKE_QUIZ": "fail"})
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await run_failure(page)
    finally:
        browser.stop()
        server.terminate()

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
