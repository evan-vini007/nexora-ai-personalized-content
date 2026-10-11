"""Browser tests for the self-sizing question box.

python tools/ui_test/autosize_scenarios.py

Text is typed and pasted through Chrome's input pipeline
(Input.insertText / key events), so the page sees the same events as
with a real keyboard.
"""

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from multilevel_scenarios import COUNT_FETCH  # noqa: E402
from scenarios import RESULTS, check, nav  # noqa: E402

BOX = """(() => { const b = document.getElementById('topic'), r = b.getBoundingClientRect();
    return { h: Math.round(r.height), bottom: Math.round(r.bottom), width: Math.round(r.width),
             scroll: b.scrollHeight, client: b.clientHeight,
             overflow: getComputedStyle(b).overflowY, resize: getComputedStyle(b).resize,
             max: parseFloat(getComputedStyle(b).maxHeight), value: b.value }; })()"""

LONG = ("How does the Java Virtual Machine load, verify and execute bytecode, and how does the "
        "just-in-time compiler decide which methods to compile into native machine code at run time?")
PARAGRAPH = "\n".join(
    f"Line {i}: explain how garbage collection, class loading and the JIT compiler work together." for i in range(1, 16))


async def box(page):
    return await page.eval(BOX)


async def clear(page):
    await page.eval("(() => { const t = document.getElementById('topic'); t.focus(); t.select(); })()")
    await page.eval("document.execCommand('delete')")      # a real deletion: fires "input"
    await asyncio.sleep(0.1)


async def type_text(page, text):
    await page.eval("document.getElementById('topic').focus()")
    await page.send("Input.insertText", text=text)
    await asyncio.sleep(0.15)


