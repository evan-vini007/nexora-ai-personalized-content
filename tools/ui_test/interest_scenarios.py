"""Browser tests for the interest picker.

python tools/ui_test/interest_scenarios.py

Fast mode (rule-based answers). What the page sends to /generate/stream
is recorded, so the test sees exactly which interests reach the backend.
"""

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, api, check, nav  # noqa: E402

TWELVE = ["Education & Learning", "Science & Technology", "Business & Finance", "Health & Wellness",
          "Psychology", "Arts & Creativity", "History & Culture", "Nature & Environment",
          "Sports & Fitness", "Current Affairs", "Travel & Exploration", "Personal Development"]

RECORD = r"""
(() => {
    const realFetch = window.fetch;
    window.__sent = [];
    window.fetch = (url, options) => {
        if (String(url).includes('/generate/stream')) window.__sent.push(JSON.parse((options || {}).body || '{}'));
        return realFetch(url, options);
    };
})();
"""


async def chosen(page):
    return await page.eval("[...document.querySelectorAll('[data-group=\"interest\"].active')].map(b => b.dataset.value)")


async def toggle(page, value):
    await page.click(f'[data-group="interest"][data-value="{value}"]')
    await asyncio.sleep(0.05)


async def ask(page, question):
    await nav(page, "ask")
    await page.eval(f"""(() => {{ const t = document.getElementById('topic');
        t.value = {question!r}; t.dispatchEvent(new Event('input')); }})()""")
    await page.click("#generateBtn")
    await page.wait_for("!document.getElementById('stopBtn').hidden", timeout=10)
    await page.wait_for("document.getElementById('stopBtn').hidden && "
                        "document.querySelectorAll('#view-ask .level-tab.is-ready').length === 3", timeout=120)
    return await page.eval("window.__sent[window.__sent.length - 1]")


