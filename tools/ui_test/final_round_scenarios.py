"""The final-round end-to-end scenarios through the real NEXORA interface,
served by the FastAPI server (backend/fastapi_app.py), in headless Chrome.

python tools/ui_test/final_round_scenarios.py

Fast mode (rule-based answers, no model server), throwaway databases.
 1 normal question            7 interests
 2 exaggerated user claim     8 backend unavailable
 3 unsupported topic          9 invalid API request
 4 empty input               10 consecutive and double-clicked requests
 5 learning levels           11 the input warning, apart from the answer
 6 learning styles           12 the reliability score and its risk
"""

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
os.environ["NEXORA_TEST_SERVER"] = "fastapi"
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, check, nav  # noqa: E402

MISLEADING = "Java recursion is 100% guaranteed to be faster than loops and can never cause memory problems."

COUNT_STREAMS = """(() => { if (window.__streams === undefined) { window.__streams = 0;
    const real = window.fetch; window.fetch = (url, ...rest) => {
        if (String(url).includes('/generate/stream')) window.__streams += 1;
        return real(url, ...rest); }; } })()"""


async def ask(page, question, wait=True):
    await page.eval(f"""(() => {{ const t = document.getElementById('topic'); t.value = {json.dumps(question)};
        t.dispatchEvent(new Event('input')); }})()""")
    await page.click("#generateBtn")
    if wait:
        await asyncio.sleep(0.5)
        await page.wait_for("!document.getElementById('generateBtn').disabled", timeout=120)
        await asyncio.sleep(0.6)


async def choose(page, group, value):
    await page.click(f'.option[data-group="{group}"][data-value="{value}"]')
    await asyncio.sleep(0.2)


async def latest(page):
    """The newest saved answer, read through the page's own session."""
    return await page.eval("""fetch('/history?limit=1').then(r => r.json()).then(b => b.items[0]
        ? fetch('/history/' + b.items[0].id).then(r => r.json()) : null)""")


