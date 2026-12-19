/* =========================================================
   NEXORA LEARNING JOURNEY
   ---------------------------------------------------------
   Every answered question joins a learning path (backend/paths.py):

     question -> its subject's path (made once by the local model,
     then reused) -> the topic is marked learned -> progress,
     milestones, mastery per topic -> the recommended next topic
     and WHY -> "Learn Next" asks it -> ...

   Milestones unlock cumulative assessments (Topic Check 20%, Module
   50%, Challenge 75%, Final 100%), taken in the assessment dialog of
   nexora-learning.js. Everything shown comes from the server.

   Shown in two places: the "Your learning path" card under each
   answer, and "My learning journeys" on the Learning Path page.
   ========================================================= */

const NexoraJourney = (() => {

    const $ = id => document.getElementById(id);
    const esc = text => escapeHtml(text);

    const KIND_LABELS = { enrichment: "Enrichment", advanced: "Advanced" };
    const ACTION_LABELS = {
        prerequisite: "Prerequisite first",
        review: "Revise",
        next: "Next topic",
        enrich: "Enrichment",
        advance: "Go further",
        complete: "Path complete"
    };

    const card = {
        interactionId: null,
        loading: false,
        view: null,
        error: null,
        controller: null
    };
    const page = { paths: null, open: new Set(), loading: false };

    // "Learn Next" remembers which path topic the next question is, so the
    // answer is placed on it even if its wording matches another topic.
    let pending = null;

    function shell() {
        return typeof NexoraApp === "undefined" ? null : NexoraApp;
    }

    async function api(url, options = {}) {
        const response = await fetch(url, { headers: { "Content-Type": "application/json" }, ...options });
        let body = null;
        try {
            body = await response.json();
        }
        catch (error) {
            // not JSON
        }
        if (!response.ok || !body) {
            const error = new Error((body && (body.message || body.error)) || `Server returned ${response.status}`);
            error.status = response.status;
            throw error;
        }
        return body;
    }


    /* ================= SHARED PIECES ================= */

    function masteryChip(topic) {
        if (topic.mastery === null || topic.mastery === undefined) {
            return "";
        }
        const value = Number(topic.mastery);
        const [cls, label] = value >= 0.8 ? ["jr-m-strong", "Mastered"]
            : topic.weak ? ["jr-m-weak", "Needs revision"] : ["jr-m-dev", "Developing"];
        return `<span class="jr-mastery ${cls}" title="Mastery ${value.toFixed(2)} from your assessments">` +
            `${label} · ${Math.round(value * 100)}%</span>`;
    }

    function statusMark(topic) {
        if (topic.status === "current") {
            return `<span class="jr-mark jr-mark-current" aria-label="Current topic">→</span>`;
        }
        if (topic.learned) {
            return `<span class="jr-mark jr-mark-done" aria-label="Learned"><svg class="icon"><use href="#i-check"></use></svg></span>`;
        }
        return `<span class="jr-mark jr-mark-todo" aria-label="Not learned yet"></span>`;
    }

    // The checklist is a navigator: a learned (or the current) topic reopens
    // the lesson the learner read on it, read-only (no progress is written);
    // a topic not learned yet keeps "Learn this".
    const nav = { missing: new Set(), lesson: null };

    function topicKey(view, topic) {
        return `${view.path_id}/${topic.id}`;
    }

    function topicName(view, t) {
        const data = `data-path="${esc(view.path_id)}" data-topic-id="${esc(t.id)}" data-topic="${esc(t.name)}"
            data-subject="${esc(view.subject)}"`;
        if (t.learned && !nav.missing.has(topicKey(view, t))) {
            const action = t.interaction_id ? `data-jr="open-topic" data-id="${esc(t.interaction_id)}"` : `data-jr="open-lesson"`;
            return `<button type="button" class="jr-topic-name jr-topic-link" ${action} ${data}
                title="Open the lesson you read on ${esc(t.name)}">${esc(t.name)}</button>`;
        }
        return `<span class="jr-topic-name">${esc(t.name)}</span>`;
    }

    function topicAction(view, t) {
        const data = `data-path="${esc(view.path_id)}" data-topic-id="${esc(t.id)}" data-topic="${esc(t.name)}"
            data-subject="${esc(view.subject)}"`;
        if (t.learned && nav.missing.has(topicKey(view, t))) {
            return `<span class="jr-missing">The saved lesson is no longer available.</span>
                <button type="button" class="btn-small" data-jr="learn" ${data}>Ask again</button>`;
        }
        if (!t.learned) {
            return `<button type="button" class="btn-small jr-learn-this" data-jr="learn" ${data}
                aria-label="Learn ${esc(t.name)}">Learn this</button>`;
        }
        return "";
    }

    function storedLesson(view) {
        const shown = nav.lesson;
        if (!shown || shown.pathId !== view.path_id) {
            return "";
        }
        return `
            <div class="jr-lesson" role="region" aria-label="Your lesson on ${esc(shown.name)}">
                <div class="jr-lesson-head">
                    <strong>${esc(shown.name)}</strong>
                    <span class="jr-muted">the lesson you read (from a combined quiz)</span>
                    <button type="button" class="btn-small" data-jr="close-lesson">Close</button>
                </div>
                ${shown.text.split(/\n\s*\n/).map(p => `<p>${esc(p)}</p>`).join("")}
            </div>`;
    }

    function topicList(view) {
        const final = view.milestones.find(m => m.key === "final");
        const next = view.recommendation && view.recommendation.action !== "complete"
            ? view.recommendation.topic_id : null;
        return `
            <ol class="jr-topics">
                ${view.topics.map(t => `
                    <li class="jr-topic jr-${esc(t.status)}${t.weak ? " jr-weak" : ""}${t.id === next ? " jr-recommended" : ""}">
                        ${statusMark(t)}
                        ${topicName(view, t)}
                        ${t.id === next && !t.learned ? `<span class="jr-kind jr-kind-next">Next</span>` : ""}
                        ${KIND_LABELS[t.kind] ? `<span class="jr-kind">${esc(KIND_LABELS[t.kind])}</span>` : ""}
                        ${masteryChip(t)}
                        ${topicAction(view, t)}
                    </li>`).join("")}
                <li class="jr-topic jr-final${final && final.unlocked ? " jr-final-open" : ""}">
                    <span class="jr-mark jr-mark-lock" aria-hidden="true"><svg class="icon"><use href="#i-${final && final.unlocked ? "target" : "lock"}"></use></svg></span>
                    <span class="jr-topic-name">Final Assessment</span>
                    <span class="jr-kind">${final && final.unlocked ? "Unlocked" : "Unlocks at 100%"}</span>
                </li>
            </ol>`;
    }

    function progressHtml(view) {
        const p = view.progress;
        const current = view.topics.find(t => t.id === view.current_topic);
        const next = view.next_milestone;
        return `
            <div class="jr-progress">
                <div class="jr-progress-head">
                    <span class="jr-subject">${esc(view.subject)}</span>
                    <span class="jr-percent">${p.percent}%</span>
                </div>
                <div class="jr-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${p.percent}"
                     aria-label="${esc(view.subject)} progress">
                    <span style="width:${p.percent}%"></span>
                    ${view.milestones.map(m => `<i class="jr-tick${m.unlocked ? " on" : ""}" style="left:${m.threshold * 100}%"
                        title="${esc(m.label)} at ${Math.round(m.threshold * 100)}%"></i>`).join("")}
                </div>
                <dl class="jr-stats">
                    <div><dt>Completed</dt><dd>${p.learned} of ${p.total} topics</dd></div>
                    <div><dt>Current</dt><dd>${current ? esc(current.name) : "—"}</dd></div>
                    <div><dt>Remaining</dt><dd>${p.total - p.learned}</dd></div>
                    <div><dt>Next milestone</dt><dd>${next
                        ? `${esc(next.label)} <span class="jr-muted">· ${next.topics_needed} more topic${next.topics_needed === 1 ? "" : "s"}</span>`
                        : "All unlocked"}</dd></div>
                </dl>
            </div>`;
    }

    function recommendationHtml(view, options = {}) {
        const rec = view && view.recommendation;
        if (!rec) {
            return "";
        }
        const title = options.title || "Recommended next";
        if (rec.action === "complete") {
            return `
                <div class="jr-rec jr-rec-complete">
                    <span class="jr-rec-tag">${esc(ACTION_LABELS.complete)}</span>
                    <p class="jr-rec-topic">${esc(view.subject)} complete</p>
                    <p class="jr-rec-why">${esc(rec.reason)}</p>
                    <div class="jr-actions">
                        <button type="button" class="btn-primary" data-jr="assess" data-path="${esc(view.path_id)}"
                            data-kind="final">Take the Final Assessment</button>
                    </div>
                </div>`;
        }
        const target = view.topics.find(t => t.id === rec.topic_id);
        const reviewOpen = rec.action === "review" && target && target.interaction_id;
        return `
            <div class="jr-rec">
                <span class="jr-rec-tag jr-act-${esc(rec.action)}">${esc(ACTION_LABELS[rec.action] || title)}</span>
                <p class="jr-rec-topic"><span class="jr-muted">${esc(title)}:</span> ${esc(rec.topic)}</p>
                <p class="jr-rec-why"><strong>Why:</strong> ${esc(rec.reason)}</p>
                <div class="jr-actions">
                    <button type="button" class="btn-primary" data-jr="learn" data-path="${esc(view.path_id)}"
                        data-topic-id="${esc(rec.topic_id)}" data-topic="${esc(rec.topic)}" data-subject="${esc(view.subject)}"
                        data-review="${rec.action === "review" ? "1" : ""}">
                        ${rec.action === "review" ? "Revise it →" : "Learn Next →"}</button>
                    ${reviewOpen ? `<button type="button" class="btn-secondary" data-jr="open"
                        data-id="${esc(target.interaction_id)}">Reopen your answer</button>` : ""}
                </div>
            </div>`;
    }

    function milestonesHtml(view) {
        return `
            <ul class="jr-milestones">
                ${view.milestones.map(m => {
                    const last = m.last_attempt;
                    let state;
                    if (!m.unlocked) {
                        state = `<span class="jr-ms-state"><svg class="icon"><use href="#i-lock"></use></svg>
                            ${m.topics_needed} more topic${m.topics_needed === 1 ? "" : "s"}</span>`;
                    }
                    else if (last && last.submitted) {
                        state = `<span class="jr-ms-state jr-ms-done">Scored ${last.accuracy}%</span>
                            <button type="button" class="btn-small" data-jr="assess" data-path="${esc(view.path_id)}"
                                data-kind="${esc(m.key)}" data-new="1">Retake</button>`;
                    }
                    else {
                        state = `<button type="button" class="btn-small jr-ms-go" data-jr="assess" data-path="${esc(view.path_id)}"
                            data-kind="${esc(m.key)}">${last ? "Continue" : "Start"}</button>`;
                    }
                    return `
                        <li class="jr-ms${m.unlocked ? " jr-ms-open" : ""}">
                            <span class="jr-ms-pct">${Math.round(m.threshold * 100)}%</span>
                            <span class="jr-ms-text"><strong>${esc(m.label)}</strong><span class="jr-muted">${esc(m.title)}</span></span>
                            ${state}
                        </li>`;
                }).join("")}
            </ul>`;
    }

    function pathHtml(view, compact) {
        return `
            ${progressHtml(view)}
            ${recommendationHtml(view)}
            <div class="jr-columns">
                <div>
                    <h4 class="jr-h4">Path</h4>
                    ${topicList(view)}
                    ${storedLesson(view)}
                </div>
                <div>
                    <h4 class="jr-h4">Milestones and assessments</h4>
                    ${milestonesHtml(view)}
                    ${compact ? `<p class="jr-foot"><a href="#/path">All your learning journeys</a></p>` : ""}
                </div>
            </div>`;
    }


    /* ================= THE CARD UNDER AN ANSWER ================= */

    function answerShown(full, level) {
        const variant = full && full.variants ? full.variants[level] : null;
        const ready = full && full.interaction_id && (variant ? variant.status === "ready" : Boolean(full.content));
        if (!ready) {
            hide();
            return;
        }
        if (card.interactionId === full.interaction_id && (card.view || card.loading)) {
            return;
        }
        if (card.controller) {
            card.controller.abort();
        }
        card.interactionId = full.interaction_id;
        card.view = null;
        card.error = null;
        const explicit = pending && pending.question === String(full.topic || "").trim() ? pending : null;
        if (explicit) {
            pending = null;
        }
        load(full.interaction_id, explicit);
    }

    function hide() {
        if (card.controller) {
            card.controller.abort();
        }
        card.interactionId = null;
        card.view = null;
        card.loading = false;
        const box = $("journeyCard");
        if (box) {
            box.hidden = true;
        }
    }

    async function load(interactionId, explicit) {
        const controller = new AbortController();
        card.controller = controller;
        card.loading = true;
        render();
        try {
            const body = await api("/learning/path", {
                method: "POST",
                body: JSON.stringify({
                    interaction_id: interactionId,
                    path_id: explicit ? explicit.path_id : null,
                    topic_id: explicit ? explicit.topic_id : null
                }),
                signal: controller.signal
            });
            if (card.interactionId !== interactionId) {
                return;
            }
            card.view = body.path;
            page.paths = null;           // the page list is stale now
        }
        catch (error) {
            if (error.name === "AbortError" || card.interactionId !== interactionId) {
                return;
            }
            card.error = error.status === 503
                ? "Your learning path is made by the local model, which is not available right now. " +
                  "Your answer is saved; the path appears when you reopen it once the model is running."
                : "This answer could not be placed in a learning path right now. Reopen it later to try again.";
        }
        finally {
            if (card.controller === controller) {
                card.controller = null;
                card.loading = false;
            }
            render();
        }
    }

    function render() {
        const box = $("journeyCard");
        if (!box) {
            return;
        }
        box.hidden = !card.interactionId;
        const body = $("journeyBody");
        if (card.loading) {
            body.innerHTML = `
                <div class="quiz-loading" role="status">
                    <span class="quiz-spinner" aria-hidden="true"></span>
                    <div>
                        <p class="quiz-loading-title">Connecting this question to your learning path…</p>
                        <p class="quiz-loading-note">For a new subject the local model maps its topics, prerequisites and
                            order first (usually under a minute); later questions on it are placed at once.</p>
                    </div>
                </div>`;
            return;
        }
        if (card.error) {
            body.innerHTML = `<p class="jr-note">${esc(card.error)}</p>`;
            return;
        }
        if (card.view) {
            body.innerHTML = pathHtml(card.view, true);
        }
    }

    // A graded quiz or assessment returns the path again: show it.
    function pathUpdated(view) {
        if (!view) {
            return;
        }
        page.paths = null;
        if (card.view && card.view.path_id === view.path_id) {
            card.view = { ...view, current_topic: card.view.current_topic };
            render();
        }
    }

    function viewFor(interactionId) {
        return card.interactionId === interactionId ? card.view : null;
    }


    /* ================= LEARN NEXT ================= */

    function learnNext(button) {
        const topic = button.dataset.topic;
        const subject = button.dataset.subject;
        const question = button.dataset.review
            ? `Help me revise ${topic} in ${subject}.`
            : `Explain ${topic} in ${subject}.`;
        pending = { question, path_id: button.dataset.path, topic_id: button.dataset.topicId };
        const app = shell();
        if (app && app.prefillQuestion) {
            app.prefillQuestion(question, null);
            if (typeof generateContent === "function") {
                generateContent();
            }
        }
    }


    /* ================= REOPENING A TOPIC (read-only) ================= */

    function redraw() {
        render();
        if (page.paths && $("jrPaths")) {
            renderPage();
        }
    }

    function markMissing(button) {
        nav.missing.add(`${button.dataset.path}/${button.dataset.topicId}`);
        redraw();
    }

    // The learner's saved answer on the topic, opened as any saved answer
    // is (its address, so refresh and back/forward work). Nothing is written.
    async function openTopic(button) {
        const app = shell();
        if (!app) {
            return;
        }
        try {
            await api(`/history/${encodeURIComponent(button.dataset.id)}`);
        }
        catch (error) {
            if (error.status === 404) {
                markMissing(button);
                return;
            }
            throw error;
        }
        nav.lesson = null;
        await app.openInteraction(button.dataset.id, { view: "ask" });
    }

    // A topic learned through a combined quiz has no answer of its own: the
    // lesson it showed is stored with the path.
    async function openStoredLesson(button) {
        try {
            const body = await api(`/learning/paths/${encodeURIComponent(button.dataset.path)}/topics/` +
                                   `${encodeURIComponent(button.dataset.topicId)}/lesson`);
            nav.lesson = { pathId: button.dataset.path, topicId: button.dataset.topicId, name: body.topic,
                           text: body.lesson };
            redraw();
        }
        catch (error) {
            if (error.status === 404) {
                markMissing(button);
                return;
            }
            throw error;
        }
    }


    /* ================= LEARNING PATH PAGE ================= */

    async function loadPage() {
        const box = $("jrPaths");
        if (!box || page.loading) {
            return;
        }
        page.loading = true;
        try {
            const body = await api("/learning/paths");
            page.paths = body.paths;
            renderPage();
        }
        catch (error) {
            box.innerHTML = `<p class="jr-note">Your learning journeys could not be loaded: ${esc(error.message)}</p>`;
        }
        finally {
            page.loading = false;
        }
    }

    function renderPage() {
        const box = $("jrPaths");
        const list = page.paths || [];
        if (!list.length) {
            box.innerHTML = `
                <div class="jr-empty">
                    <p><strong>No learning journey yet.</strong> Ask NEXORA about anything you are studying: the question
                        becomes the first step of a path for its subject, with the topics before and after it.</p>
                    <a class="btn-primary" href="#/ask">Ask a question</a>
                </div>`;
            return;
        }
        if (!page.open.size) {
            page.open.add(list[0].path_id);
        }
        box.innerHTML = list.map(view => {
            const open = page.open.has(view.path_id);
            return `
                <article class="jr-path${open ? " open" : ""}">
                    <button type="button" class="jr-path-head" data-jr="toggle" data-path="${esc(view.path_id)}"
                        aria-expanded="${open}">
                        <span class="jr-path-title">${esc(view.subject)}</span>
                        <span class="jr-path-meta">${view.progress.learned}/${view.progress.total} topics ·
                            ${view.next_milestone ? `next: ${esc(view.next_milestone.label)}` : "complete"}</span>
                        <span class="jr-mini-bar" aria-hidden="true"><span style="width:${view.progress.percent}%"></span></span>
                        <span class="jr-percent">${view.progress.percent}%</span>
                    </button>
                    ${open ? `<div class="jr-path-body">${pathHtml(view, false)}</div>` : ""}
                </article>`;
        }).join("");
    }


    /* ================= EVENTS ================= */

    async function handleClick(event) {
        const button = event.target.closest("[data-jr]");
        if (!button || button.disabled) {
            return;
        }
        switch (button.dataset.jr) {
            case "learn":
                learnNext(button);
                break;
            case "assess":
                NexoraLearning.openAssessment(button.dataset.path, button.dataset.kind, Boolean(button.dataset.new));
                break;
            case "open": {
                const app = shell();
                if (app) {
                    await app.openInteraction(button.dataset.id, { view: "ask" });
                }
                break;
            }
            case "open-topic":
                await openTopic(button);
                break;
            case "open-lesson":
                await openStoredLesson(button);
                break;
            case "close-lesson":
                nav.lesson = null;
                redraw();
                break;
            case "toggle":
                if (page.open.has(button.dataset.path)) {
                    page.open.delete(button.dataset.path);
                }
                else {
                    page.open.add(button.dataset.path);
                }
                renderPage();
                break;
            default:
                break;
        }
    }

    function start() {
        document.addEventListener("click", handleClick);
    }

    return {
        start,
        answerShown,
        hide,
        loadPage,
        pathUpdated,
        viewFor,
        recommendationHtml,
        pathHtml,
        isPageStale: () => page.paths === null
    };

})();

NexoraJourney.start();