async def main():

    server = start_server(os.path.join(tempfile.mkdtemp(), "history.db"))
    browser = Browser(port=9681)

    try:
        page = await browser.page()
        await page.send("Page.addScriptToEvaluateOnNewDocument", source=RECORD)
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await asyncio.sleep(1)
        await nav(page, "ask")

        labels = await page.eval("[...document.querySelectorAll('[data-group=\"interest\"]')].map(b => b.textContent.trim())")
        check("General Knowledge and the 12 interests are offered, in order", labels == ["General Knowledge"] + TWELVE, labels)
        check("the old computing-only options are gone",
              not any(old in labels for old in ("AI", "Cybersecurity", "Java", "ML", "Python", "Web")))
        check("nothing is chosen at first (interests are optional)", await chosen(page) == [])
        check("the summary says no interests are chosen",
              (await page.text("#dnaText")).strip().endswith("No interests chosen"), await page.text("#dnaText"))

        # several at once, and deselecting
        for value in ("Sports & Fitness", "Psychology", "Arts & Creativity"):
            await toggle(page, value)
        check("several interests can be chosen", await chosen(page) == ["Psychology", "Arts & Creativity", "Sports & Fitness"],
              await chosen(page))
        check("chosen interests are marked for screen readers",
              await page.eval("[...document.querySelectorAll('[data-group=\"interest\"]')].filter(b => b.getAttribute('aria-pressed') === 'true').length") == 3)
        await toggle(page, "Psychology")
        check("an interest can be deselected", await chosen(page) == ["Arts & Creativity", "Sports & Fitness"])
        check("the summary lists them", "Interested in Arts & Creativity, Sports & Fitness" in await page.text("#dnaText"))
        await page.eval("document.getElementById('prefsBox').scrollIntoView()")
        await page.screenshot(os.path.join(SHOTS, "interests-01-desktop.png"))

        # General Knowledge excludes the others, both ways
        await toggle(page, "General Knowledge")
        check("General Knowledge clears the particular interests", await chosen(page) == ["General Knowledge"])
        check("the summary says general knowledge", (await page.text("#dnaText")).strip().endswith("General knowledge"))
        await toggle(page, "History & Culture")
        check("a particular interest clears General Knowledge", await chosen(page) == ["History & Culture"])

        # what reaches the backend, with level and style kept
        await page.click('.option[data-group="level"][data-value="intermediate"]')
        await page.click('.option[data-group="style"][data-value="visual"]')
        await toggle(page, "Business & Finance")
        sent = await ask(page, "What is inflation?")
        check("the chosen interests are sent with level and style",
              sent["preferences"] == {"level": "intermediate", "style": "visual",
                                      "interests": ["Business & Finance", "History & Culture"]}, sent)
        saved = api("/history")["items"][0]
        check("they are saved with the answer",
              saved["interests"] == ["Business & Finance", "History & Culture"] and saved["level"] == "intermediate")
        check("the answer shows them", "Business & Finance" in await page.text("#resultInterest"))

        # none chosen: an empty list (a neutral answer)
        for value in await chosen(page):
            await toggle(page, value)
        await page.click('.option[data-group="style"][data-value="practical"]')
        sent = await ask(page, "What is gravity?")
        check("no interest chosen: an empty list is sent", sent["preferences"]["interests"] == [], sent)

        # General Knowledge alone
        await toggle(page, "General Knowledge")
        sent = await ask(page, "What is photosynthesis?")
        check("General Knowledge is sent on its own", sent["preferences"]["interests"] == ["General Knowledge"], sent)

        # Save as default, and old saved defaults
        await toggle(page, "Sports & Fitness")
        await toggle(page, "Psychology")
        await page.click("#saveDefaultsBtn")
        await page.reload()
        await asyncio.sleep(1)
        check("saved default interests come back", await chosen(page) == ["Psychology", "Sports & Fitness"])
        await page.eval("""localStorage.setItem('nexora.defaults', JSON.stringify(
            {level: 'beginner', style: 'story-based', interests: ['AI', 'Java', 'Psychology']}))""")
        await page.reload()
        await asyncio.sleep(1)
        check("old saved interests (AI, Java) are dropped, current ones kept", await chosen(page) == ["Psychology"])
        sent = await ask(page, "What is a habit?")
        check("only offered interests are sent", sent["preferences"]["interests"] == ["Psychology"], sent)
        await page.eval("localStorage.removeItem('nexora.defaults')")

        # layout
        layout = await page.eval("""(() => { const cards = [...document.querySelectorAll('.prefs-box .pref-card')]
            .map(c => c.getBoundingClientRect());
            return { levelStyleSideBySide: Math.abs(cards[0].top - cards[1].top) < 2 && cards[1].left > cards[0].right,
                     interestsFullWidth: Math.abs(cards[2].left - cards[0].left) < 2 && Math.abs(cards[2].right - cards[1].right) < 2
                                         && cards[2].top > cards[0].bottom }; })()""")
        check("desktop: Level and Style side by side, Interests full width below", all(layout.values()), layout)
        for width, name in ((820, "tablet"), (390, "mobile")):
            await page.viewport(width, 900)
            await asyncio.sleep(0.5)
            await nav(page, "ask")
            ok = await page.eval("""document.documentElement.scrollWidth <= window.innerWidth &&
                [...document.querySelectorAll('[data-group="interest"]')].every(b => {
                    const r = b.getBoundingClientRect(), c = b.closest('.pref-card').getBoundingClientRect();
                    return r.left >= c.left && r.right <= c.right + 0.5 && r.height >= 30; })""")
            check(f"{name}: every interest fits inside its card, no sideways scroll", ok)
            await page.eval("document.getElementById('prefsBox').scrollIntoView()")
            await page.screenshot(os.path.join(SHOTS, f"interests-02-{name}.png"))
        await page.viewport(1400, 900)

        check("no JavaScript errors", not page.errors, page.errors[:3])
    finally:
        browser.stop()
        server.terminate()

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} checks passed")


if __name__ == "__main__":
    asyncio.run(main())
