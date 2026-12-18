"""Browser tests for diagrams (Visual explanation style).

python tools/ui_test/diagram_scenarios.py

Fast mode (rule-based answers, verifier off): the diagrams are built by
the deterministic rules from each level's answer. A second server run
uses the test-only switch NEXORA_TEST_DIAGRAM_FAIL (extraction raises).
Model-drafted diagrams are checked separately with a real model.
"""

import asyncio
import copy
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from multilevel_scenarios import COUNT_FETCH, LABEL, LEVELS, generate, switch, viewed  # noqa: E402
from scenarios import RESULTS, api, check, nav  # noqa: E402

PANEL = """(() => { const $ = id => document.getElementById(id);
    return { hidden: $('diagramPanel').hidden,
             svg: !!document.querySelector('#diagramViewport svg'),
             labels: [...document.querySelectorAll('#diagramViewport .dg-label')]
                 .map(t => [...t.querySelectorAll('tspan')].map(s => s.textContent).join(' ')),
             message: $('diagramMessage').hidden ? '' : $('diagramMessage').textContent,
             meta: $('diagramMeta').textContent,
             textItems: document.querySelectorAll('#diagramTextBody li').length,
             answer: $('answerBody').textContent.trim().length }; })()"""

# Boxes overlap when their rectangles intersect (diamonds by their bounds).
OVERLAP = """(() => { const r = [...document.querySelectorAll('#diagramViewport .dg-shape')].map(s => s.getBBox());
    for (let i = 0; i < r.length; i++) for (let j = i + 1; j < r.length; j++) {
        const a = r[i], b = r[j];
        if (a.x < b.x + b.width - 1 && b.x < a.x + a.width - 1 && a.y < b.y + b.height - 1 && b.y < a.y + a.height - 1) return true; }
    return false; })()"""


def labels_of(diagram):
    return [n["label"] for n in diagram["nodes"]]


async def panel(page):
    return await page.eval(PANEL)


async def show_injected(page, diagram, style="visual"):
    """Renders a diagram object directly (malformed-data tests)."""
    await page.eval(f"NexoraDiagram.show({{content: {{style: {json.dumps(style)}}}, "
                    f"diagram: {json.dumps(diagram)}}})")
    await asyncio.sleep(0.2)


