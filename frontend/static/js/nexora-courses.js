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
     #/my-learning                   your courses and what to learn next

   Recommendations (Home, My Learning) and a course's connections to
   other courses come from the knowledge graph (knowledge_graph.py).
   ========================================================= */

const NexoraCourses = (() => {

    const $ = id => document.getElementById(id);
    const esc = text => escapeHtml(text);

    const LEVEL_NAMES = { beginner: "Beginner", intermediate: "Intermediate", advanced: "Advanced" };
    const ACTIVITY_NAMES = { lesson: "AI lesson", visual: "Visual explanation", quiz: "Lesson quiz" };

    const state = { facets: null, catalogTimer: null, course: null, progress: null, refs: null, mine: null };

    const LESSON_STATES = { completed: "Completed", in_progress: "In progress", available: "Available", locked: "Locked",
                            coming_soon: "Coming soon" };
    const MODULE_STATES = { completed: "completed", in_progress: "in progress", available: "open", locked: "locked" };
    const ASSESSMENT_STATES = { locked: "after the lessons", available: "ready to take", passed: "passed" };
    const FINAL_STATES = {
        locked: "unlocks when every module is complete", available: "unlocked", waiting: "next attempt later",
        no_attempts_left: "no attempts left", passed: "passed"
    };

    const day = iso => {
        const d = new Date(iso);
        return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
    };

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
    const assessmentHref = (id, moduleId) => `#/assessment?c=${encodeURIComponent(id)}` +
        (moduleId ? `&m=${encodeURIComponent(moduleId)}` : "&final=1");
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

    // One catalogue card: artwork, icon, level, length, contents, the
    // learner's progress (enrolled courses) and what they can do now. A
    // course still being prepared says so and cannot be started yet.
    function card(course) {
        const matches = course.matches && course.matches.length
            ? `<p class="crs-matches"><span>Matching lessons:</span> ${course.matches.map(m => esc(m.title)).join(" · ")}</p>`
            : "";
        const prep = course.preparation || { published: true };
        const mine = state.mine && state.mine[course.id];
        const percent = mine ? mine.progress.percent : 0;
        let action, status = "";
        if (prep.event_ready) {
            // event edition: the lessons with content can be studied now
            status = `<p class="crs-prep crs-prep-event" role="status">
                    <span class="crs-prep-dot" aria-hidden="true"></span>
                    ${prep.lessons_available} of ${prep.lessons_total} lessons available now</p>`;
            action = `<span class="crs-action">${mine ? "Continue learning" : "Start learning"}</span>`;
        }
        else if (!prep.published) {
            const total = prep.lessons_total || course.lessons;
            status = `<p class="crs-prep" role="status">
                    <span class="crs-prep-dot" aria-hidden="true"></span>
                    Preparing: ${prep.lessons_ready || 0} of ${total} lessons written and verified</p>`;
            action = `<span class="crs-action crs-action-off" aria-disabled="true">Available when ready</span>`;
        }
        else if (mine && mine.completed) {
            action = `<span class="crs-action">Review course</span>`;
        }
        else if (mine) {
            action = `<span class="crs-action">Continue learning</span>`;
        }
        else {
            action = `<span class="crs-action">Start learning</span>`;
        }
        const progress = mine ? `
                    <div class="crs-card-progress">
                        <div class="crs-bar" role="progressbar" aria-valuenow="${percent}" aria-valuemin="0"
                             aria-valuemax="100" aria-label="Course progress"><span style="width:${percent}%"></span></div>
                        <span class="crs-progress-pct">${percent}% complete</span>
                    </div>` : "";
        return `
            <li class="crs-card${prep.published || prep.event_ready ? "" : " crs-card-preparing"}">
                <a class="crs-card-link" href="${courseHref(course.id)}" aria-label="${esc(course.title)}${prep.published || prep.event_ready ? "" : " (being prepared)"}">
                    <div class="crs-card-art">${typeof NexoraCourseArt !== "undefined" ? NexoraCourseArt.thumb(course) : ""}</div>
                    <div class="crs-card-body">
                        <div class="crs-card-top">
                            <span class="crs-category">${esc(course.category)}</span>
                            <span class="crs-level crs-level-${esc(course.level)}">${esc(LEVEL_NAMES[course.level] || course.level)}</span>
                        </div>
                        <h3 class="crs-card-title">
                            ${typeof NexoraCourseArt !== "undefined" ? NexoraCourseArt.icon(course) : ""}
                            <span>${esc(course.title)}</span></h3>
                        <p class="crs-card-summary">${esc(course.summary)}</p>
                        ${matches}
                        <div class="crs-card-meta">
                            <span>${course.modules} modules</span>
                            <span>${course.lessons} lessons</span>
                            <span title="Estimated: ${esc(course.estimate_basis)}">≈ ${hours(course.estimated_hours)}</span>
                        </div>
                        ${course.prerequisites.courses.length
                            ? `<p class="crs-card-prereq">Recommended first: ${course.prerequisites.courses.map(id => esc(titleOf(id))).join(", ")}</p>` : ""}
                        ${progress}
                        ${status}
                        <div class="crs-card-foot">${action}</div>
                    </div>
                </a>
            </li>`;
    }

    // The learner's enrolled courses by id (progress on the cards); empty when unknown.
    async function loadMine() {
        try {
            const list = await myCourses();
            state.mine = Object.fromEntries(list.map(m => [m.course_id, m]));
        }
        catch (error) {
            state.mine = {};
        }
        return state.mine;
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
        const cont = $("homeContinue");
        loadRecommendations("homeRecs", "homeRecsList", 3);
        state.facets = null;                 // preparation states change while courses are prepared
        myCourses().then(mine => {
            const active = mine.filter(m => !m.completed).slice(0, 3);
            cont.hidden = !active.length;
            $("homeContinueList").innerHTML = active.map(myCourseCard).join("");
        }).catch(() => {
            cont.hidden = true;
        });
        try {
            const [all] = await Promise.all([facets(), loadMine()]);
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
            const [all] = await Promise.all([facets(), loadMine()]);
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
            const [c, p] = await Promise.all([
                api(`/api/v1/courses/${encodeURIComponent(courseId)}`),
                api(`/api/v1/courses/${encodeURIComponent(courseId)}/progress`)
            ]);
            state.course = c;
            state.progress = p;
            setTitle(c.title);
            renderCourse(box, c, p);
            loadConnections(c.id);
        }
        catch (error) {
            setTitle("Course");
            showError(box, error.status === 404 ? new Error("there is no such course") : error, "The course");
        }
    }

    function renderCourse(box, c, p) {
        const rules = c.rules;
        const open = new Set([...box.querySelectorAll(".crs-module-head[aria-expanded='true']")]
            .map(b => b.closest(".crs-module").dataset.module));
        if (!open.size && p && p.enrolled && p.current) {
            open.add(p.current.module_id);          // the module being studied starts open
        }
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
                ${progressPanel(c, p)}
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
                        <ol class="crs-modules">${c.modules_detail.map((m, i) =>
                            moduleHtml(m, i, ma, p && p.modules[i], open.has(m.id))).join("")}
                            <li class="crs-module crs-final">
                                <div class="crs-module-head static">
                                    <span class="crs-module-no" aria-hidden="true">★</span>
                                    <span class="crs-module-title">Final Course Assessment</span>
                                    <span class="crs-module-meta">${fa.questions} questions · pass ${fa.pass_percent}%
                                        ${p && p.enrolled ? ` · ${esc(FINAL_STATES[p.final_assessment.status] || p.final_assessment.status)}` : ""}</span>
                                </div>
                                ${p && p.enrolled && p.final_assessment.status === "available" ? `
                                <div class="crs-final-action">
                                    <a class="btn-primary" href="${assessmentHref(c.id)}">Take the final assessment</a>
                                    <span class="crs-muted">${p.final_assessment.attempts_left} of ${fa.max_attempts} attempts left</span>
                                </div>` : ""}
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
                        <ol class="crs-milestones">${c.milestones.map((s, i) => {
                            const mine = p && p.enrolled ? p.milestones[i] : null;
                            return `
                            <li class="${mine && mine.achieved ? "achieved" : ""}">
                                <strong>${esc(s.title)}</strong>
                                <span>${esc(s.description)}</span>
                                ${s.kind === "modules" ? `<span class="crs-muted">Complete: ${s.modules.map(m => esc(m.title)).join(", ")}</span>` : ""}
                                ${mine ? `<span class="crs-ms-state">${mine.achieved
                                    ? `Achieved ${esc(day(mine.achieved_at))}` : esc(mine.progress)}</span>` : ""}
                            </li>`; }).join("")}</ol>
                    </section>

                    <section id="crsConnections" class="card crs-section" aria-labelledby="crsConnTitle" hidden>
                        <h3 id="crsConnTitle" class="lx-title">Connected to other courses</h3>
                        <ul id="crsConnList" class="crs-conn"></ul>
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
        if (p && p.completed) {
            loadCertificate(c.id);
        }
    }

    // Lessons here that lessons of other courses take further (related edges of the graph).
    async function loadConnections(courseId) {
        try {
            const graph = await api(`/api/v1/graph?course=${encodeURIComponent(courseId)}`);
            if (!state.course || state.course.id !== courseId) {
                return;
            }
            const nodes = {};
            graph.nodes.forEach(n => { nodes[n.id] = n; });
            const links = graph.edges.filter(e => e.kind === "related").map(e => {
                const here = nodes[e.from].course_id === courseId ? nodes[e.from] : nodes[e.to];
                const there = here === nodes[e.from] ? nodes[e.to] : nodes[e.from];
                return { here, there, score: e.score, shared: e.shared || [] };
            }).sort((a, b) => b.score - a.score).slice(0, 6);
            const box = $("crsConnections");
            if (!box || !links.length) {
                return;
            }
            $("crsConnList").innerHTML = links.map(l => `
                <li><span class="crs-conn-here">${esc(l.here.title)}</span>
                    <span class="crs-conn-arrow" aria-hidden="true">↔</span>
                    <a href="${courseHref(l.there.course_id)}">${esc(l.there.title)}</a>
                    <span class="crs-muted">${esc(l.there.course_title)}${l.shared.length ? ` · ${esc(l.shared.join(", "))}` : ""}</span></li>`).join("");
            box.hidden = false;
        }
        catch (error) {
            // connections are extra: the course page stays as it is
        }
    }

    function statusMark(status) {
        const label = LESSON_STATES[status] || status;
        const symbol = { completed: "✓", in_progress: "→", available: "○", locked: "", coming_soon: "…" }[status] || "";
        return `<span class="crs-mark crs-mark-${esc(status)}" title="${esc(label)}" aria-label="${esc(label)}">${
            status === "locked" ? '<svg class="icon" aria-hidden="true"><use href="#i-lock"></use></svg>' : symbol}</span>`;
    }

    function lessonActions(m, l) {
        if (!state.progress || !state.progress.enrolled) {
            return "";
        }
        const ids = `data-module="${esc(m.id)}" data-lesson="${esc(l.id)}"`;
        const event = state.progress.event && state.progress.event.active;
        if (l.status === "coming_soon") {
            return `<span class="crs-soon">Coming soon</span>`;
        }
        if (l.status === "in_progress" && event) {
            // completing needs the lesson's slides and activity: done on the lesson page
            return `<button type="button" class="btn-small crs-go" data-crs="open" ${ids}>Continue lesson</button>`;
        }
        if (l.status === "available") {
            return `<button type="button" class="btn-small crs-go" data-crs="start" ${ids}>Start lesson</button>`;
        }
        if (l.status === "in_progress") {
            return `<button type="button" class="btn-small crs-go" data-crs="open" ${ids}>Continue lesson</button>
                <button type="button" class="btn-small" data-crs="complete" ${ids}>Mark complete</button>`;
        }
        if (l.status === "completed" && l.interaction_id) {
            return `<button type="button" class="btn-small" data-crs="open" ${ids}>Review</button>`;
        }
        return "";
    }

    // where an event-edition lesson's content comes from, and whether it has slides
    function sourceTag(m, l) {
        const own = (m.lessons || []).find(x => x.id === l.id) || l;
        const tags = [];
        if (own.prepared) {
            tags.push(`<span class="crs-tag crs-tag-verified" title="Written by NEXORA's local AI and checked by its verifier before publication">Verified</span>`);
        }
        else if (own.curated) {
            tags.push(`<span class="crs-tag crs-tag-curated" title="Written and reviewed by the NEXORA team; not checked by the verifier">Curated</span>`);
        }
        if (own.has_slides) {
            tags.push(`<span class="crs-tag crs-tag-slides" title="This lesson has visual slides">Slides</span>`);
        }
        return tags.join("");
    }

    function moduleHtml(m, index, ma, mine, open) {
        const requires = m.requires.length
            ? `<p class="crs-requires">Requires: ${m.requires.map(r => esc(r.title)).join(", ")}</p>` : "";
        const lessons = mine ? mine.lessons : m.lessons;
        const assessment = mine ? mine.assessment : null;
        return `
            <li class="crs-module${mine ? ` crs-${esc(mine.status)}` : ""}" data-module="${esc(m.id)}">
                <button type="button" class="crs-module-head" aria-expanded="${open}" data-crs="toggle">
                    <span class="crs-module-no">${mine && mine.status === "completed" ? "✓" : index + 1}</span>
                    <span class="crs-module-title">${esc(m.title)}</span>
                    <span class="crs-module-meta">${mine && state.progress.enrolled
                        ? `${mine.lessons_completed}/${mine.lessons_total} lessons · ${esc(MODULE_STATES[mine.status] || mine.status)}`
                        : `${m.lessons.length} lesson${m.lessons.length === 1 ? "" : "s"} · ${m.minutes} min`}</span>
                    <svg class="icon crs-chevron" aria-hidden="true"><use href="#i-chevron"></use></svg>
                </button>
                <div class="crs-module-body" ${open ? "" : "hidden"}>
                    <p class="crs-module-summary">${esc(m.summary)}</p>
                    ${requires}
                    <ol class="crs-lessons">${lessons.map(l => `
                        <li class="crs-lesson${mine ? ` crs-l-${esc(l.status)}` : ""}">
                            <div class="crs-lesson-head">
                                ${mine && state.progress.enrolled ? statusMark(l.status) : ""}
                                <span class="crs-lesson-title">${esc(l.title)}</span>
                                ${sourceTag(m, l)}
                                <span class="crs-lesson-min">${l.minutes} min</span>
                            </div>
                            <ul class="crs-lesson-objectives">${l.objectives.map(o => `<li>${esc(o)}</li>`).join("")}</ul>
                            <div class="crs-lesson-foot">
                                <p class="crs-activities">${l.activities.map(a => `<span>${esc(ACTIVITY_NAMES[a] || a)}</span>`).join("")}</p>
                                <div class="crs-lesson-actions">${mine ? lessonActions(m, l) : ""}</div>
                            </div>
                        </li>`).join("")}
                        <li class="crs-lesson crs-module-assessment">
                            <div class="crs-assess-head">
                                <span class="crs-lesson-title">Module assessment</span>
                                <span class="crs-lesson-min">${ma.questions} questions · pass ${ma.pass_percent}%${assessment && state.progress.enrolled
                                    ? ` · ${esc(ASSESSMENT_STATES[assessment.status] || assessment.status)}${assessment.best_percent !== null && assessment.best_percent !== undefined
                                        ? ` (best ${assessment.best_percent}%)` : ""}` : ""}</span>
                            </div>
                            ${assessment && state.progress.enrolled && assessment.status === "available" ? `
                            <div class="crs-lesson-actions">
                                <a class="btn-small" href="${assessmentHref(state.course.id, m.id)}">${assessment.attempts
                                    ? "Take a new attempt" : "Take the assessment"}</a>
                            </div>` : ""}
                        </li>
                    </ol>
                </div>
            </li>`;
    }

    // Enroll, or the learner's progress and what to do next.
    function progressPanel(c, p) {
        if (!p) {
            return "";
        }
        const prep = c.preparation || { published: true };
        if (!p.enrolled && !prep.published && !prep.event_ready) {
            const total = prep.lessons_total || c.lessons;
            const percent = total ? Math.round(100 * (prep.lessons_ready || 0) / total) : 0;
            return `
                <div class="crs-progress crs-progress-new crs-progress-preparing" role="status">
                    <p class="crs-progress-title">Being prepared</p>
                    <p class="crs-muted">Every lesson of this course is written, verified and illustrated before it
                        opens, so you never wait for one. ${prep.lessons_ready || 0} of ${total} lessons are ready.</p>
                    <div class="crs-bar" aria-hidden="true"><span style="width:${percent}%"></span></div>
                    <p class="crs-muted">You can read the curriculum now; enrolment opens when the course is ready.</p>
                </div>`;
        }
        if (!p.enrolled) {
            return `
                <div class="crs-progress crs-progress-new">
                    <p class="crs-progress-title">Start this course</p>
                    <p class="crs-muted">Free. Your progress is saved on this computer.</p>
                    ${prep.event_ready ? `<p class="crs-muted crs-event-note">${prep.lessons_available} of ${prep.lessons_total}
                        lessons are available now (${prep.lessons_prepared ? `${prep.lessons_prepared} written and verified by NEXORA's AI` : ""}${prep.lessons_prepared && prep.lessons_curated ? ", " : ""}${prep.lessons_curated ? `${prep.lessons_curated} curated by the NEXORA team` : ""});
                        the others are coming soon.</p>` : ""}
                    <button type="button" class="btn-primary" data-crs="enroll">Enroll in ${esc(c.title)}</button>
                </div>`;
        }
        const pr = p.progress;
        const next = p.next || {};
        const nextButton = next.kind === "lesson"
            ? `<button type="button" class="btn-primary" data-crs="${next.action === "continue" ? "open" : "start"}"
                   data-module="${esc(next.module_id)}" data-lesson="${esc(next.lesson_id)}">
                   ${next.action === "continue" ? "Continue" : "Start"}: ${esc(next.title)}</button>`
            : next.kind === "module_assessment"
                ? `<a class="btn-primary" href="${assessmentHref(c.id, next.module_id)}">Take the module assessment</a>`
                : next.kind === "final_assessment"
                    ? `<a class="btn-primary" href="${assessmentHref(c.id)}">Take the final assessment</a>`
                    : "";
        return `
            <div class="crs-progress">
                <div class="crs-progress-head">
                    <span class="crs-progress-title">${p.completed ? "Course completed" : "Your progress"}</span>
                    <span class="crs-progress-pct">${pr.percent}%</span>
                </div>
                <div class="crs-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pr.percent}"
                     aria-label="Course progress"><span style="width:${pr.percent}%"></span></div>
                <p class="crs-muted">${pr.requirements_met} of ${pr.requirements_total} requirements ·
                    ${pr.lessons_completed}/${pr.lessons_total} lessons · ${pr.modules_completed}/${pr.modules_total} modules
                    ${pr.remaining_minutes ? ` · about ${hours(Math.round(pr.remaining_minutes / 6) / 10)} left` : ""}</p>
                <p class="crs-next"><strong>Next:</strong> ${esc(next.reason || "")}</p>
                ${nextButton}
                ${p.completed ? `<div class="crs-cert" id="crsCert" aria-live="polite"></div>` : ""}
            </div>`;
    }

    /* ================= THE CERTIFICATE ================= */
    // Issued by the server only for a completed course and a registered
    // learner (certificates.py); the page only shows what it answers.

    function certificateHtml(s) {
        const date = iso => new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
        if (s.state === "issued") {
            const cert = s.certificate;
            return `
                <p class="crs-cert-title"><svg class="icon" aria-hidden="true"><use href="#i-award"></use></svg>
                    Your certificate</p>
                <p class="crs-muted">Issued to <strong>${esc(cert.learner_name)}</strong> · completed ${esc(date(cert.completed_on))}</p>
                <p class="crs-muted">Certificate ID <code class="crs-cert-id">${esc(cert.certificate_id)}</code></p>
                <div class="crs-cert-actions">
                    <a class="btn-primary" href="${esc(cert.pdf_url)}" download>Download PDF</a>
                    <a class="btn-secondary" href="${esc(cert.verify_path)}" target="_blank" rel="noopener">Verification page</a>
                </div>`;
        }
        if (s.state === "ready") {
            return `
                <p class="crs-cert-title"><svg class="icon" aria-hidden="true"><use href="#i-award"></use></svg>
                    Your certificate is ready</p>
                <p class="crs-muted">It will show the name <strong>${esc(s.name)}</strong> and the completion date
                    ${esc(date(s.completed_on))}. The name cannot be changed once it is issued:
                    <a href="#/profile">edit your display name</a> first if it is not right.</p>
                <button type="button" class="btn-primary" data-crs="certificate">Issue my certificate</button>`;
        }
        if (s.state === "needs_account") {
            return `
                <p class="crs-cert-title"><svg class="icon" aria-hidden="true"><use href="#i-award"></use></svg>
                    Get your certificate</p>
                <p class="crs-muted">${esc(s.reason)}</p>
                <div class="crs-cert-actions">
                    <button type="button" class="btn-primary" data-acc="signup">Sign up</button>
                    <button type="button" class="btn-secondary" data-acc="login">Log in</button>
                </div>`;
        }
        return s.state === "not_offered" ? `<p class="crs-muted">${esc(s.reason)}</p>` : "";
    }

    async function loadCertificate(courseId) {
        const box = $("crsCert");
        if (!box) {
            return;
        }
        try {
            const s = await api(`/api/v1/courses/${encodeURIComponent(courseId)}/certificate`);
            if (state.course && state.course.id === courseId && $("crsCert")) {
                $("crsCert").innerHTML = certificateHtml(s);
            }
        }
        catch (error) {
            box.innerHTML = `<p class="crs-muted" role="alert">The certificate could not be loaded: ${esc(error.message)}</p>`;
        }
    }

    async function issueCertificate(button) {
        const c = state.course;
        button.disabled = true;
        try {
            const body = await post(`/api/v1/courses/${encodeURIComponent(c.id)}/certificate`);
            $("crsCert").innerHTML = certificateHtml({ state: "issued", certificate: body.certificate });
            toast("Your certificate has been issued.");
        }
        catch (error) {
            button.disabled = false;
            toast(error.message, "error");
        }
    }

    function handleCourseClick(event) {
        const button = event.target.closest("[data-crs]");
        if (!button || button.disabled) {
            return;
        }
        const action = button.dataset.crs;
        if (["enroll", "start", "open", "complete"].includes(action)) {
            courseAction(action, button);
            return;
        }
        if (action === "certificate") {
            issueCertificate(button);
            return;
        }
        if (action === "toggle") {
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


    function findLesson(moduleId, lessonId) {
        const module = state.course.modules_detail.find(m => m.id === moduleId);
        const lesson = module && module.lessons.find(l => l.id === lessonId);
        const mine = state.progress && state.progress.modules.find(m => m.id === moduleId);
        const progressLesson = mine && mine.lessons.find(l => l.id === lessonId);
        return { module, lesson, mine: progressLesson };
    }

    async function post(url, payload) {
        const response = await fetch(url, {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload || {})
        });
        const body = await response.json().catch(() => null);
        if (!response.ok || !body) {
            const error = new Error((body && body.error) || `Server returned ${response.status}`);
            error.reason = body && body.reason;
            throw error;
        }
        return body;
    }

    function toast(message, kind) {
        if (typeof NexoraApp !== "undefined" && NexoraApp.toast) {
            NexoraApp.toast(message, kind ? { kind } : undefined);
        }
    }

    async function courseAction(action, button) {
        const c = state.course;
        const base = `/api/v1/courses/${encodeURIComponent(c.id)}`;
        try {
            if (action === "enroll") {
                button.disabled = true;
                state.progress = await post(`${base}/enroll`);
                state.facets = null;
                toast(`You are enrolled in ${c.title}.`);
                renderCourse($("courseBody"), c, state.progress);
                return;
            }
            const { module, lesson } = findLesson(button.dataset.module, button.dataset.lesson);
            if (action === "start" || action === "open") {
                // the lesson page writes the lesson (or shows yours) and tracks it
                location.hash = `#/lesson?c=${encodeURIComponent(c.id)}&m=${encodeURIComponent(module.id)}&l=${encodeURIComponent(lesson.id)}`;
            }
            else if (action === "complete") {
                button.disabled = true;
                const view = await post(`${base}/lessons/${module.id}/${lesson.id}/complete`);
                state.progress = view;
                toast(`“${lesson.title}” completed.`);
                renderCourse($("courseBody"), c, view);
            }
        }
        catch (error) {
            button.disabled = false;
            toast(error.message, "error");
        }
    }


    /* ================= LESSONS THROUGH THE AI TUTOR ================= */
    // "Start lesson" asks the AI tutor the lesson's question; when the
    // answer is saved it is linked to the lesson (POST .../start), and a
    // banner above the answer offers "Mark lesson complete". The link
    // between answers and lessons is kept for the session so a reopened
    // answer still shows its lesson.

    const LESSON_KEY = "nexora.courseLessons";
    let pendingLesson = null;

    function lessonRefs() {
        try {
            return JSON.parse(sessionStorage.getItem(LESSON_KEY) || "{}") || {};
        }
        catch (error) {
            return {};
        }
    }

    function rememberLesson(interactionId, c, module, lesson) {
        const refs = lessonRefs();
        refs[interactionId] = { course_id: c.id, course: c.title, module_id: module.id, module: module.title,
                                lesson_id: lesson.id, lesson: lesson.title };
        try {
            sessionStorage.setItem(LESSON_KEY, JSON.stringify(refs));
        }
        catch (error) {
            // storage blocked: the banner shows only for this page load
        }
        state.refs = refs;
    }

    function startLesson(c, module, lesson) {
        pendingLesson = { question: lesson.question, c, module, lesson };
        if (typeof NexoraApp !== "undefined" && NexoraApp.prefillQuestion) {
            NexoraApp.prefillQuestion(lesson.question, null);
            if (typeof generateContent === "function") {
                generateContent();
            }
        }
    }

    // Called after every rendered answer (nexora-learning.js answerShown).
    async function answerShown(full) {
        const banner = $("lessonBanner");
        if (!banner) {
            return;
        }
        const id = full && full.interaction_id;
        if (id && pendingLesson && String(full.topic || "").trim() === pendingLesson.question.trim()) {
            const { c, module, lesson } = pendingLesson;
            pendingLesson = null;
            rememberLesson(id, c, module, lesson);
            try {
                state.progress = await post(`/api/v1/courses/${encodeURIComponent(c.id)}/lessons/${module.id}/${lesson.id}/start`,
                                            { interaction_id: id });
            }
            catch (error) {
                toast(`This answer could not be linked to the lesson: ${error.message}`, "error");
            }
        }
        const ref = id ? (state.refs || lessonRefs())[id] : null;
        banner.hidden = !ref;
        if (!ref) {
            return;
        }
        let status = "";
        try {
            const view = await api(`/api/v1/courses/${encodeURIComponent(ref.course_id)}/progress`);
            const lesson = view.modules.find(m => m.id === ref.module_id).lessons.find(l => l.id === ref.lesson_id);
            status = lesson.status;
        }
        catch (error) {
            status = "";
        }
        banner.innerHTML = `
            <div class="lb-text">
                <span class="lb-eyebrow">Course lesson</span>
                <span class="lb-path"><a href="${courseHref(ref.course_id)}">${esc(ref.course)}</a> › ${esc(ref.module)} ›
                    <strong>${esc(ref.lesson)}</strong></span>
            </div>
            <div class="lb-actions">
                ${status === "completed"
                    ? `<span class="lb-done">✓ Completed</span>`
                    : `<button type="button" class="btn-primary" data-lb="complete">Mark lesson complete</button>`}
                <a class="btn-secondary" href="${courseHref(ref.course_id)}">Back to course</a>
            </div>`;
        banner.dataset.interaction = id;
    }

    async function handleBannerClick(event) {
        const button = event.target.closest("[data-lb='complete']");
        if (!button) {
            return;
        }
        const ref = (state.refs || lessonRefs())[$("lessonBanner").dataset.interaction];
        if (!ref) {
            return;
        }
        button.disabled = true;
        try {
            await post(`/api/v1/courses/${encodeURIComponent(ref.course_id)}/lessons/${ref.module_id}/${ref.lesson_id}/complete`);
            toast(`“${ref.lesson}” completed. The next lesson is open.`);
            button.outerHTML = `<span class="lb-done">✓ Completed</span>`;
        }
        catch (error) {
            button.disabled = false;
            toast(error.message, "error");
        }
    }

    function hideBanner() {
        const banner = $("lessonBanner");
        if (banner) {
            banner.hidden = true;
        }
    }


    /* ================= MY LEARNING ================= */

    function myCourseCard(mine) {
        const pr = mine.progress;
        const next = mine.next || {};
        return `
            <li class="crs-card ml-card">
                <div class="crs-card-link ml-card-body">
                    <div class="crs-card-top">
                        <span class="crs-category">${mine.completed ? "Completed" : "In progress"}</span>
                        <span class="crs-progress-pct">${pr.percent}%</span>
                    </div>
                    <h3 class="crs-card-title"><a href="${courseHref(mine.course_id)}">${esc(mine.title)}</a></h3>
                    <div class="crs-bar" aria-hidden="true"><span style="width:${pr.percent}%"></span></div>
                    <p class="crs-muted">${pr.lessons_completed}/${pr.lessons_total} lessons · ${pr.modules_completed}/${pr.modules_total} modules</p>
                    ${mine.current && !mine.completed ? `<p class="ml-current">Current lesson: <strong>${esc(mine.current.title)}</strong>
                        <span class="crs-muted">(${esc(mine.current.module_title)})</span></p>` : ""}
                    <p class="crs-next">${esc(next.reason || "")}</p>
                    <a class="btn-primary ml-continue" href="${courseHref(mine.course_id)}">${mine.completed ? "View course and certificate" : "Continue"}</a>
                </div>
            </li>`;
    }

    const REC_LABELS = {
        revise: "Revise", assessment: "Assessment", final: "Final assessment", continue: "Continue",
        explore: "Explore", start_course: "Start a course"
    };

    function recItem(rec) {
        return `
            <li class="rec-item rec-${esc(rec.kind)}">
                <span class="rec-kind">${esc(REC_LABELS[rec.kind] || rec.kind)}</span>
                <div class="rec-text">
                    <a class="rec-title" href="${esc(rec.href)}">${esc(rec.title)}</a>
                    ${rec.course && rec.kind !== "start_course" ? `<span class="crs-muted">${esc(rec.course)}</span>` : ""}
                    <p>${esc(rec.reason)}</p>
                </div>
            </li>`;
    }

    async function loadRecommendations(section, list, limit) {
        try {
            const body = await api(`/api/v1/me/recommendations?limit=${limit}&log=1`);
            $(list).innerHTML = body.recommendations.map(recItem).join("");
            $(section).hidden = !body.recommendations.length;
        }
        catch (error) {
            $(section).hidden = true;
        }
    }

    async function myCourses() {
        return (await api("/api/v1/me/courses")).courses;
    }

    async function loadMyLearning() {
        const box = $("myCourses");
        loadRecommendations("myRecs", "myRecsList", 6);
        try {
            const mine = await myCourses();
            box.innerHTML = mine.length
                ? mine.map(myCourseCard).join("")
                : `<li class="crs-empty"><p>You have not enrolled in a course yet. Pick one to start: your progress,
                       current lesson and next step will appear here.</p>
                       <a class="btn-primary" href="#/courses">Explore courses</a></li>`;
        }
        catch (error) {
            showError(box, error, "Your courses");
        }
    }


    /* ================= ROUTING ================= */

    // Called by the app shell for #/home, #/courses, #/course and #/my-learning.
    function show(view, params) {
        if (view === "home") {
            loadHome();
        }
        else if (view === "my-learning") {
            loadMyLearning();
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
        const banner = $("lessonBanner");
        if (banner) {
            banner.addEventListener("click", handleBannerClick);
        }
    }

    return { start, show, answerShown, hideBanner };

})();

NexoraCourses.start();
