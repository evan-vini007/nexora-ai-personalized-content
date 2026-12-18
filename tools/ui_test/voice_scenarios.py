"""Browser tests for voice input.

python tools/ui_test/voice_scenarios.py

Headless Chrome cannot hear speech, so a scripted SpeechRecognition is
installed before the page loads (Page.addScriptToEvaluateOnNewDocument).
It behaves like the browser's: start/stop/onstart/onresult/onerror/onend,
plus available()/install() for on-device recognition, and lets the test
say words, finish them, or fail with the browser's error codes. A
second page has no speech recognition at all (as in Firefox).
"""

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, api, check, nav  # noqa: E402

FAKE = r"""
(() => {
    const ctl = window.__sr = { available: 'available', installOk: true, installCalls: 0,
                                availableCalls: [], instances: [] };
    class FakeRecognition {
        constructor() { this.results = []; this.running = false; this.processLocally = false; ctl.last = this; }
        start() {
            if (this.running) throw new Error('InvalidStateError');
            this.running = true; ctl.instances.push(this);
            setTimeout(() => this.onstart && this.onstart(), 20);
        }
        stop() { this.finish(); }
        abort() { this.finish(); }
        finish() {
            if (!this.running) return;
            this.running = false;
            // like Chrome: what was still interim is finalised on stop
            this.results.forEach(r => { r.isFinal = true; });
            setTimeout(() => this.onend && this.onend(), 20);
        }
        static async available(options) { ctl.availableCalls.push(options); return ctl.available; }
        static async install(options) { ctl.installCalls++; return ctl.installOk; }
    }
    // say(text, final): one result, replacing the last one while it is interim
    ctl.say = (text, final) => {
        const r = ctl.last;
        let index = r.results.length;
        if (index && !r.results[index - 1].isFinal) index -= 1;
        r.results[index] = Object.assign([{ transcript: text, confidence: 0.9 }], { isFinal: final });
        r.onresult({ resultIndex: index, results: r.results });
    };
    ctl.fail = error => {
        const r = ctl.last;
        r.onerror({ error });
        r.running = false;
        setTimeout(() => r.onend && r.onend(), 20);
    };
    window.SpeechRecognition = FakeRecognition;
    window.webkitSpeechRecognition = FakeRecognition;

    // what the page sends to /generate/stream
    const realFetch = window.fetch;
    window.__sent = [];
    window.fetch = (url, options) => {
        if (String(url).includes('/generate')) window.__sent.push(JSON.parse((options || {}).body || '{}'));
        return realFetch(url, options);
    };
})();
"""

NO_SPEECH_API = """
delete window.SpeechRecognition; delete window.webkitSpeechRecognition;
window.SpeechRecognition = undefined; window.webkitSpeechRecognition = undefined;
"""

STATE = """(() => { const b = document.getElementById('topic'), m = document.getElementById('micBtn');
    const s = document.getElementById('voiceStatus'), r = window.__sr && window.__sr.last;
    return { value: b.value, h: Math.round(b.getBoundingClientRect().height),
             listening: m.classList.contains('is-listening'), pressed: m.getAttribute('aria-pressed'),
             label: m.getAttribute('aria-label'), status: s.hidden ? '' : s.textContent,
             statusKind: s.className, consent: !document.getElementById('voiceConsent').hidden,
             instances: window.__sr ? window.__sr.instances.length : 0,
             local: r ? r.processLocally : null, lang: r ? r.lang : null,
             continuous: r ? r.continuous : null, interim: r ? r.interimResults : null,
             sent: window.__sent ? window.__sent.length : 0 }; })()"""


async def state(page):
    return await page.eval(STATE)


async def mic(page):
    await page.click("#micBtn")
    await asyncio.sleep(0.25)


async def say(page, text, final=True):
    await page.eval(f"window.__sr.say({json.dumps(text)}, {json.dumps(final)})")
    await asyncio.sleep(0.1)


async def fail(page, error):
    await page.eval(f"window.__sr.fail({json.dumps(error)})")
    await asyncio.sleep(0.2)


async def clear(page):
    await page.eval("(() => { const t = document.getElementById('topic'); t.focus(); t.select(); })()")
    await page.eval("document.execCommand('delete')")
    await asyncio.sleep(0.1)


async def fresh(page):
    """Reload with a clean voice state (no remembered choices)."""
    await page.eval("localStorage.removeItem('nexora.voiceCloudOk')")
    await page.goto(BASE + "#/ask")
    await page.reload()
    await asyncio.sleep(1)


