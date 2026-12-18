"""Browser tests for Phase 9: course certificates.

python tools/ui_test/certificate_scenarios.py

A guest enrolls in a course in the browser; its completion (every lesson,
every module assessment, the final assessment) is then written to the
records as the assessment engine would. On the course page the guest is
asked to sign up; after signing up and bringing the guest's learning
along, the certificate is issued, downloaded as a PDF, listed on the
profile and on My Learning, and checked on the public verification page
(also on a phone, and for an unknown id).
"""

import asyncio
import os
import sys
import tempfile
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
FOLDER = tempfile.mkdtemp()
os.environ.update({
    "NEXORA_HISTORY_PATH": os.path.join(FOLDER, "history.db"),
    "NEXORA_LEARNERS_PATH": os.path.join(FOLDER, "learners.db"),
    "NEXORA_COURSES_PATH": os.path.join(FOLDER, "courses.db"),
    "NEXORA_LLM_BACKEND": "rules", "NEXORA_NLI_ENABLED": "0",
})
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.path.insert(0, HERE)

import courses  # noqa: E402
import learner_store  # noqa: E402
import progress  # noqa: E402
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, check  # noqa: E402

COURSE = "java-programming"
PASSWORD = "correct horse battery"


async def at(page, hash_, ready, timeout=20):
    await page.eval(f"location.hash = {hash_!r}")
    await page.wait_for(ready, timeout=timeout)
    await asyncio.sleep(0.3)


async def fill(page, values):
    await page.eval(f"""(() => {{ const v = {values!r};
        for (const [id, value] of Object.entries(v)) {{ const el = document.getElementById(id); el.value = value;
            el.dispatchEvent(new Event('input')); }} }})()""")


def complete(learner):
    """The course's completion in the records, as the lesson page and assessment engine write them."""

    course = courses.get_course(COURSE)
    with learner_store.connect() as db:
        for module in course["modules_detail"]:
            for lesson in module["lessons"]:
                db.execute("INSERT OR REPLACE INTO lesson_progress (learner_id, course_id, module_id, lesson_id, "
                           "status, interaction_id, started_at, completed_at) VALUES (?, ?, ?, ?, 'completed', ?, ?, ?)",
                           (learner, COURSE, module["id"], lesson["id"], uuid.uuid4().hex,
                            "2026-10-01T09:00:00+00:00", "2026-10-01T09:00:00+00:00"))
    for module in course["modules_detail"]:
        progress.record_attempt(learner, COURSE, "module", 6, 6, module_id=module["id"], ref=uuid.uuid4().hex)
    progress.record_attempt(learner, COURSE, "final", 14, 15, ref=uuid.uuid4().hex)


def guest_id():
    with learner_store.connect() as db:
        row = db.execute("SELECT learner_id FROM enrollments WHERE course_id = ? AND learner_id LIKE 'guest-%'",
                         (COURSE,)).fetchone()
    return row[0] if row else None


