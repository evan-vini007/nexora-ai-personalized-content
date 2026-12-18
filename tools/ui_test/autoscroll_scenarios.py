"""Browser tests for scrolling to the answer on Generate.

python tools/ui_test/autoscroll_scenarios.py

Fast mode with NEXORA_TEST_STAGE_DELAY, so the progress phase lasts a
few seconds. The page's scroll position is sampled every 100 ms during
each generation, so every jump is counted, not guessed.
"""

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, check, nav  # noqa: E402

SAMPLE = """(() => {
    window.__scrollCalls = 0;
    if (!window.__counting) {
        window.__counting = true;
        const into = Element.prototype.scrollIntoView, to = window.scrollTo;
        Element.prototype.scrollIntoView = function (...a) { window.__scrollCalls++; return into.apply(this, a); };
        window.scrollTo = function (...a) { window.__scrollCalls++; return to.apply(this, a); };
    }
    window.__scrolls = [];
    clearInterval(window.__sampler);
    window.__screen = [];
    // scrollY, and where the answer is on screen: the browser's scroll
    // anchoring changes scrollY to keep the content still when something
    // above it changes height; only the on-screen position is a jump.
    window.__sampler = setInterval(() => {
        window.__scrolls.push(Math.round(window.scrollY));
        window.__screen.push(Math.round(document.getElementById('answerBody').getBoundingClientRect().top));
    }, 100);
})()"""

# where a section is: its top below the sticky bar and inside the window
PLACE = """(id => { const r = document.getElementById(id).getBoundingClientRect(),
    bar = document.querySelector('.topbar').getBoundingClientRect().bottom;
    return { top: Math.round(r.top), bar: Math.round(bar), visible: r.top >= bar - 1 && r.top < innerHeight - 40,
             shown: r.height > 0 }; })"""


async def tap(page, selector):
    """Clicks without scrolling to the element first (page.click does)."""
    await page.eval(f"document.querySelector({selector!r}).click()")


async def place(page, section):
    return await page.eval(f"({PLACE})('{section}')")


async def type_question(page, question):
    await page.eval(f"""(() => {{ const t = document.getElementById('topic');
        t.value = {question!r}; t.dispatchEvent(new Event('input')); }})()""")


async def jumps(page):
    """Number of separate scroll movements in the samples."""
    samples = await page.eval("window.__scrolls")
    screen = await page.eval("window.__screen")
    moves, moving = 0, False
    for a, b in zip(samples, samples[1:]):
        if abs(b - a) > 2 and not moving:
            moves, moving = moves + 1, True
        elif abs(b - a) <= 2:
            moving = False
    return moves, samples


async def wait_answer(page):
    await page.wait_for("document.getElementById('results').classList.contains('show') && "
                        "document.getElementById('answerBody').textContent.length > 50", timeout=60)


async def wait_done(page):
    await page.wait_for("document.getElementById('stopBtn').hidden && "
                        "document.querySelectorAll('#view-ask .level-tab.is-ready').length === 3", timeout=120)


