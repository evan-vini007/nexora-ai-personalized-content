/* =========================================================
   NEXORA ACCOUNT
   ---------------------------------------------------------
   Guest or account (backend/accounts.py): the Log in / Sign up buttons
   or the account menu at the top right, the dialog that logs in, signs
   up, recovers a password and moves earlier learning into the account,
   and the Profile page (#/profile, GET /api/v1/me/profile).

   Nobody has to sign up: a guest learns with everything saved in this
   browser. After logging in or out the page reloads, so every view shows
   the right learner's data.
   ========================================================= */

const NexoraAccount = (() => {

    const $ = id => document.getElementById(id);
    const esc = text => escapeHtml(text);

    const AVATARS = ["green", "ink", "sky", "amber", "rose", "violet", "teal", "slate"];
    const KIND_NAMES = { module: "Module assessment", final: "Final assessment" };
    const state = { me: null, mode: "login", afterImport: null };

    async function call(url, method = "GET", payload) {
        const response = await fetch(url, {
            method,
            headers: { "Content-Type": "application/json" },
            body: payload === undefined ? undefined : JSON.stringify(payload),
            credentials: "same-origin"
        });
        const body = await response.json().catch(() => null);
        if (!response.ok) {
            const error = new Error((body && body.error) || `Server returned ${response.status}`);
            error.status = response.status;
            error.body = body;
            throw error;
        }
        return body;
    }

    const initials = name => String(name || "?").split(/\s+/).filter(Boolean).slice(0, 2)
        .map(w => w[0].toUpperCase()).join("") || "?";

    function avatar(user, size = "") {
        return `<span class="acc-avatar acc-av-${esc(user.avatar || "green")} ${size}" aria-hidden="true">${esc(initials(user.display_name))}</span>`;
    }

    const day = iso => {
        const d = new Date(iso);
        return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
    };

    function toast(message, kind) {
        if (typeof NexoraApp !== "undefined" && NexoraApp.toast) {
            NexoraApp.toast(message, kind ? { kind } : undefined);
        }
    }


    /* ================= TOP BAR ================= */

    function renderArea() {
        const box = $("accountArea");
        if (!box || !state.me) {
            return;
        }
        if (!state.me.authenticated) {
            box.innerHTML = `
                <button type="button" class="btn-secondary acc-btn" data-acc="login">Log in</button>
                <button type="button" class="btn-primary acc-btn" data-acc="signup">Sign up</button>`;
            return;
        }
        const user = state.me.user;
        box.innerHTML = `
            <div class="acc-menu">
                <button type="button" class="acc-me" data-acc="menu" aria-haspopup="true" aria-expanded="false">
                    ${avatar(user)}
                    <span class="acc-name">${esc(user.display_name)}</span>
                </button>
                <div class="acc-dropdown" role="menu" hidden>
                    <p class="acc-dropdown-head"><strong>${esc(user.display_name)}</strong><span>@${esc(user.username)}</span></p>
                    <a role="menuitem" href="#/profile">Profile</a>
                    <a role="menuitem" href="#/my-learning">My Learning</a>
                    <button type="button" role="menuitem" data-acc="logout">Log out</button>
                </div>
            </div>`;
    }

    function closeMenu() {
        const menu = document.querySelector(".acc-dropdown");
        if (menu && !menu.hidden) {
            menu.hidden = true;
            document.querySelector(".acc-me").setAttribute("aria-expanded", "false");
        }
    }


    /* ================= THE DIALOG ================= */

    function dialog() {
        return $("accountDialog");
    }

    function open(mode) {
        state.mode = mode;
        renderDialog();
        const box = dialog();
        if (!box.open) {
            box.showModal();
        }
        const first = box.querySelector("input");
        if (first) {
            first.focus();
        }
    }

    function close() {
        const box = dialog();
        if (box.open) {
            box.close();
        }
    }

    function field(id, label, type = "text", attrs = "") {
        return `<label class="acc-field"><span>${esc(label)}</span>
            <input id="${id}" name="${id}" type="${type}" ${attrs}>
            <small class="acc-error" data-for="${id}"></small></label>`;
    }

    function renderDialog(extra) {
        const body = $("accountDialogBody");
        const mode = state.mode;
        const tabs = `
            <div class="acc-tabs" role="tablist">
                <button type="button" role="tab" data-acc-mode="login" aria-selected="${mode === "login"}">Log in</button>
                <button type="button" role="tab" data-acc-mode="signup" aria-selected="${mode === "signup"}">Sign up</button>
            </div>`;
        if (mode === "login") {
            body.innerHTML = `${tabs}
                <form class="acc-form" data-acc-form="login" novalidate>
                    ${field("accUser", "Username", "text", 'autocomplete="username" required')}
                    ${field("accPass", "Password", "password", 'autocomplete="current-password" required')}
                    <p class="acc-form-error" role="alert"></p>
                    <button type="submit" class="btn-primary acc-submit">Log in</button>
                    <button type="button" class="acc-link" data-acc-mode="recover">Forgot your password?</button>
                </form>`;
        }
        else if (mode === "signup") {
            body.innerHTML = `${tabs}
                <form class="acc-form" data-acc-form="signup" novalidate>
                    ${field("accName", "Your name (shown on certificates)", "text", 'autocomplete="name" maxlength="60" required')}
                    ${field("accUser", "Username", "text", 'autocomplete="username" maxlength="32" required')}
                    ${field("accPass", "Password (at least 10 characters)", "password", 'autocomplete="new-password" required')}
                    <p class="acc-note">Your learning stays on this NEXORA installation. An account lets you continue on
                        any browser that uses it, and is needed for certificates.</p>
                    <p class="acc-form-error" role="alert"></p>
                    <button type="submit" class="btn-primary acc-submit">Create account</button>
                </form>`;
        }
        else if (mode === "recover") {
            body.innerHTML = `
                <h3 class="acc-title">Reset your password</h3>
                <p class="acc-note">Use one of the recovery codes you saved when you signed up. Each code works once.</p>
                <form class="acc-form" data-acc-form="recover" novalidate>
                    ${field("accUser", "Username", "text", 'autocomplete="username" required')}
                    ${field("accCode", "Recovery code", "text", 'autocomplete="one-time-code" placeholder="xxxx-xxxx-xxxx" required')}
                    ${field("accPass", "New password (at least 10 characters)", "password", 'autocomplete="new-password" required')}
                    <p class="acc-form-error" role="alert"></p>
                    <button type="submit" class="btn-primary acc-submit">Reset password and log in</button>
                    <button type="button" class="acc-link" data-acc-mode="login">Back to log in</button>
                </form>`;
        }
        else if (mode === "codes") {
            const codes = extra.codes;
            body.innerHTML = `
                <h3 class="acc-title">Save your recovery codes</h3>
                <p class="acc-note">NEXORA cannot e-mail you. If you forget your password, one of these codes lets you set
                    a new one. Each works once, and they are shown only now.</p>
                <ol class="acc-codes">${codes.map(c => `<li><code>${esc(c)}</code></li>`).join("")}</ol>
                <div class="acc-row">
                    <button type="button" class="btn-secondary" data-acc="copy-codes">Copy</button>
                    <button type="button" class="btn-secondary" data-acc="download-codes">Download</button>
                    <button type="button" class="btn-primary" data-acc="codes-done">I have saved them</button>
                </div>`;
            body.dataset.codes = codes.join("\n");
        }
        else if (mode === "import") {
            const sources = extra.sources;
            const lines = Object.entries(sources).map(([name, s]) => {
                const m = s.summary;
                const what = [m.courses && `${m.courses} course${m.courses === 1 ? "" : "s"}`,
                              m.lessons_completed && `${m.lessons_completed} lesson${m.lessons_completed === 1 ? "" : "s"} completed`,
                              m.answers && `${m.answers} answer${m.answers === 1 ? "" : "s"}`,
                              m.quizzes && `${m.quizzes} quiz result${m.quizzes === 1 ? "" : "s"}`,
                              m.learning_paths && `${m.learning_paths} learning path${m.learning_paths === 1 ? "" : "s"}`]
                    .filter(Boolean).join(", ");
                return `<label class="acc-source">
                    <input type="checkbox" name="accSource" value="${esc(name)}" checked>
                    <span><strong>${name === "guest" ? "What you did as a guest in this browser"
                        : "Learning saved on this computer before accounts existed"}</strong>
                    <small>${esc(what || "some activity")}${s.conflicts.length ? ` · ${s.conflicts.length} course(s) also in your account: their progress will be combined, keeping the best result of each lesson` : ""}</small></span>
                </label>`;
            }).join("");
            body.innerHTML = `
                <h3 class="acc-title">Bring your earlier learning?</h3>
                <p class="acc-note">Move it into your account, so it is there on any browser. Nothing moves unless you choose it.</p>
                <form class="acc-form" data-acc-form="import">
                    ${lines}
                    <p class="acc-form-error" role="alert"></p>
                    <div class="acc-row">
                        <button type="button" class="btn-secondary" data-acc="skip-import">Not now</button>
                        <button type="submit" class="btn-primary acc-submit">Move it to my account</button>
                    </div>
                </form>`;
        }
    }

    function showErrors(form, error) {
        form.querySelectorAll(".acc-error").forEach(e => { e.textContent = ""; });
        const fieldName = error.body && error.body.field;
        const map = { username: "accUser", password: "accPass", display_name: "accName", current_password: "accPass" };
        const target = fieldName && form.querySelector(`.acc-error[data-for="${map[fieldName] || ""}"]`);
        if (target) {
            target.textContent = error.message;
            form.querySelector(".acc-form-error").textContent = "";
        }
        else {
            form.querySelector(".acc-form-error").textContent = error.message;
        }
    }

    async function submit(form) {
        const kind = form.dataset.accForm;
        const value = id => (form.querySelector(`#${id}`) || {}).value || "";
        const button = form.querySelector(".acc-submit");
        button.disabled = true;
        try {
            if (kind === "login") {
                state.me = await call("/api/v1/auth/login", "POST", { username: value("accUser").trim(), password: value("accPass") });
                afterLogin();
            }
            else if (kind === "signup") {
                const result = await call("/api/v1/auth/signup", "POST", {
                    username: value("accUser").trim(), password: value("accPass"), display_name: value("accName"),
                    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone
                });
                state.me = result;
                state.mode = "codes";
                renderDialog({ codes: result.recovery_codes });
            }
            else if (kind === "recover") {
                state.me = await call("/api/v1/auth/recover", "POST", {
                    username: value("accUser").trim(), recovery_code: value("accCode").trim(), new_password: value("accPass")
                });
                toast(`Password reset. ${state.me.recovery_codes_left} recovery code${state.me.recovery_codes_left === 1 ? "" : "s"} left.`);
                afterLogin();
            }
            else if (kind === "import") {
                const sources = [...form.querySelectorAll("input[name='accSource']:checked")].map(i => i.value);
                if (!sources.length) {
                    finish();
                    return;
                }
                await importData(sources, false, form);
            }
        }
        catch (error) {
            button.disabled = false;
            showErrors(form, error);
        }
    }

    async function importData(sources, confirm, form) {
        try {
            await call("/api/v1/auth/import", "POST", { sources, confirm });
            toast("Your earlier learning is now in your account.");
            finish();
        }
        catch (error) {
            if (error.status === 409 && error.body && error.body.needs_confirmation) {
                const ok = typeof NexoraApp !== "undefined" && NexoraApp.confirmAction
                    ? await NexoraApp.confirmAction("Combine course progress?", error.body.message, "Combine")
                    : window.confirm(error.body.message);
                if (ok) {
                    await importData(sources, true, form);
                }
                else {
                    form.querySelector(".acc-submit").disabled = false;
                }
                return;
            }
            throw error;
        }
    }

    function afterLogin() {
        const sources = (state.me && state.me.import) || {};
        if (Object.keys(sources).length) {
            state.mode = "import";
            renderDialog({ sources });
            return;
        }
        finish();
    }

    // Everything on the page belongs to the learner who was signed in before.
    function finish() {
        close();
        window.location.reload();
    }

    async function logout() {
        try {
            await call("/api/v1/auth/logout", "POST");
        }
        finally {
            window.location.hash = "#/home";
            window.location.reload();
        }
    }

    function handleClick(event) {
        const modeButton = event.target.closest("[data-acc-mode]");
        if (modeButton) {
            state.mode = modeButton.dataset.accMode;
            renderDialog();
            const first = dialog().querySelector("input");
            if (first) {
                first.focus();
            }
            return;
        }
        const button = event.target.closest("[data-acc]");
        if (!button) {
            if (!event.target.closest(".acc-menu")) {
                closeMenu();
            }
            return;
        }
        const action = button.dataset.acc;
        if (action === "login" || action === "signup") {
            open(action);
        }
        else if (action === "menu") {
            const menu = button.parentElement.querySelector(".acc-dropdown");
            menu.hidden = !menu.hidden;
            button.setAttribute("aria-expanded", String(!menu.hidden));
        }
        else if (action === "logout") {
            logout();
        }
        else if (action === "close") {
            close();
        }
        else if (action === "copy-codes") {
            navigator.clipboard.writeText($("accountDialogBody").dataset.codes || "")
                .then(() => toast("Recovery codes copied."), () => toast("Copy did not work; write them down.", "error"));
        }
        else if (action === "download-codes") {
            const blob = new Blob([`NEXORA recovery codes for ${state.me.user.username}\n\n${$("accountDialogBody").dataset.codes}\n`],
                                  { type: "text/plain" });
            const link = Object.assign(document.createElement("a"), {
                href: URL.createObjectURL(blob), download: "nexora-recovery-codes.txt"
            });
            link.click();
            URL.revokeObjectURL(link.href);
        }
        else if (action === "codes-done") {
            if (state.inProfile) {
                state.inProfile = false;
                close();
                return;
            }
            afterLogin();
        }
        else if (action === "skip-import") {
            finish();
        }
    }


    /* ================= PROFILE PAGE ================= */

    function list(items, empty) {
        return items.length ? `<ul class="acc-chips">${items.map(i => `<li>${esc(i)}</li>`).join("")}</ul>`
            : `<p class="lx-muted">${esc(empty)}</p>`;
    }

    async function loadProfile() {
        const box = $("profileBody");
        box.innerHTML = `<p class="lx-muted">Loading…</p>`;
        let p;
        try {
            p = await call("/api/v1/me/profile");
        }
        catch (error) {
            box.innerHTML = `<p class="error-box show">Your profile could not be loaded: ${esc(error.message)}</p>`;
            return;
        }
        const user = p.user;
        const head = user ? `
            <section class="card acc-hero">
                ${avatar(user, "acc-avatar-lg")}
                <div>
                    <h2 class="acc-hero-name">${esc(user.display_name)}</h2>
                    <p class="lx-muted">@${esc(user.username)} · member since ${esc(day(user.created_at))}
                        ${user.timezone ? ` · ${esc(user.timezone)}` : ""}</p>
                </div>
            </section>` : `
            <section class="card acc-hero acc-guest">
                <span class="acc-avatar acc-av-slate acc-avatar-lg" aria-hidden="true">G</span>
                <div>
                    <h2 class="acc-hero-name">Guest learner</h2>
                    <p class="lx-muted">Your learning is saved in this browser. Sign up to keep it on any browser and to earn
                        certificates; you can bring what you did as a guest with you.</p>
                </div>
                <button type="button" class="btn-primary" data-acc="signup">Sign up</button>
            </section>`;

        const next = p.next_action;
        const nextHtml = next.kind === "course"
            ? `<p><strong>${esc(next.title)}:</strong> ${esc(next.reason || "")}</p>
               <a class="btn-primary" href="#/course?c=${encodeURIComponent(next.course_id)}">Continue</a>`
            : next.kind === "topic"
                ? `<p><strong>${esc(next.topic || "")}</strong> ${esc(next.reason || "")}</p>`
                : `<p>${esc(next.reason)}</p><a class="btn-primary" href="#/courses">Explore courses</a>`;

        const courseRow = c => `
            <li class="acc-course">
                <a href="#/course?c=${encodeURIComponent(c.course_id)}">${esc(c.title)}</a>
                <span class="crs-bar" aria-hidden="true"><span style="width:${c.progress.percent}%"></span></span>
                <span class="acc-pct">${c.progress.percent}%</span>
            </li>`;

        const a = p.assessments;
        box.innerHTML = `
            ${head}
            <div class="acc-grid">
                <div class="acc-col">
                    <section class="card acc-card" aria-labelledby="accNext">
                        <h3 id="accNext" class="lx-title">Next</h3>
                        ${nextHtml}
                    </section>
                    <section class="card acc-card" aria-labelledby="accCourses">
                        <h3 id="accCourses" class="lx-title">Courses</h3>
                        ${p.courses.in_progress.length ? `<h4 class="acc-h4">In progress</h4>
                            <ul class="acc-courses">${p.courses.in_progress.map(courseRow).join("")}</ul>` : ""}
                        ${p.courses.completed.length ? `<h4 class="acc-h4">Completed</h4>
                            <ul class="acc-courses">${p.courses.completed.map(courseRow).join("")}</ul>` : ""}
                        ${!p.courses.in_progress.length && !p.courses.completed.length
                            ? `<p class="lx-muted">No courses yet. <a href="#/courses">Explore courses</a></p>` : ""}
                    </section>
                    <section class="card acc-card" aria-labelledby="accAssess">
                        <h3 id="accAssess" class="lx-title">Assessments and quizzes</h3>
                        ${a.answers.total ? `<p class="lx-muted">${a.answers.correct} of ${a.answers.total} quiz answers correct (${a.accuracy}%).</p>` : ""}
                        ${a.course.length || a.quizzes.length ? `<ul class="acc-results">
                            ${a.course.map(r => `<li><span>${esc(KIND_NAMES[r.kind] || r.kind)} · ${esc(r.course)}</span>
                                <strong class="${r.passed ? "acc-pass" : "acc-fail"}">${r.percent}% ${r.passed ? "passed" : "not passed"}</strong>
                                <small>${esc(day(r.submitted_at))}</small></li>`).join("")}
                            ${a.quizzes.map(q => `<li><span>Quiz · ${esc(q.topic || "")}</span>
                                <strong>${q.correct}/${q.total}</strong><small>${esc(day(q.at))}</small></li>`).join("")}
                        </ul>` : `<p class="lx-muted">No quizzes or assessments yet.</p>`}
                    </section>
                    <section class="card acc-card" aria-labelledby="accTopics">
                        <h3 id="accTopics" class="lx-title">Topics</h3>
                        <h4 class="acc-h4">Strong</h4>${list(p.topics.strong, "None yet: topics become strong with quiz results of 80% or more.")}
                        <h4 class="acc-h4">Developing</h4>${list(p.topics.developing, "None.")}
                        <h4 class="acc-h4">Studied, not tested yet</h4>${list(p.topics.untested, "None.")}
                    </section>
                </div>
                <div class="acc-col">
                    <section class="card acc-card" aria-labelledby="accAchieve">
                        <h3 id="accAchieve" class="lx-title">Achievements</h3>
                        <p class="acc-streak"><strong>${p.achievements.streak.current}</strong>-day streak ·
                            longest ${p.achievements.streak.longest}</p>
                        ${p.achievements.badges.length ? `<ul class="acc-badges">${p.achievements.badges.map(b => `
                            <li title="${esc(b.description)}"><svg class="icon" aria-hidden="true"><use href="#i-award"></use></svg>
                                ${esc(b.title)} <small>${esc(day(b.awarded_at))}</small></li>`).join("")}</ul>`
                            : `<p class="lx-muted">No badges yet: they are earned by completing lessons, quizzes and assessments.</p>`}
                        <a class="acc-link-more" href="#/achievements">All achievements →</a>
                    </section>
                    <section class="card acc-card" aria-labelledby="accCerts">
                        <h3 id="accCerts" class="lx-title">Certificates</h3>
                        ${p.certificates.length ? `<ul class="acc-certs">${p.certificates.map(c => `
                            <li><svg class="icon" aria-hidden="true"><use href="#i-award"></use></svg>
                                <span class="acc-cert-text"><a href="#/course?c=${encodeURIComponent(c.course_id)}">${esc(c.course_title)}</a>
                                    <small>${esc(day(c.completed_on))} · ${esc(c.certificate_id)}</small></span>
                                <a class="acc-cert-link" href="${esc(c.pdf_url)}" download aria-label="Download the certificate for ${esc(c.course_title)}">PDF</a>
                                <a class="acc-cert-link" href="${esc(c.verify_path)}" target="_blank" rel="noopener"
                                   aria-label="Verification page for ${esc(c.course_title)}">Verify</a></li>`).join("")}</ul>`
                            : `<p class="lx-muted">No certificates yet: one is issued for each course you complete
                                (every lesson, every module assessment and the final assessment)${user ? "" : " with an account"}.</p>`}
                    </section>
                    <section class="card acc-card" aria-labelledby="accRevise">
                        <h3 id="accRevise" class="lx-title">Areas to revise</h3>
                        ${list(p.revision.topics.concat(p.revision.path_topics.map(t => `${t.topic} (${t.subject})`)),
                               "Nothing flagged: weak quiz and assessment results show up here.")}
                        ${p.revision.repeated_mistakes.length ? `<p class="lx-muted acc-mistakes">Missed more than once:
                            ${p.revision.repeated_mistakes.map(m => esc(m.concept)).join(", ")}</p>` : ""}
                    </section>
                    <section class="card acc-card" aria-labelledby="accActivity">
                        <h3 id="accActivity" class="lx-title">Recent activity</h3>
                        ${p.activity.length ? `<ul class="acc-activity">${p.activity.map(e => `
                            <li><span class="acc-kind">${esc({ lesson: "Lesson completed", question: "Question", quiz: "Quiz" }[e.kind] || e.kind)}</span>
                                <span class="acc-text">${esc(e.kind === "lesson" ? `${e.text} · ${e.course}` : e.kind === "quiz"
                                    ? `${e.topic} · ${e.correct}/${e.total}` : e.text || "")}</span>
                                <small>${esc(day(e.at))}</small></li>`).join("")}</ul>`
                            : `<p class="lx-muted">Nothing yet.</p>`}
                    </section>
                    ${user ? settingsHtml(user) : ""}
                </div>
            </div>`;
    }

    function settingsHtml(user) {
        // the learner's zone (else this browser's) is always listed and chosen: saving the
        // form must never move streak days to whatever zone happens to be first in the list
        let browserZone = "UTC";
        try {
            browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
        }
        catch (error) { /* keep UTC */ }
        const current = user.timezone || browserZone;
        let zones = [];
        try {
            zones = Intl.supportedValuesOf("timeZone");
        }
        catch (error) {
            zones = [];
        }
        if (!zones.includes(current)) {
            zones = [current, ...zones];
        }
        return `
            <section class="card acc-card" aria-labelledby="accSettings">
                <h3 id="accSettings" class="lx-title">Profile settings</h3>
                <form class="acc-form" data-acc-profile novalidate>
                    ${field("profName", "Display name (shown on certificates)", "text", `maxlength="60" value="${esc(user.display_name)}"`)}
                    <fieldset class="acc-avatars"><legend>Avatar colour</legend>
                        ${AVATARS.map(a => `<label><input type="radio" name="profAvatar" value="${a}" ${a === user.avatar ? "checked" : ""}>
                            <span class="acc-avatar acc-av-${a}">${esc(initials(user.display_name))}</span></label>`).join("")}
                    </fieldset>
                    <label class="acc-field"><span>Time zone (used for daily streaks)</span>
                        <select id="profZone">${zones.map(z => `<option ${z === current ? "selected" : ""}>${esc(z)}</option>`).join("")}</select>
                    </label>
                    <p class="acc-form-error" role="alert"></p>
                    <button type="submit" class="btn-primary">Save</button>
                </form>
                <h4 class="acc-h4">Password</h4>
                <form class="acc-form" data-acc-password novalidate>
                    ${field("pwCurrent", "Current password", "password", 'autocomplete="current-password"')}
                    ${field("pwNew", "New password (at least 10 characters)", "password", 'autocomplete="new-password"')}
                    <p class="acc-form-error" role="alert"></p>
                    <button type="submit" class="btn-secondary">Change password</button>
                </form>
                <h4 class="acc-h4">Recovery codes</h4>
                <form class="acc-form" data-acc-codes novalidate>
                    ${field("codesPass", "Password", "password", 'autocomplete="current-password"')}
                    <p class="acc-form-error" role="alert"></p>
                    <button type="submit" class="btn-secondary">Create new recovery codes</button>
                </form>
            </section>`;
    }

    async function handleProfileSubmit(event) {
        const form = event.target;
        if (!form.matches("[data-acc-profile], [data-acc-password], [data-acc-codes]")) {
            return;
        }
        event.preventDefault();
        const button = form.querySelector("button[type='submit']");
        button.disabled = true;
        try {
            if (form.matches("[data-acc-profile]")) {
                state.me = await call("/api/v1/auth/profile", "PUT", {
                    display_name: $("profName").value,
                    avatar: (form.querySelector("input[name='profAvatar']:checked") || {}).value,
                    timezone: $("profZone").value
                });
                renderArea();
                toast("Profile saved.");
                loadProfile();
            }
            else if (form.matches("[data-acc-password]")) {
                await call("/api/v1/auth/password", "POST", { current_password: $("pwCurrent").value, new_password: $("pwNew").value });
                form.reset();
                toast("Password changed. Other browsers are logged out.");
            }
            else {
                const result = await call("/api/v1/auth/recovery-codes", "POST", { password: $("codesPass").value });
                form.reset();
                state.inProfile = true;
                state.mode = "codes";
                renderDialog({ codes: result.recovery_codes });
                dialog().showModal();
            }
        }
        catch (error) {
            showErrors(form, error);
        }
        finally {
            button.disabled = false;
        }
    }


    /* ================= START ================= */

    async function refresh() {
        try {
            state.me = await call("/api/v1/auth/me");
        }
        catch (error) {
            state.me = { authenticated: false, kind: "guest" };
        }
        renderArea();
        document.body.classList.toggle("is-guest", !state.me.authenticated);
        return state.me;
    }

    function start() {
        document.addEventListener("click", handleClick);
        document.addEventListener("keydown", event => {
            if (event.key === "Escape") {
                closeMenu();
            }
        });
        const box = dialog();
        if (box) {
            box.addEventListener("submit", event => {
                const form = event.target.closest("[data-acc-form]");
                if (form) {
                    event.preventDefault();
                    submit(form);
                }
            });
        }
        const profile = $("profileBody");
        if (profile) {
            profile.addEventListener("submit", handleProfileSubmit);
        }
        refresh();
    }

    return { start, refresh, loadProfile, open, me: () => state.me };

})();

NexoraAccount.start();
