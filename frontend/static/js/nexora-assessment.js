/* =========================================================
   NEXORA COURSE ASSESSMENTS
   ---------------------------------------------------------
   #/assessment?c=<course>&m=<module>   a module assessment
   #/assessment?c=<course>&final=1      the final course assessment

   The rules come first (what it covers, questions, pass mark, attempts).
   The questions are written for this learner from the lessons they
   studied, in the background (course_assessments.py): the page follows
   the preparation and the learner may leave and come back. Answers are
   graded on the server; the result shows a score per lesson and what to
   revise. Nothing here decides a pass: the server does.
   ========================================================= */

const NexoraAssessment = (() => {

    const $ = id => document.getElementById(id);
    const esc = text => escapeHtml(text);
    const POLL_MS = 2500;

    const page = {
        key: null, course: null, progress: null, kind: null, moduleId: null,
        body: null, answers: {}, index: 0, busy: false, poll: null, started: 0
    };

    const store = {
        get(key) {
            try {
                return JSON.parse(localStorage.getItem(key) || "null");
            }
            catch (error) {
                return null;
            }
        },
        set(key, value) {
            try {
                localStorage.setItem(key, JSON.stringify(value));
            }
            catch (error) {
                // storage blocked: kept in memory only
            }
        },
        clear(key) {
            try {
                localStorage.removeItem(key);
            }
            catch (error) {
                // nothing to clear
            }
        }
    };

    async function api(url, method = "GET", payload) {
        const response = await fetch(url, {
            method, headers: { "Content-Type": "application/json", Accept: "application/json" },
            body: payload === undefined ? undefined : JSON.stringify(payload)
        });
        const body = await response.json().catch(() => null);
        if (!response.ok || !body) {
            const error = new Error((body && (body.error || body.message)) || `Server returned ${response.status}`);
            error.status = response.status;
            throw error;
        }
        return body;
    }

    const courseHref = c => `#/course?c=${encodeURIComponent(c)}`;
    const lessonHref = (c, m, l) => `#/lesson?c=${encodeURIComponent(c)}&m=${encodeURIComponent(m)}&l=${encodeURIComponent(l)}`;
    const openKey = () => `nexora.assessment.${page.key}`;
    const draftKey = quizId => `nexora.assessmentDraft.${quizId}`;

    function setTitle(text) {
        $("pageTitle").textContent = text;
        document.title = `${text} · NEXORA`;
    }

    function stopPolling() {
        clearTimeout(page.poll);
        page.poll = null;
    }

    function module() {
        return page.progress.modules.find(m => m.id === page.moduleId);
    }

    function rules() {
        return page.kind === "final" ? page.course.rules.final_assessment : page.course.rules.module_assessment;
    }

    function title() {
        return page.kind === "final" ? `Final assessment · ${page.course.title}` : `Module assessment · ${module().title}`;
    }


    /* ================= OPEN ================= */

    async function show(params) {
        stopPolling();
        const c = params.get("c");
        const kind = params.get("final") ? "final" : "module";
        const m = kind === "module" ? params.get("m") : null;
        page.key = `${c}/${kind}/${m || ""}`;
        Object.assign(page, { kind, moduleId: m, body: null, answers: {}, index: 0, busy: false });
        const box = $("assessmentPage");
        box.innerHTML = `<p class="lx-muted">Loading the assessment…</p>`;
        const key = page.key;
        try {
            const [course, progress] = await Promise.all([
                api(`/api/v1/courses/${encodeURIComponent(c)}`),
                api(`/api/v1/courses/${encodeURIComponent(c)}/progress`)
            ]);
            if (page.key !== key) {
                return;
            }
            page.course = course;
            page.progress = progress;
            if (kind === "module" && !module()) {
                throw new Error("there is no such module in this course");
            }
            setTitle(kind === "final" ? "Final assessment" : "Module assessment");
            renderFrame();
            // an assessment started earlier (being prepared, or not yet submitted) continues
            const saved = store.get(openKey());
            if (saved && saved.id) {
                try {
                    const body = await api(`/api/v1/courses/${encodeURIComponent(c)}/assessments/${encodeURIComponent(saved.id)}`);
                    if (page.key === key && body.assessment.status !== "submitted") {
                        adopt(body);
                        return;
                    }
                }
                catch (error) {
                    store.clear(openKey());
                }
            }
            renderIntro();
        }
        catch (error) {
            box.innerHTML = `<div class="crs-empty" role="alert"><p>The assessment could not be opened: ${esc(error.message)}</p>
                <a class="btn-secondary" href="${c ? courseHref(c) : "#/courses"}">Back to the course</a></div>`;
        }
    }

    function renderFrame() {
        const c = page.course;
        const r = rules();
        const covered = page.kind === "final"
            ? `<ul class="as-cover">${page.course.modules_detail.map(m => `<li><strong>${esc(m.title)}</strong>
                   <span class="lx-muted">${m.lessons.length} lesson${m.lessons.length === 1 ? "" : "s"}</span></li>`).join("")}</ul>`
            : `<ul class="as-cover">${c.modules_detail.find(m => m.id === page.moduleId).lessons.map(l => `
                   <li><strong>${esc(l.title)}</strong>
                       <ul class="as-objectives">${l.objectives.map(o => `<li>${esc(o)}</li>`).join("")}</ul></li>`).join("")}</ul>`;
        const fa = page.progress.final_assessment;
        $("assessmentPage").innerHTML = `
            <nav class="crs-crumbs" aria-label="Breadcrumb">
                <a href="${courseHref(c.id)}">${esc(c.title)}</a> <span aria-hidden="true">›</span>
                <span>${page.kind === "final" ? "Final assessment" : esc(module().title)}</span>
            </nav>
            <div class="as-layout">
                <section class="card as-main" aria-labelledby="asTitle">
                    <h2 id="asTitle" class="as-title">${esc(title())}</h2>
                    <div id="assessmentBody" class="quiz-body as-body" aria-live="polite"></div>
                </section>
                <aside class="as-side">
                    <section class="card crs-section" aria-labelledby="asRules">
                        <h3 id="asRules" class="lx-title">Rules</h3>
                        <ul class="crs-list as-rules">
                            <li><strong>${r.questions}</strong> multiple-choice questions, one correct answer each</li>
                            <li>Pass mark <strong>${r.pass_percent}%</strong></li>
                            ${page.kind === "final"
                                ? `<li>Up to <strong>${r.max_attempts}</strong> attempts (${fa.attempts_left} left)${r.retry_after_hours
                                       ? `, <strong>${r.retry_after_hours} h</strong> between attempts` : ""}</li>
                                   <li>Passing completes the course</li>`
                                : `<li>No attempt limit; each new attempt asks about other points of your lessons</li>
                                   <li>Passing completes the module and opens what builds on it</li>`}
                            <li>Graded on the server; your score per lesson updates your mastery</li>
                        </ul>
                    </section>
                    <section class="card crs-section" aria-labelledby="asCovers">
                        <h3 id="asCovers" class="lx-title">${page.kind === "final" ? "Covers every module" : "Covers these lessons"}</h3>
                        ${covered}
                    </section>
                </aside>
            </div>`;
    }

    function body() {
        return $("assessmentBody");
    }

    // Why the assessment cannot be taken now, or "" when it can.
    function blocked() {
        if (!page.progress.enrolled) {
            return "Enroll in the course first.";
        }
        if (page.kind === "module") {
            const m = module();
            const status = m.assessment.status;
            if (status === "passed") {
                return `You have passed this assessment${m.assessment.best_percent !== null ? ` (best ${m.assessment.best_percent}%)` : ""}.`;
            }
            if (status !== "available") {
                const left = m.lessons_total - m.lessons_completed;
                return left ? `Complete the module's lessons first: ${left} left.` : "This module is not open yet.";
            }
            return "";
        }
        const fa = page.progress.final_assessment;
        return {
            passed: `You passed the final assessment${fa.best_percent !== null ? ` (best ${fa.best_percent}%)` : ""}.`,
            locked: "The final assessment opens when every module is complete.",
            no_attempts_left: `All ${fa.max_attempts} attempts have been used.`,
            waiting: `Your next attempt opens on ${new Date(fa.next_attempt_at).toLocaleString()}.`
        }[fa.status] || "";
    }

    function renderIntro(message) {
        const reason = blocked();
        body().innerHTML = `
            ${message ? `<p class="as-note as-warn" role="alert">${esc(message)}</p>` : ""}
            <p class="quiz-lead">${page.kind === "final"
                ? "Questions across the whole course, at least one on every module, more on the lessons you found hardest."
                : "A question on each objective of the module's lessons, written from the lessons you studied."}
                Every answer key is checked against your lessons and confirmed by a second, blind answer before you see it.</p>
            ${reason ? `<p class="as-note">${esc(reason)}</p>
                <div class="quiz-actions"><a class="btn-secondary" href="${courseHref(page.course.id)}">Back to the course</a></div>`
                : `<p class="lx-muted">Preparing takes one to a few minutes on this computer. You can keep learning meanwhile
                    and come back: your assessment waits here.</p>
                   <div class="quiz-actions">
                       <button type="button" class="btn-primary" data-as="prepare">Prepare my assessment</button>
                       <a class="btn-secondary" href="${courseHref(page.course.id)}">Back to the course</a>
                   </div>`}`;
    }


    /* ================= PREPARE AND FOLLOW ================= */

    async function prepare(button) {
        if (button) {
            button.disabled = true;
        }
        const key = page.key;
        try {
            const result = await api(`/api/v1/courses/${encodeURIComponent(page.course.id)}/assessments`, "POST",
                                     { kind: page.kind, module_id: page.moduleId });
            if (page.key === key) {
                page.started = Date.now();
                adopt(result);
            }
        }
        catch (error) {
            if (page.key === key) {
                renderIntro(error.message);
            }
        }
    }

    function adopt(result) {
        page.body = result;
        const a = result.assessment;
        store.set(openKey(), { id: a.assessment_id });
        if (a.status === "preparing") {
            renderPreparing();
            stopPolling();
            page.poll = setTimeout(follow, POLL_MS);
        }
        else if (a.status === "failed") {
            store.clear(openKey());
            renderIntro(a.error || "The assessment could not be prepared.");
        }
        else if (result.result) {
            store.clear(openKey());
            renderResult(result.result);
        }
        else if (result.quiz) {
            startTaking(result.quiz);
        }
    }

    async function follow() {
        const key = page.key;
        if (!page.body || $("view-assessment").hidden) {
            return;
        }
        try {
            const result = await api(`/api/v1/courses/${encodeURIComponent(page.course.id)}/assessments/` +
                                     encodeURIComponent(page.body.assessment.assessment_id));
            if (page.key === key) {
                adopt(result);
            }
        }
        catch (error) {
            if (page.key === key) {
                page.poll = setTimeout(follow, POLL_MS * 2);
            }
        }
    }

    function renderPreparing() {
        const a = page.body.assessment;
        const since = Math.round((Date.now() - (page.started || Date.parse(a.created_at) || Date.now())) / 1000);
        body().innerHTML = `
            <div class="quiz-loading" role="status">
                <span class="quiz-spinner" aria-hidden="true"></span>
                <div>
                    <p class="quiz-loading-title">Preparing your assessment
                        <span class="quiz-elapsed">${Math.floor(since / 60)}:${String(since % 60).padStart(2, "0")}</span></p>
                    <p class="quiz-loading-note">${esc(a.progress || "Planning the questions")}. The local model writes a
                        question for each objective; each answer key is checked against your lessons and confirmed by a
                        blind re-answer. You can leave this page and come back.</p>
                </div>
            </div>`;
    }


    /* ================= TAKING ================= */

    function startTaking(quiz) {
        const saved = store.get(draftKey(quiz.id)) || {};
        const answers = {};
        quiz.questions.forEach(q => {
            const choice = (saved.answers || {})[q.id];
            if (Number.isInteger(choice) && choice >= 0 && choice < q.options.length) {
                answers[q.id] = choice;
            }
        });
        page.answers = answers;
        page.index = Math.min(Math.max(0, saved.index || 0), quiz.questions.length - 1);
        renderQuestion();
    }

    function saveDraft() {
        const quiz = page.body && page.body.quiz;
        if (quiz) {
            store.set(draftKey(quiz.id), { answers: page.answers, index: page.index });
        }
    }

    function renderQuestion() {
        const questions = page.body.quiz.questions;
        const q = questions[page.index];
        const answered = questions.filter(item => item.id in page.answers).length;
        const last = page.index === questions.length - 1;
        const busy = page.busy;
        body().innerHTML = `
            <div class="quiz-progress">
                <span class="quiz-count">Question ${page.index + 1} of ${questions.length}</span>
                <ol class="quiz-steps" aria-label="Questions">
                    ${questions.map((item, i) => `
                        <li><button type="button" class="quiz-step${i === page.index ? " current" : ""}${item.id in page.answers ? " done" : ""}"
                            data-as-goto="${i}" aria-label="Question ${i + 1}${item.id in page.answers ? ", answered" : ""}"
                            ${i === page.index ? 'aria-current="step"' : ""} ${busy ? "disabled" : ""}>${i + 1}</button></li>`).join("")}
                </ol>
            </div>
            <fieldset class="quiz-question" ${busy ? "disabled" : ""}>
                <legend>
                    <span class="quiz-tags">
                        <span class="quiz-tag">${esc(q.difficulty.charAt(0).toUpperCase() + q.difficulty.slice(1))}</span>
                        <span class="quiz-tag quiz-tag-concept">${esc(q.concept)}</span>
                    </span>
                    <span class="quiz-q-text">${esc(q.question)}</span>
                </legend>
                <div class="quiz-options">
                    ${q.options.map((option, i) => `
                        <label class="quiz-option${page.answers[q.id] === i ? " chosen" : ""}">
                            <input type="radio" name="as-${esc(q.id)}" value="${i}" ${page.answers[q.id] === i ? "checked" : ""}>
                            <span class="quiz-letter" aria-hidden="true">${String.fromCharCode(65 + i)}</span>
                            <span class="quiz-option-text">${esc(option)}</span>
                        </label>`).join("")}
                </div>
            </fieldset>
            <div class="quiz-nav">
                <button type="button" class="btn-secondary" data-as="prev" ${page.index === 0 || busy ? "disabled" : ""}>Previous</button>
                <span class="quiz-answered" aria-live="polite">${answered} of ${questions.length} answered</span>
                ${last
                    ? `<button type="button" class="btn-primary" data-as="submit" ${answered < questions.length || busy ? "disabled" : ""}>
                           ${busy ? "Submitting…" : "Submit assessment"}</button>`
                    : `<button type="button" class="btn-primary" data-as="next" ${busy ? "disabled" : ""}>Next</button>`}
            </div>
            ${last && answered < questions.length && !busy
                ? `<p class="quiz-hint">Answer every question to submit. Unanswered: ${questions
                    .map((item, i) => item.id in page.answers ? null : i + 1).filter(Boolean).join(", ")}.</p>` : ""}`;
    }

    async function submit() {
        const quiz = page.body.quiz;
        if (page.busy || quiz.questions.some(q => !(q.id in page.answers))) {
            return;
        }
        page.busy = true;
        renderQuestion();
        const key = page.key;
        try {
            const result = await api(`/api/v1/courses/${encodeURIComponent(page.course.id)}/assessments/` +
                                     `${encodeURIComponent(page.body.assessment.assessment_id)}/submit`, "POST",
                                     { answers: page.answers });
            store.clear(draftKey(quiz.id));
            store.clear(openKey());
            NexoraAchievements.refreshChip();
            if (page.key === key) {
                page.busy = false;
                renderResult(result.result);
            }
        }
        catch (error) {
            page.busy = false;
            if (page.key === key) {
                renderQuestion();
                body().insertAdjacentHTML("afterbegin",
                    `<p class="as-note as-warn" role="alert">Your answers were not submitted: ${esc(error.message)}</p>`);
            }
        }
    }


    /* ================= RESULT ================= */

    function renderResult(result) {
        const c = page.course;
        const view = result.progress || page.progress;
        if (result.progress) {
            page.progress = result.progress;
        }
        const next = view.next || {};
        const nextLink = next.kind === "lesson"
            ? `<a class="btn-primary" href="${lessonHref(c.id, next.module_id, next.lesson_id)}">Next: ${esc(next.title)}</a>`
            : next.kind === "final_assessment"
                ? `<a class="btn-primary" href="#/assessment?c=${encodeURIComponent(c.id)}&final=1">Go to the final assessment</a>`
                : next.kind === "module_assessment" && next.module_id !== page.moduleId
                    ? `<a class="btn-primary" href="#/assessment?c=${encodeURIComponent(c.id)}&m=${encodeURIComponent(next.module_id)}">Next module assessment</a>`
                    : "";
        const again = !result.passed && page.kind === "module";
        const fa = view.final_assessment;
        body().innerHTML = `
            <div class="quiz-result as-result">
                <div class="quiz-result-head">
                    <div class="quiz-result-score" tabindex="-1">
                        <span class="quiz-big">${result.correct} / ${result.total}</span>
                        <span class="quiz-pct">${result.accuracy}% correct</span>
                    </div>
                    <div class="quiz-result-topic">
                        <span class="as-verdict ${result.passed ? "as-pass" : "as-fail"}">${result.passed ? "Passed" : "Not passed yet"}</span>
                        <span class="quiz-note">Pass mark ${result.pass_percent}%.
                            ${result.passed
                                ? page.kind === "final" ? "You have completed the course." : "This module is complete."
                                : page.kind === "final"
                                    ? fa.status === "waiting" ? `Next attempt from ${new Date(fa.next_attempt_at).toLocaleString()}.`
                                        : fa.status === "no_attempts_left" ? "No attempts left." : ""
                                    : "Revise the lessons below, then take a new attempt."}
                            ${result.already_submitted ? " Already counted once." : ""}</span>
                    </div>
                </div>

                <h4 class="jr-h4">Your score by lesson</h4>
                <ul class="as-lessons">
                    ${result.lessons.map(l => {
                        const pct = Math.round(100 * l.correct / l.total);
                        return `
                        <li>
                            <span class="as-lesson-name">${esc(l.title)}</span>
                            <span class="jr-score">${l.correct}/${l.total}</span>
                            <span class="jr-meter" aria-hidden="true"><span style="width:${pct}%" class="${pct >= 80 ? "strong" : pct < 60 ? "weak" : ""}"></span></span>
                        </li>`; }).join("")}
                </ul>

                ${result.revise.length ? `
                <div class="as-revise">
                    <h4 class="jr-h4">Revise</h4>
                    <ul>${result.revise.map(r => `<li><a href="${esc(r.href)}">${esc(r.title)}</a>
                        <span class="lx-muted">${r.correct} of ${r.total} correct</span></li>`).join("")}</ul>
                </div>` : ""}

                <details class="quiz-review">
                    <summary>Review the questions and explanations</summary>
                    <ol>
                        ${result.answers.map(a => `
                            <li class="${a.is_correct ? "right" : "wrong"}">
                                <p class="quiz-review-q"><span class="quiz-mark">${a.is_correct ? "Correct" : "Incorrect"}</span>
                                    ${esc(a.question)}</p>
                                <p>Your answer: <strong>${esc(a.options[a.chosen])}</strong>
                                   ${a.is_correct ? "" : ` · Correct answer: <strong>${esc(a.options[a.answer_index])}</strong>`}</p>
                                <p class="quiz-why">${esc(a.explanation)}</p>
                                <p class="quiz-source">Lesson: ${esc(a.concept)}</p>
                            </li>`).join("")}
                    </ol>
                </details>

                <div class="quiz-actions">
                    ${nextLink}
                    ${again ? `<button type="button" class="btn-primary" data-as="prepare">Take a new attempt</button>` : ""}
                    <a class="btn-secondary" href="${courseHref(c.id)}">Back to the course</a>
                </div>
            </div>`;
        const head = body().querySelector(".quiz-result-score");
        if (head) {
            head.focus({ preventScroll: true });
        }
    }


    /* ================= EVENTS ================= */

    function handleClick(event) {
        const goto = event.target.closest("[data-as-goto]");
        if (goto && !page.busy) {
            page.index = Number(goto.dataset.asGoto);
            saveDraft();
            renderQuestion();
            return;
        }
        const button = event.target.closest("[data-as]");
        if (!button || button.disabled) {
            return;
        }
        const action = button.dataset.as;
        if (action === "prepare") {
            prepare(button);
        }
        else if (action === "prev" || action === "next") {
            const count = page.body.quiz.questions.length;
            page.index = Math.min(count - 1, Math.max(0, page.index + (action === "next" ? 1 : -1)));
            saveDraft();
            renderQuestion();
        }
        else if (action === "submit") {
            submit();
        }
    }

    function handleChange(event) {
        const input = event.target;
        if (input.type !== "radio" || !page.body || !page.body.quiz) {
            return;
        }
        const q = page.body.quiz.questions[page.index];
        page.answers[q.id] = Number(input.value);
        saveDraft();
        renderQuestion();
        const chosen = body().querySelector(".quiz-question input:checked");
        if (chosen) {
            chosen.focus({ preventScroll: true });
        }
    }

    function start() {
        const box = $("assessmentPage");
        if (box) {
            box.addEventListener("click", handleClick);
            box.addEventListener("change", handleChange);
        }
    }

    return { start, show, stop: stopPolling };

})();

NexoraAssessment.start();
