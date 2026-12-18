"""Minimal Chrome DevTools Protocol client for UI tests (no extra deps)."""

import asyncio
import base64
import json
import os
import socket
import subprocess
import tempfile
import time
import urllib.request

import websockets

CANDIDATES = [
    os.environ.get("NEXORA_TEST_BROWSER", ""),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/usr/bin/google-chrome", "/usr/bin/chromium",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]
CHROME = next((c for c in CANDIDATES if c and os.path.exists(c)), None)


class Page:

    def __init__(self, ws):
        self.ws = ws
        self.next_id = 0
        self.pending = {}
        self.console = []
        self.errors = []
        self.reader = asyncio.ensure_future(self._read())

    async def _read(self):
        try:
            await self._read_messages()
        except websockets.ConnectionClosed:
            pass        # the browser was closed at the end of a run

    async def _read_messages(self):
        async for message in self.ws:
            data = json.loads(message)
            if "id" in data and data["id"] in self.pending:
                self.pending.pop(data["id"]).set_result(data)
            elif data.get("method") == "Runtime.exceptionThrown":
                details = data["params"]["exceptionDetails"]
                self.errors.append((details.get("exception") or {}).get("description") or details.get("text"))
            elif data.get("method") == "Runtime.consoleAPICalled":
                params = data["params"]
                text = " ".join(str(a.get("value", a.get("description", ""))) for a in params["args"])
                self.console.append((params["type"], text))
                if params["type"] == "error":
                    self.errors.append("console.error: " + text)

    async def send(self, method, **params):
        self.next_id += 1
        future = asyncio.get_event_loop().create_future()
        self.pending[self.next_id] = future
        await self.ws.send(json.dumps({"id": self.next_id, "method": method, "params": params}))
        result = await asyncio.wait_for(future, 60)
        if "error" in result:
            raise RuntimeError(f"{method}: {result['error']}")
        return result.get("result", {})

    async def eval(self, expression):
        result = await self.send("Runtime.evaluate", expression=expression,
                                 awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in result:
            raise RuntimeError(f"JS error in {expression[:80]!r}: "
                               f"{result['exceptionDetails'].get('exception', {}).get('description')}")
        return result.get("result", {}).get("value")

    async def wait_for(self, expression, timeout=30, interval=0.2):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if await self.eval(expression):
                return True
            await asyncio.sleep(interval)
        raise TimeoutError(f"Timed out waiting for: {expression}")

    async def goto(self, url):
        await self.send("Page.navigate", url=url)
        await asyncio.sleep(0.3)
        await self.wait_for("document.readyState === 'complete'")

    async def reload(self):
        await self.send("Page.reload", ignoreCache=True)
        await asyncio.sleep(0.5)
        await self.wait_for("document.readyState === 'complete'")

    async def viewport(self, width, height, mobile=False):
        await self.send("Emulation.setDeviceMetricsOverride", width=width, height=height,
                        deviceScaleFactor=1, mobile=mobile)

    async def screenshot(self, path, full=False):
        params = {"format": "png"}
        if full:
            metrics = await self.send("Page.getLayoutMetrics")
            size = metrics["cssContentSize"]
            params["clip"] = {"x": 0, "y": 0, "width": size["width"],
                              "height": min(size["height"], 6000), "scale": 1}
            params["captureBeyondViewport"] = True
        data = await self.send("Page.captureScreenshot", **params)
        with open(path, "wb") as handle:
            handle.write(base64.b64decode(data["data"]))

    async def click(self, selector):
        ok = await self.eval(f"""(() => {{
            const el = document.querySelector({json.dumps(selector)});
            if (!el) return false;
            el.scrollIntoView({{block: 'center'}});
            el.click();
            return true;
        }})()""")
        if not ok:
            raise RuntimeError(f"No element for {selector}")

    async def press(self, key, code=None, keycode=None, shift=False):
        modifiers = 8 if shift else 0
        for kind in ("keyDown", "keyUp"):
            await self.send("Input.dispatchKeyEvent", type=kind, key=key, code=code or key,
                            windowsVirtualKeyCode=keycode or 0, modifiers=modifiers,
                            text="\r" if (key == "Enter" and kind == "keyDown") else "")

    async def visible(self, selector):
        return await self.eval(f"""(() => {{
            const el = document.querySelector({json.dumps(selector)});
            if (!el) return false;
            const r = el.getBoundingClientRect();
            const s = getComputedStyle(el);
            return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
        }})()""")

    async def text(self, selector):
        return await self.eval(f"(document.querySelector({json.dumps(selector)})||{{}}).innerText || ''")


def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Browser:

    def __init__(self, port=None):
        # A free port of its own: a fixed port let a test drive a leftover
        # Chrome from an earlier, killed run (with that run's cached scripts).
        self.port = port or _free_port()
        self.profile = tempfile.mkdtemp(prefix="nexora-chrome-")
        self.process = None

    def start(self):
        if self.process is not None and self.process.poll() is None:
            # already running: a further page is a new tab of this browser
            request = urllib.request.Request(f"http://127.0.0.1:{self.port}/json/new?about:blank", method="PUT")
            with urllib.request.urlopen(request) as r:
                return json.load(r)["webSocketDebuggerUrl"]
        self.process = subprocess.Popen([
            CHROME, "--headless=new", f"--remote-debugging-port={self.port}",
            f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check",
            "--disable-gpu", "--window-size=1400,900", "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json") as r:
                    targets = json.load(r)
                pages = [t for t in targets if t["type"] == "page"]
                if pages:
                    return pages[0]["webSocketDebuggerUrl"]
            except OSError:
                pass
            time.sleep(0.2)
        raise RuntimeError("Chrome did not start")

    async def page(self):
        url = self.start()
        ws = await websockets.connect(url, max_size=50 * 1024 * 1024)
        page = Page(ws)
        await page.send("Page.enable")
        await page.send("Runtime.enable")
        return page

    def stop(self):
        if self.process:
            if os.name == "nt":
                # On Windows the started process hands over to a browser
                # process of its own, and terminate() left it and its
                # renderer and GPU processes running after every test run.
                # End every Chrome process that uses this run's profile.
                profile = os.path.basename(self.profile)
                subprocess.run(["powershell", "-NoProfile", "-Command",
                                "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
                                f"Where-Object {{ $_.CommandLine -like '*{profile}*' }} | "
                                "ForEach-Object { Stop-Process -Id $_.ProcessId -Force "
                                "-ErrorAction SilentlyContinue }"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            self.process.terminate()
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()
