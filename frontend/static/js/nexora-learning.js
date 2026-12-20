/* =========================================================
   NEXORA LEARNING INTELLIGENCE
   ---------------------------------------------------------
   The learning loop around the answer pipeline:

     answer -> Test your understanding (quiz card under the answer)
            -> graded on the server -> learner profile, knowledge map
            -> recommended next step (Learning page) -> next answer

   Everything shown comes from the server (backend/learning.py,
   backend/quiz.py): the profile, map and recommendations are derived
   there from recorded questions and quiz results. This file only
   renders them. The answer key never reaches the page before a quiz
   is submitted.

   Browser storage keeps only unsent quiz answers, so a refresh in the
   middle of a quiz does not lose them.
   ========================================================= */

const NexoraLearning = (() => {

    const $ = id => document.getElementById(id);

    const STATE_LABELS = {
        STRONG: "Strong",
        DEVELOPING: "Developing",
        NEEDS_PRACTICE: "Needs practice",
        LEARNING: "Learning",
        NOT_STARTED: "Not started"
    };

    const STATE_HELP = {
        STRONG: "80% or more correct in your last two quizzes on it",
        DEVELOPING: "50-79% correct in your last two quizzes on it",
        NEEDS_PRACTICE: "under 50% correct in your last two quizzes on it",
        LEARNING: "you asked about it; no quiz yet",
        NOT_STARTED: "suggested as a next topic after a quiz; not studied yet"
    };

    // The page calls the first level "Simple" (see the level buttons).
    const LEVEL_NAMES = { beginner: "Simple", intermediate: "Intermediate", advanced: "Advanced" };

    const ACTION_LABELS = {
        revise: "Revise",
        quiz: "Test yourself",
        practice: "Practise again",
        learn_next: "Learn next",
        level_up: "Go deeper",
        start: "Start"
    };

    const DRAFT_PREFIX = "nexora.quizDraft.";

    // What each question tests (quiz.py KINDS).
    const KIND_LABELS = {
        concept: "Concept",
        understanding: "Understanding",
        application: "Application",
        scenario: "Scenario",
        cause_effect: "Cause and effect",
        comparison: "Comparison",
        practical: "Practical use"
    };

    const esc = text => escapeHtml(text);
    const levelName = level => LEVEL_NAMES[level] || (level ? String(level) : "");

    // The app shell (nexora-app.js) loads after this file.
    function app() {
        return typeof NexoraApp === "undefined" ? null : NexoraApp;
    }

    function toast(message, options) {
        const shell = app();
        if (shell && shell.toast) {
            shell.toast(message, options);
        }
    }

    async function api(url, options = {}) {
        const response = await fetch(url, {
            headers: { "Content-Type": "application/json" },
            ...options
        });
        let body = null;
        try {
            body = await response.json();
        }
        catch (error) {
            // not JSON: an HTML error page or a cut-off response
        }
        if (!response.ok || !body) {
            const error = new Error((body && body.message) ||
                (response.ok ? "The server sent an unreadable response." : `Server returned ${response.status}`));
            error.status = response.status;
            error.body = body;
            throw error;
        }
        return body;
    }

    function stateBadge(state, extra = "") {
        if (!state) {
            return "";
        }
        return `<span class="lx-state lx-${state.toLowerCase()} ${extra}" title="${esc(STATE_HELP[state] || "")}">` +
            `<span class="lx-dot" aria-hidden="true"></span>${esc(STATE_LABELS[state] || state)}</span>`;
    }

    function fraction(correct, total) {
        return `${correct}/${total}`;
    }

    function when(iso) {
        const date = new Date(iso);
        if (!iso || Number.isNaN(date.getTime())) {
            return "";
        }
        const today = new Date();
        return date.toDateString() === today.toDateString()
            ? date.toLocaleTimeString(undefined, { timeStyle: "short" })
            : date.toLocaleDateString(undefined, { day: "numeric", month: "short" });
    }

    const draft = {
        get(quizId) {
            try {
                const value = JSON.parse(localStorage.getItem(DRAFT_PREFIX + quizId) || "null");
                return value && typeof value === "object" ? value : null;
            }
            catch (error) {
                return null;
            }
        },
        set(quizId, value) {
            try {
                localStorage.setItem(DRAFT_PREFIX + quizId, JSON.stringify(value));
            }
            catch (error) {
                // storage blocked: answers stay in memory only
            }
        },
        clear(quizId) {
            try {
                localStorage.removeItem(DRAFT_PREFIX + quizId);
            }
            catch (error) {
                // nothing to clear
            }
        }
    };


    /* =====================================================
       QUIZ CARD (under the answer)
       ===================================================== */

    const quiz = {
        prep: null,          // the background preparation of the next quiz (quiz_prep.py)
        prepTimer: null,
        context: null,       // "interactionId:level" being shown
        interaction: null,   // { id, level, topic }
        mode: "hidden",      // hidden | idle | loading | taking | submitting | result | error
        data: null,          // public quiz (no key)
        answers: {},         // question id -> option index
        index: 0,
        result: null,
        error: null,
        started: 0,
        timer: null,
        controller: null,
        topicState: null,
        lastResult: null,    // an earlier result on this answer, shown in the idle state
        keep: null,          // {message, path}: too little to quiz on; learn the next topic
        root: null,          // where the quiz is shown: the card under the answer or the assessment dialog
        assessment: null,    // {pathId, kind}: a cumulative path assessment is being taken
        shown: null          // the answer under which the card is: {full, level}
    };

    function card() {
        return quiz.root || $("quizCard");
    }

    function quizBody() {
        return card().querySelector(".quiz-body");
    }

    function setMode(mode) {
        quiz.mode = mode;
        if (mode !== "loading") {
            clearInterval(quiz.timer);
            quiz.timer = null;
        }
        renderQuiz();
    }

    // Called after every render of an answer (NexoraApp.afterRender).
    // full: the whole interaction; level: the level shown.
    function answerShown(full, level) {

        renderLearnerChip(full);
        quiz.shown = { full, level };
        if (typeof NexoraCourses !== "undefined") {
            NexoraCourses.answerShown(full);
        }
        if (typeof NexoraJourney !== "undefined") {
            NexoraJourney.answerShown(full, level);
        }
        if (quiz.assessment) {
            return;           // the answer card returns when the assessment closes
        }
        if (cardHome.lesson) {
            return;           // the card is on the lesson page; it comes back when the lesson is left
        }
        quizFor(full, level);
    }

    // The quiz card for one answer and level (under the answer, or on the lesson page).
    function quizFor(full, level) {

        const variant = full && full.variants ? full.variants[level] : null;
        const ready = full && full.interaction_id &&
            (variant ? variant.status === "ready" : Boolean(full.content));
        if (!ready) {
            hideQuiz();
            return;
        }

        const context = `${full.interaction_id}:${level}`;
        if (context === quiz.context && quiz.mode !== "hidden") {
            return;       // the same answer re-rendered: keep the quiz where it is
        }

        if (quiz.controller) {
            quiz.controller.abort();
        }
        Object.assign(quiz, {
            context,
            interaction: { id: full.interaction_id, level, topic: full.topic || "" },
            data: null, answers: {}, index: 0, result: null, error: null,
            topicState: null, lastResult: null, controller: null, keep: null, prep: null
        });
        clearTimeout(quiz.prepTimer);
        setMode("idle");
        restore(context);
        refreshPrep(context);

    }

    /* ----- the same card on the lesson page (nexora-lesson.js) ----- */

    const cardHome = { parent: null, next: null, lesson: false };

    // Moves the quiz card into `slot` and shows the quiz of this lesson answer.
    function attachQuiz(slot, full, level) {
        const box = $("quizCard");
        if (!box || !slot) {
            return;
        }
        if (!cardHome.parent) {
            cardHome.parent = box.parentNode;
            cardHome.next = box.nextSibling;
        }
        slot.appendChild(box);
        cardHome.lesson = true;
        if (!quiz.assessment) {
            quizFor(full, level);
            renderQuiz();
        }
    }

    // Before the lesson page redraws: the card waits at home, its quiz kept.
    function parkQuiz() {
        const box = $("quizCard");
        if (box && cardHome.parent && box.parentNode !== cardHome.parent) {
            cardHome.parent.insertBefore(box, cardHome.next);
        }
    }

    // The lesson page was left: the card is the answer page's again.
    function detachQuiz() {
        if (!cardHome.lesson) {
            return;
        }
        parkQuiz();
        cardHome.lesson = false;
        if (quiz.controller) {
            quiz.controller.abort();
        }
        if (quiz.mode === "taking") {
            saveDraft();
        }
        quiz.context = null;
        quiz.mode = "hidden";
        if (quiz.shown) {
            answerShown(quiz.shown.full, quiz.shown.level);
        }
        else {
            renderQuiz();
        }
    }

    function hideQuiz() {
        if (typeof NexoraJourney !== "undefined") {
            NexoraJourney.hide();
        }
        if (typeof NexoraCourses !== "undefined") {
            NexoraCourses.hideBanner();
        }
        quiz.shown = null;
        if (quiz.assessment) {
            return;
        }
        if (quiz.controller) {
            quiz.controller.abort();
        }
        clearTimeout(quiz.prepTimer);
        quiz.context = null;
        setMode("hidden");
    }

    // Whether a checked quiz is ready for this answer (prepared in the
    // background, quiz_prep.py). Read quietly, again every few seconds while
    // it is being prepared: no timer, no spinner; the button just appears.
    const PREP_POLL_MS = 4000;

    async function refreshPrep(context) {
        clearTimeout(quiz.prepTimer);
        if (!quiz.interaction || quiz.assessment) {
            return;
        }
        const { id, level } = quiz.interaction;
        let prep = null;
        try {
            const body = await api(`/learning/quiz/status?interaction_id=${encodeURIComponent(id)}` +
                                   `&level=${encodeURIComponent(level)}`);
            prep = body.prep;
        }
        catch (error) {
            prep = null;          // unknown: no button; asked again below
        }
        if (quiz.context !== context) {
            return;
        }
        const wasReady = quiz.prep && quiz.prep.state === "READY";
        quiz.prep = prep;
        const ready = prep && prep.state === "READY";
        if (ready !== wasReady && (quiz.mode === "idle" || quiz.mode === "result")) {
            renderQuiz();
        }
        const waiting = !prep || ["QUEUED", "PREPARING", "STALE"].includes(prep.state) ||
            (prep.state === "FAILED" && prep.retrying);
        if (waiting) {
            quiz.prepTimer = setTimeout(() => refreshPrep(context), PREP_POLL_MS);
        }
    }

    function quizReady() {
        return Boolean(quiz.prep && quiz.prep.state === "READY");
    }

    // An unfinished quiz on this answer (refresh, reopened from history)
    // continues; a finished one shows its result.
    async function restore(context) {
        const { id, level } = quiz.interaction;
        try {
            const body = await api(`/learning/quiz/latest?interaction_id=${encodeURIComponent(id)}&level=${encodeURIComponent(level)}`);
            if (quiz.context !== context || quiz.mode !== "idle" || !body.quiz) {
                return;
            }
            if (body.result) {
                quiz.lastResult = body.result;
                quiz.data = body.quiz;
                renderQuiz();
            }
            else {
                startTaking(body.quiz);
            }
        }
        catch (error) {
            // no saved quiz state: the idle card stays as it is
        }
    }

    async function requestQuiz(fresh) {

        if (!quiz.interaction || quiz.mode === "loading") {
            return;
        }
        const context = quiz.context;
        const controller = new AbortController();
        quiz.controller = controller;
        quiz.error = null;
        quiz.started = Date.now();
        setMode("loading");
        quiz.timer = setInterval(updateElapsed, 1000);

        try {
            const body = await api("/learning/quiz", {
                method: "POST",
                body: JSON.stringify({
                    interaction_id: quiz.interaction.id,
                    level: quiz.interaction.level,
                    new: Boolean(fresh)
                }),
                signal: controller.signal
            });
            if (quiz.context !== context) {
                return;
            }
            if (body.status === "keep_learning" || body.status === "too_few") {
                // not an error: too few distinct points to test yet
                quiz.keep = body;
                setMode("keep");
                return;
            }
            if (!body.quiz || !Array.isArray(body.quiz.questions) || !body.quiz.questions.length) {
                throw new Error("The quiz arrived without questions.");
            }
            startTaking(body.quiz);
        }
        catch (error) {
            if (quiz.context !== context) {
                return;
            }
            if (error.name === "AbortError") {
                setMode("idle");
                return;
            }
            if (error.status === 409 && error.body && error.body.prep) {
                // not ready after all (the answer changed meanwhile): wait for it again
                quiz.prep = error.body.prep;
                setMode("idle");
                refreshPrep(context);
                return;
            }
            quiz.error = error.message || "The quiz could not be made.";
            setMode("error");
        }
        finally {
            if (quiz.controller === controller) {
                quiz.controller = null;
            }
        }

    }

    function startTaking(data) {
        quiz.data = data;
        quiz.result = null;
        const saved = draft.get(data.id);
        const valid = {};
        if (saved && saved.answers) {
            data.questions.forEach(q => {
                const choice = saved.answers[q.id];
                if (Number.isInteger(choice) && choice >= 0 && choice < q.options.length) {
                    valid[q.id] = choice;
                }
            });
        }
        quiz.answers = valid;
        const index = saved && Number.isInteger(saved.index) ? saved.index : 0;
        quiz.index = Math.min(Math.max(0, index), data.questions.length - 1);
        // a combined quiz first shows what it connected, and the lesson to read
        setMode(data.combined && !Object.keys(valid).length && !(saved && saved.begun) ? "intro" : "taking");
    }

    function saveDraft() {
        if (quiz.data) {
            draft.set(quiz.data.id, { answers: quiz.answers, index: quiz.index, begun: true });
        }
    }

    async function submitQuiz() {

        if (quiz.mode !== "taking" || !quiz.data) {
            return;           // a second click while submitting does nothing
        }
        const unanswered = quiz.data.questions.filter(q => !(q.id in quiz.answers));
        if (unanswered.length) {
            quiz.index = quiz.data.questions.indexOf(unanswered[0]);
            renderQuiz();
            return;
        }

        const context = quiz.context;
        setMode("submitting");
        try {
            const body = await api(`/learning/quiz/${quiz.data.id}/submit`, {
                method: "POST",
                body: JSON.stringify({ answers: quiz.answers })
            });
            draft.clear(quiz.data.id);
            if (quiz.context !== context) {
                return;
            }
            quiz.result = body.result;
            setMode("result");
            refreshPrep(context);        // the next quiz on this answer is being prepared
            if (typeof NexoraJourney !== "undefined") {
                NexoraJourney.pathUpdated(body.result.path);
            }
            const head = card().querySelector(".quiz-result-score");
            if (head) {
                head.focus({ preventScroll: true });
                card().scrollIntoView({ behavior: "smooth", block: "start" });
            }
            learningChanged();
        }
        catch (error) {
            if (quiz.context !== context) {
                return;
            }
            // the answers are kept; the reader can submit again
            setMode("taking");
            toast(`Your answers were not submitted: ${error.message}`, { kind: "error" });
        }

    }

    function updateElapsed() {
        const box = card().querySelector(".quiz-elapsed");
        if (!box) {
            return;
        }
        const seconds = Math.round((Date.now() - quiz.started) / 1000);
        box.textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
    }

    function renderQuiz() {

        const box = card();
        if (!box) {
            return;
        }
        box.hidden = quiz.mode === "hidden";
        if (box.hidden) {
            return;
        }

        const body = quizBody();
        const levelText = quiz.interaction ? levelName(quiz.interaction.level).toLowerCase() : "";
        if (!quiz.assessment && $("quizTitle")) {
            $("quizTitle").textContent = quiz.data && quiz.data.combined && quiz.mode !== "idle"
                ? "Combined assessment" : "Test your understanding";
        }

        if (quiz.mode === "intro") {
            renderCombinedIntro(body);
            return;
        }

        if (quiz.mode === "idle") {
            const last = quiz.lastResult;
            if (!last && !quizReady()) {
                box.hidden = true;        // no quiz ready yet: nothing to show, nothing to wait for
                return;
            }
            body.innerHTML = `
                <p class="quiz-lead">
                    5 to 8 multiple-choice questions on different points of this ${esc(levelText)} answer
                    (more only when the answer covers more; a short quiz of 3 or 4 when only those passed every
                    check). Your result updates your learning profile
                    and knowledge map, and decides what NEXORA recommends next.
                </p>
                ${last ? `
                <div class="quiz-last">
                    <span class="quiz-last-score">${fraction(last.correct, last.total)}</span>
                    <span>Your last quiz on this answer (${esc(when(last.submitted_at))})
                        ${last.state_after ? `· topic now ${stateBadge(last.state_after)}` : ""}</span>
                    <button type="button" class="btn-small" data-quiz="review">Review it</button>
                </div>` : ""}
                ${quizReady() ? `
                <div class="quiz-actions">
                    <button type="button" class="btn-primary" data-quiz="start">
                        <svg class="icon" aria-hidden="true"><use href="#i-target"></use></svg>
                        ${last ? "Take a new quiz" : "Test your understanding"}
                    </button>
                </div>` : ""}`;
            return;
        }

        if (quiz.mode === "keep") {
            renderKeepLearning(body);
            return;
        }

        if (quiz.mode === "loading" && quiz.assessment) {
            body.innerHTML = `
                <div class="quiz-loading" role="status">
                    <span class="quiz-spinner" aria-hidden="true"></span>
                    <div>
                        <p class="quiz-loading-title">Building your assessment <span class="quiz-elapsed">0:00</span></p>
                        <p class="quiz-loading-note">
                            A question for each topic you studied on this path, and extra ones on the topics you found
                            hardest. Each answer key is checked against what you learned and confirmed by a blind
                            re-answer. This takes up to about a minute and a half.
                        </p>
                    </div>
                </div>
                <div class="quiz-actions">
                    <button type="button" class="btn-secondary" data-quiz="cancel">Cancel</button>
                </div>`;
            updateElapsed();
            return;
        }

        if (quiz.mode === "loading") {
            // the quiz was prepared and checked in advance (quiz_prep.py):
            // opening only reads it, so no timer and no estimate
            body.innerHTML = `<p class="quiz-lead" role="status">Opening your quiz…</p>`;
            return;
        }

        if (quiz.mode === "error") {
            body.innerHTML = `
                <div class="quiz-error" role="alert">
                    <svg class="icon" aria-hidden="true"><use href="#i-alert"></use></svg>
                    <p>${esc(quiz.error)}</p>
                </div>
                <div class="quiz-actions">
                    <button type="button" class="btn-secondary" data-quiz="${quiz.assessment ? "retry" : "start"}">Try again</button>
                </div>`;
            return;
        }

        if (quiz.mode === "taking" || quiz.mode === "submitting") {
            renderQuestion(body);
            return;
        }

        if (quiz.mode === "result") {
            renderResult(body, quiz.result);
        }

    }

    function renderQuestion(body) {

        const questions = quiz.data.questions;
        const q = questions[quiz.index];
        const answered = questions.filter(item => item.id in quiz.answers).length;
        const last = quiz.index === questions.length - 1;
        const busy = quiz.mode === "submitting";
        const kind = KIND_LABELS[q.kind] || (q.type === "true_false" ? "True or false" : "Choose one");

        body.innerHTML = `
            ${quiz.data.adaptation ? `<p class="quiz-adapt">${esc(quiz.data.adaptation)}</p>` : ""}
            <div class="quiz-progress">
                <span class="quiz-count">Question ${quiz.index + 1} of ${questions.length}</span>
                <ol class="quiz-steps" aria-label="Questions">
                    ${questions.map((item, i) => `
                        <li><button type="button" class="quiz-step${i === quiz.index ? " current" : ""}${item.id in quiz.answers ? " done" : ""}"
                            data-quiz-goto="${i}" aria-label="Question ${i + 1}${item.id in quiz.answers ? ", answered" : ""}"
                            ${i === quiz.index ? 'aria-current="step"' : ""} ${busy ? "disabled" : ""}>${i + 1}</button></li>`).join("")}
                </ol>
            </div>
            <fieldset class="quiz-question" ${busy ? "disabled" : ""}>
                <legend>
                    <span class="quiz-tags">
                        <span class="quiz-tag">${esc(kind)}</span>
                        <span class="quiz-tag">${esc(q.difficulty.charAt(0).toUpperCase() + q.difficulty.slice(1))}</span>
                        ${q.concept ? `<span class="quiz-tag quiz-tag-concept">${esc(q.concept)}</span>` : ""}
                    </span>
                    <span class="quiz-q-text">${esc(q.question)}</span>
                </legend>
                <div class="quiz-options">
                    ${q.options.map((option, i) => `
                        <label class="quiz-option${quiz.answers[q.id] === i ? " chosen" : ""}">
                            <input type="radio" name="quiz-${esc(q.id)}" value="${i}" ${quiz.answers[q.id] === i ? "checked" : ""}>
                            <span class="quiz-letter" aria-hidden="true">${String.fromCharCode(65 + i)}</span>
                            <span class="quiz-option-text">${esc(option)}</span>
                        </label>`).join("")}
                </div>
            </fieldset>
            <div class="quiz-nav">
                <button type="button" class="btn-secondary" data-quiz="prev" ${quiz.index === 0 || busy ? "disabled" : ""}>Previous</button>
                <span class="quiz-answered" aria-live="polite">${answered} of ${questions.length} answered</span>
                ${last
                    ? `<button type="button" class="btn-primary" data-quiz="submit" ${answered < questions.length || busy ? "disabled" : ""}>
                           ${busy ? "Submitting…" : "Submit quiz"}</button>`
                    : `<button type="button" class="btn-primary" data-quiz="next" ${busy ? "disabled" : ""}>Next</button>`}
            </div>
            ${last && answered < questions.length && !busy
                ? `<p class="quiz-hint">Answer every question to submit. Unanswered: ${questions
                    .map((item, i) => item.id in quiz.answers ? null : i + 1).filter(Boolean).join(", ")}.</p>`
                : ""}`;

    }

    function recommendationHtml(rec, compact = false) {
        if (!rec) {
            return "";
        }
        return `
            <div class="lx-rec${compact ? " lx-rec-compact" : ""}">
                <span class="lx-rec-action lx-act-${esc(rec.action)}">${esc(ACTION_LABELS[rec.action] || rec.action)}</span>
                <div class="lx-rec-text">
                    ${rec.topic ? `<strong>${esc(rec.topic)}</strong>` : ""}
                    ${rec.level ? `<span class="lx-rec-level">${esc(levelName(rec.level))} level</span>` : ""}
                    <p>${esc(rec.reason)}</p>
                </div>
                ${recActions(rec)}
            </div>`;
    }

    function recActions(rec) {
        const buttons = [];
        if (rec.action === "start") {
            buttons.push(`<a class="btn-small" href="#/ask">Ask a question</a>`);
        }
        if (rec.interaction_id && ["revise", "quiz", "practice"].includes(rec.action)) {
            buttons.push(`<button type="button" class="btn-small" data-lx="open" data-id="${esc(rec.interaction_id)}">
                ${rec.action === "revise" ? "Review the answer" : "Open the answer"}</button>`);
        }
        if (rec.topic && ["learn_next", "level_up", "revise"].includes(rec.action)) {
            buttons.push(`<button type="button" class="btn-small" data-lx="ask" data-topic="${esc(rec.topic)}"
                data-level="${esc(rec.level || "")}">Ask about it${rec.level ? ` (${esc(levelName(rec.level))})` : ""}</button>`);
        }
        return buttons.length ? `<div class="lx-rec-actions">${buttons.join("")}</div>` : "";
    }

    // A combined quiz: this answer and its connected topic, in one quiz.
    function renderCombinedIntro(body) {
        const c = quiz.data.combined;
        const current = c.current.name;
        const next = c.connected;
        const paragraphs = String(next.lesson || "").match(/[^.!?]+[.!?]+(\s|$)/g) || [next.lesson || ""];
        const half = Math.ceil(paragraphs.length / 2);
        const checked = next.verification && next.verification.claims
            ? ` · ${next.verification.claims} claim${next.verification.claims === 1 ? "" : "s"} checked` +
              (next.verification.removed ? `, ${next.verification.removed} unsupported sentence${next.verification.removed === 1 ? "" : "s"} removed` : "")
            : "";
        body.innerHTML = `
            <div class="cq-intro">
                <p class="cq-eyebrow">Your topic connects to another concept</p>
                <p class="cq-flow"><span class="cq-chip">${esc(current)}</span>
                    <span class="cq-arrow" aria-label="connects to">→</span>
                    <span class="cq-chip cq-chip-next">${esc(next.name)}</span></p>
                ${next.reason ? `<p class="cq-why">${esc(next.reason)}</p>` : ""}
                <p class="quiz-lead">To give you a meaningful assessment, NEXORA connected this topic with
                    <strong>${esc(next.name)}</strong>. Read it first: the assessment covers both.</p>
                <details class="cq-lesson" open>
                    <summary>${esc(next.name)}</summary>
                    <p>${esc(paragraphs.slice(0, half).join(" ").trim())}</p>
                    ${paragraphs.length > 1 ? `<p>${esc(paragraphs.slice(half).join(" ").trim())}</p>` : ""}
                    <p class="cq-source">Source: ${esc(next.source || "")}${esc(checked)}</p>
                </details>
                ${c.second ? `
                <details class="cq-lesson" open>
                    <summary>${esc(c.second.name)}</summary>
                    ${c.second.reason ? `<p><em>${esc(c.second.reason)}</em></p>` : ""}
                    <p>${esc(c.second.lesson || "")}</p>
                    <p class="cq-source">Source: ${esc(c.second.source || "")}</p>
                </details>` : ""}
                <div class="cq-assess">
                    <div>
                        <span class="cq-label">Combined assessment</span>
                        <strong>${esc(current)} + ${esc(next.name)}${c.second ? ` + ${esc(c.second.name)}` : ""}</strong>
                    </div>
                    <span class="cq-count">${quiz.data.questions.length} questions</span>
                    <button type="button" class="btn-primary" data-quiz="begin">Start assessment</button>
                </div>
            </div>`;
    }

    // No quiz could be made: the actual reason (too few facts in the answer,
    // too few questions that passed the checks, too few topics studied for
    // an assessment), with the learning path only as a place to go on from.
    function renderKeepLearning(body) {
        const keep = quiz.keep || {};
        const view = keep.path ||
            (quiz.interaction && typeof NexoraJourney !== "undefined" ? NexoraJourney.viewFor(quiz.interaction.id) : null);
        const lead = keep.status === "too_few" && keep.message
            ? keep.message
            : quiz.assessment
                ? "This assessment covers the topics you have studied on this path. Learn the next connected " +
                  "topic and NEXORA will assess them together."
                : "Continue with the next connected topic: NEXORA will assess them together.";
        const title = keep.status === "too_few" ? "No quiz from this yet" : "Keep learning";
        const retry = keep.status === "too_few" && keep.reason === "unverified"
            && (!quiz.assessment || quiz.assessment.weak)
            ? `<p><button type="button" class="btn-secondary" data-quiz="${quiz.assessment ? "retry" : "new"}">Try again</button></p>`
            : "";
        body.innerHTML = `
            <div class="jr-keep">
                <p class="jr-keep-title">${esc(title)}</p>
                <p class="quiz-lead">${esc(lead)}</p>
                ${retry}
                ${view && typeof NexoraJourney !== "undefined"
                    ? NexoraJourney.recommendationHtml(view, { title: "Recommended next topic" })
                    : `<p class="quiz-lead">Your learning path for this subject appears below the answer; its
                        recommended next topic is the best place to continue.</p>`}
            </div>`;
    }

    // A cumulative assessment's result: per topic, mastery, what next.
    function renderAssessmentResult(body, result) {
        const view = result.path;
        const byName = {};
        (result.concepts || []).forEach(c => { byName[c.name] = c; });
        const tested = view ? view.topics.filter(t => byName[t.name]) : [];
        const weak = tested.filter(t => t.weak);
        body.innerHTML = `
            <div class="quiz-result">
                <div class="quiz-result-head">
                    <div class="quiz-result-score" tabindex="-1">
                        <span class="quiz-big">${result.correct} / ${result.total}</span>
                        <span class="quiz-pct">${result.accuracy}% correct</span>
                    </div>
                    <div class="quiz-result-topic">
                        <span class="quiz-result-label">${esc(quiz.data.assessment_label || "Assessment")} · ${esc(result.topic)}</span>
                        ${view ? `<span class="quiz-note">Path progress ${view.progress.percent}% ·
                            ${view.progress.learned} of ${view.progress.total} topics</span>` : ""}
                    </div>
                </div>

                ${tested.length ? `
                <h4 class="jr-h4">Mastery by topic</h4>
                <ul class="jr-result-topics">
                    ${tested.map(t => `
                        <li>
                            <span class="jr-topic-name">${esc(t.name)}</span>
                            <span class="jr-score">${byName[t.name].correct}/${byName[t.name].total}</span>
                            ${t.mastery !== null ? `<span class="jr-meter" aria-hidden="true"><span style="width:${Math.round(t.mastery * 100)}%"
                                class="${t.mastery >= 0.8 ? "strong" : t.weak ? "weak" : ""}"></span></span>` : ""}
                            <span class="jr-result-mastery">${t.mastery !== null
                                ? `${t.mastery >= 0.8 ? "Mastered" : t.weak ? "Needs revision" : "Developing"} · ${Math.round(t.mastery * 100)}%`
                                : ""}</span>
                        </li>`).join("")}
                </ul>
                <p class="jr-muted jr-method">Mastery weighs your recent results most (0.7 decay per older result) and
                    starts from your level; below 60% a topic is marked for revision.</p>` : ""}

                ${weak.length ? `<p class="quiz-mastery">To revise: <strong>${weak.map(t => esc(t.name)).join(", ")}</strong>.</p>` : ""}

                ${view ? NexoraJourney.recommendationHtml(view, { title: "Recommended next" }) : ""}

                <details class="quiz-review">
                    <summary>Review the questions</summary>
                    <ol>
                        ${result.answers.map(a => `
                            <li class="${a.is_correct ? "right" : "wrong"}">
                                <p class="quiz-review-q">
                                    <span class="quiz-mark">${a.is_correct ? "Correct" : "Incorrect"}</span>
                                    ${esc(a.question)}
                                </p>
                                <p>Your answer: <strong>${esc(a.options[a.chosen])}</strong>
                                   ${a.is_correct ? "" : ` · Correct answer: <strong>${esc(a.options[a.answer_index])}</strong>`}</p>
                                <p class="quiz-why">${esc(a.explanation)}</p>
                            </li>`).join("")}
                    </ol>
                </details>

                <div class="quiz-actions">
                    <button type="button" class="btn-secondary" data-quiz="close">Back to my path</button>
                </div>
            </div>`;
    }

    function renderResult(body, result) {

        if ((quiz.assessment && !quiz.assessment.weak) || (quiz.data && quiz.data.path_id)) {
            renderAssessmentResult(body, result);
            return;
        }

        const transition = result.state_before && result.state_after && result.state_before !== result.state_after
            ? `${stateBadge(result.state_before)} <span class="lx-arrow" aria-label="changed to">→</span> ${stateBadge(result.state_after)}`
            : stateBadge(result.state_after);
        const recs = (result.recommendations || []).slice(0, 2);

        body.innerHTML = `
            <div class="quiz-result">
                <div class="quiz-result-head">
                    <div class="quiz-result-score" tabindex="-1">
                        <span class="quiz-big">${result.correct} / ${result.total}</span>
                        <span class="quiz-pct">${result.accuracy}% correct</span>
                    </div>
                    <div class="quiz-result-topic">
                        <span class="quiz-result-label">${quiz.data && quiz.data.combined
                            ? `Combined assessment · ${esc(quiz.data.combined.current.name)} + ${esc(quiz.data.combined.connected.name)}`
                            : esc(result.topic)}</span>
                        <span class="quiz-transition">${transition}</span>
                        ${result.already_submitted ? `<span class="quiz-note">Already counted once in your profile (${esc(when(result.submitted_at))}).</span>` : ""}
                    </div>
                </div>

                <div class="quiz-areas">
                    <div>
                        <h4>Strong areas</h4>
                        ${result.strong_concepts.length
                            ? `<ul class="quiz-list quiz-good">${result.strong_concepts.map(c => `<li>${esc(c)}</li>`).join("")}</ul>`
                            : `<p class="quiz-none">None in this quiz.</p>`}
                    </div>
                    <div>
                        <h4>Needs practice</h4>
                        ${result.weak_concepts.length
                            ? `<ul class="quiz-list quiz-weak">${result.weak_concepts.map(c => `<li>${esc(c)}</li>`).join("")}</ul>`
                            : `<p class="quiz-none">Nothing missed.</p>`}
                    </div>
                </div>

                ${result.mastery_update && result.mastery_update.mastery !== null ? `
                <p class="quiz-mastery">Your ${esc(result.mastery_update.topic)} mastery is now
                   <strong>${Number(result.mastery_update.mastery).toFixed(2)}</strong>
                   (${esc(result.mastery_update.state.replace("_", " "))}).
                   <a href="#/path">See your learning path</a></p>` : ""}

                ${result.path && typeof NexoraJourney !== "undefined"
                    ? `<div class="quiz-recs">${NexoraJourney.recommendationHtml(result.path, { title: "Recommended next" })}</div>`
                    : recs.length ? `<div class="quiz-recs"><h4>Recommended next</h4>${recs.map(r => recommendationHtml(r, true)).join("")}</div>` : ""}

                <details class="quiz-review">
                    <summary>Review the questions</summary>
                    <ol>
                        ${result.answers.map(a => `
                            <li class="${a.is_correct ? "right" : "wrong"}">
                                <p class="quiz-review-q">
                                    <span class="quiz-mark">${a.is_correct ? "Correct" : "Incorrect"}</span>
                                    ${esc(a.question)}
                                </p>
                                <p>Your answer: <strong>${esc(a.options[a.chosen])}</strong>
                                   ${a.is_correct ? "" : ` · Correct answer: <strong>${esc(a.options[a.answer_index])}</strong>`}</p>
                                <p class="quiz-why">${esc(a.explanation)}</p>
                                ${a.source ? `<p class="quiz-source">From the answer: “${esc(a.source)}”</p>` : ""}
                            </li>`).join("")}
                    </ol>
                </details>

                <div class="quiz-actions">
                    ${quizReady() ? `<button type="button" class="btn-primary" data-quiz="new">New quiz on this answer</button>` : ""}
                    <button type="button" class="btn-secondary" data-quiz="back">${cardHome.lesson ? "Back to the lesson" : "Back to the answer"}</button>
                    <a class="btn-secondary" href="#/learning">Open my learning profile</a>
                </div>
            </div>`;

    }

    function handleQuizClick(event) {

        const goto = event.target.closest("[data-quiz-goto]");
        if (goto && quiz.mode === "taking") {
            quiz.index = Number(goto.dataset.quizGoto);
            saveDraft();
            renderQuiz();
            focusQuestion();
            return;
        }

        const button = event.target.closest("[data-quiz]");
        if (!button || button.disabled) {
            return;
        }

        switch (button.dataset.quiz) {
            case "start":
                requestQuiz(Boolean(quiz.lastResult));
                break;
            case "new":
                requestQuiz(true);
                break;
            case "begin":
                saveDraft();
                setMode("taking");
                focusQuestion();
                break;
            case "retry":
                if (quiz.assessment) {
                    requestAssessment(true);
                }
                break;
            case "close":
                closeAssessment();
                break;
            case "cancel":
                if (quiz.controller) {
                    quiz.controller.abort();
                }
                break;
            case "review":
                if (quiz.lastResult) {
                    quiz.result = quiz.lastResult;
                    setMode("result");
                }
                break;
            case "prev":
                quiz.index = Math.max(0, quiz.index - 1);
                saveDraft();
                renderQuiz();
                focusQuestion();
                break;
            case "next":
                quiz.index = Math.min(quiz.data.questions.length - 1, quiz.index + 1);
                saveDraft();
                renderQuiz();
                focusQuestion();
                break;
            case "submit":
                submitQuiz();
                break;
            case "back": {
                const answer = document.querySelector(cardHome.lesson ? "#lessonContent" : ".answer-card");
                if (answer) {
                    answer.scrollIntoView({ behavior: "smooth", block: "start" });
                }
                break;
            }
            default:
                break;
        }

    }

    /* ================= PATH ASSESSMENTS (dialog) ================= */

    function dialog() {
        return $("assessDialog");
    }

    // A quiz on what the learner got wrong on a topic (POST /learning/quiz/weak),
    // in the assessment dialog.
    function openWeakQuiz(topic) {
        const box = dialog();
        if (!box) {
            return;
        }
        if (quiz.controller) {
            quiz.controller.abort();
        }
        if (quiz.mode === "taking") {
            saveDraft();
        }
        quiz.root = box;
        quiz.assessment = { weak: topic, kind: "weak" };
        quiz.context = `weak:${topic}`;
        Object.assign(quiz, { data: null, answers: {}, index: 0, result: null, error: null, keep: null });
        $("assessTitle").textContent = `Weak points · ${topic}`;
        $("assessSub").textContent = "";
        if (!box.open) {
            box.showModal();
        }
        requestAssessment(true);
    }

    function openAssessment(pathId, kind, fresh) {
        const box = dialog();
        if (!box) {
            return;
        }
        if (quiz.controller) {
            quiz.controller.abort();      // an answer quiz being written; its card restores later
        }
        if (quiz.mode === "taking") {
            saveDraft();
        }
        quiz.root = box;
        quiz.assessment = { pathId, kind };
        quiz.context = `assessment:${pathId}:${kind}`;
        Object.assign(quiz, { data: null, answers: {}, index: 0, result: null, error: null, keep: null });
        $("assessTitle").textContent = "Assessment";
        $("assessSub").textContent = "";
        if (!box.open) {
            box.showModal();
        }
        requestAssessment(fresh);
    }

    async function requestAssessment(fresh) {
        const { pathId, kind } = quiz.assessment;
        const context = quiz.context;
        const controller = new AbortController();
        quiz.controller = controller;
        quiz.error = null;
        quiz.started = Date.now();
        setMode("loading");
        quiz.timer = setInterval(updateElapsed, 1000);
        try {
            const weak = quiz.assessment.weak;
            const body = weak
                ? await api("/learning/quiz/weak", {
                    method: "POST", body: JSON.stringify({ topic: weak }), signal: controller.signal })
                : await api(`/learning/paths/${encodeURIComponent(pathId)}/assessment`, {
                    method: "POST",
                    body: JSON.stringify({ kind, new: Boolean(fresh) }),
                    signal: controller.signal
                });
            if (quiz.context !== context) {
                return;
            }
            if (body.status === "keep_learning" || body.status === "too_few") {
                quiz.keep = body;
                setMode("keep");
                return;
            }
            $("assessTitle").textContent = body.quiz.assessment_label || "Assessment";
            $("assessSub").textContent = body.quiz.weak_review
                ? `${body.quiz.questions.length} questions on what you answered wrongly before, asked another way`
                : `${body.quiz.topic} · ${body.quiz.questions.length} questions on the topics you studied`;
            if (body.result) {
                quiz.data = body.quiz;
                quiz.result = body.result;
                setMode("result");
                return;
            }
            startTaking(body.quiz);
        }
        catch (error) {
            if (quiz.context !== context || error.name === "AbortError") {
                if (quiz.context === context) {
                    closeAssessment();
                }
                return;
            }
            if (error.status === 409 && error.body) {
                // locked: what unlocks it, and the next topic
                const m = error.body.milestone;
                const rec = error.body.recommendation;
                quiz.error = `${m.label} unlocks after ${m.topics_needed} more topic${m.topics_needed === 1 ? "" : "s"}.` +
                    (rec && rec.topic ? ` Recommended next: ${rec.topic}. ${rec.reason}` : "");
            }
            else {
                quiz.error = error.message || "The assessment could not be made.";
            }
            setMode("error");
        }
        finally {
            if (quiz.controller === controller) {
                quiz.controller = null;
            }
        }
    }

    function closeAssessment() {
        if (!quiz.assessment) {
            return;
        }
        if (quiz.controller) {
            quiz.controller.abort();
        }
        const finished = quiz.mode === "result";
        quiz.assessment = null;
        quiz.root = null;
        quiz.context = null;
        clearInterval(quiz.timer);
        quiz.timer = null;
        const box = dialog();
        if (box && box.open) {
            box.close();
        }
        // the card under the answer comes back as it was (its unfinished quiz restores)
        quiz.mode = "hidden";
        if (quiz.shown) {
            answerShown(quiz.shown.full, quiz.shown.level);
        }
        else {
            renderQuiz();
        }
        if (finished) {
            learningChanged();
            if (typeof NexoraJourney !== "undefined") {
                NexoraJourney.loadPage();
            }
        }
    }

    function focusQuestion() {
        const legend = card().querySelector(".quiz-question input:checked") ||
            card().querySelector(".quiz-question input");
        if (legend) {
            legend.focus({ preventScroll: true });
        }
    }

    function handleQuizChange(event) {
        const input = event.target;
        if (input.type !== "radio" || quiz.mode !== "taking") {
            return;
        }
        const q = quiz.data.questions[quiz.index];
        quiz.answers[q.id] = Number(input.value);
        saveDraft();
        // Keyboard users move between options with the arrow keys:
        // re-rendering would lose their place, so only the marks change.
        card().querySelectorAll(".quiz-option").forEach(label => {
            label.classList.toggle("chosen", label.querySelector("input").checked);
        });
        const answered = quiz.data.questions.filter(item => item.id in quiz.answers).length;
        const count = card().querySelector(".quiz-answered");
        if (count) {
            count.textContent = `${answered} of ${quiz.data.questions.length} answered`;
        }
        const step = card().querySelector(`.quiz-step[data-quiz-goto="${quiz.index}"]`);
        if (step) {
            step.classList.add("done");
        }
        const submit = card().querySelector('[data-quiz="submit"]');
        if (submit) {
            submit.disabled = answered < quiz.data.questions.length;
            const hint = card().querySelector(".quiz-hint");
            if (hint && !submit.disabled) {
                hint.remove();
            }
        }
    }

    // The answer header says when the learner's quiz record shaped the answer.
    function renderLearnerChip(full) {
        const chip = $("resultLearner");
        if (!chip) {
            return;
        }
        const learner = full && full.preferences ? full.preferences.learner : null;
        const weak = learner && Array.isArray(learner.weak_concepts) ? learner.weak_concepts : [];
        const simpler = learner && learner.state === "NEEDS_PRACTICE";
        const deeper = learner && learner.state === "STRONG" && (learner.quizzes || 0) >= 2;
        chip.hidden = !(learner && (simpler || deeper || weak.length || (learner.strong_concepts || []).length));
        if (!chip.hidden) {
            chip.textContent = "Adapted to your quiz results";
            const parts = [];
            if (simpler) {
                parts.push("simpler, with more examples (recent results were weak)");
            }
            if (deeper) {
                parts.push("a little deeper (recent results were strong)");
            }
            if (weak.length) {
                parts.push(`extra care on what you missed: ${weak.join(", ")}`);
            }
            chip.title = `${learner.topic}: ${parts.join("; ") || "shorter on what you already know well"}`;
        }
    }


    /* =====================================================
       LEARNING PAGE
       ===================================================== */

    const page = { data: null, loading: false, open: new Set(), stale: true };

    // A quiz result or a new answer changed the learning data.
    function learningChanged() {
        if (typeof NexoraAchievements !== "undefined") {
            NexoraAchievements.refreshChip();      // a submitted quiz is a learning activity
        }
        page.stale = true;
        const shell = app();
        if (shell && shell.currentView && shell.currentView() === "learning") {
            loadPage();
        }
    }

    async function loadPage() {

        if (page.loading) {
            return;
        }
        page.loading = true;
        $("learningError").textContent = "";
        $("learningError").classList.remove("show");
        if (!page.data) {
            $("learningStatus").textContent = "Loading your learning profile…";
        }

        try {
            const body = await api("/learning");
            page.data = body;
            page.stale = false;
            renderPage();
        }
        catch (error) {
            $("learningStatus").textContent = "";
            const box = $("learningError");
            box.textContent = `Your learning profile could not be loaded: ${error.message}`;
            box.classList.add("show");
        }
        finally {
            page.loading = false;
        }

    }

    function renderPage() {

        const { profile, map, recommendations } = page.data;
        $("learningStatus").textContent = "";
        const empty = !profile.has_data;
        $("learningEmpty").hidden = !empty;
        $("learningBody").hidden = empty;
        $("learningReset").hidden = empty;
        if (empty) {
            return;
        }

        renderNext(recommendations);
        renderProfile(profile);
        renderMap(map);
        renderPractice(map);

    }

    function renderNext(recommendations) {
        const [first, ...rest] = recommendations;
        $("lxNextBody").innerHTML = first
            ? recommendationHtml(first) +
              (rest.length ? `<details class="lx-more"><summary>${rest.length} more suggestion${rest.length === 1 ? "" : "s"}</summary>
                  ${rest.map(r => recommendationHtml(r, true)).join("")}</details>` : "")
            : `<p class="lx-muted">Nothing to recommend yet.</p>`;
    }

    function stat(label, value, sub) {
        return `<div class="lx-stat"><span class="lx-stat-label">${esc(label)}</span>
            <span class="lx-stat-value">${value}</span><span class="lx-stat-sub">${sub}</span></div>`;
    }

    function renderProfile(profile) {

        const answers = profile.answers;
        const usual = profile.usual_level;
        const style = profile.preferred_style;

        $("lxStats").innerHTML = [
            stat("Questions explored", profile.questions, "answers you asked for"),
            stat("Topics studied", profile.topics_studied, `${profile.quizzes} quiz${profile.quizzes === 1 ? "" : "zes"} taken`),
            profile.accuracy === null
                ? stat("Quiz accuracy", `<span class="lx-nodata">Not enough data yet</span>`, "take a quiz after an answer")
                : stat("Quiz accuracy", `${profile.accuracy}%`, `${answers.correct} of ${answers.total} answers correct`),
            usual
                ? stat("Usual level", esc(levelName(usual.value)), `${usual.count} of ${usual.of} questions` +
                    (style ? ` · style: ${esc(style.value)}` : ""))
                : stat("Usual level", `<span class="lx-nodata">Not enough data yet</span>`, "")
        ].join("");

        const list = (items, cls, none) => items.length
            ? `<ul class="lx-list ${cls}">${items.map(name => `<li>${esc(name)}</li>`).join("")}</ul>`
            : `<p class="lx-muted">${none}</p>`;

        $("lxStrong").innerHTML = list(profile.strong, "lx-good", "No topic is strong yet: a quiz score of 80% or more makes it strong.");
        // each topic that needs practice: a quiz on what was answered wrongly there
        const practise = name => `<button type="button" class="btn-small lx-practise" data-lx="practise"
            data-topic="${esc(name)}" aria-label="Practise your weak points in ${esc(name)}">Practise</button>`;
        $("lxWeak").innerHTML = profile.needs_practice.length || profile.developing.length
            ? `<ul class="lx-list lx-weak">${profile.needs_practice.map(name => `<li>${esc(name)} ${practise(name)}</li>`)
                .concat(profile.developing.map(name => `<li>${esc(name)} <span class="lx-muted">(developing)</span>
                    ${practise(name)}</li>`)).join("")}</ul>`
            : `<p class="lx-muted">Nothing needs practice.</p>`;
        $("lxUntested").innerHTML = list(profile.untested, "lx-plain", "Every topic you studied has been tested.");
        $("lxMistakes").innerHTML = profile.repeated_mistakes.length
            ? `<ul class="lx-list lx-weak">${profile.repeated_mistakes.map(m => `<li>${esc(m.concept)}
                 <span class="lx-muted">· ${esc(m.topic)} · missed in ${m.times} quizzes${m.still_missed ? "" : ", right the last time"}</span></li>`).join("")}</ul>`
            : `<p class="lx-muted">No concept missed in two quizzes.</p>`;
        $("lxImprovement").innerHTML = profile.improvement.length
            ? `<ul class="lx-trend">${profile.improvement.map(t => `<li><span class="lx-trend-topic">${esc(t.topic)}</span>
                 <span class="lx-trend-scores">${fraction(t.first.correct, t.first.total)} → ${fraction(t.latest.correct, t.latest.total)}</span>
                 <span class="lx-trend-change ${t.change > 0 ? "up" : t.change < 0 ? "down" : ""}">${t.change > 0 ? "+" : ""}${t.change} points</span>
                 <span class="lx-muted">over ${t.quizzes} quizzes</span></li>`).join("")}</ul>`
            : `<p class="lx-muted">Take a second quiz on a topic to see how you improve.</p>`;
        $("lxDifficulty").innerHTML = profile.by_difficulty.length
            ? profile.by_difficulty.map(d => `<span class="lx-run" title="${esc(d.difficulty)} questions">
                 ${esc(d.difficulty.charAt(0).toUpperCase() + d.difficulty.slice(1))} ${fraction(d.correct, d.total)}</span>`).join("")
            : `<span class="lx-muted">No quiz answers yet.</span>`;
        $("lxRevisited").innerHTML = profile.revisited.length
            ? `<ul class="lx-list lx-plain">${profile.revisited.map(r => `<li>${esc(r.name)} <span class="lx-muted">· ${r.questions} questions</span></li>`).join("")}</ul>`
            : `<p class="lx-muted">No topic asked about twice yet.</p>`;

        $("lxActivity").innerHTML = profile.recent_activity.map(item => item.kind === "quiz"
            ? `<li><span class="lx-act-kind">Quiz</span><span class="lx-act-text">${esc(item.topic)}
                 <strong>${fraction(item.correct, item.total)}</strong></span><span class="lx-act-when">${esc(when(item.at))}</span></li>`
            : `<li><span class="lx-act-kind">Asked</span><span class="lx-act-text">${item.interaction_id
                 ? `<button type="button" class="lx-link" data-lx="open" data-id="${esc(item.interaction_id)}">${esc(item.text || item.topic)}</button>`
                 : esc(item.text || item.topic)}</span><span class="lx-act-when">${esc(when(item.at))}</span></li>`
        ).join("");

    }

    function topicEvidence(topic) {
        if (topic.state === "NOT_STARTED") {
            return `suggested after your ${topic.suggested_by.map(esc).join(", ")} quiz`;
        }
        const parts = [];
        if (topic.recent.total) {
            parts.push(`${fraction(topic.recent.correct, topic.recent.total)} correct in the last ${topic.recent.quizzes === 1 ? "quiz" : `${topic.recent.quizzes} quizzes`}`);
        }
        if (topic.questions) {
            parts.push(`${topic.questions} question${topic.questions === 1 ? "" : "s"}`);
        }
        return parts.join(" · ");
    }

    function renderMap(map) {

        const legend = Object.keys(STATE_LABELS).map(state =>
            `<li>${stateBadge(state)}<span class="lx-legend-help">${esc(STATE_HELP[state])}</span></li>`).join("");
        $("lxLegend").innerHTML = legend;

        $("lxMap").innerHTML = map.map(domain => `
            <section class="lx-domain" aria-label="${esc(domain.name)}">
                <header class="lx-domain-head">
                    <h4>${esc(domain.name)}</h4>
                    <span class="lx-counts">${Object.keys(STATE_LABELS).filter(s => domain.counts[s])
                        .map(s => `<span class="lx-count lx-${s.toLowerCase()}" title="${esc(STATE_LABELS[s])}">
                            <span class="lx-dot" aria-hidden="true"></span>${domain.counts[s]}<span class="visually-hidden"> ${esc(STATE_LABELS[s])}</span></span>`).join("")}</span>
                </header>
                ${domain.areas.map(area => `
                    <div class="lx-area">
                        ${area.name ? `<h5 class="lx-area-name">${esc(area.name)}</h5>` : ""}
                        <ul class="lx-topics">
                            ${area.topics.map(topicHtml).join("")}
                        </ul>
                    </div>`).join("")}
            </section>`).join("");

    }

    function topicHtml(topic) {

        const open = page.open.has(topic.key);
        const share = topic.recent.total ? Math.round(100 * topic.recent.correct / topic.recent.total) : null;

        return `
            <li class="lx-topic lx-t-${topic.state.toLowerCase()}">
                <button type="button" class="lx-topic-row" data-lx="toggle" data-key="${esc(topic.key)}"
                        aria-expanded="${open}">
                    <span class="lx-topic-name">${esc(topic.name)}</span>
                    ${stateBadge(topic.state)}
                    <span class="lx-topic-evidence">${topicEvidence(topic)}</span>
                    ${share !== null ? `<span class="lx-meter" role="img" aria-label="${fraction(topic.recent.correct, topic.recent.total)} correct">
                        <span style="width:${share}%"></span></span>` : ""}
                </button>
                ${topic.concepts.length ? `
                <ul class="lx-concepts" aria-label="Concepts tested in quizzes">
                    ${topic.concepts.map(c => `
                        <li class="lx-concept ${c.total >= 2 && c.state ? `lx-${c.state.toLowerCase()}` : (c.last ? "lx-once-right" : "lx-once-wrong")}"
                            title="${esc(c.total >= 2 && c.state ? STATE_LABELS[c.state] : (c.last ? "Answered correctly the last time" : "Missed the last time"))}">
                            ${esc(c.name)} <span class="lx-concept-score">${fraction(c.correct, c.total)}</span>
                        </li>`).join("")}
                </ul>` : ""}
                <div class="lx-topic-detail" ${open ? "" : "hidden"}>
                    ${topic.history.length ? `
                    <p class="lx-detail-label">Quiz results</p>
                    <ul class="lx-history">${topic.history.slice().reverse().map(h => `
                        <li><strong>${fraction(h.correct, h.total)}</strong> · ${esc(levelName(h.level))} · ${esc(when(h.submitted_at))}</li>`).join("")}
                    </ul>` : `<p class="lx-muted">${topic.state === "NOT_STARTED" ? "Not studied yet." : "No quiz taken on this topic yet."}</p>`}
                    <div class="lx-rec-actions">
                        ${topic.interaction_id ? `<button type="button" class="btn-small" data-lx="open" data-id="${esc(topic.interaction_id)}">Open the answer${topic.state === "LEARNING" ? " and take a quiz" : ""}</button>` : ""}
                        <button type="button" class="btn-small" data-lx="ask" data-topic="${esc(topic.name)}" data-level="">Ask about it</button>
                    </div>
                </div>
            </li>`;

    }

    function renderPractice(map) {

        const tested = [];
        map.forEach(domain => domain.areas.forEach(area => area.topics.forEach(topic => {
            if (topic.quizzes) {
                tested.push(topic);
            }
        })));
        tested.sort((a, b) => String(b.last_seen).localeCompare(String(a.last_seen)));

        $("lxPractice").innerHTML = tested.length
            ? `<ul class="lx-practice-list">${tested.map(topic => `
                <li>
                    <div class="lx-practice-topic"><strong>${esc(topic.name)}</strong> ${stateBadge(topic.state)}</div>
                    <div class="lx-practice-runs">${topic.history.map(h =>
                        `<span class="lx-run" title="${esc(levelName(h.level))} · ${esc(when(h.submitted_at))}">${fraction(h.correct, h.total)}</span>`).join("")}
                        <span class="lx-muted">${topic.quizzes} quiz${topic.quizzes === 1 ? "" : "zes"}</span></div>
                    ${topic.interaction_id ? `<button type="button" class="btn-small" data-lx="open" data-id="${esc(topic.interaction_id)}">Practise</button>` : ""}
                </li>`).join("")}</ul>`
            : `<p class="lx-muted">No quizzes yet. Open an answer and choose “Test your understanding”.</p>`;

    }

    async function handlePageClick(event) {

        const target = event.target.closest("[data-lx]");
        if (!target) {
            return;
        }
        const shell = app();

        switch (target.dataset.lx) {
            case "practise":
                openWeakQuiz(target.dataset.topic);
                break;
            case "toggle": {
                const key = target.dataset.key;
                if (page.open.has(key)) {
                    page.open.delete(key);
                }
                else {
                    page.open.add(key);
                }
                target.setAttribute("aria-expanded", String(page.open.has(key)));
                const detail = target.parentElement.querySelector(".lx-topic-detail");
                if (detail) {
                    detail.hidden = !page.open.has(key);
                }
                break;
            }
            case "open":
                if (shell) {
                    await shell.openInteraction(target.dataset.id, { view: "ask" });
                    const box = card();
                    if (box && !box.hidden) {
                        box.scrollIntoView({ behavior: "smooth", block: "start" });
                    }
                }
                break;
            case "ask":
                if (shell && shell.prefillQuestion) {
                    shell.prefillQuestion(`Explain ${target.dataset.topic}`, target.dataset.level || null);
                }
                break;
            default:
                break;
        }

    }

    async function resetProfile() {
        const shell = app();
        const ok = shell && shell.confirmAction
            ? await shell.confirmAction("Reset your learning profile?",
                "This deletes your recorded questions, quizzes and results from the learning profile. " +
                "Your answer history is kept.", "Reset")
            : window.confirm("Reset your learning profile?");
        if (!ok) {
            return;
        }
        try {
            await api("/learning", { method: "DELETE", body: JSON.stringify({ confirm: true }) });
            page.open.clear();
            toast("Your learning profile was reset.");
            quiz.lastResult = null;
            loadPage();
        }
        catch (error) {
            toast(`The profile could not be reset: ${error.message}`, { kind: "error" });
        }
    }


    /* ================= START ================= */

    function start() {
        const box = $("quizCard");
        if (box) {
            box.addEventListener("click", handleQuizClick);
            box.addEventListener("change", handleQuizChange);
            box.addEventListener("click", handlePageClick);
        }
        const assess = dialog();
        if (assess) {
            assess.addEventListener("click", handleQuizClick);
            assess.addEventListener("change", handleQuizChange);
            assess.addEventListener("cancel", event => {      // Escape
                event.preventDefault();
                closeAssessment();
            });
        }
        const view = $("view-learning");
        if (view) {
            view.addEventListener("click", handlePageClick);
        }
        const reset = $("learningReset");
        if (reset) {
            reset.addEventListener("click", resetProfile);
        }
    }

    return {
        start,
        answerShown,
        attachQuiz,
        parkQuiz,
        detachQuiz,
        hideQuiz,
        openAssessment,
        openWeakQuiz,
        loadPage,
        learningChanged,
        isStale: () => page.stale
    };

})();
