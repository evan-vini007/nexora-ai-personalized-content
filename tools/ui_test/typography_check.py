"""Typography check: Inter is loaded and used by every visible text element
(JetBrains Mono for code), on every main page, at desktop and phone width.

python tools/ui_test/typography_check.py

Fast mode, throwaway databases. Screenshots: tools/ui_test/shots/type-*.png
"""

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, check  # noqa: E402

PAGES = ["#/home", "#/courses", "#/ask", "#/hallucination", "#/reliability", "#/path", "#/learning",
         "#/history", "#/my-learning", "#/achievements", "#/profile", "#/about"]

# every visible element with its own text: its first font must be Inter (code: JetBrains Mono)
WRONG_FONTS = """(() => {
    const wrong = [];
    for (const el of document.querySelectorAll('body *')) {
        if (!el.offsetParent && getComputedStyle(el).position !== 'fixed') continue;
        const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
        if (!own && !['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON'].includes(el.tagName)) continue;
        const family = getComputedStyle(el).fontFamily.split(',')[0].replace(/["']/g, '').trim();
        const code = el.closest('pre, code, kbd, samp, .crs-cert-id');
        if ((code ? 'JetBrains Mono' : 'Inter') !== family)
            wrong.push(`${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}.${String(el.className).split(' ')[0]}: ${family}`);
    }
    return [...new Set(wrong)].slice(0, 12);
})()"""


async def run(page):
    await page.goto(BASE + "#/home")
    await page.wait_for("document.readyState === 'complete'", timeout=30)
    await page.eval("document.fonts.ready.then(() => true)")
    loaded = await page.eval("[...document.fonts].filter(f => f.status === 'loaded').map(f => f.family + ' ' + f.weight)")
    check("Inter is loaded from the app's own files", any("Inter" in f for f in loaded), loaded)
    check("Inter renders (document.fonts.check)", await page.eval("document.fonts.check('16px Inter')"))

    # an answer, so the answer text, claims, reliability and code are on the pages
    await page.eval("location.hash = '#/ask'")
    await page.wait_for("!!document.getElementById('topic')", timeout=20)
    await page.eval("""(() => { const t = document.getElementById('topic'); t.value = 'Write a Python function for factorial';
        t.dispatchEvent(new Event('input')); document.getElementById('generateBtn').click(); })()""")
    await asyncio.sleep(1)
    await page.wait_for("!document.getElementById('generateBtn').disabled", timeout=120)
    await asyncio.sleep(1)
    controls = await page.eval("""['topic', 'generateBtn'].map(id => [id, getComputedStyle(document.getElementById(id)).fontFamily.split(',')[0]])""")
    check("the question box and Generate button use Inter",
          all("Inter" in family for _, family in controls), controls)

    for width in (1400, 390):
        await page.viewport(width, 900)
        for hash_ in PAGES:
            await page.eval(f"location.hash = {hash_!r}")
            await asyncio.sleep(1.2)
            wrong = await page.eval(WRONG_FONTS)
            check(f"{width}px {hash_}: every visible text uses Inter (code: JetBrains Mono)", not wrong, wrong)
            if hash_ in ("#/ask", "#/home", "#/reliability", "#/hallucination"):
                await page.screenshot(os.path.join(SHOTS, f"type-{width}-{hash_[2:]}.png"))
        sizes = await page.eval("""(() => { const g = s => { const e = document.querySelector(s);
            return e ? getComputedStyle(e).fontSize + '/' + getComputedStyle(e).fontWeight : null; };
            return {pageTitle: g('.page-title'), sidebar: g('.sb-item'), body: g('.answer-body'), button: g('#generateBtn')}; })()""")
        print(f"   {width}px sizes/weights: {json.dumps(sizes)}", flush=True)

    await page.goto(BASE + "verify/NXC-AAAA-BBBB-CCCC")
    await asyncio.sleep(1)
    family = await page.eval("getComputedStyle(document.body).fontFamily.split(',')[0]")
    check("the certificate verification page uses Inter", "Inter" in family, family)


async def main():
    folder = tempfile.mkdtemp()
    server = start_server(os.path.join(folder, "history.db"),
                          env={"NEXORA_COURSES_PATH": os.path.join(folder, "courses.db")})
    browser = Browser()
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await run(page)
    finally:
        browser.stop()
        server.terminate()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
