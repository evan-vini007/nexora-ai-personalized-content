"""Browser tests for guests and accounts: sign up, recovery codes, moving a
guest's learning into the account, the profile, log out, log in elsewhere.

python tools/ui_test/account_scenarios.py

Fast mode (no models). Throwaway databases and its own signing key.
"""

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from cdp import Browser  # noqa: E402
from harness import BASE, SHOTS, start_server  # noqa: E402
from scenarios import RESULTS, check  # noqa: E402

COURSE = "object-oriented-programming"
PASSWORD = "correct horse battery"


async def at(page, hash_, ready, timeout=20):
    await page.eval(f"location.hash = {hash_!r}")
    await page.wait_for(ready, timeout=timeout)
    await asyncio.sleep(0.3)


async def fill(page, values):
    await page.eval(f"""(() => {{ const v = {values!r};
        for (const [id, value] of Object.entries(v)) {{ const el = document.getElementById(id); el.value = value;
            el.dispatchEvent(new Event('input')); }} }})()""")


async def area(page):
    return await page.text("#accountArea")


async def run(page, second):
    errors = len(page.errors)
    await page.goto(BASE + "#/home")
    await page.wait_for("!!document.querySelector('#accountArea [data-acc=\"signup\"]')", timeout=20)

    # ---- a guest ------------------------------------------------------
    check("guest: Log in and Sign up are offered at the top right",
          "Log in" in await area(page) and "Sign up" in await area(page))
    await at(page, f"#/course?c={COURSE}", "!!document.querySelector('#courseBody [data-crs=\"enroll\"]')")
    await page.click("#courseBody [data-crs='enroll']")
    await page.wait_for("!!document.querySelector('#courseBody .crs-progress-pct')", timeout=20)
    check("guest: can enroll without an account", True)
    await at(page, "#/my-learning", "!!document.querySelector('#myCourses .ml-card')")
    check("guest: My Learning says progress is kept in this browser", await page.visible(".acc-guest-note"))
    await at(page, "#/profile", "!!document.querySelector('#profileBody .acc-hero')")
    check("guest: the profile shows a guest learner with their own course",
          "Guest learner" in await page.text("#profileBody")
          and "Object-Oriented Programming" in await page.text("#profileBody"))

    # ---- sign up --------------------------------------------------------
    await page.click("#accountArea [data-acc='signup']")
    await page.wait_for("document.getElementById('accountDialog').open", timeout=10)
    await fill(page, {"accName": "Ada Lovelace", "accUser": "ada", "accPass": "short"})
    await page.eval("document.querySelector('[data-acc-form=\"signup\"]').requestSubmit()")
    await page.wait_for("!!document.querySelector('.acc-error[data-for=\"accPass\"]:not(:empty)')", timeout=10)
    check("sign up: a weak password is explained next to the field",
          "10 characters" in await page.text(".acc-error[data-for='accPass']"))
    await fill(page, {"accPass": PASSWORD})
    await page.eval("document.querySelector('[data-acc-form=\"signup\"]').requestSubmit()")
    await page.wait_for("!!document.querySelector('#accountDialogBody .acc-codes')", timeout=15)
    codes = await page.eval("document.querySelectorAll('#accountDialogBody .acc-codes code').length")
    check("sign up: eight recovery codes are shown once", codes == 8, codes)
    await page.screenshot(os.path.join(SHOTS, "account-1-codes.png"))
    await page.click("#accountDialogBody [data-acc='codes-done']")
    await page.wait_for("!!document.querySelector('#accountDialogBody [data-acc-form=\"import\"]')", timeout=10)
    offer = await page.text("#accountDialogBody")
    check("import: the guest's learning is offered, nothing moved yet", "as a guest" in offer and "1 course" in offer, offer[:200])
    await page.screenshot(os.path.join(SHOTS, "account-2-import.png"))
    await page.eval("document.querySelector('[data-acc-form=\"import\"]').requestSubmit()")
    await page.wait_for("document.readyState === 'complete' && !!document.querySelector('#accountArea .acc-me')", timeout=20)
    await asyncio.sleep(0.5)
    check("signed in: the top bar shows the account", "Ada Lovelace" in await area(page))

    await at(page, "#/my-learning", "!!document.querySelector('#myCourses .ml-card')")
    check("import: the course is now in the account", "Object-Oriented Programming" in await page.text("#myCourses"))
    check("signed in: the guest note is gone", not await page.visible(".acc-guest-note"))

    # ---- profile ----------------------------------------------------
    await at(page, "#/profile", "!!document.querySelector('#profileBody [data-acc-profile]')")
    check("profile: name, username and courses", "@ada" in await page.text("#profileBody .acc-hero")
          and "Object-Oriented Programming" in await page.text("#profileBody"))
    await fill(page, {"profName": "Ada King"})
    await page.eval("document.querySelector('#profileBody input[name=\"profAvatar\"][value=\"sky\"]').click()")
    await page.eval("document.querySelector('[data-acc-profile]').requestSubmit()")
    await page.wait_for("document.getElementById('accountArea').innerText.includes('Ada King')", timeout=10)
    check("profile: a new display name and avatar are saved",
          await page.eval("!!document.querySelector('#accountArea .acc-av-sky')"))
    await page.screenshot(os.path.join(SHOTS, "account-3-profile.png"), full=True)

    # ---- log out, log in elsewhere --------------------------------------
    await page.click("#accountArea [data-acc='menu']")
    await page.click("#accountArea [data-acc='logout']")
    await page.wait_for("!!document.querySelector('#accountArea [data-acc=\"login\"]')", timeout=20)
    check("log out: back to a guest", "Log in" in await area(page))
    await at(page, "#/my-learning", "!!document.querySelector('#myCourses .crs-empty, #myCourses .ml-card')")
    check("log out: the account's courses are not shown to the guest",
          "Object-Oriented Programming" not in await page.text("#myCourses"))

    await second.goto(BASE + "#/home")
    await second.wait_for("!!document.querySelector('#accountArea [data-acc=\"login\"]')", timeout=20)
    await second.click("#accountArea [data-acc='login']")
    await fill(second, {"accUser": "ada", "accPass": "wrong password!"})
    await second.eval("document.querySelector('[data-acc-form=\"login\"]').requestSubmit()")
    await second.wait_for("!!document.querySelector('.acc-form-error:not(:empty)')", timeout=10)
    check("log in: a wrong password gets a message that does not say which part was wrong",
          "username or password" in (await second.text(".acc-form-error")).lower())
    await fill(second, {"accPass": PASSWORD})
    await second.eval("document.querySelector('[data-acc-form=\"login\"]').requestSubmit()")
    await second.wait_for("!!document.querySelector('#accountArea .acc-me')", timeout=20)
    await at(second, "#/my-learning", "!!document.querySelector('#myCourses .ml-card')")
    check("log in elsewhere: the course is there on another browser",
          "Object-Oriented Programming" in await second.text("#myCourses"))

    # ---- phone ------------------------------------------------------
    await second.viewport(390, 844, mobile=True)
    await at(second, "#/profile", "!!document.querySelector('#profileBody .acc-hero')")
    await second.screenshot(os.path.join(SHOTS, "account-4-phone.png"), full=True)
    check("phone: the profile does not scroll sideways",
          await second.eval("document.documentElement.scrollWidth - innerWidth") <= 0)

    new = page.errors[errors:] + second.errors
    check("no JavaScript errors", not new, new)


async def main():
    folder = tempfile.mkdtemp()
    server = start_server(os.path.join(folder, "history.db"),
                          env={"NEXORA_COURSES_PATH": os.path.join(folder, "courses.db"),
                               "NEXORA_SECRET_KEY": "test-key-" + "x" * 40,
                               "NEXORA_TEST_SINGLE_LEARNER": "0"})
    one, two = Browser(), Browser()
    try:
        page = await one.page()
        await page.viewport(1400, 900)
        second = await two.page()
        await second.viewport(1400, 900)
        await run(page, second)
    finally:
        one.stop()
        two.stop()
        server.terminate()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
