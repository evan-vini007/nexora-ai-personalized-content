/* =========================================================
   NEXORA LEARNING PATH (PS4) AND VALIDATION REPORT (PS2)
   ---------------------------------------------------------
   Learning Path page: what to learn next, why, in what order, and the
   topic mastery behind it, from the recommendation engine
   (POST /api/v1/recommend, GET /api/v1/students/{id}/mastery).
   The recommendation chooses WHAT to learn; "Learn this with NEXORA"
   hands the resource to the content generator (HOW), whose answer is
   then verified (WHETHER it can be trusted).

   Validation report: the PS2 verdict of the answer shown, on the
   Reliability page (reliability.validation, as /api/v1/verify gives it).
   ========================================================= */

const NexoraPath = (() => {

    const $ = id => document.getElementById(id);
    const esc = text => escapeHtml(text);

    const ACTIONS = {
        reinforce: "Reinforce",
        prerequisite: "Prerequisite first",
        learn_next: "Learn next",
        advance: "Go further"
    };
    // what the resource is for this learner (recommender._kind)
    const KINDS = {
        next_lesson: "Next lesson", practice: "Practice", revision: "Revision",
        supplementary: "Supplementary", advanced: "Advanced challenge"
    };
    const STATE_NAMES = {
        gap: "Gap", developing: "Developing", mastered: "Mastered", not_assessed: "Not assessed"
    };
    const LEVEL_FOR = { beginner: "beginner", intermediate: "intermediate", advanced: "advanced" };

    const page = { student: null, local: null, loading: false, students: null };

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
            throw new Error((body && (body.error || body.message)) || `Server returned ${response.status}`);
        }
        return body;
    }

    const pct = value => `${Math.round(value * 100)}%`;
    const two = value => (value === null || value === undefined ? "—" : Number(value).toFixed(2));


    /* ================= LEARNING PATH PAGE ================= */

    async function loadStudents() {
        const body = await api("/api/v1/students");
        page.local = body.local_student_id;
        page.students = body.students;
        const select = $("lpStudent");
        const options = [{ student_id: body.local_student_id, source: "app" }]
            .concat(body.students.filter(s => s.student_id !== body.local_student_id));
        select.innerHTML = options.map(s => {
            const label = s.student_id === body.local_student_id ? "You (this NEXORA)"
                : `${s.student_id}${s.source === "synthetic" ? " · synthetic demo learner" : s.source && s.source !== "app" ? ` · ${s.source}` : ""}`;
            return `<option value="${esc(s.student_id)}">${esc(label)}</option>`;
        }).join("");
        select.value = page.student || body.local_student_id;
    }

    async function loadPage() {
        if (page.loading) {
            return;
        }
        page.loading = true;
        $("lpError").classList.remove("show");
        $("lpStatus").textContent = "Ranking resources for this learner…";
        try {
            if (!page.students) {
                await loadStudents();
            }
            page.student = $("lpStudent").value || page.local;
            const topic = $("lpTopic").value.trim();
            const [rec, mastery] = await Promise.all([
                api("/api/v1/recommend", {
                    method: "POST",
                    body: JSON.stringify({ student_id: page.student, top_k: 6,
                                           context: topic ? { current_topic: topic } : {} })
                }),
                api(`/api/v1/students/${encodeURIComponent(page.student)}/mastery`)
            ]);
            render(rec, mastery);
            $("lpStatus").textContent = `Ranked ${rec.candidates} candidate resources in ${rec.latency_ms} ms.`;
        }
        catch (error) {
            $("lpStatus").textContent = "";
            $("lpError").textContent = `Recommendations could not be loaded: ${error.message}`;
            $("lpError").classList.add("show");
        }
        finally {
            page.loading = false;
        }
    }

    function render(rec, mastery) {

        const own = page.student === page.local;
        $("lpCold").hidden = !rec.cold_start;
        $("lpCurrent").textContent = rec.current_topic
            ? `Current topic: ${rec.current_topic.name} (${rec.current_topic.chosen_from})`
            : "No current topic: ranked across everything you can start.";

        $("lpRecs").innerHTML = rec.recommendations.map(item => `
            <li class="lp-rec">
                <div class="lp-rank">${item.rank}</div>
                <div class="lp-rec-main">
                    <div class="lp-rec-head">
                        <span class="lp-action lp-${esc(item.action)}">${esc(ACTIONS[item.action] || item.action)}</span>
                        <strong class="lp-title">${esc(item.title)}</strong>
                    </div>
                    <div class="lp-meta">
                        ${item.kind ? `<span>${esc(KINDS[item.kind] || item.kind)}</span>` : ""}
                        <span>${esc(item.topic)}</span><span>${esc(item.format)}</span>
                        <span>${esc(item.level)}</span><span>${item.duration_min} min</span>
                        <span title="Ranking score (weighted sum of the factors below)">score ${item.score.toFixed(2)}</span>
                    </div>
                    <p class="lp-reason">${esc(item.reason)}</p>
                    <details class="lp-factors">
                        <summary>Ranking factors</summary>
                        <ul>${Object.entries(item.features).map(([k, v]) =>
                            `<li><span>${esc(k.replace(/_/g, " "))}</span><span class="lp-bar"><span style="width:${Math.round(v * 100)}%"></span></span><span>${v.toFixed(2)}</span></li>`).join("")}</ul>
                    </details>
                </div>
                ${own ? `<button type="button" class="btn-small lp-learn" data-lp-learn="${esc(item.content_id)}"
                         data-topic="${esc(item.topic)}" data-level="${esc(LEVEL_FOR[item.level] || "")}"
                         data-title="${esc(item.title)}">Learn this with NEXORA</button>` : ""}
            </li>`).join("") || `<li class="lx-muted">No resources to recommend.</li>`;

        $("lpPath").innerHTML = rec.learning_path.length
            ? rec.learning_path.map(step => `
                <li class="lp-step lp-step-${esc(step.step)}">
                    <span class="lp-step-dot" aria-hidden="true"></span>
                    <span class="lp-step-name">${esc(step.name)}</span>
                    <span class="lp-step-state">${esc(STATE_NAMES[step.state] || step.state)} · ${two(step.mastery)}</span>
                    <span class="lp-step-tag">${{ done: "ready", next: "next step", unassessed: "not assessed yet" }[step.step] || "later"}</span>
                </li>`).join("")
            : `<li class="lx-muted">Choose a current topic, or take a quiz: a path appears for the topic you are working towards or your weakest topic.</li>`;

        const subjects = {};
        mastery.topics.forEach(t => (subjects[t.subject || "Other"] = subjects[t.subject || "Other"] || []).push(t));
        $("lpMastery").innerHTML = Object.entries(subjects).map(([subject, topics]) => `
            <div class="lp-subject">
                <h4>${esc(subject)}</h4>
                <ul>${topics.map(t => `
                    <li class="lp-m lp-m-${esc(t.state)}">
                        <span class="lp-m-name">${esc(t.name)}</span>
                        <span class="lp-m-bar" role="img" aria-label="mastery ${two(t.mastery)}"><span style="width:${Math.round(t.mastery * 100)}%"></span></span>
                        <span class="lp-m-value">${two(t.mastery)}</span>
                        <span class="lp-m-state">${esc(STATE_NAMES[t.state])}${t.evidence ? ` · ${t.evidence} score${t.evidence === 1 ? "" : "s"}` : " · prior"}</span>
                    </li>`).join("")}</ul>
            </div>`).join("");
        $("lpMethod").textContent = `Mastery: ${mastery.method}. Gap below ${mastery.thresholds.gap_below}, mastered from ${mastery.thresholds.mastered_at}.`;
    }

    async function learn(button) {
        const app = shell();
        if (!app) {
            return;
        }
        // the learner opened this resource: an engagement event
        try {
            await api(`/api/v1/students/${encodeURIComponent(page.local)}/engagement`, {
                method: "POST", body: JSON.stringify({ content_id: button.dataset.lpLearn, event_type: "start" })
            });
        }
        catch (error) {
            // the question can still be asked
        }
        app.prefillQuestion(`Explain ${button.dataset.topic}: ${button.dataset.title.replace(/^.*?:\s*/, "")}`,
            button.dataset.level || null);
    }


    /* ================= VALIDATION REPORT (Reliability page) ================= */

    const VERDICTS = {
        trustworthy: "Trustworthy", partially_reliable: "Partially reliable", misleading: "Misleading",
        fabricated: "Fabricated", unverifiable: "Unverifiable"
    };
    const DECISIONS = { accept: "Accept", review: "Review", reject: "Reject" };
    const SPAN_TYPES = {
        contradicted: "Contradicted by evidence", self_contradiction: "Contradicts the answer itself",
        inconclusive: "Inconclusive evidence", unverified: "Unverified (not judged false)"
    };

    function renderValidation(validation) {

        const box = $("validationCard");
        if (!box) {
            return;
        }
        box.hidden = !validation;
        if (!validation) {
            return;
        }
        const metric = (label, value, hint) => `<div class="vr-metric" title="${esc(hint)}">
            <span class="vr-label">${esc(label)}</span><span class="vr-value">${value}</span></div>`;
        const show = v => (v === null || v === undefined ? "—" : pct(v));
        const spans = validation.flagged_spans || [];

        $("validationBody").innerHTML = `
            <div class="vr-head">
                <span class="vr-verdict vr-${esc(validation.classification || validation.verdict)}">${esc(VERDICTS[validation.classification || validation.verdict] || validation.classification || validation.verdict)}</span>
                <span class="vr-decision vr-d-${esc(validation.decision)}">${esc(DECISIONS[validation.decision] || validation.decision)}</span>
                <p class="vr-why">${esc(validation.verdict_reason)}</p>
                ${validation.recommended_action ? `<p class="vr-action"><strong>Recommended:</strong> ${esc(validation.recommended_action)}</p>` : ""}
            </div>
            <div class="vr-metrics">
                ${metric("Reliability score", show(validation.reliability_score), "expected share of correct claims")}
                ${metric("Hallucination probability", show(validation.hallucination_probability),
                         "probability that at least one claim is false, from contradicted claims and self-contradictions; unverified claims add nothing")}
                ${metric("Confidence", show(validation.confidence_score), "how much of the answer the evidence could decide")}
                ${metric("Factual consistency", show(validation.factual_consistency), "share of decided claims the evidence supports")}
                ${metric("Claims decided", `${validation.claims_decided} / ${validation.claims_total}`, "claims with supporting or contradicting evidence")}
            </div>
            <h4 class="lx-sub">Flagged statements (${spans.length})</h4>
            ${spans.length ? `<ul class="vr-spans">${spans.map(s => `
                <li class="vr-span vr-s-${esc(s.severity)}">
                    <div class="vr-span-type">${esc(SPAN_TYPES[s.type] || s.type)}</div>
                    <blockquote>${esc(s.text)}</blockquote>
                    <p>${esc(s.reason)}</p>
                    ${(() => { const e = Array.isArray(s.evidence) ? s.evidence[0] : s.evidence;
                        return e ? `<p class="vr-evidence">Evidence (${esc(e.source || "source")}): “${esc(e.text)}”</p>` : ""; })()}
                </li>`).join("")}</ul>` : `<p class="lx-muted">Nothing was flagged.</p>`}
            ${(validation.limitations || []).length ? `
            <h4 class="lx-sub">Limits of this check</h4>
            <ul class="vr-limits">${validation.limitations.map(l => `<li>${esc(l)}</li>`).join("")}</ul>` : ""}`;
    }


    /* ================= START ================= */

    function start() {
        const view = $("view-path");
        if (!view) {
            return;
        }
        $("lpStudent").addEventListener("change", loadPage);
        $("lpTopicForm").addEventListener("submit", event => {
            event.preventDefault();
            loadPage();
        });
        view.addEventListener("click", event => {
            const button = event.target.closest("[data-lp-learn]");
            if (button) {
                learn(button);
            }
        });
    }

    return { start, loadPage, renderValidation };

})();
