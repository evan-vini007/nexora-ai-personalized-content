import asyncio
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402

# scenarios that call the backend in their own process use the on-demand
# lesson flow too (see start_server)
os.environ.setdefault("NEXORA_REQUIRE_PREPARED_COURSES", "0")

HERE = os.path.dirname(__file__)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
PY = sys.executable
BASE = f"http://127.0.0.1:{os.environ.get('NEXORA_TEST_PORT', '5001')}/"


def start_server(history_db, real=False, env=None):
    log = open(os.path.join(HERE, "server.log"), "w")
    process = subprocess.Popen([PY, os.path.join(HERE, "server.py"), history_db] + (["real"] if real else []),
                               stdout=log, stderr=subprocess.STDOUT,
                               # scenarios written before course preparation run the on-demand lesson flow
                               # underneath it; prepared_scenarios.py turns the real rule on
                               env={"NEXORA_TEST_SINGLE_LEARNER": "1", "NEXORA_REQUIRE_PREPARED_COURSES": "0",
                                    **os.environ, **(env or {})})
    for _ in range(300):
        try:
            urllib.request.urlopen(BASE + "health", timeout=2)
            return process
        except OSError:
            time.sleep(0.3)
    process.kill()
    raise RuntimeError("server did not start")


async def main():
    server = start_server(os.path.join(tempfile.mkdtemp(), "history.db"))
    browser = Browser()
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE)
        await asyncio.sleep(1)
        print("hash", await page.eval("location.hash"))
        print("title", await page.eval("document.title"))
        await page.screenshot(os.path.join(SHOTS, "01-ask-empty.png"))
        print("errors", page.errors)
    finally:
        browser.stop()
        server.terminate()


if __name__ == "__main__":
    asyncio.run(main())
