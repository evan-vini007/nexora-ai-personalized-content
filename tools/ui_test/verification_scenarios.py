"""Browser test: verification results reach the page as the backend computed them.

python tools/ui_test/verification_scenarios.py

Rule-based answers (no language model) with the REAL NLI verifier and the
local knowledge base, so the verdicts are real. For each answer the
reliability page is compared field by field with the stored interaction:
verdict, decision, reliability score, hallucination probability, claims
decided, flagged statements, recommended action and limitations. A
false statement inside a question ("... Is that true?") must be shown as
checked and contradicted.
"""

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import SHOTS, start_server  # noqa: E402
from learning_scenarios import api  # noqa: E402
from scenarios import RESULTS, check, nav  # noqa: E402

VERDICTS = {"trustworthy": "Trustworthy", "partially_reliable": "Partially reliable",
            "misleading": "Misleading", "fabricated": "Fabricated", "unverifiable": "Unverifiable"}


async def ask(page, question):
    await nav(page, "ask")
    await page.eval(f"""(() => {{ const t = document.getElementById('topic');
        t.value = {question!r}; t.dispatchEvent(new Event('input')); }})()""")
    await page.click("#generateBtn")
    await page.wait_for("document.getElementById('stopBtn').hidden && "
                        "document.getElementById('results').classList.contains('show')", timeout=300)
    await asyncio.sleep(1)


def stored_report():
    _, listing = api("/history?limit=1")
    items = listing.get("items") or listing.get("history") or listing
    item_id = items[0]["id"] if isinstance(items, list) else None
    _, item = api(f"/history/{item_id}")
    data = item.get("result") or item
    level = (data.get("preferences") or {}).get("level")
    variant = ((data.get("variants") or {}).get(level) or {}) if data.get("variants") else data
    rel = variant.get("reliability") or data.get("reliability") or {}
    return data, rel.get("validation") or {}


async def page_report(page):
    await nav(page, "reliability")
    await asyncio.sleep(0.8)
    return await page.eval("""(() => {
        const q = s => document.querySelector('#validationCard ' + s);
        const metrics = {};
        document.querySelectorAll('#validationCard .vr-metric').forEach(m =>
            metrics[m.querySelector('.vr-label').textContent] = m.querySelector('.vr-value').textContent);
        return {
            visible: !document.getElementById('validationCard').hidden,
            verdict: (q('.vr-verdict') || {}).textContent || '',
            decision: (q('.vr-decision') || {}).textContent || '',
            action: (q('.vr-action') || {}).textContent || '',
            limits: document.querySelectorAll('#validationCard .vr-limits li').length,
            spans: document.querySelectorAll('#validationCard .vr-span').length,
            overview: (document.getElementById('hdOverview') || {}).className || '',
            metrics,
        };
    })()""")


def pct(value):
    return "—" if value is None else f"{round(value * 100)}%"


async def compare(page, label):
    data, report = stored_report()
    shown = await page_report(page)
    print(f"\n[{label}] backend: {report.get('verdict')} rel={report.get('reliability_score')} "
          f"p_hall={report.get('hallucination_probability')} decided={report.get('claims_decided')}/"
          f"{report.get('claims_total')} flagged={len(report.get('flagged_spans') or [])}")
    print(f"[{label}] page:    {shown}")
    check(f"{label}: the report is shown", shown["visible"])
    check(f"{label}: the verdict on the page is the backend's",
          shown["verdict"] == VERDICTS.get(report.get("verdict")), (shown["verdict"], report.get("verdict")))
    check(f"{label}: the scores on the page are the backend's",
          shown["metrics"].get("Reliability score") == pct(report.get("reliability_score"))
          and shown["metrics"].get("Hallucination probability") == pct(report.get("hallucination_probability"))
          and shown["metrics"].get("Claims decided") == f"{report.get('claims_decided')} / {report.get('claims_total')}",
          shown["metrics"])
    check(f"{label}: every flagged statement is listed", shown["spans"] == len(report.get("flagged_spans") or []),
          (shown["spans"], len(report.get("flagged_spans") or [])))
    check(f"{label}: the recommended action and the limits are shown",
          report.get("recommended_action", "") in shown["action"]
          and shown["limits"] == len(report.get("limitations") or []), (shown["action"], shown["limits"]))
    # The overview card and the validation card must not disagree: a
    # misleading answer (e.g. one that contradicts itself) is never shown
    # as "every claim supported".
    flagged = report.get("verdict") in ("misleading", "fabricated")
    check(f"{label}: the overview card agrees with the verdict",
          ("overview-danger" in shown["overview"]) == flagged, (shown["overview"], report.get("verdict")))
    return data, report


async def main():
    folder = tempfile.mkdtemp()
    server = start_server(os.path.join(folder, "history.db"), env={"NEXORA_TEST_NLI": "1"})
    browser = Browser()
    try:
        page = await browser.page()
        await page.viewport(1400, 900)
        await page.goto("http://127.0.0.1:5001/#/ask")
        await page.eval("localStorage.clear()")

        await ask(page, "What is photosynthesis?")
        data, report = await compare(page, "answer")
        check("answer: the verifier really ran", (data.get("verification") or {}).get("available") is not False
              and report.get("claims_decided", 0) > 0, report.get("claims_decided"))
        await page.screenshot(os.path.join(SHOTS, "verify-1-report.png"), full=True)

        await ask(page, "Photosynthesis takes place in the mitochondria of plant cells. Is that true?")
        data, report = await compare(page, "false statement")
        check_box = (data.get("input_claim_analysis") or {}).get("evidence_check") or {}
        print("statement check:", check_box.get("text"), check_box.get("status"))
        check("false statement: the statement itself was checked",
              check_box.get("text") == "Photosynthesis takes place in the mitochondria of plant cells.",
              check_box.get("text"))
        check("false statement: it is contradicted by the evidence", check_box.get("status") == "CONTRADICTED",
              check_box.get("status"))
        await nav(page, "ask")
        await asyncio.sleep(0.5)
        shown = await page.eval("""(() => { const b = document.getElementById('inputEvidenceCheck');
            return b && !b.hidden ? b.innerText : ''; })()""")
        check("false statement: the page shows it checked and contradicted",
              "mitochondria" in shown and "Contradicted" in shown, shown[:200])
        await page.screenshot(os.path.join(SHOTS, "verify-2-statement.png"), full=True)
        check("no JavaScript errors", not page.errors, page.errors)
    finally:
        browser.stop()
        server.terminate()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
