"""Browser tests for multi-level answers (Simple / Intermediate / Advanced).

python tools/ui_test/multilevel_scenarios.py

Fast mode (rule-based answers, verifier off). A second and third server
run with the test-only switches NEXORA_TEST_LEVEL_DELAY (to observe the
"preparing" states) and NEXORA_TEST_FAIL_LEVEL (one level fails).
"""

import asyncio
import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, api, check, nav  # noqa: E402

LEVELS = ["beginner", "intermediate", "advanced"]
LABEL = {"beginner": "Simple", "intermediate": "Intermediate", "advanced": "Advanced"}

COUNT_FETCH = """(() => {
    if (window.__countingFetch) return;
    window.__countingFetch = true;
    window.__generateCalls = 0;
    const real = window.fetch;
    window.fetch = (url, opts) => {
        if (String(url).includes('/generate') || String(url).includes('/adapt')) window.__generateCalls++;
        return real(url, opts);
    };
})()"""


def first_line(markdown):
    for line in markdown.splitlines():
        text = re.sub(r"[#*_`>|]", "", line).strip()
        if len(text) > 12:
            return text[:40]
    return markdown.strip()[:30]


async def viewed(page, view="ask"):
    return await page.eval(
        f"(document.querySelector('#view-{view} .level-tab[aria-selected=\"true\"]') || {{}}).dataset?.level || null")


async def states(page):
    return await page.eval("""Object.fromEntries([...document.querySelectorAll('#view-ask .level-tab')]
        .map(t => [t.dataset.level, t.className.match(/is-([a-z]+)/)[1]]))""")


async def generate(page, question, level, style):
    await nav(page, "ask")
    await page.click(f'.option[data-group="level"][data-value="{level}"]')
    await page.click(f'.option[data-group="style"][data-value="{style}"]')
    await page.eval(f"""(() => {{ const t = document.getElementById('topic');
        t.value = {json.dumps(question)}; t.dispatchEvent(new Event('input')); }})()""")
    await page.click("#generateBtn")
    await page.wait_for("document.getElementById('generateBtn').disabled")
    await page.wait_for("!document.getElementById('generateBtn').disabled && "
                        "document.querySelectorAll('#view-ask .level-tab.is-ready, #view-ask .level-tab.is-failed').length === 3",
                        timeout=120)
    await asyncio.sleep(0.4)
    return await page.eval("(location.hash.match(/id=([0-9a-f]{32})/)||[])[1]")


async def switch(page, level, view="ask"):
    await page.click(f'#view-{view} .level-tab[data-level="{level}"]')
    await asyncio.sleep(0.3)


async def check_level_everywhere(page, saved, level, tag):
    """The answer, claims and score shown on all pages belong to `level`."""
    variant = saved["variants"][level]

    await nav(page, "ask")
    answer = await page.eval("document.getElementById('answerBody').textContent")
    check(f"{tag}: answer page shows the {LABEL[level]} answer",
          await viewed(page) == level and first_line(variant["content"]["content"]) in answer
          and (await page.text("#resultLevel")).strip() == LABEL[level],
          (await viewed(page), first_line(variant["content"]["content"])))

    await nav(page, "hallucination")
    claims = await page.eval("document.querySelectorAll('#claimList .claim-item').length")
    check(f"{tag}: hallucination page shows the {LABEL[level]} claims",
          await viewed(page, "hallucination") == level and claims == len(variant["claims"]["claims"]),
          (claims, len(variant["claims"]["claims"])))

    await nav(page, "reliability")
    extracted = (await page.text("#claimsChecked")).strip()
    score = variant["reliability"]["reliability_score"]
    gauge = (await page.text("#gaugeValue")).strip()
    check(f"{tag}: reliability page shows the {LABEL[level]} result",
          await viewed(page, "reliability") == level
          and extracted == str(variant["reliability"]["claims_total"])
          and (gauge == f"{score}%" if score is not None else gauge in ("—", "-")),
          (extracted, variant["reliability"]["claims_total"], gauge, score))
    check(f"{tag}: URL carries the level", f"level={level}" in await page.eval("location.hash"))