async def run(page, restart):
    await page.goto(BASE + "#/ask")
    await page.wait_for("!!document.getElementById('topic')", timeout=30)
    await page.eval(COUNT_STREAMS)

    # ---- 1 normal question ---------------------------------------------
    await ask(page, "What is inheritance in Java?")
    answer = (await page.text("#answerBody")).lower()
    check("1. a normal question is answered on the page", "inheritance" in answer, answer[:120])
    await nav(page, "hallucination")
    card_hidden = await page.eval("getComputedStyle(document.getElementById('claimAnalysisCard')).display === 'none'")
    check("1. a question raises no input warning", card_hidden)

    # ---- 12 reliability score and risk ----------------------------------
    saved = await latest(page)
    shown = saved["variants"][saved["selected_level"]]
    await nav(page, "reliability")
    gauge = (await page.text("#gaugeValue")).strip()
    risk = (await page.text("#riskLevel")).strip()
    score = shown["reliability"]["reliability_score"]
    check("12. the reliability score on the page is the saved one",
          gauge in (f"{score}%", str(score)) if score is not None else gauge in ("—", "-"), (gauge, score))
    # without a verifier (fast mode) the honest label is "not verified"
    verified = (shown.get("verification") or {}).get("available")
    expected = str(shown["reliability"].get("risk_level")).upper() if verified else "NOT_VERIFIED"
    check("12. the risk level shown matches the analysis", risk.upper().replace(" ", "_") == expected,
          (risk, expected))

    # ---- 2 / 11 an exaggerated claim, its warning apart from the answer --
    await nav(page, "ask")
    await ask(page, MISLEADING)
    answer = (await page.text("#answerBody")).lower()
    check("2. the claim is answered about Java recursion", "recursion" in answer, answer[:120])
    await nav(page, "hallucination")
    card = await page.eval("""(() => { const c = document.getElementById('claimAnalysisCard');
        return {shown: getComputedStyle(c).display !== 'none', text: c.innerText}; })()""")
    check("11. the input warning is shown", card["shown"], card["text"][:200])
    check("11. it names strong certainty and the absolute claim",
          "certainty" in card["text"].lower() and "absolute" in card["text"].lower(), card["text"][:300])
    saved = await latest(page)
    shown = saved["variants"][saved["selected_level"]]
    check("11. the answer's reliability is its own, not the input's",
          saved["reliability_score"] == shown["reliability"]["reliability_score"]
          and saved["input_claim_analysis"]["risk"] != "LOW")
    await page.screenshot(os.path.join(SHOTS, "final-11-input-warning.png"))

    # ---- 3 unsupported topic (no model: the offline notes do not cover it) --
    await nav(page, "ask")
    await ask(page, "Explain the history of medieval tapestry weaving.")
    # without the model: a clear error, or reference quotes labelled as such
    error = await page.eval("document.getElementById('errorBox').classList.contains('show') "
                            "? document.getElementById('errorBox').innerText : ''")
    answer = (await page.text("#answerBody")).lower()
    labelled = "local ai model is unavailable" in answer and "not personalized" in answer
    check("3. an unsupported topic gets a clear message, not a pretend answer",
          (bool(error) and "model" in error.lower()) or labelled, (error or answer)[:200])
    check("3. the page is ready for the next question", not await page.eval("document.getElementById('generateBtn').disabled"))

    # ---- 4 empty input ---------------------------------------------------
    before = await page.eval("window.__streams")
    await ask(page, "   ", wait=False)
    await asyncio.sleep(0.5)
    message = await page.eval("document.getElementById('topicError').classList.contains('show') "
                              "? document.getElementById('topicErrorText').innerText : ''")
    check("4. empty input asks for a question", "enter a question" in message.lower(), message)
    check("4. and sends nothing", await page.eval("window.__streams") == before)

    # ---- 5 levels ----------------------------------------------------------
    await ask(page, "What is polymorphism in Java?")
    saved = await latest(page)
    levels = sorted(saved["variants"])
    check("5. all three levels are written", levels == ["advanced", "beginner", "intermediate"], levels)
    texts = {lv: (v.get("content") or {}).get("content") for lv, v in saved["variants"].items()}
    check("5. the levels differ", len(set(texts.values())) == 3)
    await page.click('[data-level-switch] .level-tab[data-level="advanced"]')
    await asyncio.sleep(0.5)
    check("5. switching level shows that level", (await page.text("#answerBody")).strip()[:60]
          in (texts["advanced"] or "") or await page.eval(
              "document.querySelector('[data-level-switch] .level-tab[data-level=\"advanced\"]').getAttribute('aria-selected') === 'true'"))

    # ---- 6 / 7 style and interests ------------------------------------------
    await choose(page, "style", "story-based")
    await choose(page, "interest", "Sports & Fitness")
    await ask(page, "What is encapsulation in Java?")
    saved = await latest(page)
    check("6. the chosen style is used", saved["preferences"]["style"] == "story-based", saved["preferences"])
    check("7. the chosen interest is used", "Sports & Fitness" in saved["preferences"]["interests"], saved["preferences"])

    # ---- 10 consecutive and double-clicked requests --------------------------
    before = await page.eval("window.__streams")
    await page.eval("""(() => { const t = document.getElementById('topic'); t.value = 'What is a class in Java?';
        t.dispatchEvent(new Event('input')); const b = document.getElementById('generateBtn'); b.click(); b.click(); })()""")
    await asyncio.sleep(0.5)
    await page.wait_for("!document.getElementById('generateBtn').disabled", timeout=120)
    check("10. a double click sends one request", await page.eval("window.__streams") - before == 1,
          await page.eval("window.__streams") - before)
    await ask(page, "What is an interface in Java?")
    titles = await page.eval("fetch('/history?limit=3').then(r => r.json()).then(b => b.items.map(i => i.question))")
    check("10. consecutive questions are each answered and saved",
          titles[:2] == ["What is an interface in Java?", "What is a class in Java?"], titles)

    # ---- 9 invalid API request -------------------------------------------------
    reply = await page.eval("""fetch('/generate', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({topic: ''})}).then(async r => ({status: r.status, body: await r.json()}))""")
    check("9. an invalid API request gets 422 with a message",
          reply["status"] == 422 and reply["body"]["status"] == "error" and reply["body"]["message"], reply)
    docs = await page.eval("fetch('/docs').then(r => r.status)")
    check("9. the API documentation is served", docs == 200)

    # ---- 8 backend unavailable (last: the server is stopped) -----------------
    restart()
    await page.eval("""(() => { const t = document.getElementById('topic'); t.value = 'What is inheritance in Java?';
        t.dispatchEvent(new Event('input')); document.getElementById('generateBtn').click(); })()""")
    await page.wait_for("!document.getElementById('generateBtn').disabled", timeout=60)
    await asyncio.sleep(0.5)
    error = await page.eval("document.getElementById('errorBox').innerText")
    check("8. with the server down, the page says so", bool(error.strip()), error[:200])
    check("8. and is ready to try again", not await page.eval("document.getElementById('generateBtn').disabled"))
    await page.wait_for("document.body.innerText.includes('Server not reachable')", timeout=60)
    check("8. the status shows the server is not reachable", True)
    await page.screenshot(os.path.join(SHOTS, "final-8-server-down.png"))


async def main():
    folder = tempfile.mkdtemp()
    servers = [start_server(os.path.join(folder, "history.db"),
                            env={"NEXORA_COURSES_PATH": os.path.join(folder, "courses.db"),
                                 "NEXORA_SECRET_KEY": "test-key-" + "x" * 40, "NEXORA_TEST_SINGLE_LEARNER": "0"})]

    def stop_server():
        servers[0].terminate()
        servers[0].wait(timeout=20)

    browser = Browser()
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await run(page, stop_server)
        errors = [e for e in page.errors if "Failed to fetch" not in str(e) and "NetworkError" not in str(e)
                  and "generation error" not in str(e) and "ERR_CONNECTION_REFUSED" not in str(e)]
        check("no unexpected JavaScript errors", not errors, errors[:3])
    finally:
        browser.stop()
        if servers[0].poll() is None:
            servers[0].terminate()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
