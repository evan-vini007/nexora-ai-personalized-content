"""End-to-end UI scenarios in headless Chrome against a test server.

Fast mode (default): rule-based answers, no verifier.
python scenarios.py
"""

import asyncio
import json
import os
import sys
import tempfile
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not ok else ""), flush=True)


def api(path, method="GET", body=None):
    request = urllib.request.Request(BASE.rstrip("/") + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request) as response:
        return json.load(response)


async def ask(page, question, use_enter=True):
    await page.eval(f"""(() => {{
        const t = document.getElementById('topic');
        t.value = {json.dumps(question)};
        t.dispatchEvent(new Event('input'));
        t.focus();
    }})()""")
    if use_enter:
        await page.press("Enter", "Enter", 13)
    else:
        await page.click("#generateBtn")
    await page.wait_for("!document.getElementById('generateBtn').disabled && "
                        "/[?]id=[0-9a-f]{32}/.test(location.hash)", timeout=120)
    await asyncio.sleep(0.4)


async def current_id(page):
    return await page.eval("(location.hash.match(/id=([0-9a-f]{32})/)||[])[1] || null")


async def nav(page, view):
    await page.click(f'.sb-item[data-nav="{view}"]')
    await page.wait_for(f"!document.getElementById('view-{view}').hidden")
    await asyncio.sleep(0.3)


async def expand_recent(page):
    if await page.eval("document.getElementById('recentToggle').getAttribute('aria-expanded') !== 'true'"):
        await page.click("#recentToggle")
        await asyncio.sleep(0.2)


async def confirm_dialog(page, accept=True):
    await page.wait_for("document.getElementById('confirmDialog').open")
    await page.click('#confirmDialog button[value="confirm"]' if accept else '#confirmDialog button[value="cancel"]')
    await page.wait_for("!document.getElementById('confirmDialog').open")
    await asyncio.sleep(0.5)