async def main():

    db = os.path.join(tempfile.mkdtemp(), "history.db")
    server = start_server(db)
    browser = Browser(port=9601)

    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await asyncio.sleep(0.8)
        await page.eval(COUNT_FETCH)

        check("level buttons say Simple / Intermediate / Advanced",
              await page.eval("[...document.querySelectorAll('.option[data-group=\"level\"]')].map(b => b.textContent.trim())")
              == ["Simple", "Intermediate", "Advanced"])

        # ---- Tests A, B, C ------------------------------------------------
        for preferred, style in (("beginner", "practical"), ("intermediate", "story-based"),
                                 ("advanced", "visual")):
            tag = f"Test {'ABC'[LEVELS.index(preferred)]} ({LABEL[preferred]} first)"
            before = api("/history")["total"]
            calls_before = await page.eval("window.__generateCalls")

            iid = await generate(page, "What is inheritance in Java?", preferred, style)
            saved = api(f"/history/{iid}")

            check(f"{tag}: one generate request", await page.eval("window.__generateCalls") - calls_before == 1)
            check(f"{tag}: one history record", api("/history")["total"] == before + 1)
            check(f"{tag}: all three levels saved",
                  all(saved["variants"][lv]["status"] == "ready" for lv in LEVELS)
                  and saved["preferred_level"] == preferred, {lv: saved["variants"][lv]["status"] for lv in LEVELS})
            check(f"{tag}: style kept for every level",
                  {saved["variants"][lv]["content"]["style"] for lv in LEVELS} == {style})
            check(f"{tag}: the chosen level is shown first", await viewed(page) == preferred)

            await check_level_everywhere(page, saved, preferred, tag)
            await nav(page, "ask")
            for other in [lv for lv in LEVELS if lv != preferred]:
                await switch(page, other)
                await check_level_everywhere(page, saved, other, tag)
                await nav(page, "ask")

            check(f"{tag}: switching sent no generate request",
                  await page.eval("window.__generateCalls") - calls_before == 1)
            check(f"{tag}: switching added no history record", api("/history")["total"] == before + 1)
            check(f"{tag}: personalization controls unchanged by switching",
                  await page.eval("document.querySelector('.option[data-group=\"level\"].active').dataset.value") == preferred)

        await page.screenshot(os.path.join(SHOTS, "ml-01-ask.png"))

        # ---- switch on the analysis pages too ----------------------------
        await nav(page, "reliability")
        await switch(page, "beginner", "reliability")
        check("switcher on the reliability page changes every page",
              await viewed(page, "reliability") == "beginner" and await viewed(page, "ask") == "beginner"
              and await viewed(page, "hallucination") == "beginner")
        await page.screenshot(os.path.join(SHOTS, "ml-02-reliability.png"))

        # ---- keyboard ---------------------------------------------------------
        await nav(page, "ask")
        await page.eval("document.querySelector('#view-ask .level-tab[aria-selected=\"true\"]').focus()")
        await page.press("ArrowRight", "ArrowRight", 39)
        await asyncio.sleep(0.3)
        check("arrow keys move to the next level",
              await viewed(page) == "intermediate"
              and await page.eval("document.activeElement.dataset.level") == "intermediate")

        # ---- refresh keeps question and level ---------------------------------
        await nav(page, "hallucination")
        await switch(page, "advanced", "hallucination")
        hash_before = await page.eval("location.hash")
        await page.reload()
        await asyncio.sleep(1)
        check("refresh restores the interaction and the level",
              await page.eval("location.hash") == hash_before and await viewed(page, "hallucination") == "advanced")

        # ---- open an old interaction from History -----------------------------
        items = api("/history")["items"]
        oldest = items[-1]
        await nav(page, "history")
        await page.click(f'.history-item[data-id="{oldest["id"]}"] [data-view="ask"]')
        await asyncio.sleep(0.8)
        check("history opens at the preferred level", await viewed(page) == oldest["level"])
        saved = api(f"/history/{oldest['id']}")
        await switch(page, "advanced")
        await check_level_everywhere(page, saved, "advanced", "Old interaction")

        # ---- interaction saved before multi-level answers ----------------------
        legacy = {k: v for k, v in saved.items() if k not in (
            "variants", "levels", "preferred_level", "selected_level", "variants_complete",
            "interaction_id", "created_at")}
        legacy["topic"] = "Legacy single-level question"
        legacy["preferences"] = {**legacy["preferences"], "level": "beginner"}
        legacy["content"] = {**legacy["content"], "level": "beginner"}
        os.environ["NEXORA_HISTORY_PATH"] = db
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "backend"))
        import history  # noqa: E402
        legacy_id = history.save(legacy)["id"]
        await page.goto(BASE + f"#/ask?id={legacy_id}")
        await page.reload()
        await asyncio.sleep(1)
        st = await states(page)
        check("old single-level interaction opens with its one level",
              st == {"beginner": "ready", "intermediate": "missing", "advanced": "missing"}, st)
        check("missing levels explained, not offered",
              "only Simple exists" in await page.text("#view-ask [data-level-status]")
              and await page.eval("document.querySelector('#view-ask .level-tab[data-level=\"advanced\"]').getAttribute('aria-disabled')") == "true")
        await switch(page, "advanced")
        check("a missing level cannot be selected", await viewed(page) == "beginner")

        check("no JavaScript errors (fast run)", not page.errors, page.errors[:3])

    finally:
        browser.stop()
        server.terminate()

    # ---- levels still being prepared (slowed down) --------------------------
    server = start_server(os.path.join(tempfile.mkdtemp(), "history.db"),
                          env={"NEXORA_TEST_LEVEL_DELAY": "3"})
    browser = Browser(port=9602)
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await asyncio.sleep(0.8)
        await page.click('.option[data-group="level"][data-value="intermediate"]')
        await page.eval("document.getElementById('topic').value = 'What is polymorphism in Java?'")
        await page.click("#generateBtn")
        await page.wait_for("document.querySelectorAll('#view-ask .level-tab.is-ready').length === 1", timeout=60)
        await asyncio.sleep(0.3)
        st = await states(page)
        check("first level shown while the others are prepared",
              st["intermediate"] == "ready" and await viewed(page) == "intermediate"
              and {st["beginner"], st["advanced"]} <= {"active", "queued"}, st)
        check("progress of the other levels is explained",
              "Preparing" in await page.text("#view-ask [data-level-status]"))
        check("Generate stays disabled until every level is done",
              await page.eval("document.getElementById('generateBtn').disabled"))
        check("history saved once the first level is ready", api("/history")["total"] == 1)
        await page.screenshot(os.path.join(SHOTS, "ml-03-preparing.png"))
        await switch(page, "advanced")
        check("a level still being prepared cannot be opened", await viewed(page) == "intermediate")
        await nav(page, "hallucination")
        check("analysis pages show the finished level meanwhile",
              await viewed(page, "hallucination") == "intermediate"
              and await page.visible("#claimList"))
        await page.wait_for("document.querySelectorAll('#view-ask .level-tab.is-ready').length === 3", timeout=60)
        await page.wait_for("!document.getElementById('generateBtn').disabled", timeout=30)
        check("all levels become available without another request",
              await viewed(page, "hallucination") == "intermediate" and api("/history")["total"] == 1)
        check("progress note cleared when done",
              (await page.text("#view-ask [data-level-status]")).strip() == "")
        check("no JavaScript errors (slow run)", not page.errors, page.errors[:3])
    finally:
        browser.stop()
        server.terminate()

    # ---- one level fails ------------------------------------------------------
    server = start_server(os.path.join(tempfile.mkdtemp(), "history.db"),
                          env={"NEXORA_TEST_FAIL_LEVEL": "advanced"})
    browser = Browser(port=9603)
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto(BASE + "#/ask")
        await asyncio.sleep(0.8)
        iid = await generate(page, "What is inheritance in Java?", "beginner", "practical")
        st = await states(page)
        check("a failed level is marked failed, the others ready",
              st == {"beginner": "ready", "intermediate": "ready", "advanced": "failed"}, st)
        status = await page.text("#view-ask [data-level-status]")
        # a plain sentence for the learner; the internal error stays in the server log
        check("the failure is explained, without internal details",
              "Advanced could not be generated" in status and "try again" in status.lower()
              and "test failure" not in status, status)
        saved = api(f"/history/{iid}")
        check("the failure is saved with the interaction",
              saved["variants"]["advanced"]["status"] == "failed" and "content" not in saved["variants"]["advanced"])
        await page.screenshot(os.path.join(SHOTS, "ml-04-failed.png"))

        # the chosen level itself fails: the next one is shown, honestly labelled
        iid = await generate(page, "What is polymorphism in Java?", "advanced", "practical")
        st = await states(page)
        check("if the chosen level fails, the next finished one is shown",
              await viewed(page) == "beginner" and st["advanced"] == "failed", (await viewed(page), st))
        check("no JavaScript errors (failure run)", not page.errors, page.errors[:3])
    finally:
        browser.stop()
        server.terminate()

    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} checks passed")


if __name__ == "__main__":
    asyncio.run(main())
