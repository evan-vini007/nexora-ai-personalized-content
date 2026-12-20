/* =========================================================
   NEXORA OPERATIONS (administrators)
   ---------------------------------------------------------
   #/operations - shown in the sidebar only when GET /api/v1/admin/status
   answers (this machine, or the administrator token):

     course preparation   each course's state, lessons ready, a button to
                          prepare it (POST /api/v1/admin/course-prep/<id>),
                          the lessons that failed and why
     scheduler            per priority (P0-P4): calls, calls waiting now,
                          wait and call times, aged, cancelled, failed
     queues and machine   background queues, running generations, CPU, RAM,
                          GPU, model loading time

   Refreshed every 10 s while the page is open. Every figure comes from
   the server's own measurements.
   ========================================================= */

const NexoraOps = (() => {

    const $ = id => document.getElementById(id);
    const esc = text => escapeHtml(String(text === null || text === undefined ? "" : text));
    const REFRESH_MS = 10000;
    const state = { timer: null, admin: null };

    async function api(url, method = "GET") {
        const response = await fetch(url, { method, headers: { "Content-Type": "application/json" } });
        const body = await response.json().catch(() => null);
        if (!response.ok || !body) {
            const error = new Error((body && (body.error || body.message)) || `Server returned ${response.status}`);
            error.status = response.status;
            throw error;
        }
        return body;
    }

    const sec = v => v === null || v === undefined ? "—" : `${v} s`;
    const STATE_NAMES = { READY: "Published", PREPARING: "Preparing", FAILED: "Failed", STALE: "Needs update",
        NOT_STARTED: "Not prepared" };

    function coursesTable(prep) {
        return `
            <section class="card ops-section" aria-labelledby="opsCourses">
                <h3 id="opsCourses" class="lx-title">Course preparation</h3>
                <p class="lx-muted">A course opens to students only when every lesson is written, verified, illustrated
                    where useful and quizzed. ${prep.queue.pending_jobs} lesson job(s) pending; worker
                    ${prep.queue.worker_alive ? "running" : "idle"}. Prepared lessons took ${sec(prep.lesson_seconds.min)}
                    to ${sec(prep.lesson_seconds.max)} (average ${sec(prep.lesson_seconds.avg)}).</p>
                <div class="ops-table-wrap"><table class="ops-table">
                    <thead><tr><th scope="col">Course</th><th scope="col">State</th><th scope="col">Lessons ready</th><th scope="col"></th></tr></thead>
                    <tbody>${prep.courses.map(c => `
                        <tr><td>${esc(c.title)}</td>
                            <td><span class="ops-state ops-${esc(c.state.toLowerCase())}">${esc(STATE_NAMES[c.state] || c.state)}</span></td>
                            <td>${c.lessons_ready} / ${c.lessons_total}</td>
                            <td>${c.state === "READY" ? "" : `<button type="button" class="btn-small" data-ops="prepare"
                                data-course="${esc(c.id)}">${c.state === "PREPARING" ? "Queue again" : "Prepare"}</button>`}</td></tr>`).join("")}
                    </tbody></table></div>
                ${prep.failed_lessons.length ? `<h4 class="crs-h4">Lessons that failed</h4><ul class="ops-failed-list">${prep.failed_lessons.map(f => `
                    <li><strong>${esc(f.course_id)}/${esc(f.module_id)}/${esc(f.lesson_id)}</strong> (attempt ${esc(f.attempts)}):
                        ${esc(f.error)}</li>`).join("")}</ul>` : ""}
            </section>`;
    }

    function schedulerTable(m) {
        const tiers = m.scheduler.tiers;
        return `
            <section class="card ops-section" aria-labelledby="opsScheduler">
                <h3 id="opsScheduler" class="lx-title">Local model scheduler</h3>
                <p class="lx-muted">One model answers one request at a time; lower priorities wait between calls for
                    higher ones, and go after waiting ${esc(m.scheduler.aging_s.P2)} s (P2), ${esc(m.scheduler.aging_s.P3)} s (P3)
                    or ${esc(m.scheduler.aging_s.P4)} s (P4) so nothing waits forever.</p>
                <div class="ops-table-wrap"><table class="ops-table">
                    <thead><tr><th scope="col">Priority</th><th scope="col">Calls</th><th scope="col">Waiting now</th>
                        <th scope="col">Wait median / p95</th><th scope="col">Call median / p95</th>
                        <th scope="col">Aged</th><th scope="col">Cancelled</th><th scope="col">Failed</th></tr></thead>
                    <tbody>${Object.values(tiers).map(t => `
                        <tr><td>${esc(t.name)}</td><td>${t.calls}</td><td>${t.waiting_now}</td>
                            <td>${sec(t.wait.median_s)} / ${sec(t.wait.p95_s)}</td><td>${sec(t.call.median_s)} / ${sec(t.call.p95_s)}</td>
                            <td>${t.aged}</td><td>${t.cancelled}</td><td>${t.failed}</td></tr>`).join("")}
                    </tbody></table></div>
                <p class="lx-muted">Running now: ${Object.entries(m.scheduler.running).map(([k, v]) => `${esc(k.replace(/_/g, " "))} ${v}`).join(" · ")}.
                    Model loading: median ${sec(m.scheduler.model_load.median_s)}, ${m.scheduler.model_load.cold_loads} cold load(s)
                    ${m.scheduler.model_load.cold_median_s ? `(median ${sec(m.scheduler.model_load.cold_median_s)})` : ""}.</p>
            </section>`;
    }

    function machineCard(m) {
        const mc = m.machine;
        const q = m.queues;
        return `
            <section class="card ops-section" aria-labelledby="opsMachine">
                <h3 id="opsMachine" class="lx-title">Queues and machine</h3>
                <dl class="ops-facts">
                    <div><dt>Quiz preparation</dt><dd>${q.quiz_preparation.pending_jobs} pending</dd></div>
                    <div><dt>Course preparation</dt><dd>${q.course_preparation.pending_jobs} pending</dd></div>
                    <div><dt>Learner generations</dt><dd>${q.learner_generations_running} running</dd></div>
                    <div><dt>CPU</dt><dd>${mc.cpu_percent === null ? "—" : `${mc.cpu_percent}%`}</dd></div>
                    <div><dt>RAM</dt><dd>${mc.ram ? `${mc.ram.used_gb} / ${mc.ram.total_gb} GB (${mc.ram.percent}%)` : "—"}</dd></div>
                    <div><dt>GPU</dt><dd>${mc.gpu ? `${esc(mc.gpu.name)}: ${mc.gpu.utilization_percent}% busy,
                        ${mc.gpu.memory_used_mb} / ${mc.gpu.memory_total_mb} MB` : "not reported"}</dd></div>
                </dl>
                <p class="lx-muted">Updated ${esc(m.at)}.</p>
            </section>`;
    }

    async function refresh() {
        clearTimeout(state.timer);
        const box = $("opsBody");
        if (!box || $("view-operations").hidden) {
            return;
        }
        try {
            const [prep, metrics] = await Promise.all([api("/api/v1/admin/course-prep"), api("/api/v1/admin/metrics")]);
            box.innerHTML = coursesTable(prep) + schedulerTable(metrics) + machineCard(metrics);
        }
        catch (error) {
            box.innerHTML = `<div class="card"><p>${error.status === 403
                ? "This page is for whoever runs this NEXORA installation." : esc(error.message)}</p></div>`;
            return;
        }
        state.timer = setTimeout(refresh, REFRESH_MS);
    }

    async function checkAdmin() {
        try {
            await api("/api/v1/admin/status");
            state.admin = true;
        }
        catch (error) {
            state.admin = false;
        }
        const link = $("navOperations");
        if (link) {
            link.hidden = !state.admin;
        }
    }

    function start() {
        const box = $("opsBody");
        if (!box) {
            return;
        }
        box.addEventListener("click", async event => {
            const button = event.target.closest("[data-ops='prepare']");
            if (!button) {
                return;
            }
            button.disabled = true;
            try {
                await api(`/api/v1/admin/course-prep/${encodeURIComponent(button.dataset.course)}`, "POST");
            }
            catch (error) {
                button.disabled = false;
            }
            refresh();
        });
        checkAdmin();
    }

    function show() {
        refresh();
    }

    start();
    return { show, refresh };
})();