async def run(page):
    errors = len(page.errors)
    courses.ensure_synced()

    # ---- a guest completes the course -------------------------------------------
    await page.goto(BASE + "#/home")
    await at(page, f"#/course?c={COURSE}", "!!document.querySelector('#courseBody [data-crs=\"enroll\"]')")
    await page.click("#courseBody [data-crs='enroll']")
    await page.wait_for("!!document.querySelector('#courseBody .crs-progress-pct')", timeout=20)
    guest = guest_id()
    check("guest: enrolled in the browser", bool(guest), guest)
    check("not completed: no certificate panel", not await page.eval("!!document.getElementById('crsCert')"))
    complete(guest)

    await page.eval("location.reload()")
    await page.wait_for("!!document.querySelector('#crsCert [data-acc=\"signup\"]')", timeout=20)
    text = await page.text("#crsCert")
    check("guest: a completed course asks to sign up for the certificate",
          "registered learners" in text and await page.text(".crs-progress-title") == "Course completed", text[:160])
    await page.screenshot(os.path.join(SHOTS, "cert-1-guest.png"))

    # ---- sign up from the panel, bringing the guest's learning --------------------------
    await page.click("#crsCert [data-acc='signup']")
    await page.wait_for("document.getElementById('accountDialog').open", timeout=10)
    await fill(page, {"accName": "Grace Hopper", "accUser": "grace", "accPass": PASSWORD})
    await page.eval("document.querySelector('[data-acc-form=\"signup\"]').requestSubmit()")
    await page.wait_for("!!document.querySelector('#accountDialogBody .acc-codes')", timeout=15)
    await page.click("#accountDialogBody [data-acc='codes-done']")
    await page.wait_for("!!document.querySelector('#accountDialogBody [data-acc-form=\"import\"]')", timeout=10)
    await page.eval("document.querySelector('[data-acc-form=\"import\"]').requestSubmit()")
    await page.wait_for("!!document.querySelector('#accountArea .acc-me')", timeout=20)
    await at(page, f"#/course?c={COURSE}", "!!document.querySelector('#crsCert [data-crs=\"certificate\"]')")
    text = await page.text("#crsCert")
    check("account: the certificate is ready, with the name it will show", "Grace Hopper" in text, text[:200])

    # ---- issue it ----------------------------------------------------------------
    await page.click("#crsCert [data-crs='certificate']")
    await page.wait_for("!!document.querySelector('#crsCert .crs-cert-id')", timeout=20)
    cert_id = await page.text("#crsCert .crs-cert-id")
    check("issued: an id is shown", cert_id.startswith("NXC-") and len(cert_id) == 18, cert_id)
    await page.screenshot(os.path.join(SHOTS, "cert-2-issued.png"))
    pdf = await page.eval("""(async () => { const a = document.querySelector('#crsCert a[download]');
        const r = await fetch(a.href); const b = new Uint8Array(await r.arrayBuffer());
        return { status: r.status, type: r.headers.get('content-type'), size: b.length,
                 head: String.fromCharCode(...b.slice(0, 5)) }; })()""")
    check("download: the PDF comes from the server", pdf["status"] == 200 and pdf["type"] == "application/pdf"
          and pdf["head"] == "%PDF-" and pdf["size"] > 5000, pdf)
    await page.eval("location.reload()")
    await page.wait_for("!!document.querySelector('#crsCert .crs-cert-id')", timeout=20)
    check("reload: the same certificate, not a new one", await page.text("#crsCert .crs-cert-id") == cert_id)

    # ---- the profile and My Learning ------------------------------------------------
    await at(page, "#/profile", "!!document.querySelector('#profileBody .acc-certs li')")
    check("profile: the certificate is listed", cert_id in await page.text("#profileBody .acc-certs"))
    await at(page, "#/my-learning", "!!document.querySelector('#myCourses .ml-card')")
    check("My Learning: the completed course leads to its certificate",
          "certificate" in await page.text("#myCourses .ml-continue"))

    # ---- public verification ------------------------------------------------------
    target = page
    await target.goto(BASE + f"verify/{cert_id.lower()}")
    await target.wait_for("document.readyState === 'complete' && !!document.querySelector('main dl')", timeout=15)
    body = await target.text("main")
    check("verify: valid, with the name, course and date", "This certificate is valid" in body
          and "Grace Hopper" in body and "Java" in body and "completed on" in body.lower(), body[:200])
    check("verify: a lower-case id goes to the canonical address",
          (await target.eval("location.pathname")).endswith(cert_id))
    check("verify: nothing else of the learner", "grace" not in body.replace("Grace", ""))
    await target.screenshot(os.path.join(SHOTS, "cert-3-verify.png"))
    await target.viewport(390, 844, mobile=True)
    await target.goto(BASE + f"verify/{cert_id}")
    await target.wait_for("!!document.querySelector('main dl')", timeout=15)
    check("verify on a phone: no sideways scroll", await target.eval("document.documentElement.scrollWidth - innerWidth") <= 0)
    await target.screenshot(os.path.join(SHOTS, "cert-4-verify-phone.png"))
    await target.goto(BASE + "verify/NXC-0000-0000-0000")
    await target.wait_for("!!document.querySelector('main form')", timeout=15)
    check("verify: an unknown id says so and offers to check another",
          "No certificate has this ID" in await target.text("main"))
    await target.eval(f"document.getElementById('certId').value = {cert_id.replace('-', ' ')!r}")
    await target.eval("document.querySelector('main form').submit()")
    await target.wait_for("!!document.querySelector('main dl')", timeout=15)
    check("verify: an id typed with spaces is found", "Grace Hopper" in await target.text("main"))
    await target.viewport(1400, 900)

    new = page.errors[errors:]
    check("no JavaScript errors", not new, new)


async def main():
    server = start_server(os.environ["NEXORA_HISTORY_PATH"], env={"NEXORA_TEST_SINGLE_LEARNER": "0"})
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
