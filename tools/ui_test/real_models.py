"""UI scenarios with the real local models (Ollama + NLI verifier)."""

import asyncio
import json
import os
import sys
import tempfile
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")      # quiz text may hold arrows etc.
sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, api, check, current_id, nav  # noqa: E402


async def wait_ready():
    for _ in range(300):
        with urllib.request.urlopen(BASE + "health") as r:
            health = json.load(r)
        if health["llm"]["warm"] != "loading" and health["verifier"]["warm"] != "loading":
            return health
        await asyncio.sleep(1)
    raise TimeoutError("models did not warm up")


async def start_question(page, question):
    await page.eval(f"document.getElementById('topic').value = {json.dumps(question)}")
    await page.click("#generateBtn")
    await page.wait_for("document.getElementById('generateBtn').disabled")


async def main():

    server = start_server(os.path.join(tempfile.mkdtemp(), "history.db"), real=True)
    browser = Browser()

    try:
        health = await wait_ready()
        print("models:", health["llm"]["model"], health["llm"]["warm"], health["verifier"]["warm"], flush=True)

        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await asyncio.sleep(1)

        # ---- navigate while the answer is being produced ---------------
        await start_question(page, "Compare TCP and UDP.")
        await nav(page, "hallucination")
        check("real: hallucination page shows progress while checking",
              await page.visible("#view-hallucination [data-pending]")
              and await page.text("#view-hallucination [data-context-question]") == "Compare TCP and UDP.")
        check("real: previous cards hidden while waiting",
              not await page.visible("#claimList"))
        await page.screenshot(os.path.join(SHOTS, "20-real-pending.png"))
        await nav(page, "reliability")
        check("real: reliability page shows progress while checking",
              await page.visible("#view-reliability [data-pending]"))
        await nav(page, "ask")
        await page.wait_for("document.getElementById('answerBody').innerText.length > 40", timeout=180)
        check("real: answer streams in on the answer page", True)
        # every level with the real model: 241 s for this question on a 4 GB GPU
        # (measured over HTTP), more with a browser and the server competing for memory
        started = time.time()
        await page.wait_for("!document.getElementById('generateBtn').disabled", timeout=900)
        print(f"   first answer, all levels: {time.time() - started:.0f} s after it began streaming", flush=True)
        first = await current_id(page)
        check("real: answer complete, saved and selected", bool(first) and api("/history")["total"] == 1)
        await page.screenshot(os.path.join(SHOTS, "21-real-ask.png"))

        await nav(page, "hallucination")
        overview = await page.text("#hdOverview h3")
        claims = await page.eval("document.querySelectorAll('#claimList .claim-item').length")
        check("real: verified claims shown", claims > 0 and await page.visible("#claimList"), (overview, claims))
        print("   overview:", overview, "| claims:", claims, flush=True)
        await page.screenshot(os.path.join(SHOTS, "22-real-hallucination.png"))

        await nav(page, "reliability")
        gauge = (await page.text("#gaugeValue")).strip()
        saved = api(f"/history/{first}")
        score = saved["reliability"]["reliability_score"]
        check("real: score on page equals the saved backend score",
              (gauge == f"{score}%" or gauge == str(score)) if score is not None else gauge in ("—", "-"),
              (gauge, score))
        print("   score:", gauge, saved["reliability"]["risk_level"], flush=True)
        await page.screenshot(os.path.join(SHOTS, "23-real-reliability.png"))

        # ---- open an old answer while a new one is generating ----------
        await nav(page, "ask")
        await start_question(page, "Solve 2x + 3 = 11.")
        await asyncio.sleep(2)
        await page.click("#recentToggle")
        await asyncio.sleep(0.2)
        await page.click(f'.recent-item[data-id="{first}"] .recent-open')
        await asyncio.sleep(1)
        check("real: old answer opens during a generation",
              "tcp" in (await page.text("#resultTopic")).lower())
        started = time.time()
        # the toast comes when every level is written: minutes with the real model
        await page.wait_for("!document.getElementById('toast').hidden && "
                            "document.getElementById('toast').innerText.includes('is ready')", timeout=900)
        print(f"   background answer, all levels: {time.time() - started:.0f} s", flush=True)
        check("real: the old answer was not overwritten",
              "tcp" in (await page.text("#resultTopic")).lower() and await current_id(page) == first)
        check("real: background answer saved", api("/history")["total"] == 2)
        await page.click("#toast .toast-action")
        await asyncio.sleep(1)
        check("real: toast opens the new answer", "2x" in (await page.text("#resultTopic")).lower())
        await nav(page, "hallucination")
        check("real: maths checks shown for the new answer", await page.visible("#checksCard"),
              await page.text("#checksList"))
        await page.screenshot(os.path.join(SHOTS, "24-real-maths.png"))

        unexpected = [e for e in page.errors]
        check("real: no JavaScript errors", not unexpected, unexpected[:5])

    finally:
        browser.stop()
        server.terminate()

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} checks passed")


if __name__ == "__main__":
    asyncio.run(main())