async def checks(page, tag):

    await nav(page, "ask")
    await clear(page)
    empty = await box(page)
    # one line (58 px), or two where the placeholder wraps (phones)
    check(f"{tag}: empty box is compact and shows its placeholder",
          empty["h"] in (58, 82) and empty["scroll"] <= empty["client"] + 1, empty)
    check(f"{tag}: no resize handle", empty["resize"] == "none", empty["resize"])

    # 1. short question
    await type_text(page, "What is TCP?")
    short = await box(page)
    check(f"{tag}: typing a short question does not change the height", short["h"] == empty["h"], short)

    # 2. long question wraps -> grows
    await clear(page)
    await type_text(page, LONG)
    grown = await box(page)
    check(f"{tag}: long question grows to fit its lines",
          grown["h"] > 58 and grown["scroll"] <= grown["client"] + 1 and grown["overflow"] == "hidden", grown)

    # 4. deleting shrinks
    await page.eval("(() => { const t = document.getElementById('topic'); t.focus();"
                    " t.setSelectionRange(20, t.value.length); })()")
    await page.eval("document.execCommand('delete')")
    await asyncio.sleep(0.15)
    shrunk = await box(page)
    check(f"{tag}: deleting text shrinks the box", shrunk["h"] < grown["h"] and shrunk["h"] == empty["h"],
          (grown["h"], shrunk["h"]))

    # 3 / 5. pasting a long paragraph -> stops at max height, scrolls inside
    await clear(page)
    await type_text(page, PARAGRAPH)
    full = await box(page)
    check(f"{tag}: pasted paragraph stops at the maximum height",
          abs(full["h"] - full["max"]) <= 1 and full["overflow"] == "auto", full)
    await page.eval("document.getElementById('topic').scrollTop = 99999")
    scrolled = await page.eval("document.getElementById('topic').scrollTop")
    check(f"{tag}: beyond the maximum the text scrolls inside", full["scroll"] > full["client"] and scrolled > 0,
          (full["scroll"], full["client"], scrolled))
    check(f"{tag}: no sideways page scroll", await page.eval("document.documentElement.scrollWidth <= window.innerWidth"))

    # 6. dragging the corner does nothing
    rect = await page.eval("(() => { const r = document.getElementById('topic').getBoundingClientRect();"
                           " return [r.right - 3, r.bottom - 3]; })()")
    before = (await box(page))["h"]
    for kind, (x, y) in (("mousePressed", rect), ("mouseMoved", (rect[0], rect[1] + 150)),
                         ("mouseReleased", (rect[0], rect[1] + 150))):
        await page.send("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)
    await asyncio.sleep(0.2)
    check(f"{tag}: dragging the corner does not resize", (await box(page))["h"] == before)

    # 7. Shift+Enter: a new line, the box grows; Enter: submits
    await clear(page)
    await type_text(page, "First line")
    await page.press("Enter", keycode=13, shift=True)
    await type_text(page, "Second line")
    two = await box(page)
    check(f"{tag}: Shift+Enter adds a line and the box grows",
          two["value"] == "First line\nSecond line" and two["h"] > 58, two)


async def main():

    server = start_server(os.path.join(tempfile.mkdtemp(), "history.db"))
    browser = Browser(port=9651)

    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await asyncio.sleep(0.8)
        await page.eval(COUNT_FETCH)

        await checks(page, "desktop")

        # buttons stay aligned with the growing box
        await clear(page)
        await type_text(page, LONG + " " + LONG)
        aligned = await page.eval("""(() => { const t = document.getElementById('topic').getBoundingClientRect(),
            g = document.getElementById('generateBtn').getBoundingClientRect();
            return {box: Math.round(t.bottom), button: Math.round(g.bottom), height: Math.round(g.height)}; })()""")
        check("desktop: Generate keeps its size, level with the box's last line",
              aligned["box"] == aligned["button"] and aligned["height"] == 58, aligned)
        await page.eval("document.querySelector('.question-card').scrollIntoView()")
        await page.screenshot(os.path.join(SHOTS, "autosize-01-desktop.png"))

        # quick prompt chip sets the text: the box fits it
        await clear(page)
        await page.click(".quick-btn")
        chip = await box(page)
        check("a quick prompt fits the box", chip["h"] == 58 and chip["value"], chip)

        # 7 / 8. Enter submits; generation and the queue still work
        await clear(page)
        await type_text(page, "Explain recursion in Java")
        calls = await page.eval("window.__generateCalls")
        await page.press("Enter", keycode=13)
        await page.wait_for("!document.getElementById('stopBtn').hidden", timeout=10)
        check("Enter submits the question", await page.eval("window.__generateCalls") == calls + 1)
        check("Enter does not leave a line break", await page.eval("document.getElementById('topic').value") ==
              "Explain recursion in Java")
        await page.wait_for("document.getElementById('stopBtn').hidden && "
                            "document.querySelectorAll('#view-ask .level-tab.is-ready').length === 3", timeout=120)
        check("all three levels are generated", True)

        # reopening a long question, then New Question, resize the box
        await clear(page)
        await type_text(page, LONG)
        await page.press("Enter", keycode=13)
        await page.wait_for("document.getElementById('stopBtn').hidden && "
                            "document.querySelectorAll('#view-ask .level-tab.is-ready').length === 3", timeout=120)
        await page.click(".sb-new")
        await asyncio.sleep(0.4)
        check("New Question empties and shrinks the box", (await box(page))["h"] == 58)
        await nav(page, "history")
        await page.click(".history-item [data-open]" if await page.eval("!!document.querySelector('.history-item [data-open]')")
                         else ".history-item")
        await asyncio.sleep(1)
        reopened = await box(page)
        check("reopening a long question fits the box to it", reopened["value"] == LONG and reopened["h"] > 58, reopened)

        # 9. mobile
        await page.viewport(390, 844)
        await asyncio.sleep(0.5)
        await checks(page, "mobile")
        layout = await page.eval("""(() => { const t = document.getElementById('topic').getBoundingClientRect(),
            g = document.getElementById('generateBtn').getBoundingClientRect();
            return {below: g.top >= t.bottom, right: Math.abs(g.right - t.right) <= 1}; })()""")
        check("mobile: Generate stays below the box, aligned to its right edge",
              layout == {"below": True, "right": True}, layout)
        await page.eval("document.querySelector('.question-card').scrollIntoView()")
        await page.screenshot(os.path.join(SHOTS, "autosize-02-mobile.png"))

        check("no JavaScript errors", not page.errors, page.errors[:3])
    finally:
        browser.stop()
        server.terminate()

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} checks passed")


if __name__ == "__main__":
    asyncio.run(main())
