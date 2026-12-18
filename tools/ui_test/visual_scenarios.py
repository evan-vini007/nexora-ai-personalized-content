"""Browser tests for visual explanations (Phase 6).

python tools/ui_test/visual_scenarios.py

1. Gallery: every format visuals.py can produce (visual_gallery.json holds
   real-model results from tools/check_visuals.py, plus memory, cycle and
   key-ideas samples) is drawn on the answer page and at phone width. Text
   must stay inside the picture, labels must not overlap, and a text
   version must list it. A screenshot of each is saved for reading.
2. On demand: an answer in another style offers "Show a visual
   explanation"; the picture is made from the saved answer, saved with it
   and shown again on reopening without the button.

Fast mode (no models): the on-demand visual is built by the rules.
"""

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from multilevel_scenarios import COUNT_FETCH, generate  # noqa: E402
from scenarios import RESULTS, api, check, nav  # noqa: E402

GALLERY = json.load(open(os.path.join(os.path.dirname(__file__), "visual_gallery.json"), encoding="utf-8"))

# Text outside the picture, and pairs of labels that overlap.
LAYOUT = """((sel) => { const svg = document.querySelector(sel); if (!svg) return null;
    const vb = svg.viewBox.baseVal, w = vb && vb.width ? vb.width : +svg.getAttribute('width'),
          h = vb && vb.height ? vb.height : +svg.getAttribute('height');
    const texts = [...svg.querySelectorAll('text')].filter(t => t.textContent.trim());
    const boxes = texts.map(t => ({ t: t.textContent.trim(), b: t.getBBox() }));
    const outside = boxes.filter(({ b }) => b.x < -1 || b.y < -1 || b.x + b.width > w + 1 || b.y + b.height > h + 1)
        .map(x => x.t);
    const overlaps = [];
    for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
        const a = boxes[i].b, b = boxes[j].b;
        if (a.x < b.x + b.width - 2 && b.x < a.x + a.width - 2 && a.y < b.y + b.height - 2 && b.y < a.y + a.height - 2)
            overlaps.push([boxes[i].t, boxes[j].t]); }
    return { texts: texts.length, outside, overlaps, width: w, height: h }; })"""


async def gallery(page):
    await nav(page, "ask")
    await page.eval("document.getElementById('results').classList.add('show')")
    for index, row in enumerate(GALLERY):
        diagram = row["diagram"]
        kind = diagram["kind"]
        await page.eval(f"NexoraDiagram.show({{content: {{style: 'visual'}}, diagram: {json.dumps(diagram)}}})")
        await asyncio.sleep(0.3)
        state = await page.eval(f"({LAYOUT})('#diagramViewport svg')")
        meta = await page.eval("document.getElementById('diagramMeta').textContent")
        items = await page.eval("document.querySelectorAll('#diagramTextBody li, #diagramTextBody tr').length")
        shown = await page.eval("(() => { const r = document.querySelector('#diagramViewport svg')"
                                ".getBoundingClientRect(); return r.width > 100 && r.height > 50; })()")
        check(f"gallery {kind}: drawn on screen with its labels", shown and state["texts"] >= 3, state)
        check(f"gallery {kind}: no text outside the picture", state and not state["outside"], state and state["outside"])
        check(f"gallery {kind}: no labels overlap", state and not state["overlaps"], state and state["overlaps"])
        check(f"gallery {kind}: a text version and a caption", items >= 2 and len(meta) > 5, (items, meta))
        await page.eval("document.getElementById('diagramPanel').scrollIntoView()")
        await page.screenshot(os.path.join(SHOTS, f"vz-{index + 1:02d}-{kind}.png"))

    # the lesson page's static drawing at phone width
    await page.viewport(390, 844, mobile=True)
    await page.eval("""(() => { let box = document.getElementById('vzPhone');
        if (!box) { box = document.createElement('div'); box.id = 'vzPhone';
                    document.getElementById('view-ask').prepend(box); } })()""")
    for index, row in enumerate(GALLERY):
        kind = row["diagram"]["kind"]
        drawn = await page.eval(f"NexoraDiagram.drawInto(document.getElementById('vzPhone'), {json.dumps(row['diagram'])})")
        await asyncio.sleep(0.2)
        wide = await page.eval("document.documentElement.scrollWidth - innerWidth")
        fits = await page.eval("(() => { const f = document.querySelector('#vzPhone .vz-frame'), "
                               "s = f && f.querySelector('svg'); return !!s && f.getBoundingClientRect().width <= innerWidth "
                               "&& s.getBoundingClientRect().width >= 590; })()")
        check(f"phone {kind}: readable size, scrolls in its own box, page does not scroll sideways",
              drawn and fits and wide <= 0, (drawn, fits, wide))
        inside = await page.eval(f"({LAYOUT})('#vzPhone svg')")
        check(f"phone {kind}: no text outside the picture", inside and not inside["outside"], inside and inside["outside"])
        if kind in ("hierarchy", "comparison", "timeline", "journey"):
            await page.eval("document.getElementById('vzPhone').scrollIntoView()")
            await page.screenshot(os.path.join(SHOTS, f"vz-phone-{kind}.png"))
    await page.eval("document.getElementById('vzPhone').remove()")
    await page.viewport(1400, 900)


async def on_demand(page):
    iid = await generate(page, "Explain machine learning", "beginner", "practical")
    offered = await page.eval("(() => { const b = document.querySelector('#diagramMessage button'); "
                              "return !document.getElementById('diagramPanel').hidden && !!b && "
                              "b.textContent.includes('Show a visual explanation'); })()")
    check("on demand: a practical answer offers a visual explanation", offered)
    calls = await page.eval("window.__generateCalls")
    await page.click("#diagramMessage button")
    await page.wait_for("!!document.querySelector('#diagramViewport svg') || "
                        "document.getElementById('diagramMessage').classList.contains('error')", timeout=60)
    check("on demand: the picture is drawn", await page.eval("!!document.querySelector('#diagramViewport svg')"))
    check("on demand: no new answer was generated", await page.eval("window.__generateCalls") == calls)
    stored = api(f"/history/{iid}")
    diagram = stored["variants"]["beginner"].get("diagram") or {}
    check("on demand: the visual is saved with the answer", diagram.get("available") is True, diagram.get("kind"))
    check("on demand: still one history record", api("/history")["total"] == 1)
    await page.eval("document.getElementById('diagramPanel').scrollIntoView()")
    await page.screenshot(os.path.join(SHOTS, "vz-on-demand.png"))

    # reopening shows the saved picture, no button
    await nav(page, "history")
    await page.goto(BASE + f"#/ask?id={iid}")
    await page.wait_for("!!document.querySelector('#diagramViewport svg') || "
                        "!!document.querySelector('#diagramMessage button')", timeout=20)
    check("reopen: the saved visual is shown without asking again",
          await page.eval("!!document.querySelector('#diagramViewport svg') && "
                          "!document.querySelector('#diagramMessage button')"))


async def main():
    db = os.path.join(tempfile.mkdtemp(), "history.db")
    server = start_server(db)
    browser = Browser()
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await asyncio.sleep(0.8)
        await page.eval(COUNT_FETCH)
        errors = len(page.errors)
        await gallery(page)
        await on_demand(page)
        new = page.errors[errors:]
        check("no JavaScript errors", not new, new)
    finally:
        browser.stop()
        server.terminate()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
