/* =========================================================
   NEXORA APP SHELL
   ---------------------------------------------------------
   Pages, sidebar, the selected interaction and history.

   - Pages are sections of the same document, chosen by the URL hash:
       #/ask  #/hallucination  #/reliability  #/history  #/about
     (#/settings, from older links, opens About.)
     A selected interaction travels in the hash too (#/reliability?id=…),
     so a refresh or a shared link reopens the same answer.
   - Exactly one interaction is selected at a time. Rendering it fills
     the cards on every page at once (renderResults in nexora.js), so
     switching pages never loses or replaces it.
   - History lives on the server (SQLite). The server saves each answer
     once when it is complete; this file only lists, opens and deletes.
   ========================================================= */

const NexoraApp = (() => {

    const VIEWS = {
        home: "Home",
        courses: "Explore Courses",
        course: "Course",
        "my-learning": "My Learning",
        achievements: "Achievements",
        profile: "Profile",
        lesson: "Lesson",
        assessment: "Assessment",
        ask: "Content Generator",
        hallucination: "Hallucination Detection",
        reliability: "Reliability Score",
        "verify-content": "Content Verification",
        operations: "Operations",
        path: "Learning Path",
        learning: "My Progress",
        history: "History",
        about: "About NEXORA"
    };

    // Pages that show the selected interaction.
    const SELECTION_VIEWS = ["ask", "hallucination", "reliability"];

    const RECENT_LIMIT = 20;
    const MOBILE_QUERY = window.matchMedia("(max-width: 900px)");

    const app = {
        view: "ask",
        current: null,      // { id, data }: the selected interaction
        pending: null,      // { question }: a generation in progress
        live: false,        // the pages are showing that generation
        cache: new Map(),   // id -> saved result (this session)
        level: null,        // learning level being viewed
        rendering: null,    // whole interaction while one level renders
        firstRoute: true
    };

    const $ = id => document.getElementById(id);


    /* ================= SMALL HELPERS ================= */

    // Browser storage is a convenience only (sidebar state, defaults);
    // it can be unavailable, so every access is guarded.
    const store = {
        get(key, fallback) {
            try {
                const value = localStorage.getItem(key);
                return value === null ? fallback : JSON.parse(value);
            }
            catch (error) {
                return fallback;
            }
        },
        set(key, value) {
            try {
                localStorage.setItem(key, JSON.stringify(value));
                return true;
            }
            catch (error) {
                return false;
            }
        }
    };

    function formatDate(iso) {
        if (!iso) {
            return "";
        }
        const date = new Date(iso);
        if (Number.isNaN(date.getTime())) {
            return "";
        }
        return date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
    }

    function shortDate(iso) {
        const date = new Date(iso);
        if (Number.isNaN(date.getTime())) {
            return "";
        }
        const today = new Date();
        return date.toDateString() === today.toDateString()
            ? date.toLocaleTimeString(undefined, { timeStyle: "short" })
            : date.toLocaleDateString(undefined, { day: "numeric", month: "short" });
    }

    function plural(n, word, many) {
        return `${n} ${n === 1 ? word : (many || word + "s")}`;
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
            // non-JSON error page
        }
        if (!response.ok) {
            const error = new Error((body && body.message) || `Server returned ${response.status}`);
            error.status = response.status;
            throw error;
        }
        return body;
    }


    /* ================= TOAST ================= */

    let toastTimer = null;

    function toast(message, { action, onAction, kind = "info" } = {}) {

        const box = $("toast");
        box.className = `toast toast-${kind}`;
        box.innerHTML = "";

        const text = document.createElement("span");
        text.textContent = message;
        box.appendChild(text);

        if (action) {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "toast-action";
            button.textContent = action;
            button.addEventListener("click", () => {
                box.hidden = true;
                onAction();
            });
            box.appendChild(button);
        }

        const close = document.createElement("button");
        close.type = "button";
        close.className = "toast-close";
        close.setAttribute("aria-label", "Dismiss");
        close.innerHTML = iconSvg("close");
        close.addEventListener("click", () => { box.hidden = true; });
        box.appendChild(close);

        box.hidden = false;
        clearTimeout(toastTimer);
        toastTimer = setTimeout(() => { box.hidden = true; }, action ? 15000 : 6000);

    }


    /* ================= CONFIRMATION ================= */

    function confirmAction(title, text, okLabel = "Delete") {

        const dialog = $("confirmDialog");

        $("confirmTitle").textContent = title;
        $("confirmText").textContent = text;
        $("confirmOk").textContent = okLabel;

        if (typeof dialog.showModal !== "function") {
            return Promise.resolve(window.confirm(`${title}\n\n${text}`));
        }

        return new Promise(resolve => {
            dialog.returnValue = "cancel";
            dialog.addEventListener("close", () => resolve(dialog.returnValue === "confirm"), { once: true });
            dialog.showModal();
            dialog.querySelector('button[value="cancel"]').focus();
        });

    }


    /* ================= ROUTING ================= */

    function parseHash() {

        const raw = location.hash.replace(/^#\/?/, "").replace(/^settings\b/, "about");
        const [path, query = ""] = raw.split("?");
        const view = Object.prototype.hasOwnProperty.call(VIEWS, path) ? path : "home";
        const params = new URLSearchParams(query);
        const id = params.get("id");
        const level = params.get("level");

        const legacy = /^#\/?settings\b/.test(location.hash);
        return {
            view,
            params,
            id: id && /^[0-9a-f]{32}$/.test(id) ? id : null,
            level: LEVELS.includes(level) ? level : null,
            known: path in VIEWS && !legacy
        };

    }

    // The selected interaction and the level being viewed travel in the
    // hash, so a refresh or a shared link shows the same answer.
    function hashFor(view, id = app.current && app.current.id, level = app.level) {
        if (!(id && SELECTION_VIEWS.includes(view))) {
            return `#/${view}`;
        }
        return `#/${view}?id=${id}` + (level ? `&level=${level}` : "");
    }

    function setHash(view, replace = true) {
        const target = hashFor(view);
        if (location.hash === target) {
            return;
        }
        if (replace) {
            window.history.replaceState(null, "", target);
        }
        else {
            window.history.pushState(null, "", target);
        }
    }

    function go(view) {
        const target = hashFor(view);
        if (location.hash === target) {
            route();
        }
        else {
            location.hash = target;
        }
    }

    async function route() {

        const { view, params, id, level, known } = parseHash();

        if (!known) {
            setHash(view);
        }

        showView(view);
        if (view !== "lesson") {
            NexoraLearning.detachQuiz();      // a lesson's quiz card returns under the answer
        }

        if (id && (!app.current || app.current.id !== id)) {
            await openInteraction(id, { stay: true, level });
        }
        else if (id && level && level !== app.level) {
            selectLevel(level, { updateHash: false });
        }

        if (["home", "courses", "course", "my-learning"].includes(view)) {
            NexoraCourses.show(view, params);
        }
        else if (view === "profile") {
            NexoraAccount.loadProfile();
        }
        else if (view === "lesson") {
            NexoraLesson.show(params);
        }
        else if (view === "assessment") {
            NexoraAssessment.show(params);
        }
        else if (view === "achievements") {
            NexoraAchievements.show();
        }
        else if (view === "history") {
            loadHistoryPage();
        }
        else if (view === "learning") {
            NexoraLearning.loadPage();
        }
        else if (view === "path") {
            NexoraJourney.loadPage();
            NexoraPath.loadPage();
        }
        else if (view === "about") {
            loadAboutPage();
        }
        else if (view === "verify-content") {
            NexoraVerify.show();
        }
        else if (view === "operations") {
            NexoraOps.show();
        }

        // the streak follows the learner's activity (a lesson, quiz or assessment just done)
        NexoraAchievements.refreshChip();
        closeDrawer();
        app.firstRoute = false;

    }

    function showView(view) {

        app.view = view;

        document.querySelectorAll(".view").forEach(section => {
            section.hidden = section.dataset.view !== view;
        });

        document.querySelectorAll(".sb-item[data-nav]").forEach(link => {
            if (link.dataset.nav === view) {
                link.setAttribute("aria-current", "page");
            }
            else {
                link.removeAttribute("aria-current");
            }
        });

        $("pageTitle").textContent = VIEWS[view];
        document.title = `${VIEWS[view]} · NEXORA`;

        updateSelectionUi();

        if (!app.firstRoute) {
            // a generation that brought the reader here shows its progress
            if (view === "ask" && isFollowing()) {
                revealProgress();
            }
            else {
                window.scrollTo({ top: 0 });
            }
            $("mainContent").focus({ preventScroll: true });
        }

    }

    function updateNavLinks() {

        document.querySelectorAll("[data-nav]").forEach(link => {
            link.setAttribute("href", hashFor(link.dataset.nav));
        });

        document.querySelectorAll("[data-nav-link]").forEach(link => {
            link.setAttribute("href", hashFor(link.dataset.navLink));
        });

    }


    /* ================= LEARNING LEVELS ================= */
    /*
     * One interaction holds up to three answers (see backend
     * multilevel.py). Each has its own claims, verification, corrections,
     * checks and reliability. Switching level renders the chosen
     * answer's saved data on every page; nothing is requested again.
     */

    const LEVEL_FIELDS = [
        "generator", "claims", "verification", "consistency", "correction", "checks",
        "diagram", "reliability", "reliability_score", "verification_confidence", "risk_level"
    ];

    // The level an interaction opens at.
    function defaultLevel(data) {
        if (data.variants) {
            return data.selected_level || data.preferred_level;
        }
        return (data.content && data.content.level) || (data.preferences || {}).level || "beginner";
    }

    // The data of one level, in the shape renderResults expects, or null
    // when that level has no answer.
    function viewFor(data, level) {

        if (!data.variants) {
            return level === defaultLevel(data) ? data : null;
        }

        const variant = data.variants[level];
        if (!variant || variant.status !== "ready") {
            return null;
        }

        const view = { ...data };
        LEVEL_FIELDS.forEach(key => { view[key] = variant[key]; });
        view.consistency = variant.consistency || [];
        view.content = { ...variant.content };
        return view;

    }

    // State of each level: ready, active (being written), queued,
    // failed, interrupted (saved while unfinished) or missing (saved
    // before multi-level answers).
    function levelStates(data) {

        const states = {};

        if (data && data.variants) {
            const generating = app.pending && app.pending.id === data.interaction_id;
            LEVELS.forEach(level => {
                const variant = data.variants[level];
                if (!variant) {
                    states[level] = { status: "missing" };
                }
                else if (variant.status === "pending") {
                    states[level] = { status: !generating ? "interrupted"
                        : app.pending.activeLevel === level ? "active" : "queued" };
                }
                else {
                    states[level] = { status: variant.status, error: variant.error,
                                      score: variant.reliability_score };
                }
            });
        }
        else if (data) {
            const own = defaultLevel(data);
            LEVELS.forEach(level => {
                states[level] = level === own
                    ? { status: "ready", score: data.reliability_score }
                    : { status: "missing" };
            });
        }
        else if (app.pending && app.live) {
            LEVELS.forEach(level => {
                states[level] = { status: level === app.pending.level ? "active" : "queued" };
            });
        }

        return states;

    }

    const LEVEL_NOTE = {
        active: "Preparing",
        queued: "Queued",
        failed: "Failed",
        cancelled: "Stopped",
        interrupted: "Not finished",
        missing: "Not generated"
    };

    function levelStatusText(states, data) {

        const names = levels => levels.map(levelLabel).join(" and ");
        const of = status => LEVELS.filter(level => (states[level] || {}).status === status);
        const parts = [];

        if (!data && app.pending && app.live) {
            const others = LEVELS.filter(level => level !== app.pending.level);
            return `Writing the ${levelLabel(app.pending.level)} answer first; ` +
                   `${names(others)} are prepared after it.`;
        }

        const active = of("active");
        if (active.length) {
            const stage = app.pending && app.pending.stage;
            const doing = stage && STAGE_ACTIVE_TEXT[stage]
                ? STAGE_ACTIVE_TEXT[stage].replace(/…$/, "").toLowerCase() : "starting";
            parts.push(`Preparing ${levelLabel(active[0])}: ${doing}…` +
                       (of("queued").length ? ` Then ${names(of("queued"))}.` : "") +
                       " Finished levels can be opened now.");
        }

        of("failed").forEach(level => {
            parts.push(`${levelLabel(level)} could not be generated: ${states[level].error || "unknown error"}.`);
        });

        if (of("cancelled").length) {
            parts.push(`${names(of("cancelled"))} ${of("cancelled").length === 1 ? "was" : "were"} ` +
                       "not generated: you stopped the generation.");
        }

        if (of("interrupted").length) {
            parts.push(`${names(of("interrupted"))} ${of("interrupted").length === 1 ? "was" : "were"} ` +
                       "not finished (generation was interrupted).");
        }

        if (data && !data.variants) {
            parts.push(`Saved before answers were prepared at all three levels: only ` +
                       `${levelLabel(defaultLevel(data))} exists for this question.`);
        }

        return parts.join(" ");

    }

    function renderLevelSwitchers() {

        const data = app.current ? app.current.data : null;
        const states = levelStates(data);
        const viewing = app.current ? app.level : (app.pending && app.pending.level);
        const focused = document.activeElement && document.activeElement.classList.contains("level-tab")
            ? document.activeElement.closest("[data-level-switch]") : null;

        document.querySelectorAll("[data-level-switch]").forEach(box => {

            box.innerHTML = LEVELS.map(level => {
                const st = states[level] || { status: "missing" };
                const ready = st.status === "ready";
                const selected = level === viewing;
                const note = ready
                    ? (typeof st.score === "number" ? `${st.score}%` : "")
                    : LEVEL_NOTE[st.status] || "";
                const title = ready
                    ? `${levelLabel(level)} answer` + (typeof st.score === "number" ? ` · reliability ${st.score}%` : "")
                    : `${levelLabel(level)}: ${(LEVEL_NOTE[st.status] || "").toLowerCase()}`;
                return `
                    <button type="button" role="tab" class="level-tab is-${st.status}"
                            data-level="${level}" aria-selected="${selected}"
                            tabindex="${selected ? 0 : -1}" title="${escapeHtml(title)}"
                            ${ready ? "" : 'aria-disabled="true"'}>
                        ${st.status === "active" ? '<span class="level-spinner" aria-hidden="true"></span>' : ""}
                        <span class="level-name">${levelLabel(level)}</span>
                        ${note ? `<span class="level-note">${escapeHtml(note)}</span>` : ""}
                    </button>`;
            }).join("");

        });

        const text = levelStatusText(states, data);
        // While levels are prepared the line keeps a steady height, so its
        // changing text does not move the answer below it.
        const preparing = Boolean(app.pending && app.live);
        document.querySelectorAll("[data-level-status]").forEach(line => {
            line.textContent = text;
            line.hidden = !text;
            line.classList.toggle("is-preparing", preparing);
        });

        if (focused) {
            const again = focused.querySelector(`.level-tab[data-level="${viewing}"]`);
            if (again) {
                again.focus();
            }
        }

    }

    // Renders one level of an interaction on every page.
    function display(data, level) {

        const view = viewFor(data, level);
        if (!view) {
            return false;
        }

        app.level = level;
        app.rendering = data;
        try {
            renderResults(view);      // calls afterRender
        }
        finally {
            app.rendering = null;
        }
        return true;

    }

    // A visual made on demand (POST /visuals) joins the saved answer here too,
    // so it stays when the level is switched or the answer reopened.
    function adoptVisual(id, level, visual) {
        const data = app.cache.get(id) || (app.current && app.current.id === id ? app.current.data : null);
        if (!data) {
            return;
        }
        if (data.variants && data.variants[level]) {
            data.variants[level].diagram = visual;
        }
        if (!data.variants || data.selected_level === level) {
            data.diagram = visual;
        }
        if (app.current && app.current.id === id) {
            app.current.data = data;
            if (app.level === level) {
                state.streamingShown = true;
                display(data, level);
            }
        }
    }

    function selectLevel(level, { updateHash = true } = {}) {

        if (!app.current) {
            return;
        }

        const st = levelStates(app.current.data)[level];
        if (!st || st.status !== "ready" || level === app.level) {
            renderLevelSwitchers();
            return;
        }

        // Keep the reader's scroll position: this is not a new answer.
        state.streamingShown = true;
        display(app.current.data, level);

        if (updateHash && SELECTION_VIEWS.includes(app.view)) {
            setHash(app.view);
        }

    }

    function handleLevelClick(event) {

        const tab = event.target.closest(".level-tab");
        if (!tab || tab.getAttribute("aria-disabled") === "true") {
            return;
        }
        // The switchers are re-rendered, so keep the container, not the tab.
        const box = tab.closest("[data-level-switch]");
        const level = tab.dataset.level;
        selectLevel(level);
        const again = box && box.querySelector(`.level-tab[data-level="${level}"]`);
        if (again) {
            again.focus({ preventScroll: true });
        }

    }

    // Arrow keys move between the finished levels (WAI-ARIA tabs).
    function handleLevelKeys(event) {

        const tab = event.target.closest(".level-tab");
        if (!tab || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
            return;
        }
        event.preventDefault();

        const tabs = Array.from(tab.closest("[data-level-switch]").querySelectorAll(".level-tab"))
            .filter(t => t.getAttribute("aria-disabled") !== "true");
        const index = tabs.indexOf(tab);
        const next = event.key === "Home" ? tabs[0]
            : event.key === "End" ? tabs[tabs.length - 1]
            : tabs[(index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length];

        if (next) {
            const box = tab.closest("[data-level-switch]");
            selectLevel(next.dataset.level);
            const again = box.querySelector(`.level-tab[data-level="${next.dataset.level}"]`);
            if (again) {
                again.focus();
            }
        }

    }


    /* ================= SELECTED INTERACTION ================= */

    function generationIsShown() {
        return app.live;
    }

    function selectionQuestion() {
        if (app.live && app.pending && !app.current) {
            return app.pending.question;
        }
        return app.current ? app.current.data.topic : "";
    }

    function selectionMeta() {

        if (app.live && app.pending && !app.current) {
            return "Being generated now";
        }
        if (!app.current) {
            return "";
        }

        const data = app.current.data;
        const prefs = data.preferences || {};
        const parts = [
            formatDate(data.created_at),
            prefs.level ? `Preferred level: ${levelLabel(prefs.level)}` : "",
            capitalize(prefs.style || ""),
            (prefs.interests || []).length ? prefs.interests.join(", ") : "",
            data.generator && data.generator.model
        ];

        return parts.filter(Boolean).join(" · ");

    }

    function updateSelectionUi() {

        const showingPending = app.live && Boolean(app.pending);
        const has = Boolean(app.current) || showingPending;
        // While a new answer is still being checked, the analysis pages
        // show only its question and a progress note, never the cards of
        // the previously selected answer.
        const waiting = showingPending && !app.current;

        ["hallucination", "reliability"].forEach(view => {

            const section = $(`view-${view}`);
            section.querySelector("[data-empty]").hidden = has;

            const content = section.querySelector("[data-content]");
            content.hidden = !has;
            content.classList.toggle("waiting", waiting);
            content.querySelector("[data-pending]").hidden = !waiting;
            content.querySelector("[data-context-question]").textContent = selectionQuestion();
            content.querySelector("[data-context-meta]").textContent = selectionMeta();

        });

        const chip = $("selectionChip");
        chip.hidden = !(has && SELECTION_VIEWS.includes(app.view) && app.view !== "ask");
        $("selectionText").textContent = selectionQuestion() +
            (app.current && app.level ? ` · ${levelLabel(app.level)}` : "");
        chip.title = selectionQuestion();

        document.querySelectorAll(".recent-item").forEach(item => {
            const active = Boolean(app.current) && item.dataset.id === app.current.id;
            item.classList.toggle("active", active);
            const open = item.querySelector(".recent-open");
            if (active) {
                open.setAttribute("aria-current", "true");
            }
            else {
                open.removeAttribute("aria-current");
            }
        });

        renderLevelSwitchers();
        updateNavLinks();

    }

    /*
     * Shows a saved interaction on every page. Nothing is regenerated:
     * the stored result is rendered exactly as it was returned.
     */
    function showInteraction(data, level = null) {

        if (app.pending && app.live) {
            // A generation is still running: it continues and is saved,
            // but stops drawing over the interaction the reader chose.
            app.live = false;
            hideLoading();
        }

        state.streamingShown = false;
        hideError();
        hideLoading();
        $("pipelineCard").hidden = true;

        topicInput.value = data.topic || "";
        fitQuestionBox();
        state.lastQuestion = data.topic || "";

        if (!(level && display(data, level))) {
            display(data, defaultLevel(data));
        }

    }

    async function openInteraction(id, { stay = false, view = null, level = null } = {}) {

        let data = app.cache.get(id);

        if (!data) {
            try {
                data = await api(`/history/${id}`);
                app.cache.set(id, data);
            }
            catch (error) {
                toast(error.status === 404
                    ? "That question is no longer in your history."
                    : `Could not open the saved question: ${error.message}`, { kind: "error" });
                if (app.current && app.current.id === id) {
                    clearSelection();
                }
                setHash(app.view);
                updateSelectionUi();
                return;
            }
        }

        showInteraction(data, level);

        if (!stay) {
            go(view || (SELECTION_VIEWS.includes(app.view) ? app.view : "ask"));
        }
        else {
            setHash(app.view);
        }

        closeDrawer();

    }

    function clearSelection() {

        app.current = null;
        app.level = null;
        state.lastResponse = null;
        state.lastQuestion = "";
        results.classList.remove("show");
        $("pipelineCard").hidden = true;
        hideError();
        NexoraLearning.hideQuiz();
        updateSelectionUi();

    }

    // Called by renderResults (nexora.js) after every render. "data" is
    // the rendered level; the whole interaction is app.rendering.
    function afterRender(data) {

        const full = app.rendering || data;
        app.current = { id: data.interaction_id || null, data: full };
        if (!app.level || !viewFor(full, app.level)) {
            app.level = defaultLevel(full);
        }

        if (data.interaction_id) {
            app.cache.set(data.interaction_id, full);
        }

        const content = (data.content && data.content.content) || "";
        const hdAnswer = $("hdAnswer");
        hdAnswer.innerHTML = renderMarkdown(content);
        enhanceAnswer(hdAnswer);

        const date = $("resultDate");
        date.hidden = !data.created_at;
        date.textContent = data.created_at ? formatDate(data.created_at) : "";

        renderAskSummary(data);
        renderOverview(data);

        // "Test your understanding" for the level being shown
        NexoraLearning.answerShown(full, app.level);

        if (SELECTION_VIEWS.includes(app.view)) {
            setHash(app.view);
        }

        updateSelectionUi();

    }


    /* ================= GENERATION HOOKS ================= */

    function generationStarted(question) {

        app.pending = {
            question,
            id: null,              // known once the first level is saved
            level: state.level,    // shown first
            activeLevel: state.level,
            stage: null,
            rendered: false
        };
        app.live = true;
        app.current = null;
        app.level = state.level;
        NexoraLearning.hideQuiz();

        $("pipelineCard").hidden = false;
        $("askSummaryBody").innerHTML =
            `<span class="pending-note">Checks run once the answer is complete.</span>`;

        if (app.view !== "ask") {
            go("ask");
        }
        setHash("ask");
        updateSelectionUi();

    }

    function nextPendingLevel(data) {
        return (data.levels || LEVELS).find(level =>
            data.variants && data.variants[level] && data.variants[level].status === "pending") || null;
    }

    // A level finished (stream event). The first one is shown at once; the
    // others only update the level switchers.
    // current: the event belongs to the generation running now (false for
    // the levels of an earlier question still being prepared).
    function variantReady(event, current = true) {

        const data = event.interaction;
        const id = data.interaction_id;

        if (id) {
            app.cache.set(id, data);
        }

        const ours = current && app.pending && (app.pending.id === null || app.pending.id === id);

        if (ours) {
            app.pending.id = id;
            app.pending.activeLevel = nextPendingLevel(data);
            app.pending.stage = null;

            if (!app.pending.listed) {
                app.pending.listed = true;
                refreshRecent();
            }
            // rendered: the reader has seen the answer (decides the toast's
            // wording when every level is ready), not merely that a level exists
            if (!app.pending.rendered && app.live) {
                app.pending.rendered = true;
                hideLoading();
                display(data, data.selected_level);
                return;
            }
        }

        if (app.current && id && app.current.id === id) {
            app.current.data = data;
            updateSelectionUi();
        }

    }

    // Progress of a level prepared in the background.
    function levelStage(event) {

        if (!app.pending) {
            return;
        }
        app.pending.activeLevel = event.level;
        if (event.status === "active") {
            app.pending.stage = event.stage;
        }
        if (app.current && app.current.id === app.pending.id) {
            renderLevelSwitchers();
        }

    }

    // Returns true when the answer was already shown (first level).
    function generationFinished(data, shown) {

        const question = app.pending ? app.pending.question : data.topic;
        const rendered = Boolean(app.pending && app.pending.rendered);
        const id = data.interaction_id;

        app.pending = null;
        app.live = false;

        if (id) {
            app.cache.set(id, data);
        }

        if (app.current && id && app.current.id === id) {
            app.current.data = data;
        }

        if (!shown && id) {
            toast(rendered
                ? `All levels of your answer to “${question}” are ready.`
                : `Your answer to “${question}” is ready.`, {
                action: "Open",
                onAction: () => openInteraction(id, { view: "ask" })
            });
        }

        if (data.history_error) {
            toast(data.history_error, { kind: "error" });
        }

        updateSelectionUi();
        refreshRecent();

        if (app.view === "history") {
            loadHistoryPage();
        }

        return rendered && shown;

    }

    // Stop Generating was pressed. Returns true when a finished level is
    // shown (it stays; the unfinished levels are marked as stopped).
    function generationStopped() {

        const pending = app.pending;
        app.pending = null;
        app.live = false;

        const data = app.current && pending && app.current.id === pending.id ? app.current.data : null;

        if (data && data.variants) {
            markStopped(data);
            display(data, app.level);
            updateSelectionUi();
        }
        else {
            app.current = null;
            updateSelectionUi();
        }

        // The server keeps what had finished (it may finish a level in the
        // moment before the stop arrives): the lists show what it saved.
        refreshRecent();
        setTimeout(refreshRecent, 1500);

        return Boolean(data);

    }

    function markStopped(data) {
        Object.values(data.variants || {}).forEach(variant => {
            if (variant.status === "pending") {
                variant.status = "cancelled";
            }
        });
        data.cancelled = true;
        data.variants_complete = true;
        if (data.interaction_id) {
            app.cache.set(data.interaction_id, data);
        }
    }

    // The server reported a stop it carried out itself: show what it kept.
    function adoptStopped(interaction) {
        if (interaction && interaction.interaction_id && app.pending) {
            app.pending.id = interaction.interaction_id;
            if (!app.current || app.current.id !== interaction.interaction_id) {
                app.current = { id: interaction.interaction_id, data: interaction };
            }
            else {
                app.current.data = interaction;
            }
        }
    }

    function generationFailed(error, prefix) {

        const shown = app.live;
        const question = app.pending ? app.pending.question : "";

        app.pending = null;
        app.live = false;

        if (!shown) {
            toast(`${prefix} “${question}”: ${error.message}`, { kind: "error" });
        }

        updateSelectionUi();

    }


    /* ================= ANALYSIS SUMMARIES ================= */

    function countStatuses(claims) {
        const counts = {};
        claims.forEach(claim => {
            counts[claim.status] = (counts[claim.status] || 0) + 1;
        });
        return counts;
    }

    // Plain-language result of the hallucination checks, computed only
    // from the verdicts the backend returned.
    function hallucinationVerdict(data) {

        const claims = (data.claims && data.claims.claims) || [];
        const verification = data.verification || {};
        const counts = countStatuses(claims);
        const n = claims.length;
        const positive = (counts.SUPPORTED || 0) + (counts.LIKELY_SUPPORTED || 0);
        const contradicted = counts.CONTRADICTED || 0;
        const unconfirmed = n - positive - contradicted;
        const exact = claims.filter(c => c.method === "deterministic").length;

        if (n === 0) {
            return { kind: "neutral", counts, n,
                title: "No factual claims to check",
                text: "The answer contained no sentences that state checkable facts." };
        }

        if (!verification.available) {
            // Without the verifier the text claims are unchecked, even if
            // code or maths could still be checked exactly.
            const exactClaims = claims.filter(c => c.method === "deterministic");
            const passed = exactClaims.filter(c => c.status === "SUPPORTED").length;
            const failed = exactClaims.filter(c => c.status === "CONTRADICTED").length;
            return { kind: failed ? "danger" : "error", counts, n,
                title: exact ? "The text claims could not be checked" : "The claims could not be checked",
                text: `Verification did not run: ${String(verification.error || "the verification model is unavailable").replace(/\.$/, "")}. ` +
                      (exact
                          ? `Only the exact code and maths checks ran: ${passed} passed, ${failed} failed. `
                          : "") +
                      "Nothing here says whether the rest of the answer is right or wrong." };
        }

        if (contradicted) {
            return { kind: "danger", counts, n,
                title: `${plural(contradicted, "claim")} contradicted`,
                text: "Possible hallucinations: these statements conflict with evidence in the knowledge base, " +
                      "or failed an exact code or maths check. Each is listed below with its evidence." };
        }

        // The answer contradicting itself is a possible hallucination even
        // when the evidence contradicts no single claim (the validation
        // report calls this "misleading"; this card must not say "supported").
        const conflicts = (data.consistency || []).length;
        if (conflicts) {
            return { kind: "danger", counts, n,
                title: `The answer contradicts itself in ${plural(conflicts, "place")}`,
                text: "Two of its statements cannot both be true, so at least one of them is wrong. " +
                      "Both statements of each pair are listed under Flagged statements." };
        }

        if (unconfirmed > 0) {
            return { kind: "warning", counts, n,
                title: `No contradictions found; ${unconfirmed} of ${n} claims unconfirmed`,
                text: "Unconfirmed is not the same as wrong: the knowledge base had no passage that settles these claims." +
                      (verification.available ? "" : ` Text claims were not checked (${verification.error || "verifier unavailable"}).`) };
        }

        return { kind: "success", counts, n,
            title: "Every claim is supported by evidence",
            text: "Each claim matched a passage in the knowledge base or passed an exact check. " +
                  "This is evidence, not proof: the knowledge base itself can be incomplete." };

    }

    function verdictChips(counts) {
        return STATUS_ORDER
            .filter(status => counts[status])
            .map(status => {
                const info = STATUS_INFO[status];
                return `<span class="count-chip status-${info.css}">
                            <span aria-hidden="true">${info.icon}</span>
                            ${counts[status]} ${info.label.toLowerCase()}
                        </span>`;
            })
            .join("");
    }

    function renderOverview(data) {

        const verdict = hallucinationVerdict(data);
        const conflicts = (data.consistency || []).length;
        const edits = ((data.correction || {}).edits || []);
        const changed = edits.filter(e => e.action !== "kept").length;
        const checks = data.checks || {};
        const failedChecks = (checks.code || []).filter(b => b.status === "failed").length +
            (checks.math && checks.math.final && checks.math.final.status === "wrong" ? 1 : 0);

        const extras = [];
        if (conflicts) {
            extras.push(`${plural(conflicts, "pair")} of claims contradict each other.`);
        }
        if (changed) {
            extras.push(`${plural(changed, "sentence")} ${changed === 1 ? "was" : "were"} corrected or removed by self-correction.`);
        }
        if (failedChecks) {
            extras.push(`${plural(failedChecks, "code or maths check")} failed.`);
        }

        $("hdOverview").className = `card overview-card overview-${verdict.kind}`;
        $("hdOverview").innerHTML = `
            <div class="overview-head">
                <span class="overview-icon" aria-hidden="true">${iconSvg(
                    verdict.kind === "success" ? "check" : verdict.kind === "neutral" ? "info" : "alert")}</span>
                <div>
                    <h3>${escapeHtml(verdict.title)}</h3>
                    <p>${escapeHtml(verdict.text)}</p>
                </div>
            </div>
            ${verdict.n ? `<div class="claim-counts">${verdictChips(verdict.counts)}</div>` : ""}
            ${extras.length ? `<ul class="overview-extras">${extras.map(e => `<li>${escapeHtml(e)}</li>`).join("")}</ul>` : ""}
            <details class="overview-legend">
                <summary>What the verdicts mean</summary>
                <dl>
                    <dt>Supported / likely supported</dt><dd>A passage in the knowledge base states the same thing.</dd>
                    <dt>Contradicted</dt><dd>A passage about the same subject states the opposite, or an exact check failed.</dd>
                    <dt>Uncertain</dt><dd>Related passages exist but neither confirm nor contradict the claim.</dd>
                    <dt>Not verified</dt><dd>No relevant passage was found, so the claim could not be checked.</dd>
                    <dt>Passed / failed exact check</dt><dd>Code that was run, or maths that was recomputed.</dd>
                </dl>
            </details>
        `;

    }

    function renderAskSummary(data) {

        const reliability = data.reliability || {};
        const score = reliability.reliability_score;
        const risk = String(reliability.risk_level || data.risk_level || "UNVERIFIED").toUpperCase();
        const verdict = hallucinationVerdict(data);

        $("askSummaryBody").innerHTML = `
            <div class="summary-score">
                ${typeof score === "number"
                    ? `<span class="summary-number">${score}%</span>`
                    : `<span class="no-score">No score</span>`}
                <span id="askRisk" class="risk"></span>
            </div>
            <p class="summary-text summary-${verdict.kind}">${escapeHtml(verdict.title)}</p>
            ${verdict.n ? `<div class="claim-counts claim-counts-small">${verdictChips(verdict.counts)}</div>` : ""}
        `;

        setRiskBadge($("askRisk"), risk);

    }


    /* ================= RECENT QUESTIONS (SIDEBAR) ================= */

    function recentItemHtml(item) {
        const question = escapeHtml(item.question);
        return `
            <li class="recent-item" data-id="${item.id}">
                <button type="button" class="recent-open" title="${question}" data-open="${item.id}">
                    <span class="recent-question">${question}</span>
                    <span class="recent-date">${escapeHtml(shortDate(item.created_at))}</span>
                </button>
                <button type="button" class="recent-delete" data-delete="${item.id}"
                        aria-label="Delete “${question}” from history" title="Delete">
                    ${iconSvg("trash")}
                </button>
            </li>`;
    }

    async function refreshRecent() {

        const list = $("recentList");

        try {
            const body = await api(`/history?limit=${RECENT_LIMIT}`);
            list.innerHTML = body.items.map(recentItemHtml).join("");
            $("recentEmpty").textContent = "Your questions will appear here.";
            $("recentEmpty").hidden = body.items.length > 0;
            $("recentCount").textContent = body.total ? String(body.total) : "";
            $("clearHistorySidebar").hidden = body.total === 0;
            $("clearHistoryBtn").hidden = body.total === 0;
        }
        catch (error) {
            list.innerHTML = "";
            $("recentEmpty").hidden = false;
            $("recentEmpty").textContent = `History unavailable: ${error.message}`;
        }

        updateSelectionUi();

    }

    async function deleteInteraction(id, question) {

        const ok = await confirmAction(
            "Delete this question?",
            `“${question}” and its saved analysis will be removed from your history. This cannot be undone.`
        );

        if (!ok) {
            return;
        }

        try {
            await api(`/history/${id}`, { method: "DELETE" });
        }
        catch (error) {
            if (error.status !== 404) {
                toast(`Could not delete: ${error.message}`, { kind: "error" });
                return;
            }
        }

        app.cache.delete(id);

        if (app.current && app.current.id === id) {
            clearSelection();
            setHash(app.view);
        }

        toast("Deleted from history.");
        refreshRecent();

        if (app.view === "history") {
            loadHistoryPage();
        }
        if (app.view === "about") {
            loadAboutPage();
        }

    }

    async function clearHistory() {

        const ok = await confirmAction(
            "Clear the whole history?",
            "Every saved question and its analysis will be deleted from this computer. This cannot be undone.",
            "Clear history"
        );

        if (!ok) {
            return;
        }

        try {
            const body = await api("/history", { method: "DELETE", body: JSON.stringify({ confirm: true }) });
            toast(`History cleared (${plural(body.deleted, "question")} deleted).`);
        }
        catch (error) {
            toast(`Could not clear the history: ${error.message}`, { kind: "error" });
            return;
        }

        app.cache.clear();
        if (app.current && app.current.id) {
            clearSelection();
            setHash(app.view);
        }

        refreshRecent();
        if (app.view === "history") {
            loadHistoryPage();
        }
        if (app.view === "about") {
            loadAboutPage();
        }

    }

    function handleListClick(event) {

        const open = event.target.closest("[data-open]");
        const remove = event.target.closest("[data-delete]");

        if (remove) {
            const item = remove.closest("[data-id]");
            const question = item.querySelector(".recent-question, .history-question").textContent;
            deleteInteraction(remove.dataset.delete, question);
        }
        else if (open) {
            openInteraction(open.dataset.open, { view: open.dataset.view || null });
        }

    }


    /* ================= HISTORY PAGE ================= */

    let searchTimer = null;
    let historyRequest = 0;

    function historyItemHtml(item) {

        const question = escapeHtml(item.question);
        const scored = typeof item.reliability_score === "number";
        const risk = String(item.risk_level || "UNVERIFIED").toUpperCase();
        const riskCss = risk === "LOW" ? "" : risk === "HIGH" ? "risk-high" : "risk-medium";
        const prefs = [item.level ? levelLabel(item.level) : "", capitalize(item.style || ""),
            (item.interests || []).join(", ")].filter(Boolean);

        return `
            <li class="history-item card" data-id="${item.id}">
                <div class="history-main">
                    <button type="button" class="history-question" data-open="${item.id}" data-view="ask"
                            title="Open this answer">${question}</button>
                    <div class="history-meta">
                        <span>${escapeHtml(formatDate(item.created_at))}</span>
                        ${prefs.map(p => `<span class="meta">${escapeHtml(p)}</span>`).join("")}
                        ${item.intent ? `<span class="meta">${escapeHtml(humanize(item.intent))}</span>` : ""}
                    </div>
                </div>
                <div class="history-side">
                    <div class="history-score" title="Reliability score">
                        ${scored
                            ? `<span class="history-score-number">${item.reliability_score}%</span>`
                            : `<span class="no-score">No score</span>`}
                        <span class="risk ${riskCss}">${escapeHtml(RISK_LABEL[risk] || risk)}</span>
                    </div>
                    <div class="history-facts">
                        ${plural(item.claims_total || 0, "claim")}${item.contradicted ? ` · <strong>${item.contradicted} contradicted</strong>` : ""}
                    </div>
                    <div class="history-actions">
                        <button type="button" class="btn-small" data-open="${item.id}" data-view="ask">Answer</button>
                        <button type="button" class="btn-small" data-open="${item.id}" data-view="hallucination">Hallucinations</button>
                        <button type="button" class="btn-small" data-open="${item.id}" data-view="reliability">Reliability</button>
                        <button type="button" class="btn-small btn-small-danger" data-delete="${item.id}"
                                aria-label="Delete “${question}”">${iconSvg("trash")}</button>
                    </div>
                </div>
            </li>`;

    }

    async function loadHistoryPage() {

        const query = $("historySearch").value.trim();
        const request = ++historyRequest;
        const error = $("historyError");

        try {
            const body = await api(`/history?q=${encodeURIComponent(query)}`);
            if (request !== historyRequest) {
                return;     // a newer search is on its way
            }

            error.classList.remove("show");
            $("historyList").innerHTML = body.items.map(historyItemHtml).join("");
            $("clearHistoryBtn").hidden = body.total === 0;

            const empty = body.items.length === 0;
            $("historyEmpty").hidden = !empty;
            if (empty) {
                $("historyEmptyTitle").textContent = body.total ? "No matching questions" : "No saved questions yet";
                $("historyEmptyText").textContent = body.total
                    ? `None of your ${plural(body.total, "saved question")} contains “${query}”.`
                    : "Your questions and their analyses are saved here automatically.";
            }

            $("historyCount").textContent = body.total === 0 ? "" : query
                ? `${plural(body.items.length, "question")} of ${body.total} match “${query}”`
                : plural(body.total, "saved question");

        }
        catch (err) {
            if (request !== historyRequest) {
                return;
            }
            $("historyList").innerHTML = "";
            $("historyEmpty").hidden = true;
            $("historyCount").textContent = "";
            error.textContent = `Could not load the history: ${err.message}`;
            error.classList.add("show");
        }

    }


    /* ================= DEFAULT PERSONALIZATION ================= */

    // The personalization controls are always on the Question Generation
    // page; "Save as default" remembers the current choices in this
    // browser so the next session starts with them.
    const DEFAULTS_KEY = "nexora.defaults";

    // Applies preferences to the Question Generation page (the same
    // buttons the reader would click).
    function applyPreferences(prefs) {

        const setGroup = (group, values) => {
            document.querySelectorAll(`.option[data-group="${group}"]`).forEach(button => {
                button.classList.toggle("active", values.includes(button.dataset.value));
            });
        };

        if (prefs.level) {
            setGroup("level", [prefs.level]);
            state.level = prefs.level;
        }
        if (prefs.style) {
            setGroup("style", [prefs.style]);
            state.style = prefs.style;
        }
        if (Array.isArray(prefs.interests)) {
            const interests = knownInterests(prefs.interests);
            setGroup("interest", interests);
            state.interests = interests;
        }

        syncPressedState();
        updateDNA();

    }

    let defaultsTimer = null;

    function saveDefaults() {

        const saved = store.set(DEFAULTS_KEY, {
            level: state.level, style: state.style, interests: state.interests.slice()
        });
        const status = $("defaultsStatus");
        status.textContent = saved
            ? "Saved as your default"
            : "Could not save: this browser blocks local storage";
        clearTimeout(defaultsTimer);
        defaultsTimer = setTimeout(() => { status.textContent = ""; }, 4000);

    }


    /* ================= ABOUT: THIS INSTALLATION ================= */

    async function loadAboutPage() {

        const info = $("systemInfo");
        const rows = [];

        try {
            const health = await api("/health");
            const llm = health.llm || {};
            const verifier = health.verifier || {};
            const knowledge = health.knowledge || {};
            rows.push(
                ["Answer model", llm.available ? `${llm.model} (${llm.backend}), available`
                    : `${llm.model || llm.backend} — not available, rule-based answers are used`],
                ["Claim verifier", verifier.installed
                    ? `Installed${verifier.device ? `, running on ${verifier.device}` : ""}${verifier.warm ? ` (${verifier.warm})` : ""}`
                    : "Not installed or turned off — claims are not verified"],
                ["Knowledge base", `${(knowledge.documents || 0).toLocaleString()} documents, ` +
                    `${(knowledge.chunks || 0).toLocaleString()} passages`],
                ["Code execution", health.code_execution
                    ? "On — code in answers is run in a temporary folder with a time limit"
                    : "Off — code is only syntax-checked"]
            );
        }
        catch (error) {
            rows.push(["Status", `Server not reachable: ${error.message}`]);
        }

        try {
            const body = await api("/history?limit=1");
            rows.push(["Saved history", `${plural(body.total, "question")} with ` +
                `${body.total === 1 ? "its analysis" : "their analyses"}, in data/history.db on this computer`]);
        }
        catch (error) {
            rows.push(["Saved history", `unavailable: ${error.message}`]);
        }

        info.innerHTML = rows.map(([k, v]) => `<dt>${escapeHtml(k)}</dt><dd>${escapeHtml(v)}</dd>`).join("");

    }


    /* ================= SIDEBAR ================= */

    const SIDEBAR_KEY = "nexora.sidebarCollapsed";

    function setCollapsed(collapsed) {
        $("appShell").classList.toggle("sb-collapsed", collapsed);
        const button = $("sbCollapse");
        button.setAttribute("aria-expanded", String(!collapsed));
        button.setAttribute("aria-label", collapsed ? "Expand sidebar" : "Collapse sidebar");
        button.title = collapsed ? "Expand sidebar" : "Collapse sidebar";
        store.set(SIDEBAR_KEY, collapsed);
    }

    function openDrawer() {
        $("appShell").classList.add("drawer-open");
        $("sidebarBackdrop").hidden = false;
        $("menuBtn").setAttribute("aria-expanded", "true");
        $("sbClose").focus();
    }

    function closeDrawer() {
        if (!$("appShell").classList.contains("drawer-open")) {
            return;
        }
        $("appShell").classList.remove("drawer-open");
        $("sidebarBackdrop").hidden = true;
        $("menuBtn").setAttribute("aria-expanded", "false");
        if (MOBILE_QUERY.matches) {
            $("menuBtn").focus({ preventScroll: true });
        }
    }

    function newQuestion() {

        if (app.pending && app.live) {
            // The running generation continues and is saved; it just
            // stops drawing on this page.
            app.live = false;
            hideLoading();
            toast("The previous answer is still being generated. It will be saved to your history.");
        }

        clearSelection();
        topicInput.value = "";
        fitQuestionBox();
        hideFieldError();
        go("ask");
        closeDrawer();
        setTimeout(() => topicInput.focus(), 0);

    }

    // A question suggested by the learning page, ready to send.
    function prefillQuestion(text, level) {

        newQuestion();
        topicInput.value = text;
        fitQuestionBox();
        if (level) {
            applyPreferences({ level });
        }
        setTimeout(() => {
            topicInput.focus();
            topicInput.setSelectionRange(text.length, text.length);
        }, 0);

    }

    function bindShell() {

        $("sbCollapse").addEventListener("click", () =>
            setCollapsed(!$("appShell").classList.contains("sb-collapsed")));

        $("menuBtn").addEventListener("click", openDrawer);
        $("sbClose").addEventListener("click", closeDrawer);
        $("sidebarBackdrop").addEventListener("click", closeDrawer);

        document.addEventListener("keydown", event => {
            if (event.key === "Escape" && $("appShell").classList.contains("drawer-open")) {
                closeDrawer();
            }
        });

        MOBILE_QUERY.addEventListener("change", () => closeDrawer());

        $("newQuestionBtn").addEventListener("click", newQuestion);

        // Clicking the page you are on still closes the drawer.
        document.querySelectorAll(".sb-item[data-nav]").forEach(link => {
            link.addEventListener("click", closeDrawer);
        });

        $("recentList").addEventListener("click", handleListClick);

        // Independent of the sidebar's own collapse button.
        $("recentToggle").addEventListener("click", () => {
            const open = $("recentToggle").getAttribute("aria-expanded") !== "true";
            $("recentToggle").setAttribute("aria-expanded", String(open));
            $("recentBody").hidden = !open;
        });
        $("historyList").addEventListener("click", handleListClick);

        $("clearHistorySidebar").addEventListener("click", clearHistory);
        $("clearHistoryBtn").addEventListener("click", clearHistory);

        $("historySearch").addEventListener("input", () => {
            clearTimeout(searchTimer);
            searchTimer = setTimeout(loadHistoryPage, 250);
        });

        window.addEventListener("hashchange", route);

        document.addEventListener("click", handleLevelClick);
        document.addEventListener("keydown", handleLevelKeys);

    }


    /* ================= START ================= */

    function start() {

        bindShell();
        $("saveDefaultsBtn").addEventListener("click", saveDefaults);

        setCollapsed(store.get(SIDEBAR_KEY, false) === true);

        const defaults = store.get(DEFAULTS_KEY, null);
        if (defaults) {
            applyPreferences(defaults);
        }

        if (!location.hash) {
            window.history.replaceState(null, "", "#/home");
        }

        refreshRecent();
        route();

    }

    return {
        start,
        generationIsShown,
        generationStarted,
        generationFinished,
        generationFailed,
        generationStopped,
        adoptStopped,
        afterRender,
        variantReady,
        levelStage,
        openInteraction,
        adoptVisual,
        refreshRecent,
        go,
        toast,
        confirmAction,
        prefillQuestion,
        currentView: () => app.view
    };

})();

NexoraLearning.start();
NexoraPath.start();
NexoraApp.start();