async def main():

    db = os.path.join(tempfile.mkdtemp(), "history.db")
    server = start_server(db)
    browser = Browser(port=9611)

    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await asyncio.sleep(0.8)
        await page.eval(COUNT_FETCH)

        # ---- the Visual choice is explained ------------------------------
        await nav(page, "ask")
        await page.click('.option[data-group="style"][data-value="visual"]')
        check("choosing Visual says a diagram comes with each answer",
              not await page.eval("document.getElementById('visualHint').hidden"))
        await page.click('.option[data-group="style"][data-value="practical"]')
        check("the hint goes away for other styles",
              await page.eval("document.getElementById('visualHint').hidden"))

        # ---- 1. sequential process -> flowchart ---------------------------
        iid = await generate(page, "Explain machine learning", "intermediate", "visual")
        saved = api(f"/history/{iid}")
        p = await panel(page)
        expected = saved["variants"]["intermediate"]["diagram"]
        check("sequential process: a flowchart is drawn",
              not p["hidden"] and p["svg"] and expected["kind"] == "flowchart"
              and p["labels"] == labels_of(expected), (p, labels_of(expected)))
        check("sequential process: Start and End, steps in the answer's order",
              p["labels"][0] == "Start" and p["labels"][-1] == "End"
              and p["labels"][1:-1] == [l for l in labels_of(expected) if l not in ("Start", "End")])
        check("flowchart boxes do not overlap", not await page.eval(OVERLAP))
        check("pipeline shows the Diagram step, numbered 8 of 9",
              await page.eval("!document.getElementById('step-diagram').hidden && "
                              "document.querySelector('#step-diagram .step-number').textContent === '8' && "
                              "document.querySelector('#step-reliability .step-number').textContent === '9'"))
        check("a text version lists every box", p["textItems"] == len(expected["nodes"]))
        check("the answer text is shown with the diagram", p["answer"] > 200)
        await page.eval("document.getElementById('diagramPanel').scrollIntoView()")
        await page.screenshot(os.path.join(SHOTS, "dg-01-flowchart.png"))

        # zoom controls
        before = await page.eval("+document.querySelector('#diagramViewport svg').getAttribute('width')")
        await page.click("#diagramZoomIn")
        after = await page.eval("+document.querySelector('#diagramViewport svg').getAttribute('width')")
        await page.click("#diagramFit")
        fitted = await page.eval("+document.querySelector('#diagramViewport svg').getAttribute('width')")
        check("zoom in enlarges, Fit restores", after > before and abs(fitted - before) <= 1, (before, after, fitted))

        # ---- 4/5/6. level switching -----------------------------------------
        calls = await page.eval("window.__generateCalls")
        for level in LEVELS:
            await switch(page, level)
            p = await panel(page)
            check(f"{LABEL[level]}: shows the {LABEL[level]} diagram",
                  await viewed(page) == level and p["labels"] == labels_of(saved["variants"][level]["diagram"]))
        check("switching levels sent no generate request", await page.eval("window.__generateCalls") == calls)
        check("switching levels added no history record", api("/history")["total"] == 1)

        # ---- 3. conceptual question -> concept map ---------------------------
        iid = await generate(page, "What is inheritance in Java?", "beginner", "visual")
        concept = api(f"/history/{iid}")["variants"]["beginner"]["diagram"]
        p = await panel(page)
        check("conceptual question: a concept map is drawn",
              concept["kind"] == "concept" and p["svg"] and p["labels"] == labels_of(concept), (concept["kind"], p))
        check("concept map: the main idea is the dark box",
              await page.eval("!!document.querySelector('#diagramViewport .dg-root')"))
        check("concept map boxes do not overlap", not await page.eval(OVERLAP))
        await page.eval("document.getElementById('diagramPanel').scrollIntoView()")
        await page.screenshot(os.path.join(SHOTS, "dg-02-concept.png"))

        # ---- 9. nothing to draw: the answer's key ideas, never blank --------
        iid = await generate(page, "What is TCP?", "beginner", "visual")
        p = await panel(page)
        tcp = api(f"/history/{iid}")["variants"]["beginner"]["diagram"]
        check("no drawable structure: a key-ideas card is shown, not an empty box",
              not p["hidden"] and p["svg"] and tcp["kind"] == "key_ideas" and not p["message"], (tcp.get("kind"), p))
        check("no drawable structure: the answer is still shown", p["answer"] > 100)

        # ---- 11. other styles unchanged -------------------------------------
        for style in ("story-based", "practical", "simple"):
            await generate(page, "Explain machine learning", "beginner", style)
            p = await panel(page)
            offered = await page.eval("!!document.querySelector('#diagramMessage button')")
            check(f"{style}: no picture drawn, a visual is offered on request, answer shown",
                  not p["svg"] and offered and p["answer"] > 100, p)
        check("pipeline hides the Diagram step for other styles",
              await page.eval("document.getElementById('step-diagram').hidden && "
                              "document.querySelector('#step-reliability .step-number').textContent === '8'"))

        # ---- 7. reopen a saved interaction ---------------------------------
        items = api("/history")["items"]
        visual = next(i for i in items if i["question"] == "Explain machine learning" and i["style"] == "visual")
        stored = api(f"/history/{visual['id']}")
        calls = await page.eval("window.__generateCalls")
        await page.goto(BASE + f"#/ask?id={visual['id']}&level=advanced")
        await asyncio.sleep(1.2)
        p = await panel(page)
        check("reopened interaction: the Advanced diagram is restored",
              await viewed(page) == "advanced" and p["labels"] == labels_of(stored["variants"]["advanced"]["diagram"]))
        await switch(page, "beginner")
        p = await panel(page)
        check("reopened interaction: switching shows the saved Simple diagram",
              p["labels"] == labels_of(stored["variants"]["beginner"]["diagram"]))
        check("reopening and switching sent no generate request", await page.eval("window.__generateCalls") == calls)

        # an interaction saved before diagrams existed (no diagram field)
        old = copy.deepcopy(stored)
        for level in LEVELS:
            old["variants"][level] = {k: v for k, v in stored["variants"][level].items() if k != "diagram"}
        old.pop("diagram", None)
        await page.eval(f"NexoraDiagram.show({json.dumps({**old['variants']['beginner'], 'preferences': old['preferences']})})")
        p = await panel(page)
        check("older interaction without diagrams: explained", "saved before diagrams" in p["message"], p["message"])

        # ---- 8. malformed diagram data ---------------------------------------
        bad_cases = {
            "nodes not a list": {"available": True, "kind": "flowchart", "nodes": "oops", "edges": []},
            "edges to missing nodes": {"available": True, "kind": "flowchart",
                                       "nodes": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}],
                                       "edges": [{"source": "a", "target": "zzz"}]},
            "null entries": {"available": True, "nodes": [None, 5, {"id": "a"}], "edges": [None]},
            "no data": None,
        }
        for name, bad in bad_cases.items():
            await show_injected(page, bad)
            p = await panel(page)
            check(f"malformed data ({name}): message instead of a broken drawing",
                  not p["svg"] and p["message"] and p["answer"] > 100, p)
        await show_injected(page, {"available": True, "kind": "flowchart", "nodes": [
            {"id": "a", "label": "Start", "type": "start"}, {"id": "a", "label": "Duplicate", "type": "process"},
            {"id": "b", "label": "<img src=x onerror=alert(1)>", "type": "weird"},
            {"id": "c", "label": "End", "type": "end"}],
            "edges": [{"source": "a", "target": "b"}, {"source": "b", "target": "c"}, {"source": "c", "target": "c"}]})
        p = await panel(page)
        check("malformed data: duplicates and self-loops dropped, labels drawn as text",
              p["labels"] == ["Start", "<img src=x onerror=alert(1)>", "End"]
              and not await page.eval("!!document.querySelector('#diagramViewport img')"), p["labels"])

        # ---- 2. decision-based process (structure from the model path) ------
        await show_injected(page, {"available": True, "kind": "flowchart", "method": "model", "nodes": [
            {"id": "s", "label": "Start", "type": "start"},
            {"id": "i", "label": "Sorted array and target", "type": "input"},
            {"id": "m", "label": "Calculate the middle index", "type": "process"},
            {"id": "q", "label": "Is the middle element the target?", "type": "decision"},
            {"id": "r", "label": "Return the index", "type": "output"},
            {"id": "h", "label": "Search the half that can contain it", "type": "process"},
            {"id": "e", "label": "End", "type": "end"}],
            "edges": [{"source": "s", "target": "i"}, {"source": "i", "target": "m"},
                      {"source": "m", "target": "q"}, {"source": "q", "target": "r", "label": "Yes"},
                      {"source": "q", "target": "h", "label": "No"}, {"source": "h", "target": "m", "label": "Repeat"},
                      {"source": "r", "target": "e"}]})
        check("decision: drawn as a diamond with Yes / No branches and a loop back",
              await page.eval("document.querySelectorAll('#diagramViewport polygon.dg-decision').length === 1 && "
                              "[...document.querySelectorAll('#diagramViewport .dg-edge-label text')].map(t => t.textContent).sort().join() === 'No,Repeat,Yes' && "
                              "document.querySelectorAll('#diagramViewport .dg-edge-loop').length === 1"))
        check("decision: input/output drawn as parallelograms",
              await page.eval("document.querySelectorAll('#diagramViewport polygon.dg-input, #diagramViewport polygon.dg-output').length === 2"))
        check("decision diagram boxes do not overlap", not await page.eval(OVERLAP))
        check("decision: the legend names the shapes",
              await page.eval("document.getElementById('diagramLegend').textContent.includes('Decision')"))
        await page.eval("document.getElementById('diagramPanel').scrollIntoView()")
        await page.screenshot(os.path.join(SHOTS, "dg-03-decision.png"))

        # ---- 10. rendering failure keeps the answer --------------------------
        await page.eval("window.__realMeasure = CanvasRenderingContext2D.prototype.measureText;"
                        "CanvasRenderingContext2D.prototype.measureText = () => { throw new Error('boom'); };")
        await show_injected(page, stored["variants"]["beginner"]["diagram"])
        p = await panel(page)
        check("rendering failure: message shown, answer kept",
              not p["svg"] and "could not be drawn" in p["message"] and p["answer"] > 100, p)
        await page.eval("CanvasRenderingContext2D.prototype.measureText = window.__realMeasure;")

        # ---- focus mode ---------------------------------------------------------
        await page.goto(BASE + f"#/ask?id={visual['id']}&level=intermediate")
        await asyncio.sleep(1.2)
        # a real click or key press focuses the button first
        await page.eval("document.getElementById('diagramFocus').focus()")
        await page.click("#diagramFocus")
        await asyncio.sleep(0.3)
        check("Focus opens the diagram full screen",
              await page.eval("document.getElementById('diagramPanel').classList.contains('is-focus') && "
                              "document.activeElement.id === 'diagramViewport'"))
        await page.screenshot(os.path.join(SHOTS, "dg-04-focus.png"))
        await page.eval("document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))")
        await asyncio.sleep(0.2)
        check("Escape closes full screen and returns focus",
              await page.eval("!document.getElementById('diagramPanel').classList.contains('is-focus') && "
                              "document.activeElement.id === 'diagramFocus'"))

        # ---- 12. mobile ---------------------------------------------------------
        await page.viewport(390, 844)
        await asyncio.sleep(0.8)
        await page.eval("document.getElementById('diagramPanel').scrollIntoView()")
        await asyncio.sleep(0.3)
        check("mobile: no horizontal page scroll",
              await page.eval("document.documentElement.scrollWidth <= window.innerWidth"))
        check("mobile: diagram fits the panel width",
              await page.eval("document.querySelector('#diagramViewport svg').getBoundingClientRect().width <= "
                              "document.getElementById('diagramViewport').clientWidth + 1"))
        check("mobile: zoom buttons are at least 44 px", await page.eval(
            "[...document.querySelectorAll('.diagram-tool')].every(b => b.getBoundingClientRect().height >= 44)")
            or await page.eval("!matchMedia('(pointer: coarse)').matches"))
        await page.screenshot(os.path.join(SHOTS, "dg-05-mobile.png"))
        await page.viewport(1400, 900)

        # (the rendering failure above was caused on purpose)
        errors = [e for e in page.errors if "boom" not in e]
        check("no JavaScript errors (fast run)", not errors, errors[:3])
    finally:
        browser.stop()
        server.terminate()

    # ---- 9. diagram generation failure on the server -------------------------
    server = start_server(os.path.join(tempfile.mkdtemp(), "history.db"), env={"NEXORA_TEST_DIAGRAM_FAIL": "1"})
    browser = Browser(port=9612)
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await asyncio.sleep(0.8)
        iid = await generate(page, "Explain machine learning", "beginner", "visual")
        saved = api(f"/history/{iid}")
        p = await panel(page)
        check("generation failure: every level still has its answer",
              all(saved["variants"][lv]["status"] == "ready" for lv in LEVELS) and p["answer"] > 100)
        check("generation failure: the answer's key ideas are drawn instead, never a blank box",
              all(saved["variants"][lv]["diagram"]["kind"] == "key_ideas" for lv in LEVELS) and p["svg"], p)
        check("generation failure: the failure is recorded with the visual",
              all(any("Diagram extraction failed" in n for n in saved["variants"][lv]["diagram"]["notes"])
                  for lv in LEVELS))
        check("no JavaScript errors (failure run)", not page.errors, page.errors[:3])
    finally:
        browser.stop()
        server.terminate()

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} checks passed")


if __name__ == "__main__":
    asyncio.run(main())
