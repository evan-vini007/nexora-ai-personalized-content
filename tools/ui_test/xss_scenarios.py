"""Browser test: text a learner controls never runs as script or becomes
markup. A display name and a question carrying HTML/script payloads are
saved, then every page that shows them is opened.

python tools/ui_test/xss_scenarios.py

Fast mode (no models). Throwaway databases and its own signing key.
"""

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, start_server  # noqa: E402
from scenarios import RESULTS, check  # noqa: E402

MARK = "window.__xss = (window.__xss || 0) + 1"
PAYLOADS = [
    f'<img src=x onerror="{MARK}">',
    f"'\"><svg onload=\"{MARK}\">",
    f"</textarea><script>{MARK}</script>",
    "javascript:" + MARK.replace(" ", ""),
]
NAME = PAYLOADS[0][:40] + " Ada"
QUESTION = "What is inheritance in Java? " + PAYLOADS[0] + " " + PAYLOADS[2]
PAGES = ["#/home", "#/ask", "#/history", "#/profile", "#/my-learning", "#/achievements", "#/learning",
         "#/path", "#/reliability", "#/hallucination", "#/courses"]


async def run(page):
    await page.goto(BASE + "#/home")
    await page.wait_for("!!document.querySelector('#accountArea')", timeout=20)
    inline_before = await page.eval("document.querySelectorAll('script:not([src])').length")

    signup = await page.eval(f"""fetch('/api/v1/auth/signup', {{method: 'POST',
        headers: {{'Content-Type': 'application/json'}},
        body: JSON.stringify({{username: 'xss', password: 'correct horse battery', display_name: {json.dumps(NAME)}}})
    }}).then(r => r.status)""")
    check("setup: an account with a payload in its display name", signup == 201, signup)
    await page.goto(BASE + "#/ask")
    await page.wait_for("!!document.getElementById('topic')", timeout=20)
    await page.eval(f"""(() => {{ const t = document.getElementById('topic'); t.value = {json.dumps(QUESTION)};
        t.dispatchEvent(new Event('input')); }})()""")
    await page.click("#generateBtn")
    await asyncio.sleep(1)
    await page.wait_for("!document.getElementById('generateBtn').disabled", timeout=120)
    await asyncio.sleep(1)
    saved = await page.eval("fetch('/history?limit=5').then(r => r.json()).then(b => b.items.length)")
    check("setup: the question with payloads was answered and saved", saved >= 1, saved)

    for hash_ in PAGES:
        await page.eval(f"location.hash = {hash_!r}")
        await asyncio.sleep(1.5)
        fired = await page.eval("window.__xss || 0")
        markup = await page.eval("document.querySelectorAll('img[src=\"x\"], svg[onload]').length")
        scripts = await page.eval("document.querySelectorAll('script:not([src])').length")
        check(f"{hash_}: no payload ran or became markup", fired == 0 and markup == 0 and scripts <= inline_before,
              f"fired={fired} markup={markup} inline scripts {inline_before}->{scripts}")

    await page.eval("location.hash = '#/history'")
    await asyncio.sleep(1.5)
    listed = await page.text("#historyList")
    check("the question's payload is shown as plain text in the history", "<img src=x" in listed, listed[:120])
    await page.eval("location.hash = '#/profile'")
    await asyncio.sleep(1.5)
    name = await page.text("#profileBody")
    check("the display name's payload is shown as plain text on the profile", "<img src=x" in name, name[:120])


async def main():
    folder = tempfile.mkdtemp()
    server = start_server(os.path.join(folder, "history.db"),
                          env={"NEXORA_COURSES_PATH": os.path.join(folder, "courses.db"),
                               "NEXORA_SECRET_KEY": "test-key-" + "x" * 40,
                               "NEXORA_TEST_SINGLE_LEARNER": "0"})
    browser = Browser()
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await run(page)
        errors = [e for e in page.errors if "xss" not in str(e).lower()]
        check("no JavaScript errors", not errors, errors[:3])
    finally:
        browser.stop()
        server.terminate()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