async def main():

    server = start_server(os.path.join(tempfile.mkdtemp(), "history.db"))
    browser = Browser(port=9671)

    try:
        page = await browser.page()
        await page.send("Page.addScriptToEvaluateOnNewDocument", source=FAKE)
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await asyncio.sleep(1)
        await nav(page, "ask")

        # ---- 1. on-device recognition: start, words appear, resize --------
        s = await state(page)
        check("microphone sits inside the question box",
              await page.eval("""(() => { const m = document.getElementById('micBtn').getBoundingClientRect(),
                  t = document.getElementById('topic').getBoundingClientRect();
                  return m.right <= t.right && m.bottom <= t.bottom && m.left >= t.left && m.top >= t.top; })()"""))
        check("language picker shows the browser's language", await page.eval(
            "document.getElementById('voiceLang').value") == "en-US" and await page.eval(
            "!document.getElementById('voiceLangWrap').hidden"))

        await mic(page)
        s = await state(page)
        check("clicking the microphone starts listening",
              s["instances"] == 1 and s["listening"] and s["pressed"] == "true" and s["label"] == "Stop voice input", s)
        check("recognition runs on this device when the browser can",
              s["local"] is True and "on this device" in s["status"] and not s["consent"], s)
        check("continuous speech with words shown while speaking",
              s["continuous"] is True and s["interim"] is True and s["lang"] == "en-US", s)

        await say(page, "how does a neural", final=False)
        check("words appear in the box while speaking", (await state(page))["value"] == "how does a neural")
        await say(page, "How does a neural network learn", final=True)
        await say(page, "from its mistakes", final=False)
        s = await state(page)
        check("final and interim text together in the box",
              s["value"] == "How does a neural network learn from its mistakes", s["value"])
        long_text = ("and how do backpropagation, gradient descent and the learning rate work together "
                     "when the network is trained on many examples over several epochs")
        await say(page, "from its mistakes " + long_text, final=True)
        s = await state(page)
        check("the box grows with the dictated text", s["h"] > 58, s["h"])
        await page.eval("document.querySelector('.question-card').scrollIntoView()")
        await page.screenshot(os.path.join(SHOTS, "voice-01-listening.png"))

        sent_before = s["sent"]
        await mic(page)                      # 6. stop
        s = await state(page)
        check("clicking again stops listening, the text stays",
              not s["listening"] and s["pressed"] == "false"
              and s["value"].startswith("How does a neural network learn from its mistakes and how"), s)
        check("nothing is submitted automatically", s["sent"] == sent_before)
        check("after stopping: says to check and press Generate", "press Generate" in s["status"], s["status"])

        # 4. edit, 3. shrink
        await page.eval("(() => { const t = document.getElementById('topic'); t.focus();"
                        " t.setSelectionRange('How does a neural network learn from its mistakes'.length, t.value.length); })()")
        await page.eval("document.execCommand('delete')")
        await page.send("Input.insertText", text="?")
        await asyncio.sleep(0.2)
        s = await state(page)
        check("the recognised text can be edited", s["value"] == "How does a neural network learn from its mistakes?", s["value"])
        check("the box shrinks when dictated text is deleted", s["h"] == 58, s["h"])

        # 6. restart: appended to what is there
        await mic(page)
        await say(page, "Explain it simply", final=True)
        await mic(page)
        s = await state(page)
        check("recording can be restarted; new words are added after the text",
              s["instances"] == 2 and s["value"] == "How does a neural network learn from its mistakes? Explain it simply", s["value"])

        # 5. Generate sends the edited question through the normal pipeline
        await page.click("#generateBtn")
        await page.wait_for("document.getElementById('stopBtn').hidden && "
                            "document.querySelectorAll('#view-ask .level-tab.is-ready').length === 3", timeout=120)
        sent = await page.eval("window.__sent[window.__sent.length - 1]")
        saved = api("/history")["items"][0]
        check("Generate submits the edited question with the chosen preferences",
              sent["topic"] == "How does a neural network learn from its mistakes? Explain it simply"
              and set(sent["preferences"]) == {"level", "style", "interests"}
              and saved["question"] == sent["topic"], (sent, saved["question"]))

        # typing while listening hands control back to the keyboard
        await clear(page)
        await mic(page)
        await say(page, "What is TCP", final=True)
        await page.send("Input.insertText", text=" and UDP?")
        await asyncio.sleep(0.3)
        s = await state(page)
        check("typing while listening stops listening and keeps both",
              not s["listening"] and s["value"] == "What is TCP and UDP?", s)

        # Enter while listening: stops, then submits once
        await clear(page)
        await mic(page)
        await say(page, "What is inheritance in Java", final=True)
        before = (await state(page))["sent"]
        await page.press("Enter", keycode=13)
        await page.wait_for("!document.getElementById('stopBtn').hidden", timeout=10)
        await asyncio.sleep(0.3)        # the browser reports the end a moment later
        s = await state(page)
        check("Enter while listening stops listening and submits once",
              not s["listening"] and s["sent"] == before + 1, s)
        await page.wait_for("document.getElementById('stopBtn').hidden", timeout=120)

        # ---- 7. errors ---------------------------------------------------
        await clear(page)
        await mic(page)
        await fail(page, "not-allowed")
        s = await state(page)
        check("microphone blocked: explained, not listening",
              not s["listening"] and "Microphone access is blocked" in s["status"] and "is-error" in s["statusKind"], s)
        await mic(page)
        s = await state(page)
        check("after an error the microphone works again", s["listening"], s)
        await fail(page, "no-speech")
        check("no speech heard: explained", "No speech was heard" in (await state(page))["status"])
        await mic(page)
        await fail(page, "network")
        check("speech service unreachable: explained", "could not be reached" in (await state(page))["status"])
        await mic(page)
        await fail(page, "audio-capture")
        check("no microphone: explained", "No microphone was found" in (await state(page))["status"])

        # ---- on-device model to download -----------------------------------
        await fresh(page)
        await page.eval("window.__sr.available = 'downloadable'")
        await mic(page)
        s = await state(page)
        check("downloadable: the on-device model is installed, then used locally",
              await page.eval("window.__sr.installCalls") == 1 and s["listening"] and s["local"] is True, s)
        await mic(page)

        # ---- not on-device: ask before the online service ------------------
        await fresh(page)
        await page.eval("window.__sr.available = 'unavailable'")
        await mic(page)
        s = await state(page)
        check("no on-device recognition: asks before using the online service",
              s["consent"] and s["instances"] == 0 and not s["listening"], s)
        await page.eval("document.getElementById('voiceConsent').scrollIntoView({block: 'center'})")
        await page.screenshot(os.path.join(SHOTS, "voice-02-consent.png"))
        await page.click("#voiceConsentCancel")
        await asyncio.sleep(0.2)
        s = await state(page)
        check("declining keeps typing, nothing recorded",
              not s["consent"] and s["instances"] == 0 and "type your question" in s["status"], s)
        await mic(page)
        check("asked again next time while not remembered", (await state(page))["consent"])
        await page.click("#voiceConsentRemember")
        await page.click("#voiceConsentOk")
        await asyncio.sleep(0.3)
        s = await state(page)
        check("accepting uses the online service (not on-device)", s["listening"] and s["local"] is False, s)
        await mic(page)
        await mic(page)
        s = await state(page)
        check("a remembered choice is not asked again", s["listening"] and not s["consent"], s)
        await mic(page)

        # language choice is used and remembered
        await page.eval("(() => { const s = document.getElementById('voiceLang'); s.value = 'ta-IN';"
                        " s.dispatchEvent(new Event('change')); })()")
        await mic(page)
        s = await state(page)
        check("the chosen language is used", s["lang"] == "ta-IN"
              and json.dumps(await page.eval("window.__sr.availableCalls.slice(-1)[0]")).find("ta-IN") > 0, s)
        await mic(page)
        await page.reload()
        await asyncio.sleep(1)
        check("the chosen language is remembered", await page.eval("document.getElementById('voiceLang').value") == "ta-IN")
        await page.eval("localStorage.removeItem('nexora.voiceLang')")

        # ---- 9. mobile ----------------------------------------------------------
        await fresh(page)
        await page.viewport(390, 844)
        await asyncio.sleep(0.6)
        await nav(page, "ask")
        layout = await page.eval("""(() => { const m = document.getElementById('micBtn').getBoundingClientRect(),
            t = document.getElementById('topic').getBoundingClientRect(),
            g = document.getElementById('generateBtn').getBoundingClientRect();
            return { besideGenerate: m.top >= t.bottom && Math.abs(m.top - g.top) <= 1 && m.right < g.left,
                     size: Math.round(m.width), overflow: document.documentElement.scrollWidth > window.innerWidth }; })()""")
        check("mobile: microphone beside Generate below the box, no sideways scroll",
              layout["besideGenerate"] and not layout["overflow"] and layout["size"] >= 44, layout)
        await mic(page)
        await say(page, "What is photosynthesis and how do plants turn sunlight into food", final=True)
        await mic(page)
        s = await state(page)
        check("mobile: dictated text fills and resizes the box",
              s["value"].startswith("What is photosynthesis") and s["h"] > 58, s)
        await page.eval("document.querySelector('.question-card').scrollIntoView()")
        await page.screenshot(os.path.join(SHOTS, "voice-03-mobile.png"))
        await page.viewport(1400, 900)

        check("no JavaScript errors (speech supported)", not page.errors, page.errors[:3])

        # ---- unsupported browser ---------------------------------------------------
        plain = await browser.page()
        await plain.send("Page.addScriptToEvaluateOnNewDocument", source=NO_SPEECH_API)
        await plain.viewport(1400, 900)
        # a full load (not a same-page jump to the URL the tab is on), so the
        # script that removes the speech API runs
        await plain.goto(BASE + "?nospeech=1#/ask")
        await asyncio.sleep(1)
        await plain.click("#micBtn")
        await asyncio.sleep(0.2)
        message = await plain.eval("document.getElementById('voiceStatus').textContent")
        check("unsupported browser: says so and suggests typing",
              "not supported in this browser" in message and "type your question" in message, message)
        check("unsupported browser: no language picker",
              await plain.eval("document.getElementById('voiceLangWrap').hidden"))
        await plain.send("Input.insertText", text="")
        await plain.eval("document.getElementById('topic').focus()")
        await plain.send("Input.insertText", text="Typing still works")
        check("unsupported browser: typing works as before",
              await plain.eval("document.getElementById('topic').value") == "Typing still works")
        check("no JavaScript errors (unsupported)", not plain.errors, plain.errors[:3])
    finally:
        browser.stop()
        server.terminate()

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} checks passed")


if __name__ == "__main__":
    asyncio.run(main())
