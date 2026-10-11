/* =========================================================
   NEXORA LESSON PAGE
   ---------------------------------------------------------
   #/lesson?c=<course>&m=<module>&l=<lesson>

   One lesson of a course, taught by NEXORA's AI engine:

     open  -> POST /api/v1/courses/<c>/lessons/<m>/<l>/open
              your linked lesson, or a verified cached copy saved as
              yours, or "generate" with the lesson's question
     generate -> POST /generate/stream (the same pipeline as every
              answer: understanding, evidence, generation at your level,
              claims, verification, correction, reliability). The first
              level is shown and linked to the lesson as soon as it is
              ready; the other levels follow in the background. Stop ends
              it (POST /generate/cancel).
     complete -> after studying it, "Mark lesson complete".

   A generation keeps running while you move to other pages, and the
   lesson page shows it again when you come back.
   ========================================================= */

const NexoraLesson = (() => {

    const $ = id => document.getElementById(id);
    const esc = text => escapeHtml(text);

    const LEVEL_NAMES = { beginner: "Simple", intermediate: "Intermediate", advanced: "Advanced" };
    const STAGE_NAMES = {
        understanding: "Understanding the lesson", evidence: "Finding evidence", generation: "Writing the lesson",
        claims: "Finding the claims", verification: "Checking the claims", correction: "Correcting",
        checks: "Running code and maths checks", diagram: "Drawing the diagram"
    };
    const VERDICTS = {
        trustworthy: "Trustworthy", partially_reliable: "Partially reliable", misleading: "Misleading",
        fabricated: "Fabricated", unverifiable: "Unverifiable"
    };

    const runs = new Map();          // lesson key -> generation in progress or finished
    const page = { key: null, course: null, progress: null, module: null, lesson: null, level: null, opened: null };
    let paintFrame = null;

    async function api(url, method = "GET", payload) {
        const response = await fetch(url, {
            method, headers: { "Content-Type": "application/json" },
            body: payload === undefined ? undefined : JSON.stringify(payload)
        });
        const body = await response.json().catch(() => null);
        if (!response.ok || !body) {
            const error = new Error((body && (body.error || body.message)) || `Server returned ${response.status}`);
            error.status = response.status;
            error.reason = body && body.reason;
            throw error;
        }
        return body;
    }

    const keyOf = (c, m, l) => `${c}/${m}/${l}`;
    const lessonHref = (c, m, l) => `#/lesson?c=${encodeURIComponent(c)}&m=${encodeURIComponent(m)}&l=${encodeURIComponent(l)}`;
    const courseHref = c => `#/course?c=${encodeURIComponent(c)}`;

    function preferences() {
        // the same controls as the question page (nexora.js)
        return typeof state !== "undefined"
            ? { level: state.level, style: state.style, interests: state.interests }
            : { level: "beginner", style: "simple", interests: [] };
    }

    function toast(message, kind) {
        if (typeof NexoraApp !== "undefined" && NexoraApp.toast) {
            NexoraApp.toast(message, kind ? { kind } : undefined);
        }
    }

    function setTitle(text) {
        $("pageTitle").textContent = text;
        document.title = `${text} · NEXORA`;
    }


    /* ================= LOADING THE PAGE ================= */

    async function show(params) {
        const c = params.get("c"), m = params.get("m"), l = params.get("l");
        const box = $("lessonPage");
        page.key = keyOf(c, m, l);
        page.opened = null;
        NexoraLearning.parkQuiz();          // the quiz card must not be inside what is redrawn
        box.innerHTML = `<p class="lx-muted">Loading the lesson…</p>`;
        try {
            const [course, progress] = await Promise.all([
                api(`/api/v1/courses/${encodeURIComponent(c)}`),
                api(`/api/v1/courses/${encodeURIComponent(c)}/progress`)
            ]);
            if (page.key !== keyOf(c, m, l)) {
                return;
            }
            page.course = course;
            page.progress = progress;
            page.module = progress.modules.find(x => x.id === m);
            page.lesson = page.module && page.module.lessons.find(x => x.id === l);
            const authored = course.modules_detail.find(x => x.id === m);
            page.question = authored && (authored.lessons.find(x => x.id === l) || {}).question;
            if (!page.lesson) {
                throw Object.assign(new Error("there is no such lesson in this course"), { status: 404 });
            }
            setTitle(page.lesson.title);
            renderFrame();
            await openContent();
        }
        catch (error) {
            box.innerHTML = `<div class="crs-empty" role="alert"><p>The lesson could not be opened: ${esc(error.message)}</p>
                <a class="btn-secondary" href="${c ? courseHref(c) : "#/courses"}">Back to the course</a></div>`;
        }
    }

    function position() {
        const modules = page.progress.modules;
        const mi = modules.indexOf(page.module);
        const li = page.module.lessons.indexOf(page.lesson);
        const flat = modules.flatMap(mod => mod.lessons.map(les => ({ mod, les })));
        const at = flat.findIndex(x => x.les === page.lesson);
        return { mi, li, prev: flat[at - 1] || null, next: flat[at + 1] || null };
    }

    function renderFrame() {
        const c = page.course, m = page.module, l = page.lesson;
        const { mi, li } = position();
        const status = { completed: "Completed", in_progress: "In progress", available: "Not started", locked: "Locked" }[l.status];
        $("lessonPage").innerHTML = `
            <nav class="crs-crumbs" aria-label="Breadcrumb">
                <a href="${courseHref(c.id)}">${esc(c.title)}</a> <span aria-hidden="true">›</span>
                <span>Module ${mi + 1}: ${esc(m.title)}</span>
            </nav>
            <header class="ls-head card">
                <div class="ls-head-top">
                    <span class="ls-pos">Lesson ${li + 1} of ${m.lessons.length} · ${l.minutes} min</span>
                    <span class="ls-status ls-st-${esc(l.status)}">${esc(status)}</span>
                </div>
                <h2 class="ls-title">${esc(l.title)}</h2>
                <h3 class="ls-h4">By the end you can</h3>
                <ul class="crs-objectives">${l.objectives.map(o => `<li>${esc(o)}</li>`).join("")}</ul>
            </header>
            <section id="lessonContent" class="card ls-content" aria-live="polite"></section>
            <div id="lessonQuiz" class="ls-quiz"></div>
            <nav id="lessonFoot" class="ls-foot" aria-label="Lesson navigation"></nav>`;
        renderFoot();
    }

    async function openContent() {
        const box = $("lessonContent");
        const p = page.progress;
        if (!p.enrolled) {
            box.innerHTML = `<p>Enroll in ${esc(page.course.title)} to study this lesson and keep your progress.</p>
                <a class="btn-primary" href="${courseHref(page.course.id)}">Go to the course</a>`;
            return;
        }
        if (page.lesson.status === "locked") {
            box.innerHTML = `<p class="ls-locked">This lesson opens when the lessons and modules before it are complete.</p>
                <a class="btn-secondary" href="${courseHref(page.course.id)}">See your progress</a>`;
            return;
        }
        const run = runs.get(page.key);
        if (run && !run.finished) {
            paint();                       // a generation of this lesson is still running
            return;
        }
        box.innerHTML = `<p class="lx-muted">Opening the lesson…</p>`;
        const key = page.key;
        try {
            const opened = await api(`/api/v1/courses/${encodeURIComponent(page.course.id)}/lessons/${page.module.id}/${page.lesson.id}/open`,
                                     "POST", { preferences: preferences() });
            if (page.key !== key) {
                return;
            }
            if (opened.status === "ready") {
                page.opened = opened;
                if (opened.source === "cache") {
                    await refreshProgress();
                }
                renderLesson(opened.interaction, opened.source);
            }
            else {
                generate(key, opened.question, preferences());
            }
        }
        catch (error) {
            box.innerHTML = `<p class="ls-error" role="alert">${esc(error.message)}</p>`;
        }
    }

    async function refreshProgress() {
        page.progress = await api(`/api/v1/courses/${encodeURIComponent(page.course.id)}/progress`);
        page.module = page.progress.modules.find(x => x.id === page.module.id);
        page.lesson = page.module.lessons.find(x => x.id === page.lesson.id);
        renderFoot();
        const chip = document.querySelector("#lessonPage .ls-status");
        if (chip) {
            const status = page.lesson.status;
            chip.className = `ls-status ls-st-${status}`;
            chip.textContent = { completed: "Completed", in_progress: "In progress", available: "Not started", locked: "Locked" }[status];
        }
    }


    /* ================= GENERATION ================= */

    async function generate(key, question, prefs) {
        const [c, m, l] = key.split("/");
        const run = { key, question, text: "", stage: "Starting", levelNote: "", jobId: null, interaction: null,
                      linked: false, finished: false, error: null, cancelled: false, controller: new AbortController() };
        runs.set(key, run);
        paint();
        try {
            const response = await fetch("/generate/stream", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ topic: question, preferences: prefs }), signal: run.controller.signal
            });
            if (!response.ok) {
                const body = await response.json().catch(() => null);
                throw new Error((body && body.message) || `Server returned ${response.status}`);
            }
            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            let buffer = "";
            while (true) {
                const { value, done } = await reader.read();
                if (done) {
                    break;
                }
                buffer += decoder.decode(value, { stream: true });
                let boundary;
                while ((boundary = buffer.indexOf("\n\n")) >= 0) {
                    const block = buffer.slice(0, boundary);
                    buffer = buffer.slice(boundary + 2);
                    const fields = {};
                    block.split("\n").forEach(line => {
                        const colon = line.indexOf(": ");
                        if (colon > 0) {
                            fields[line.slice(0, colon)] = line.slice(colon + 2);
                        }
                    });
                    if (fields.event && fields.data) {
                        await onEvent(run, c, m, l, fields.event, JSON.parse(fields.data));
                    }
                }
            }
        }
        catch (error) {
            if (error.name !== "AbortError") {
                run.error = error.message;
            }
        }
        finally {
            run.finished = true;
            paint();
            if (page.key === key && run.linked) {
                refreshProgress().catch(() => {});
            }
        }
    }

    async function onEvent(run, c, m, l, event, data) {
        if (event === "started") {
            run.jobId = data.job_id;
        }
        else if (event === "stage") {
            if (data.status === "token" && !run.interaction) {
                run.text += data.detail;
            }
            else if (data.stage === "answer" && !run.interaction) {
                run.text = data.detail;
            }
            else if (data.status === "active" || data.status === "revising") {
                run.stage = STAGE_NAMES[data.stage] || data.stage;
            }
        }
        else if (event === "level_stage") {
            run.levelNote = `Preparing the ${LEVEL_NAMES[data.level] || data.level} level`;
        }
        else if (event === "variant" || event === "result") {
            run.interaction = event === "variant" ? data.interaction : data;
            // linked to the lesson as soon as a level is ready; again at the end
            // (a complete, verified lesson is then cached for other learners)
            if (run.interaction && run.interaction.interaction_id && (!run.linked || event === "result")) {
                try {
                    await api(`/api/v1/courses/${encodeURIComponent(c)}/lessons/${m}/${l}/start`, "POST",
                              { interaction_id: run.interaction.interaction_id });
                    if (!run.linked && page.key === run.key) {
                        run.linked = true;
                        refreshProgress().catch(() => {});
                    }
                    run.linked = true;
                }
                catch (error) {
                    run.error = `The lesson was written but could not be linked to your progress: ${error.message}`;
                }
            }
            if (event === "result") {
                run.levelNote = "";
            }
        }
        else if (event === "cancelled") {
            run.cancelled = true;
            run.interaction = data.interaction || run.interaction;
        }
        else if (event === "error") {
            run.error = data.message;
        }
        paint();
    }

    async function stop() {
        const run = runs.get(page.key);
        if (!run || run.finished) {
            return;
        }
        if (run.jobId) {
            await fetch("/generate/cancel", { method: "POST", headers: { "Content-Type": "application/json" },
                                              body: JSON.stringify({ job_id: run.jobId }) }).catch(() => {});
        }
        else {
            run.controller.abort();
        }
    }

    function paint() {
        if (paintFrame) {
            return;
        }
        paintFrame = requestAnimationFrame(() => {
            paintFrame = null;
            const run = runs.get(page.key);
            if (!run || !$("lessonContent") || (typeof NexoraApp !== "undefined" && NexoraApp.currentView() !== "lesson")) {
                return;
            }
            if (run.interaction && run.interaction.interaction_id) {
                renderLesson(run.interaction, "generated", run);
                return;
            }
            const box = $("lessonContent");
            if (run.error) {
                box.innerHTML = `<p class="ls-error" role="alert">${esc(run.error)}</p>
                    <button type="button" class="btn-secondary" data-ls="retry">Try again</button>`;
                return;
            }
            if (run.finished) {
                box.innerHTML = `<p class="ls-locked">${run.cancelled ? "Stopped before the lesson was written."
                    : "The lesson was not written."}</p>
                    <button type="button" class="btn-primary" data-ls="retry">Write the lesson</button>`;
                return;
            }
            box.innerHTML = `
                <div class="ls-progress" role="status">
                    <span class="quiz-spinner" aria-hidden="true"></span>
                    <div>
                        <p class="ls-progress-title">${esc(run.stage)}…</p>
                        <p class="lx-muted">NEXORA's local AI writes this lesson for your level, then checks every claim against
                            evidence. It takes a minute or two; you can keep using NEXORA meanwhile.</p>
                    </div>
                    <button type="button" class="btn-secondary" data-ls="stop">Stop</button>
                </div>
                ${run.text ? `<div class="answer-body ls-body ls-streaming">${renderMarkdown(run.text)}</div>` : ""}`;
        });
    }


    /* ================= THE LESSON ================= */

    function variantOf(interaction, level) {
        const variants = interaction.variants || {};
        const ready = (interaction.levels || Object.keys(variants)).filter(k => (variants[k] || {}).status === "ready");
        const chosen = ready.includes(level) ? level : (interaction.selected_level || ready[0]);
        return { chosen, ready, variant: chosen ? { ...interaction, ...variants[chosen] } : interaction };
    }

    function renderLesson(interaction, source, run) {
        const box = $("lessonContent");
        if (!box) {
            return;
        }
        const { chosen, ready, variant } = variantOf(interaction, page.level);
        const content = (variant.content && variant.content.content) || "";
        const report = (variant.reliability || {}).validation;
        const levels = interaction.levels || ready;
        const tabs = levels.map(level => {
            const st = ((interaction.variants || {})[level] || {}).status;
            return `<button type="button" class="ls-level${level === chosen ? " active" : ""}" data-ls-level="${esc(level)}"
                ${st === "ready" ? "" : "disabled"}>${esc(LEVEL_NAMES[level] || level)}${st === "ready" ? ""
                    : st === "pending" ? " · preparing" : ""}</button>`;
        }).join("");
        const verdict = report ? `
            <div class="ls-check ls-v-${esc(report.verdict)}">
                <span class="ls-check-verdict">${esc(VERDICTS[report.verdict] || report.verdict)}</span>
                <span>${report.reliability_score === null || report.reliability_score === undefined ? "no score"
                    : `reliability ${Math.round(report.reliability_score * 100)}%`} · ${report.claims_decided} of
                    ${report.claims_total} claims checked against evidence${report.flagged_spans && report.flagged_spans.length
                    ? ` · ${report.flagged_spans.length} flagged` : ""}</span>
                <button type="button" class="acc-link" data-ls="analysis">See the full check</button>
            </div>` : `<div class="ls-check"><span>Not verified: the verification model was not available.</span></div>`;
        box.innerHTML = `
            <div class="ls-lesson-head">
                <div class="ls-levels" role="group" aria-label="Explanation level">${tabs}</div>
                ${source === "cache" ? `<span class="lx-muted ls-source">A verified lesson, saved to your history</span>` : ""}
            </div>
            ${verdict}
            ${run && run.levelNote ? `<p class="lx-muted ls-note">${esc(run.levelNote)} in the background…</p>` : ""}
            <section class="ls-visual" aria-label="Visual explanation">
                <div class="ls-visual-head">
                    <h3 class="ls-h4">Visual explanation</h3>
                    ${variant.diagram && variant.diagram.available ? ""
                        : `<button type="button" class="btn-secondary" data-ls="visual">Show a visual explanation</button>`}
                </div>
                <div class="ls-visual-body"></div>
            </section>
            <div class="answer-body ls-body">${renderMarkdown(content)}</div>
            <p class="lx-muted ls-ai">Written for your level by NEXORA's local AI and checked against evidence. Check the
                flagged statements before relying on them.</p>`;
        enhanceAnswer(box.querySelector(".ls-body"));
        if (variant.diagram && variant.diagram.available) {
            NexoraDiagram.drawInto(box.querySelector(".ls-visual-body"), variant.diagram);
        }
        page.shown = interaction;
        page.shownLevel = chosen;
        // the lesson's own quiz: the same quiz card and engine as under any answer
        NexoraLearning.attachQuiz($("lessonQuiz"), interaction, chosen);
        renderFoot();
    }

    function renderFoot() {
        const foot = $("lessonFoot");
        if (!foot || !page.lesson) {
            return;
        }
        const { prev, next } = position();
        const l = page.lesson;
        const canComplete = l.status === "in_progress";
        const nextOpen = next && next.les.status !== "locked";
        const moduleDone = !next || next.mod !== page.module;
        const assessment = page.module.assessment;
        foot.innerHTML = `
            <div class="ls-foot-side">${prev ? `<a class="btn-secondary" href="${lessonHref(page.course.id, prev.mod.id, prev.les.id)}">← ${esc(prev.les.title)}</a>` : ""}</div>
            <div class="ls-foot-main">
                ${l.status === "completed" ? `<span class="lb-done">✓ Lesson completed</span>`
                    : canComplete ? `<button type="button" class="btn-primary" data-ls="complete">Mark lesson complete</button>` : ""}
            </div>
            <div class="ls-foot-side ls-right">
                ${next && nextOpen ? `<a class="btn-primary" href="${lessonHref(page.course.id, next.mod.id, next.les.id)}">${esc(next.les.title)} →</a>`
                    : moduleDone && l.status === "completed" && assessment.status !== "passed"
                        ? `<a class="btn-secondary" href="${courseHref(page.course.id)}">Module assessment next →</a>`
                        : next ? `<span class="lx-muted">Next: ${esc(next.les.title)} (opens after this lesson)</span>` : ""}
            </div>`;
    }

    async function handleClick(event) {
        const level = event.target.closest("[data-ls-level]");
        if (level && !level.disabled) {
            page.level = level.dataset.lsLevel;
            const run = runs.get(page.key);
            renderLesson((run && run.interaction) || page.shown, page.opened && page.opened.source, run);
            return;
        }
        const button = event.target.closest("[data-ls]");
        if (!button || button.disabled) {
            return;
        }
        const action = button.dataset.ls;
        if (action === "stop") {
            button.disabled = true;
            stop();
        }
        else if (action === "retry") {
            runs.delete(page.key);
            generate(page.key, page.question, preferences());
        }
        else if (action === "visual" && page.shown) {
            button.disabled = true;
            const body = document.querySelector("#lessonContent .ls-visual-body");
            body.innerHTML = `<p class="lx-muted">Choosing and drawing the picture that explains this lesson best…</p>`;
            try {
                const result = await api("/visuals", "POST", { interaction_id: page.shown.interaction_id,
                                                               level: page.shownLevel });
                const variants = page.shown.variants || {};
                if (variants[page.shownLevel]) {
                    variants[page.shownLevel].diagram = result.diagram;
                }
                else {
                    page.shown.diagram = result.diagram;
                }
                button.remove();
                NexoraDiagram.drawInto(body, result.diagram);
            }
            catch (error) {
                body.innerHTML = `<p class="ls-error">The visual could not be made: ${esc(error.message)}</p>`;
                button.disabled = false;
            }
        }
        else if (action === "analysis" && page.shown) {
            await NexoraApp.openInteraction(page.shown.interaction_id, { view: "hallucination" });
        }
        else if (action === "complete") {
            button.disabled = true;
            try {
                await api(`/api/v1/courses/${encodeURIComponent(page.course.id)}/lessons/${page.module.id}/${page.lesson.id}/complete`, "POST");
                toast(`“${page.lesson.title}” completed.`);
                NexoraAchievements.refreshChip();
                await refreshProgress();
            }
            catch (error) {
                button.disabled = false;
                toast(error.message, "error");
            }
        }
    }

    function start() {
        const box = $("lessonPage");
        if (box) {
            box.addEventListener("click", handleClick);
        }
    }

    return { start, show, href: lessonHref };

})();

NexoraLesson.start();