async def main():

    history_db = os.path.join(tempfile.mkdtemp(), "history.db")
    server = start_server(history_db)
    browser = Browser()

    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE)
        await asyncio.sleep(0.8)

        # ---- defaults and empty states ---------------------------------
        check("opens on Home", await page.eval("location.hash") == "#/home"
              and await page.visible("#view-home"))
        await page.eval("location.hash = '#/ask'")
        await asyncio.sleep(0.5)
        check("Question Generation opens from its link", await page.visible("#view-ask"))
        check("Recent questions collapsed by default",
              not await page.visible("#recentBody")
              and await page.eval("document.getElementById('recentToggle').getAttribute('aria-expanded')") == "false")
        await page.click("#recentToggle")
        await asyncio.sleep(0.2)
        check("Recent questions expands on click",
              await page.visible("#recentBody") and await page.visible("#recentEmpty"))
        await page.click("#recentToggle")
        await asyncio.sleep(0.2)
        check("Recent questions collapses again", not await page.visible("#recentBody"))
        await page.click("#sbCollapse")
        await asyncio.sleep(0.3)
        await page.click("#sbCollapse")
        await asyncio.sleep(0.3)
        check("Recent questions state independent of sidebar collapse",
              not await page.visible("#recentBody"))
        await expand_recent(page)

        check("no Settings in the sidebar", not await page.eval("!!document.querySelector('[data-nav=\"settings\"]')")
              and await page.visible('.sb-about'))

        # ---- About: icon only, at the very bottom, with a tooltip -------
        about = await page.eval('''(() => {
            const a = document.querySelector('.sb-about');
            const sb = document.getElementById('sidebar').getBoundingClientRect();
            const r = a.getBoundingClientRect();
            const last = [...document.querySelectorAll('.sb-bottom > *')].pop();
            return {text: a.innerText.trim(), label: a.getAttribute('aria-label'),
                    inNav: !!a.closest('.sb-nav'), isLast: last === a,
                    nearBottom: sb.bottom - r.bottom < 24};
        })()''')
        check("About is an icon without a text label at the bottom",
              about["text"] == "" and about["label"] == "About" and not about["inNav"]
              and about["isLast"] and about["nearBottom"], about)
        box = await page.eval("(() => { const r = document.querySelector('.sb-about').getBoundingClientRect();"
                              " return [r.left + r.width / 2, r.top + r.height / 2]; })()")
        await page.send("Input.dispatchMouseEvent", type="mouseMoved", x=box[0], y=box[1])
        await asyncio.sleep(0.3)
        tip = await page.eval("[getComputedStyle(document.querySelector('.sb-about'), '::after').content,"
                              " getComputedStyle(document.querySelector('.sb-about'), '::after').opacity]")
        check("About tooltip shows on hover", tip[0] == '"About"' and float(tip[1]) > 0.9, tip)
        await page.send("Input.dispatchMouseEvent", type="mouseMoved", x=700, y=450)
        await page.eval("document.querySelector('.sb-about').focus()")
        await asyncio.sleep(0.3)
        check("About tooltip shows on keyboard focus",
              float(await page.eval("getComputedStyle(document.querySelector('.sb-about'), '::after').opacity")) > 0.9)
        await page.screenshot(os.path.join(SHOTS, "13-about-tooltip.png"))
        await page.click(".sb-about")
        await page.wait_for("!document.getElementById('view-about').hidden")
        check("About icon opens the About page",
              (await page.eval("location.hash")) == "#/about"
              and await page.eval("document.querySelector('.sb-about').getAttribute('aria-current')") == "page")
        await page.click("#sbCollapse")
        await asyncio.sleep(0.4)
        check("About icon visible when the sidebar is collapsed", await page.visible(".sb-about"))
        await page.screenshot(os.path.join(SHOTS, "14-about-collapsed.png"))
        await page.click("#sbCollapse")
        await asyncio.sleep(0.3)
        await nav(page, "ask")
        check("promotional badge removed",
              "AI-powered personalized learning" not in (await page.text("#view-ask")))
        check("personalization visible without clicking",
              await page.visible('.option[data-group="level"]') and await page.visible('.option[data-group="interest"]')
              and not await page.eval("!!document.querySelector('#prefsBox summary, details#prefsBox')"))
        gradient = await page.eval("[getComputedStyle(document.getElementById('generateBtn')).backgroundImage,"
                                   " getComputedStyle(document.getElementById('generateBtn')).color,"
                                   " getComputedStyle(document.getElementById('generateBtn')).borderRadius]")
        check("Generate uses the green gradient pill with dark text",
              "linear-gradient" in gradient[0] and "67, 189, 117" in gradient[0] and "35, 139, 80" in gradient[0]
              and gradient[1] == "rgb(17, 17, 17)" and float(gradient[2].replace("px", "")) > 100, gradient)
        sizes = await page.eval("[parseFloat(getComputedStyle(document.querySelector('.sb-item[data-nav]')).fontSize),"
                                " parseFloat(getComputedStyle(document.getElementById('topic')).fontSize)]")
        check("sidebar text smaller than the question input", sizes[0] < sizes[1], sizes)

        await nav(page, "hallucination")
        check("hallucination empty state without a selection",
              await page.visible("#view-hallucination [data-empty]")
              and not await page.visible("#view-hallucination [data-content]"))
        await page.screenshot(os.path.join(SHOTS, "02-hallucination-empty.png"))

        await nav(page, "reliability")
        check("reliability empty state without a selection",
              await page.visible("#view-reliability [data-empty]"))

        await nav(page, "history")
        check("history empty state", await page.visible("#historyEmpty")
              and "No saved questions" in await page.text("#historyEmptyTitle"))
        check("active nav item follows the page",
              await page.eval("document.querySelector('.sb-item[aria-current=page]').dataset.nav") == "history")

        # ---- generate (Enter key) --------------------------------------
        await nav(page, "ask")
        await ask(page, "What is inheritance in Java?", use_enter=True)
        first = await current_id(page)
        check("Enter generates an answer and selects it", bool(first))
        check("answer shown on Question Generation",
              len(await page.text("#answerBody")) > 100 and await page.visible("#results"))
        check("answer page has no large analysis sections",
              not await page.eval("!!document.querySelector('#view-ask #dashboard, #view-ask .claims-card')"))
        check("analysis summary links shown", await page.visible("#askSummary")
              and "could not be checked" in (await page.text("#askSummaryBody")).lower())
        saved = api("/history")
        check("interaction saved exactly once", saved["total"] == 1 and saved["items"][0]["id"] == first,
              saved["total"])
        check("recent list updated immediately",
              await page.eval("document.querySelectorAll('#recentList .recent-item').length") == 1)
        check("recent item marked active",
              await page.eval(f"document.querySelector('.recent-item[data-id=\"{first}\"]').classList.contains('active')"))
        check("saved date shown with the answer", await page.visible("#resultDate"))
        await page.screenshot(os.path.join(SHOTS, "03-ask-result.png"))

        # ---- hallucination page shows the same interaction -------------
        await nav(page, "hallucination")
        check("hallucination page keeps the selection", await current_id(page) == first)
        check("hallucination context = selected question",
              await page.text("#view-hallucination [data-context-question]") == "What is inheritance in Java?")
        overview = await page.text("#hdOverview")
        title = (await page.text("#hdOverview h3")).lower()
        check("analysis error reported honestly (verifier off)",
              "could not be checked" in title and "no contradictions" not in overview.lower(), overview[:200])
        check("claims listed individually",
              await page.eval("document.querySelectorAll('#claimList .claim-item').length") > 0)
        check("checked answer available on the page",
              len(await page.eval("document.getElementById('hdAnswer').textContent")) > 100)
        await page.screenshot(os.path.join(SHOTS, "04-hallucination.png"), full=True)

        # ---- reliability page -------------------------------------------
        await nav(page, "reliability")
        check("reliability page keeps the selection", await current_id(page) == first)
        check("no invented score when nothing was verified",
              (await page.text("#gaugeValue")).strip() in ("—", "-") and
              "NOT VERIFIED" in (await page.text("#gaugeRisk")).upper(),
              await page.text("#gaugeValue"))
        check("topbar shows the selected question",
              await page.visible("#selectionChip") and "inheritance" in await page.text("#selectionText"))
        await page.screenshot(os.path.join(SHOTS, "05-reliability.png"), full=True)

        # ---- second question (button) ----------------------------------
        await nav(page, "ask")
        await ask(page, "What is polymorphism in Java?", use_enter=False)
        second = await current_id(page)
        check("Generate button works", bool(second) and second != first)
        order = await page.eval("[...document.querySelectorAll('#recentList .recent-item')].map(e => e.dataset.id)")
        check("recent questions newest first", order == [second, first], order)

        # ---- open an old interaction from the sidebar ------------------
        await nav(page, "reliability")
        await expand_recent(page)
        await page.click(f'.recent-item[data-id="{first}"] .recent-open')
        await page.wait_for(f"location.hash.includes('{first}')")
        await asyncio.sleep(0.4)
        check("sidebar opens old interaction on the current page",
              (await page.eval("location.hash")).startswith("#/reliability")
              and await page.text("#view-reliability [data-context-question]") == "What is inheritance in Java?")
        await nav(page, "ask")
        check("all pages switch to the opened interaction",
              "inheritance" in (await page.text("#resultTopic")).lower())
        before = api("/history")["total"]
        await nav(page, "hallucination")
        await nav(page, "reliability")
        await nav(page, "ask")
        check("navigating does not regenerate or add entries", api("/history")["total"] == before == 2)

        # ---- open from the History page ---------------------------------
        await nav(page, "history")
        await page.wait_for("document.querySelectorAll('#historyList .history-item').length === 2")
        check("history page lists both, newest first",
              await page.eval("[...document.querySelectorAll('#historyList .history-item')].map(e => e.dataset.id)") == [second, first])
        await page.screenshot(os.path.join(SHOTS, "06-history.png"))
        await page.click(f'.history-item[data-id="{second}"] [data-view="hallucination"]')
        await page.wait_for("!document.getElementById('view-hallucination').hidden")
        await asyncio.sleep(0.4)
        check("History opens an interaction on the chosen page",
              await page.text("#view-hallucination [data-context-question]") == "What is polymorphism in Java?"
              and await current_id(page) == second)

        # ---- refresh keeps history and selection ------------------------
        await page.reload()
        await page.wait_for("document.querySelectorAll('#recentList .recent-item').length === 2")
        await asyncio.sleep(0.6)
        check("refresh keeps history", True)
        check("refresh restores the selected interaction and page",
              (await page.eval("location.hash")).startswith("#/hallucination")
              and await page.text("#view-hallucination [data-context-question]") == "What is polymorphism in Java?")

        # ---- search ----------------------------------------------------
        await nav(page, "history")

        async def search(q):
            await page.eval(f"""(() => {{ const s = document.getElementById('historySearch');
                s.value = {json.dumps(q)}; s.dispatchEvent(new Event('input')); }})()""")
            await asyncio.sleep(0.8)
            return await page.eval("[...document.querySelectorAll('#historyList .history-question')].map(e => e.innerText)")

        check("search finds a question", await search("polymorph") == ["What is polymorphism in Java?"])
        check("search matches words in any order", len(await search("java what")) == 2)
        none = await search("photosynthesis")
        check("search without matches shows its own empty state",
              none == [] and "No matching" in await page.text("#historyEmptyTitle"))
        await search("")

        # ---- delete: cancel, then confirm ------------------------------
        await page.click(f'.history-item[data-id="{second}"] [data-delete]')
        await confirm_dialog(page, accept=False)
        check("cancelling deletion keeps the entry", api("/history")["total"] == 2)

        await page.click(f'.history-item[data-id="{second}"] [data-delete]')
        await confirm_dialog(page, accept=True)
        await page.wait_for("document.querySelectorAll('#historyList .history-item').length === 1")
        check("delete one entry", api("/history")["total"] == 1
              and await page.eval("document.querySelectorAll('#recentList .recent-item').length") == 1)

        # deleting the selected interaction clears the analysis pages
        await expand_recent(page)
        await page.click(f'.recent-item[data-id="{first}"] .recent-open')
        await asyncio.sleep(0.6)
        await page.click(f'.recent-item[data-id="{first}"] .recent-delete')
        await confirm_dialog(page, accept=True)
        await nav(page, "reliability")
        check("deleting the selected interaction clears its pages",
              await page.visible("#view-reliability [data-empty]") and api("/history")["total"] == 0)

        # ---- clear all --------------------------------------------------
        await nav(page, "ask")
        await ask(page, "What is inheritance in Java?")
        await ask(page, "What is polymorphism in Java?")
        await nav(page, "history")
        await page.click("#clearHistoryBtn")
        await confirm_dialog(page, accept=False)
        check("clear history needs confirmation", api("/history")["total"] == 2)
        await page.click("#clearHistoryBtn")
        await confirm_dialog(page, accept=True)
        await page.wait_for("!document.getElementById('historyEmpty').hidden")
        check("clear history after confirmation", api("/history")["total"] == 0
              and await page.eval("document.querySelectorAll('#recentList .recent-item').length") == 0)

        # ---- adapt saves a separate entry --------------------------------
        await nav(page, "ask")
        await ask(page, "What is inheritance in Java?")
        adapt_from = await current_id(page)
        await page.click('.option[data-group="level"][data-value="advanced"]')
        await page.click("#adaptBtn")
        await page.wait_for(f"!document.getElementById('adaptBtn').disabled && "
                            f"/id=[0-9a-f]{{32}}/.test(location.hash) && !location.hash.includes('{adapt_from}')",
                            timeout=120)
        items = api("/history")["items"]
        check("Adapt saves a new entry with the new level",
              len(items) == 2 and items[0]["level"] == "advanced", [i["level"] for i in items])

        # ---- collapsed sidebar ------------------------------------------
        await page.click("#sbCollapse")
        await asyncio.sleep(0.4)
        width = await page.eval("document.getElementById('sidebar').getBoundingClientRect().width")
        check("sidebar collapses to icons", width < 90 and not await page.visible("#recentList"), width)
        check("collapsed sidebar does not overlap content",
              await page.eval("document.getElementById('sidebar').getBoundingClientRect().right <= "
                              "document.querySelector('.app-main').getBoundingClientRect().left + 1"))
        await page.screenshot(os.path.join(SHOTS, "07-collapsed.png"))
        await page.reload()
        await asyncio.sleep(0.8)
        check("collapsed state remembered after refresh",
              await page.eval("document.getElementById('appShell').classList.contains('sb-collapsed')"))
        await page.click("#sbCollapse")
        await asyncio.sleep(0.4)
        check("sidebar expands again",
              await page.eval("document.getElementById('sidebar').getBoundingClientRect().width") > 250)

        # ---- default personalization (on the question page) --------------
        await nav(page, "ask")
        await page.click('.option[data-group="level"][data-value="intermediate"]')
        await page.click('.option[data-group="style"][data-value="practical"]')
        await page.click('.option[data-group="interest"][data-value="Nature & Environment"]')
        await page.click("#saveDefaultsBtn")
        await asyncio.sleep(0.3)
        check("Save as default confirms", "Saved" in await page.text("#defaultsStatus"))
        await page.reload()
        await asyncio.sleep(0.8)
        dna = await page.text("#dnaText")
        check("saved defaults applied after reopening",
              "Intermediate" in dna and "Practical" in dna and "Nature & Environment" in dna, dna)

        # ---- About with the installation panel ----------------------------
        await nav(page, "about")
        await page.wait_for("!document.querySelector('#systemInfo').innerText.includes('Loading')")
        about = await page.text("#view-about")
        check("About shows the installation panel",
              all(k in about for k in ("This installation", "Answer model", "Claim verifier",
                                        "Knowledge base", "Code execution", "Saved history")), about[:300])
        check("About explanatory sections removed",
              "How an answer is produced" not in about and "What the results mean" not in about)
        await page.screenshot(os.path.join(SHOTS, "08-about.png"))
        await page.goto(BASE + "#/settings")
        await page.reload()
        await asyncio.sleep(0.8)
        check("old Settings links open About",
              await page.eval("location.hash") == "#/about" and await page.visible("#view-about"))

        # ---- error handling -------------------------------------------------
        await page.eval("""(() => {
            window.__realFetch = window.fetch;
            window.fetch = (url, opts) => String(url).includes('/generate/stream')
                ? Promise.resolve(new Response(JSON.stringify({status: 'error', message: 'Simulated server failure'}),
                                               {status: 500, headers: {'Content-Type': 'application/json'}}))
                : window.__realFetch(url, opts);
        })()""")
        total_before = api("/history")["total"]
        await page.eval("document.getElementById('topic').value = 'This request will fail'")
        await page.click("#generateBtn")
        await page.wait_for("document.getElementById('errorBox').classList.contains('show')")
        check("generation error shown to the user",
              "Simulated server failure" in await page.text("#errorBox"))
        check("failed generation not saved", api("/history")["total"] == total_before)
        await page.eval("window.fetch = window.__realFetch")

        await page.goto(BASE + "#/reliability?id=" + "0" * 32)
        await asyncio.sleep(1)
        check("unknown interaction id reported",
              "no longer in your history" in (await page.text("#toast")))

        await page.eval("""(() => {
            window.__realFetch = window.fetch;
            window.fetch = (url, opts) => String(url).startsWith('/history')
                ? Promise.reject(new TypeError('Failed to fetch'))
                : window.__realFetch(url, opts);
        })()""")
        await page.eval("NexoraApp.refreshRecent()")
        await asyncio.sleep(0.4)
        await expand_recent(page)
        check("history API failure shown in the sidebar",
              "History unavailable" in await page.text("#recentEmpty"))
        await page.eval("window.fetch = window.__realFetch; NexoraApp.refreshRecent()")

        # ---- tablet & mobile ----------------------------------------------
        for width, height, name in ((820, 1180, "tablet"), (390, 844, "mobile")):
            await page.viewport(width, height, mobile=(width < 500))
            await page.goto(BASE + "#/ask")
            await asyncio.sleep(0.8)
            check(f"{name}: sidebar hidden behind menu button",
                  not await page.visible("#sidebar") and await page.visible("#menuBtn"))
            check(f"{name}: no horizontal scroll",
                  await page.eval("document.documentElement.scrollWidth <= window.innerWidth + 1"),
                  await page.eval("[document.documentElement.scrollWidth, window.innerWidth]"))
            check(f"{name}: page not wider than the screen (no mobile zoom-out)",
                  await page.eval(f"window.innerWidth === {width} && document.documentElement.scrollWidth <= {width}"),
                  await page.eval("[window.innerWidth, document.documentElement.scrollWidth]"))
            await page.screenshot(os.path.join(SHOTS, f"09-{name}-ask.png"))
            await page.click("#menuBtn")
            await asyncio.sleep(0.5)
            check(f"{name}: menu opens the drawer",
                  await page.visible("#sidebar") and await page.visible("#sidebarBackdrop"))
            await page.screenshot(os.path.join(SHOTS, f"10-{name}-drawer.png"))
            await page.click('.sb-item[data-nav="history"]')
            await asyncio.sleep(0.6)
            check(f"{name}: choosing a page closes the drawer",
                  not await page.visible("#sidebarBackdrop") and await page.visible("#view-history"))
            await page.click("#menuBtn")
            await asyncio.sleep(0.4)
            await page.press("Escape", "Escape", 27)
            await asyncio.sleep(0.4)
            check(f"{name}: Escape closes the drawer", not await page.visible("#sidebarBackdrop"))
            await page.click("#menuBtn")
            await asyncio.sleep(0.4)
            check(f"{name}: About icon visible in the drawer", await page.visible(".sb-about"))
            await page.click(".sb-about")
            await asyncio.sleep(0.6)
            check(f"{name}: About icon opens About and closes the drawer",
                  await page.visible("#view-about") and not await page.visible("#sidebarBackdrop"))
            await page.click("#menuBtn")
            await asyncio.sleep(0.4)
            await page.click('.sb-item[data-nav="history"]')
            await asyncio.sleep(0.6)
            await page.screenshot(os.path.join(SHOTS, f"11-{name}-history.png"))
            await page.click('.history-item [data-view="hallucination"]')
            await asyncio.sleep(0.8)
            check(f"{name}: no horizontal scroll on hallucination page",
                  await page.eval("document.documentElement.scrollWidth <= window.innerWidth + 1"))
            await page.screenshot(os.path.join(SHOTS, f"12-{name}-hallucination.png"))

        unexpected = [e for e in page.errors if "Simulated server failure" not in e]
        check("no unexpected JavaScript errors", not unexpected, unexpected[:5])

    finally:
        browser.stop()
        server.terminate()

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} checks passed")


if __name__ == "__main__":
    asyncio.run(main())