async def run(page, tag):

    # Fast-mode answers are short, so the page would end just below them
    # and the browser could not keep the text still by scrolling. Real
    # answers are several screens long: give the page that much room.
    await page.eval("""(() => { if (document.getElementById('__room')) return;
        const room = document.createElement('div'); room.id = '__room'; room.style.height = '1500px';
        document.querySelector('[data-view="ask"]').appendChild(room); })()""")

    # Different questions per run (no answer cache), all answerable in
    # rules mode from NEXORA's offline notes or strong reference passages.
    questions = {
        "desktop": ["Explain recursion in Java", "What is inheritance in Java?", "What is TCP?",
                    "What is inflation?"],
        "mobile": ["Explain recursion", "What is polymorphism in Java?", "What is UDP?",
                   "Explain photosynthesis"],
    }[tag]

    await nav(page, "ask")
    await page.eval("window.scrollTo(0, 0)")
    await asyncio.sleep(0.3)

    # ---- 1-3. one question ---------------------------------------------
    await type_question(page, questions[0])
    await page.eval(SAMPLE)
    await tap(page, "#generateBtn")
    await asyncio.sleep(1.0)
    p = await place(page, "pipelineCard" if tag == "desktop" else "loading")
    check(f"{tag}: Generate brings the progress into view at once, below the top bar",
          p["visible"] and await page.eval("window.scrollY") > 0, p)
    check(f"{tag}: the loading status is on screen while waiting",
          await page.eval("document.getElementById('loading').classList.contains('show') && "
                          "document.getElementById('loading').getBoundingClientRect().top < innerHeight"))
    await page.screenshot(os.path.join(SHOTS, f"scroll-{tag}-1-progress.png"))

    await wait_answer(page)
    await asyncio.sleep(0.8)
    r = await place(page, "results")
    check(f"{tag}: when the answer starts, it is brought into view", r["visible"], r)
    # the page's own scrolling: from Generate until the answer is shown
    calls = await page.eval("window.__scrollCalls")
    check(f"{tag}: the page scrolls twice per question (progress, then answer)", calls == 2, calls)
    await page.eval("window.__scrollCalls = 0")
    await page.screenshot(os.path.join(SHOTS, f"scroll-{tag}-2-answer.png"))
    at_answer = await page.eval("window.scrollY")

    await page.eval("window.__during = []; clearInterval(window.__watch); window.__watch = setInterval(() => "
                    "window.__during.push(Math.round(document.getElementById('answerBody').getBoundingClientRect().top)), 100)")
    await page.wait_for("document.getElementById('stopBtn').hidden", timeout=120)
    await page.eval("clearInterval(window.__watch)")
    during = await page.eval("window.__during")
    # The answer text does not move while the levels are prepared; when
    # the last one is done the status line above it clears (one change).
    changes = [i for i, (a, b) in enumerate(zip(during, during[1:])) if abs(b - a) > 2]
    check(f"{tag}: while the other levels are prepared, the answer text stays still",
          len(changes) == 0 or (len(changes) == 1 and changes[0] >= len(during) - 4),
          (changes, len(during), sorted(set(during))))
    check(f"{tag}: background levels never scroll the page", await page.eval("window.__scrollCalls") == 0,
          await page.eval("window.__scrollCalls"))
    await wait_done(page)
    await asyncio.sleep(0.5)

    # ---- reader scrolls away during generation: the page stays there -----
    await page.eval("window.scrollTo(0, 0)")
    await type_question(page, questions[1])
    await tap(page, "#generateBtn")
    await asyncio.sleep(1.0)
    await page.eval("window.dispatchEvent(new WheelEvent('wheel', {deltaY: -400})); window.scrollTo(0, 0)")
    await page.eval(SAMPLE)
    await wait_done(page)
    await asyncio.sleep(0.3)
    calls = await page.eval("window.__scrollCalls")
    _, samples = await jumps(page)
    check(f"{tag}: after the reader scrolls away, nothing moves the page again",
          calls == 0 and max(samples) <= 2, (calls, max(samples) if samples else None))

    # ---- 4. next question: followed again --------------------------------
    await page.eval("window.scrollTo(0, 0)")
    await type_question(page, questions[2])
    await page.eval(SAMPLE)
    await tap(page, "#generateBtn")
    await asyncio.sleep(1.0)
    check(f"{tag}: a new question is followed again",
          (await place(page, "pipelineCard" if tag == "desktop" else "loading"))["visible"])
    await wait_done(page)

    # ---- level switching and Stop never scroll -----------------------------
    before = await page.eval("window.scrollY")
    await page.eval(SAMPLE)
    for level in ("intermediate", "advanced", "beginner"):
        await tap(page, f'#view-ask .level-tab[data-level="{level}"]')
        await asyncio.sleep(0.3)
    calls = await page.eval("window.__scrollCalls")
    check(f"{tag}: switching levels does not scroll",
          calls == 0 and abs(await page.eval("window.scrollY") - before) <= 2, calls)

    await type_question(page, questions[3])
    await tap(page, "#generateBtn")
    await asyncio.sleep(1.2)
    held = await page.eval("window.scrollY")
    await page.eval(SAMPLE)
    await tap(page, "#stopBtn")
    await asyncio.sleep(1.0)
    moves, _ = await jumps(page)
    # Stopping before any level finished hides the loading card: the
    # page gets shorter and the browser may clamp the position; it never
    # scrolls further.
    now = await page.eval("window.scrollY")
    clamped = await page.eval("Math.abs(window.scrollY - (document.documentElement.scrollHeight - innerHeight)) <= 2")
    check(f"{tag}: Stop does not scroll (the page only shortens)", now <= held + 2, (held, now, moves, clamped))


async def main():

    server = start_server(os.path.join(tempfile.mkdtemp(), "history.db"),
                          env={"NEXORA_TEST_STAGE_DELAY": "1.0"})
    browser = Browser(port=9691)

    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await asyncio.sleep(1)
        await run(page, "desktop")

        await page.viewport(390, 844)
        await asyncio.sleep(0.6)
        await run(page, "mobile")

        # opening a saved answer from History still shows it from the top of the page
        await page.viewport(1400, 900)
        await nav(page, "history")
        await page.click(".history-question")
        await asyncio.sleep(1.2)
        check("opening a saved answer works as before",
              await page.eval("location.hash.startsWith('#/ask?id=')")
              and await page.eval("document.getElementById('answerBody').textContent.length > 50"))

        check("no JavaScript errors", not page.errors, page.errors[:3])
    finally:
        browser.stop()
        server.terminate()

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} checks passed")


if __name__ == "__main__":
    asyncio.run(main())
