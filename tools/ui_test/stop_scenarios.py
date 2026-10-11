"""Browser tests for Stop Generating.

python tools/ui_test/stop_scenarios.py

Fast mode (rule-based answers, verifier off), with the test-only switch
NEXORA_TEST_STAGE_DELAY so every pipeline stage takes a moment and a
generation can be stopped part-way through, and NEXORA_TEST_LEVEL_LOG to
see which levels the server actually started.
"""

import asyncio
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from multilevel_scenarios import COUNT_FETCH, LEVELS, states, viewed  # noqa: E402
from scenarios import RESULTS, api, check, nav  # noqa: E402

STAGE_DELAY = 0.5


def started_levels(log, question):
    if not os.path.exists(log):
        return []
    with open(log, encoding="utf-8") as f:
        return [line.strip().split("|")[1] for line in f if line.startswith(question + "|")]


async def ask(page, question, level="beginner", style="practical"):
    """Types a question and presses Generate (does not wait for the end)."""
    await nav(page, "ask")
    await page.click(f'.option[data-group="level"][data-value="{level}"]')
    await page.click(f'.option[data-group="style"][data-value="{style}"]')
    await page.eval(f"""(() => {{ const t = document.getElementById('topic');
        t.value = {question!r}; t.dispatchEvent(new Event('input')); }})()""")
    await page.click("#generateBtn")
    await page.wait_for("!document.getElementById('stopBtn').hidden", timeout=10)


async def buttons(page):
    return await page.eval("""({stop: !document.getElementById('stopBtn').hidden,
        generate: !document.getElementById('generateBtn').hidden && !document.getElementById('generateBtn').disabled})""")


async def stop(page):
    started = time.monotonic()
    await page.click("#stopBtn")
    await page.wait_for("document.getElementById('stopBtn').hidden && !document.getElementById('generateBtn').disabled",
                        timeout=5)
    return time.monotonic() - started


async def wait_done(page, timeout=120):
    await page.wait_for("document.getElementById('stopBtn').hidden && !document.getElementById('generateBtn').hidden",
                        timeout=timeout)
    await asyncio.sleep(0.4)


def latest(question):
    items = [i for i in api("/history")["items"] if i["question"] == question]
    return api(f"/history/{items[0]['id']}") if items else None


