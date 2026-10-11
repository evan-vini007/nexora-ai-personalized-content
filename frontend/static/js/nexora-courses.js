/* =========================================================
   NEXORA COURSES
   ---------------------------------------------------------
   Home, Explore Courses and the course pages. Everything comes from
   the course catalogue API (GET /api/v1/courses, /api/v1/courses/<id>),
   which is loaded from data/courses/*.json: a new course appears here
   without any change to this file.

     #/home                          introduction, search, categories,
                                     beginner courses, AI Learning entry
     #/courses?q=&category=&level=   the catalogue, searched and filtered
     #/course?c=<course id>          one course: what you learn, the
                                     curriculum, milestones and rules
   ========================================================= */

const NexoraCourses = (() => {

    const $ = id => document.getElementById(id);
    const esc = text => escapeHtml(text);

    const LEVEL_NAMES = { beginner: "Beginner", intermediate: "Intermediate", advanced: "Advanced" };
    const ACTIVITY_NAMES = { lesson: "AI lesson", visual: "Visual explanation", quiz: "Lesson quiz" };

    const state = { facets: null, catalogTimer: null };

    async function api(url) {
        const response = await fetch(url, { headers: { Accept: "application/json" } });
        let body = null;
        try {
            body = await response.json();
        }
        catch (error) {
            // not JSON
        }
        if (!response.ok || !body) {
            const error = new Error((body && body.error) || `Server returned ${response.status}`);
            error.status = response.status;
            throw error;
        }
        return body;
    }

    const hours = h => `${h % 1 ? h.toFixed(1) : h} h`;
    const courseHref = id => `#/course?c=${encodeURIComponent(id)}`;
    const catalogHref = params => {
        const query = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
        return `#/courses${query ? `?${query}` : ""}`;
    };

    function setTitle(text) {
        $("pageTitle").textContent = text;
        document.title = `${text} · NEXORA`;
    }

    function showError(box, error, what) {
        box.innerHTML = `<div class="crs-empty" role="alert"><p>${esc(what)} could not be loaded: ${esc(error.message)}</p>
            <a class="btn-secondary" href="#/home">Back to Home</a></div>`;
    }


    /* ================= CARDS ================= */

    function card(course) {
        const matches = course.matches && course.matches.length
            ? `<p class="crs-matches"><span>Matching lessons:</span> ${course.matches.map(m => esc(m.title)).join(" · ")}</p>`
            : "";
        return `
            <li class="crs-card">
                <a class="crs-card-link" href="${courseHref(course.id)}" aria-label="${esc(course.title)}">
                    <div class="crs-card-top">
                        <span class="crs-category">${esc(course.category)}</span>
                        <span class="crs-level crs-level-${esc(course.level)}">${esc(LEVEL_NAMES[course.level] || course.level)}</span>
                    </div>
                    <h3 class="crs-card-title">${esc(course.title)}</h3>
                    <p class="crs-card-summary">${esc(course.summary)}</p>
                    ${matches}
                    <div class="crs-card-meta">
                        <span>${course.modules} modules</span>
                        <span>${course.lessons} lessons</span>
                        <span title="Estimated: ${esc(course.estimate_basis)}">≈ ${hours(course.estimated_hours)}</span>
                    </div>
                    ${course.prerequisites.courses.length
                        ? `<p class="crs-card-prereq">Recommended first: ${course.prerequisites.courses.map(id => esc(titleOf(id))).join(", ")}</p>` : ""}
                </a>
            </li>`;
    }

    function titleOf(id) {
        const found = state.facets && state.facets.courses.find(c => c.id === id);
        return found ? found.title : id;
    }

    async function facets() {
        if (!state.facets) {
            state.facets = await api("/api/v1/courses");
        }
        return state.facets;
    }


    /* ================= HOME ================= */

    async function loadHome() {
        const box = $("homeCourses");
        const cats = $("homeCategories");
        try {
            const all = await facets();
            cats.innerHTML = all.categories.map(c => `
                <a class="crs-chip" href="${catalogHref({ category: c.name })}">${esc(c.name)}
                    <span class="crs-chip-count">${c.courses}</span></a>`).join("");
            const beginner = all.courses.filter(c => c.level === "beginner");
            box.innerHTML = beginner.map(card).join("");
            $("homeCourseCount").textContent =
                `${all.total} courses · ${all.courses.reduce((n, c) => n + c.lessons, 0)} lessons`;
        }
        catch (error) {
            showError(box, error, "The courses");
        }
    }


    /* ================= EXPLORE COURSES ================= */

    async function loadCatalog(params) {
        const q = params.get("q") || "";
        const category = params.get("category") || "";
        const level = params.get("level") || "";
        $("catalogSearch").value = q;
        const box = $("catalogResults");
        try {
            const all = await facets();
            $("catalogCategories").innerHTML = [`<a class="crs-chip${category ? "" : " active"}" href="${catalogHref({ q, level })}"
                    ${category ? "" : 'aria-current="true"'}>All</a>`]
                .concat(all.categories.map(c => `
                    <a class="crs-chip${c.name === category ? " active" : ""}" href="${catalogHref({ q, category: c.name, level })}"
                       ${c.name === category ? 'aria-current="true"' : ""}>${esc(c.name)}</a>`)).join("");
            const select = $("catalogLevel");
            select.innerHTML = `<option value="">All levels</option>` + all.levels.map(l =>
                `<option value="${esc(l.name)}">${esc(LEVEL_NAMES[l.name] || l.name)} (${l.courses})</option>`).join("");
            select.value = level;

            const query = new URLSearchParams(Object.entries({ q, category, level }).filter(([, v]) => v));
            const found = await api(`/api/v1/courses?${query}`);
            const what = [q && `“${q}”`, category, level && LEVEL_NAMES[level]].filter(Boolean).join(" · ");
            $("catalogCount").textContent = `${found.total} course${found.total === 1 ? "" : "s"}${what ? ` for ${what}` : ""}`;
            box.innerHTML = found.total
                ? found.courses.map(card).join("")
                : `<li class="crs-empty"><p>No course matches ${esc(what)}. Try another word, or ask NEXORA directly —
                       AI Learning answers questions on any subject.</p>
                       <a class="btn-secondary" href="${catalogHref({})}">Show all courses</a>
                       <a class="btn-primary" href="#/ask">Ask NEXORA</a></li>`;
        }
        catch (error) {
            showError(box, error, "The catalogue");
        }
    }

    function catalogChanged() {
        const params = {
            q: $("catalogSearch").value.trim(),
            category: new URLSearchParams(location.hash.split("?")[1] || "").get("category") || "",
            level: $("catalogLevel").value,
        };
        const target = catalogHref(params);
        if (location.hash !== target) {
            window.history.replaceState(null, "", target);
            loadCatalog(new URLSearchParams(target.split("?")[1] || ""));
        }
    }


    /* ================= COURSE PAGE ================= */

    async function loadCourse(courseId) {
        const box = $("courseBody");
        box.innerHTML = `<p class="lx-muted">Loading the course…</p>`;
        if (!courseId) {
            showError(box, new Error("no course was chosen"), "The course");
            return;
        }
        try {
            const c = await api(`/api/v1/courses/${encodeURIComponent(courseId)}`);
            setTitle(c.title);
            renderCourse(box, c);
        }
        catch (error) {
            setTitle("Course");
            showError(box, error.status === 404 ? new Error("there is no such course") : error, "The course");
        }
    }

    function renderCourse(box, c) {
        const rules = c.rules;
        const fa = rules.final_assessment;
        const ma = rules.module_assessment;
        box.innerHTML = `
            <nav class="crs-crumbs" aria-label="Breadcrumb">
                <a href="#/courses">Explore Courses</a> <span aria-hidden="true">›</span>
                <a href="${catalogHref({ category: c.category })}">${esc(c.category)}</a>
            </nav>
            <header class="crs-hero">
                <div class="crs-hero-text">
                    <span class="crs-level crs-level-${esc(c.level)}">${esc(LEVEL_NAMES[c.level] || c.level)}</span>
                    <h2 class="crs-title">${esc(c.title)}</h2>
                    <p class="crs-summary">${esc(c.summary)}</p>
                    <dl class="crs-facts">
                        <div><dt>Modules</dt><dd>${c.modules}</dd></div>
                        <div><dt>Lessons</dt><dd>${c.lessons}</dd></div>
                        <div><dt>Estimated time</dt><dd title="${esc(c.estimate_basis)}">≈ ${hours(c.estimated_hours)}</dd></div>
                        <div><dt>Certificate</dt><dd>${c.certificate ? "Yes, for registered learners" : "No"}</dd></div>
                    </dl>
                </div>
            </header>

            <div class="crs-layout">
                <div class="crs-main">
                    <section class="card crs-section" aria-labelledby="crsAbout">
                        <h3 id="crsAbout" class="lx-title">About this course</h3>
                        <p class="crs-description">${esc(c.description)}</p>
                        <h4 class="crs-h4">What you will learn</h4>
                        <ul class="crs-objectives">${c.objectives.map(o => `<li>${esc(o)}</li>`).join("")}</ul>
                    </section>

                    <section class="card crs-section" aria-labelledby="crsCurriculum">
                        <div class="crs-section-head">
                            <h3 id="crsCurriculum" class="lx-title">Curriculum</h3>
                            <button type="button" class="btn-small" data-crs="expand-all">Expand all</button>
                        </div>
                        <ol class="crs-modules">${c.modules_detail.map((m, i) => moduleHtml(m, i, ma)).join("")}
                            <li class="crs-module crs-final">
                                <div class="crs-module-head static">
                                    <span class="crs-module-no" aria-hidden="true">★</span>
                                    <span class="crs-module-title">Final Course Assessment</span>
                                    <span class="crs-module-meta">${fa.questions} questions · pass ${fa.pass_percent}%</span>
                                </div>
                            </li>
                        </ol>
                        <p class="crs-note">Lessons are written for your level by NEXORA's AI when you open them, checked
                            by its verifier and shown with their reliability score.</p>
                    </section>
                </div>

                <aside class="crs-side">
                    <section class="card crs-section" aria-labelledby="crsPrereq">
                        <h3 id="crsPrereq" class="lx-title">Before you start</h3>
                        ${c.prerequisite_courses.length || c.prerequisites.knowledge.length ? `
                            <ul class="crs-list">
                                ${c.prerequisite_courses.map(p => `<li>Recommended course: <a href="${courseHref(p.id)}">${esc(p.title)}</a></li>`).join("")}
                                ${c.prerequisites.knowledge.map(k => `<li>${esc(k)}</li>`).join("")}
                            </ul>` : `<p class="lx-muted">No prior knowledge needed.</p>`}
                    </section>

                    <section class="card crs-section" aria-labelledby="crsMilestones">
                        <h3 id="crsMilestones" class="lx-title">Milestones</h3>
                        <ol class="crs-milestones">${c.milestones.map(s => `
                            <li>
                                <strong>${esc(s.title)}</strong>
                                <span>${esc(s.description)}</span>
                                ${s.kind === "modules" ? `<span class="crs-muted">Complete: ${s.modules.map(m => esc(m.title)).join(", ")}</span>` : ""}
                            </li>`).join("")}</ol>
                    </section>

                    <section class="card crs-section" aria-labelledby="crsRules">
                        <h3 id="crsRules" class="lx-title">Assessments and completion</h3>
                        <ul class="crs-list">
                            <li>Each lesson has a quiz of 5–8 multiple-choice questions on what it taught.</li>
                            <li>Each module ends with a ${ma.questions}-question assessment; pass mark ${ma.pass_percent}%.</li>
                            <li>The final assessment covers the whole course: ${fa.questions} questions, pass mark
                                ${fa.pass_percent}%, up to ${fa.max_attempts} attempts${fa.retry_after_hours
                                    ? `, ${fa.retry_after_hours} h between attempts` : ""}.</li>
                            <li>The course is complete when every lesson is completed, every module assessment is passed
                                and the final assessment is passed.</li>
                            ${c.certificate ? `<li>Registered learners who complete the course receive a NEXORA
                                course-completion certificate with their name and a verification code.</li>` : ""}
                        </ul>
                    </section>
                </aside>
            </div>`;
    }

    function moduleHtml(m, index, ma) {
        const requires = m.requires.length
            ? `<p class="crs-requires">Requires: ${m.requires.map(r => esc(r.title)).join(", ")}</p>` : "";
        return `
            <li class="crs-module">
                <button type="button" class="crs-module-head" aria-expanded="false" data-crs="toggle">
                    <span class="crs-module-no">${index + 1}</span>
                    <span class="crs-module-title">${esc(m.title)}</span>
                    <span class="crs-module-meta">${m.lessons.length} lesson${m.lessons.length === 1 ? "" : "s"} · ${m.minutes} min</span>
                    <svg class="icon crs-chevron" aria-hidden="true"><use href="#i-chevron"></use></svg>
                </button>
                <div class="crs-module-body" hidden>
                    <p class="crs-module-summary">${esc(m.summary)}</p>
                    ${requires}
                    <ol class="crs-lessons">${m.lessons.map(l => `
                        <li class="crs-lesson">
                            <div class="crs-lesson-head">
                                <span class="crs-lesson-title">${esc(l.title)}</span>
                                <span class="crs-lesson-min">${l.minutes} min</span>
                            </div>
                            <ul class="crs-lesson-objectives">${l.objectives.map(o => `<li>${esc(o)}</li>`).join("")}</ul>
                            <p class="crs-activities">${l.activities.map(a => `<span>${esc(ACTIVITY_NAMES[a] || a)}</span>`).join("")}</p>
                        </li>`).join("")}
                        <li class="crs-lesson crs-module-assessment">
                            <span class="crs-lesson-title">Module assessment</span>
                            <span class="crs-lesson-min">${ma.questions} questions · pass ${ma.pass_percent}%</span>
                        </li>
                    </ol>
                </div>
            </li>`;
    }

    function handleCourseClick(event) {
        const button = event.target.closest("[data-crs]");
        if (!button) {
            return;
        }
        if (button.dataset.crs === "toggle") {
            const open = button.getAttribute("aria-expanded") !== "true";
            button.setAttribute("aria-expanded", String(open));
            button.nextElementSibling.hidden = !open;
        }
        else if (button.dataset.crs === "expand-all") {
            const heads = [...document.querySelectorAll("#courseBody .crs-module-head[data-crs='toggle']")];
            const open = heads.some(h => h.getAttribute("aria-expanded") !== "true");
            heads.forEach(h => {
                h.setAttribute("aria-expanded", String(open));
                h.nextElementSibling.hidden = !open;
            });
            button.textContent = open ? "Collapse all" : "Expand all";
        }
    }


    /* ================= ROUTING ================= */

    // Called by the app shell for #/home, #/courses and #/course.
    function show(view, params) {
        if (view === "home") {
            loadHome();
        }
        else if (view === "courses") {
            loadCatalog(params);
        }
        else if (view === "course") {
            loadCourse(params.get("c"));
        }
    }

    function start() {
        const homeSearch = $("homeSearchForm");
        if (homeSearch) {
            homeSearch.addEventListener("submit", event => {
                event.preventDefault();
                location.hash = catalogHref({ q: $("homeSearch").value.trim() });
            });
        }
        const search = $("catalogSearch");
        if (search) {
            search.addEventListener("input", () => {
                clearTimeout(state.catalogTimer);
                state.catalogTimer = setTimeout(catalogChanged, 250);
            });
            $("catalogForm").addEventListener("submit", event => {
                event.preventDefault();
                catalogChanged();
            });
            $("catalogLevel").addEventListener("change", catalogChanged);
        }
        const body = $("courseBody");
        if (body) {
            body.addEventListener("click", handleCourseClick);
        }
    }

    return { start, show };

})();

NexoraCourses.start();