async def main():

    log = os.path.join(tempfile.mkdtemp(), "levels.log")
    server = start_server(os.path.join(tempfile.mkdtemp(), "history.db"),
                          env={"NEXORA_TEST_STAGE_DELAY": str(STAGE_DELAY), "NEXORA_TEST_LEVEL_LOG": log})
    browser = Browser(port=9641)

    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await asyncio.sleep(0.8)
        await page.eval(COUNT_FETCH)

        check("Stop is hidden before anything is generated", (await buttons(page)) == {"stop": False, "generate": True})

        # ---- 8 / 7. no stop: all three levels, then Generate is back --------
        q = "Explain recursion in Java"
        await ask(page, q)
        check("while generating: Stop shown in place of Generate", (await buttons(page)) == {"stop": True, "generate": False})
        await page.eval("document.getElementById('stopBtn').scrollIntoView({block: 'center'})")
        await page.screenshot(os.path.join(SHOTS, "stop-01-button.png"))

        # Enter in the question box does not start a second generation
        calls = await page.eval("window.__generateCalls")
        await page.eval("document.getElementById('topic').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}))")
        await asyncio.sleep(0.3)
        check("Enter while generating starts no second generation", await page.eval("window.__generateCalls") == calls)

        await wait_done(page)
        saved = latest(q)
        check("without Stop: all three levels are generated",
              [saved["variants"][lv]["status"] for lv in LEVELS] == ["ready"] * 3 and not saved.get("cancelled"))
        check("after completion: Stop hidden, Generate available", (await buttons(page)) == {"stop": False, "generate": True})

        # ---- 1. stop while the first level (Simple) is being generated ------
        total = api("/history")["total"]
        q = "Explain machine learning"
        await ask(page, q)
        await page.wait_for("document.getElementById('step-generation').classList.contains('active') || "
                            "document.getElementById('step-claims').classList.contains('active')", timeout=20)
        took = await stop(page)
        check("stop during Simple: the page is free at once", took < 1.0, f"{took:.2f} s")
        check("stop during Simple: says it stopped, not an error",
              "nothing was saved" in await page.text("#pipelineStopped")
              and await page.eval("document.getElementById('errorBox') ? document.getElementById('errorBox').hidden !== false || !document.getElementById('errorBox').classList.contains('show') : true"))
        check("stop during Simple: no half-written answer left on screen",
              not await page.eval("document.getElementById('results').classList.contains('show')"))
        check("stop during Simple: the running step is marked stopped",
              await page.eval("[...document.querySelectorAll('.step.skipped .step-detail')].some(d => d.textContent === 'stopped')"))
        await page.screenshot(os.path.join(SHOTS, "stop-02-during-simple.png"))
        await asyncio.sleep(2.5)
        check("stop during Simple: nothing saved", api("/history")["total"] == total)
        check("stop during Simple: no other level was started", started_levels(log, q) == ["beginner"],
              started_levels(log, q))

        # ---- 2 / 4. stop after Simple, while Intermediate is generated -------
        q = "What is inheritance in Java?"
        await ask(page, q, level="beginner")
        await page.wait_for("!!document.querySelector('#view-ask .level-tab[data-level=\"beginner\"].is-ready') && "
                            "!!document.querySelector('#view-ask .level-tab[data-level=\"intermediate\"].is-active')", timeout=30)
        await asyncio.sleep(STAGE_DELAY * 1.5)
        took = await stop(page)
        check("stop during Intermediate: the page is free at once", took < 1.0, f"{took:.2f} s")
        st = await states(page)
        check("stop during Intermediate: Simple kept and shown, the others marked Stopped",
              st == {"beginner": "ready", "intermediate": "cancelled", "advanced": "cancelled"}
              and await viewed(page) == "beginner"
              and await page.eval("document.getElementById('answerBody').textContent.length > 200"), st)
        check("stop during Intermediate: the switcher explains it",
              "you stopped the generation" in await page.eval("document.querySelector('#view-ask [data-level-status]').textContent"))
        check("a stopped level cannot be opened",
              await page.eval("document.querySelector('#view-ask .level-tab[data-level=\"advanced\"]').getAttribute('aria-disabled') === 'true'"))
        await page.screenshot(os.path.join(SHOTS, "stop-03-during-intermediate.png"))
        await asyncio.sleep(2.0)
        saved = latest(q)
        check("stop during Intermediate: history keeps Simple only",
              [saved["variants"][lv]["status"] for lv in LEVELS] == ["ready", "cancelled", "cancelled"]
              and saved["cancelled"] is True, [saved["variants"][lv]["status"] for lv in LEVELS])
        check("queued Advanced was never started", started_levels(log, q) == ["beginner", "intermediate"],
              started_levels(log, q))

        # ---- 3. stop while Advanced is generated ------------------------------
        q = "What is polymorphism in Java?"
        await ask(page, q, level="beginner")
        await page.wait_for("!!document.querySelector('#view-ask .level-tab[data-level=\"intermediate\"].is-ready') && "
                            "!!document.querySelector('#view-ask .level-tab[data-level=\"advanced\"].is-active')", timeout=60)
        await asyncio.sleep(STAGE_DELAY * 1.5)
        await stop(page)
        await asyncio.sleep(2.0)
        saved = latest(q)
        check("stop during Advanced: Simple and Intermediate kept",
              [saved["variants"][lv]["status"] for lv in LEVELS] == ["ready", "ready", "cancelled"])
        check("stop during Advanced: both finished levels still open",
              (await states(page)) == {"beginner": "ready", "intermediate": "ready", "advanced": "cancelled"})

        # ---- 5 / 6. stop, ask something else at once; nothing late shows up ---
        old_q, new_q = "Explain recursion with code", "Explain machine learning in simple terms"
        await ask(page, old_q, level="beginner")
        await page.wait_for("!!document.querySelector('#view-ask .level-tab[data-level=\"beginner\"].is-ready')", timeout=30)
        await stop(page)
        started = time.monotonic()
        await ask(page, new_q, level="intermediate")
        await wait_done(page)
        check("a new question right after Stop is answered in full",
              [latest(new_q)["variants"][lv]["status"] for lv in LEVELS] == ["ready"] * 3,
              f"{time.monotonic() - started:.1f} s")
        await asyncio.sleep(3)          # time for anything late from the stopped run
        shown = await page.text("#resultTopic")
        check("the stopped question's results never replace the new one",
              "machine learning" in shown.lower() and await viewed(page) == "intermediate"
              and latest(new_q)["interaction_id"] in await page.eval("location.hash"), shown)
        old = latest(old_q)
        check("the stopped question kept only what had finished",
              old["variants"]["beginner"]["status"] == "ready"
              and all(old["variants"][lv]["status"] == "cancelled" for lv in ("intermediate", "advanced")))
        check("Generate available after the new answer", (await buttons(page)) == {"stop": False, "generate": True})

        # ---- 7. Stop hidden after stopping, on every page ---------------------
        await nav(page, "history")
        await nav(page, "ask")
        check("Stop stays hidden when nothing runs", (await buttons(page)) == {"stop": False, "generate": True})

        # ---- mobile ------------------------------------------------------------
        await page.viewport(390, 844)
        await asyncio.sleep(0.5)
        await ask(page, "Explain TCP", level="beginner")
        check("mobile: Stop visible, no sideways scroll",
              await page.eval("document.getElementById('stopBtn').getBoundingClientRect().width > 100 && "
                              "document.documentElement.scrollWidth <= window.innerWidth"))
        await page.eval("document.getElementById('stopBtn').scrollIntoView({block: 'center'})")
        await page.screenshot(os.path.join(SHOTS, "stop-04-mobile.png"))
        await stop(page)
        await page.viewport(1400, 900)

        check("no JavaScript errors", not page.errors, page.errors[:3])
    finally:
        browser.stop()
        server.terminate()

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} checks passed")


if __name__ == "__main__":
    asyncio.run(main())
