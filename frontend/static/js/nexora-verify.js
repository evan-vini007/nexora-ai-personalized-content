/* =========================================================
   NEXORA CONTENT VERIFICATION
   ---------------------------------------------------------
   #/verify-content - check text from any source (content_check.py):

     POST   /api/v1/content-checks        {text, corrections}  the check
     GET    /api/v1/content-checks        your recent checks
     GET    /api/v1/content-checks/<id>   one of them again
     DELETE /api/v1/content-checks/<id>

   The result: the overall assessment and reliability score, how many
   claims were analysed and how each was classified, an explanation for
   every claim, corrections where the evidence supports one, and the
   evidence itself. What each status means is shown with the results.

   PS2 additions (trust.report): the five-way classification (the title
   uses it, so "could not be verified" stays distinct from "partly
   reliable"), the citations found and their status (citations.py), the
   statements set aside as opinions, assumptions or unverifiable, and the
   credibility tier of each evidence source. Each block is shown only when
   the result carries it, so older saved checks still render.
   ========================================================= */

const NexoraVerify = (() => {

    const $ = id => document.getElementById(id);
    const esc = text => escapeHtml(text);
    const MAX = 20000;

    const STATUS_LABELS = {
        VERIFIED: "Verified", SUPPORTED: "Supported", MISLEADING: "Misleading", CONTRADICTED: "Contradicted",
        INSUFFICIENT_EVIDENCE: "Insufficient evidence"
    };
    const VERDICTS = {
        trustworthy: ["Trustworthy", "Most claims are supported by evidence and none is contradicted."],
        partially_reliable: ["Partly reliable", "Nothing is contradicted, but some claims could not be confirmed."],
        misleading: ["Misleading", "Some claims are contradicted by the evidence."],
        fabricated: ["Unreliable", "Most claims the evidence could decide are contradicted."],
        unverifiable: ["Could not be verified", "Too little of the text could be checked against evidence."]
    };
    const ORDER = ["CONTRADICTED", "MISLEADING", "INSUFFICIENT_EVIDENCE", "SUPPORTED", "VERIFIED"];
    const CITATION_LABELS = {
        verified: "Source found", unverified: "Not found (not judged false)",
        malformed: "Malformed reference", contradicted: "Source contradicts the text"
    };
    const SOURCE_TYPES = {
        request_context: "your source text", curated_notes: "curated notes", encyclopedia: "encyclopedia",
        user_upload: "uploaded document", unknown: "unknown source"
    };
    const KIND_LABELS = { opinion: "Opinion", assumption: "Assumption", unverifiable: "Unverifiable", inference: "Inference" };

    const state = { started: false, running: null, timer: null };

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

    function showError(message) {
        const box = $("vcError");
        box.textContent = message || "";
        box.hidden = !message;
    }

    function updateCount() {
        const n = $("vcText").value.length;
        $("vcCount").textContent = `${n.toLocaleString()} / ${MAX.toLocaleString()} characters`;
    }

    const pct = value => value === null || value === undefined ? "—" : `${Math.round(value * 100)}%`;

    function claimHtml(claim) {
        const ev = claim.evidence;
        const fix = claim.correction;
        return `
            <li class="vc-claim vc-${esc(claim.status.toLowerCase())}">
                <div class="vc-claim-head">
                    <span class="vc-badge vc-b-${esc(claim.status.toLowerCase())}">${esc(STATUS_LABELS[claim.status])}</span>
                    <p class="vc-claim-text">${esc(claim.text)}</p>
                </div>
                <p class="vc-why">${esc(claim.meaning)}${claim.absolute_terms.length
                    ? ` Wording: “${esc(claim.absolute_terms.join("”, “"))}”.` : ""}</p>
                ${claim.reason ? `<p class="vc-reason lx-muted">${esc(claim.reason)}</p>` : ""}
                ${fix && fix.kind === "rewrite" ? `
                <div class="vc-fix"><span class="vc-fix-label">Suggested correction${fix.verified ? " (verified)" : ""}</span>
                    <p>${esc(fix.text)}</p></div>` : ""}
                ${fix && fix.kind === "evidence" ? `
                <div class="vc-fix"><span class="vc-fix-label">What the evidence says instead</span>
                    <p>No correction could be written and verified; read the evidence below.</p></div>` : ""}
                ${ev ? `
                <details class="vc-evidence"><summary>Evidence${ev.source ? `: ${esc(ev.source)}` : ""}${ev.source_type
                    ? ` <span class="lx-muted">(${esc(SOURCE_TYPES[ev.source_type] || ev.source_type)}, credibility ${pct(ev.credibility)})</span>` : ""}</summary>
                    <blockquote>${esc(ev.text)}</blockquote>
                    ${ev.url && /^https?:\/\//i.test(ev.url) ? `<a href="${esc(ev.url)}" target="_blank" rel="noopener noreferrer">Open the source</a>` : ""}
                </details>` : `<p class="lx-muted vc-noev">No evidence passage was found for this claim.</p>`}
            </li>`;
    }

    function renderResult(result) {
        const box = $("vcResult");
        const shown = result.classification || result.verdict;
        const [title, note] = VERDICTS[shown] || [shown, ""];
        const cites = result.citations || [];
        const aside = result.statements_set_aside || [];
        const s = result.summary;
        const counts = s.statuses;
        const claims = [...result.claims].sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status));
        box.innerHTML = `
            <div class="card vc-overview vc-v-${esc(shown)}">
                <div class="vc-verdict">
                    <span class="vc-verdict-label">Overall assessment</span>
                    <strong class="vc-verdict-title">${esc(title)}</strong>
                    <p>${esc(result.verdict_reason || note)}</p>
                    <p class="vc-action">${esc(result.recommended_action || "")}</p>
                </div>
                <dl class="vc-stats">
                    <div><dt>Reliability score</dt><dd>${pct(result.reliability_score)}</dd></div>
                    <div><dt>Claims analysed</dt><dd>${s.claims}</dd></div>
                    <div class="vc-st-ok"><dt>Supported</dt><dd>${s.supported}</dd></div>
                    <div class="vc-st-bad"><dt>Contradicted</dt><dd>${s.contradicted}</dd></div>
                    <div class="vc-st-warn"><dt>Misleading</dt><dd>${s.misleading}</dd></div>
                    <div class="vc-st-unk"><dt>Insufficient evidence</dt><dd>${s.insufficient_evidence}</dd></div>
                </dl>
                <div class="vc-bar" aria-hidden="true">${ORDER.slice().reverse().map(k => counts[k]
                    ? `<span class="vc-seg vc-b-${k.toLowerCase()}" style="flex:${counts[k]}"></span>` : "").join("")}</div>
                <p class="lx-muted vc-score-note">The reliability score summarises the evidence found for these claims;
                    it is not a calibrated probability that the text is true.</p>
            </div>
            ${s.claims ? `<div class="card vc-claims-card">
                <h3 class="lx-title">Claims, one by one</h3>
                <ol class="vc-claims">${claims.map(claimHtml).join("")}</ol>
            </div>` : `<div class="card"><p>No factual claims were found in this text (questions, opinions and
                instructions are not checked).</p></div>`}
            ${cites.length ? `<div class="card vc-citations">
                <h3 class="lx-title">References and citations</h3>
                <ul class="vc-conflicts">${cites.map(c => `<li><span class="vc-badge vc-cite-${esc(c.status)}">${esc(CITATION_LABELS[c.status] || c.status)}</span>
                    “${esc(c.text)}” <span class="lx-muted">${esc(c.reason || "")}</span></li>`).join("")}</ul></div>` : ""}
            ${aside.length ? `<details class="card vc-aside"><summary>Not judged: ${aside.length} opinion, assumption or unverifiable statement${aside.length === 1 ? "" : "s"}</summary>
                <ul class="vc-conflicts">${aside.map(a => `<li><strong>${esc(KIND_LABELS[a.classification] || a.classification)}</strong>
                    “${esc(a.text)}”</li>`).join("")}</ul></details>` : ""}
            ${result.self_contradictions && result.self_contradictions.length ? `<div class="card">
                <h3 class="lx-title">The text contradicts itself</h3>
                <ul class="vc-conflicts">${result.self_contradictions.map(c =>
                    `<li>“${esc(c.first)}” <span class="lx-muted">vs</span> “${esc(c.second)}”</li>`).join("")}</ul></div>` : ""}
            <details class="card vc-meanings"><summary>What each status means</summary>
                <dl>${ORDER.slice().reverse().map(k => `<div><dt><span class="vc-badge vc-b-${k.toLowerCase()}">${STATUS_LABELS[k]}</span></dt>
                    <dd>${esc(result.status_meanings[k])}</dd></div>`).join("")}</dl>
                <ul class="vc-limits">${(result.limitations || []).map(l => `<li>${esc(l)}</li>`).join("")}</ul>
            </details>
            <p class="lx-muted vc-timing">Checked in ${(result.timing_ms.total / 1000).toFixed(1)} s
                ${result.model && result.model.verifier ? ` with ${esc(result.model.verifier)}` : ""}.</p>`;
        box.hidden = false;
    }

    async function loadHistory() {
        const list = $("vcHistory");
        try {
            const body = await api("/api/v1/content-checks");
            list.innerHTML = body.checks.length ? body.checks.map(c => `
                <li><button type="button" class="vc-history-item" data-check="${esc(c.id)}">
                    <span class="vc-badge vc-v-${esc(c.verdict || "unverifiable")}">${esc((VERDICTS[c.verdict] || [c.verdict || "—"])[0])}</span>
                    <span class="vc-history-text">${esc(c.excerpt)}</span>
                    <span class="lx-muted">${esc(new Date(c.created_at).toLocaleString())}</span></button></li>`).join("")
                : `<li class="lx-muted">Your checks appear here.</li>`;
        }
        catch (error) {
            list.innerHTML = `<li class="lx-muted">Your earlier checks could not be loaded.</li>`;
        }
    }

    async function submit(event) {
        event.preventDefault();
        const text = $("vcText").value.trim();
        if (!text) {
            showError("Paste the text you want to check.");
            $("vcText").focus();
            return;
        }
        if (text.length > MAX) {
            showError(`The text is too long: at most ${MAX.toLocaleString()} characters.`);
            return;
        }
        showError("");
        const button = $("vcSubmit");
        button.disabled = true;
        const box = $("vcResult");
        box.hidden = false;
        box.innerHTML = `<div class="card vc-loading" role="status"><div class="loader loader-small" aria-hidden="true"></div>
            <p>Finding the claims and checking each one against evidence. Longer texts and corrections take longer.</p></div>`;
        try {
            const result = await api("/api/v1/content-checks", "POST",
                                     { text, corrections: $("vcCorrections").checked });
            renderResult(result);
            loadHistory();
        }
        catch (error) {
            box.innerHTML = `<div class="card vc-failed" role="alert"><p><strong>The text could not be checked.</strong>
                ${esc(error.message)}</p><button type="button" class="btn-secondary" data-vc="retry">Try again</button></div>`;
        }
        finally {
            button.disabled = false;
        }
    }

    function reset() {
        $("vcText").value = "";
        updateCount();
        showError("");
        $("vcResult").hidden = true;
        $("vcResult").innerHTML = "";
        $("vcText").focus();
    }

    async function paste() {
        try {
            const text = await navigator.clipboard.readText();
            $("vcText").value = text.slice(0, MAX);
            updateCount();
            $("vcText").focus();
        }
        catch (error) {
            showError("The browser did not allow reading the clipboard: paste with Ctrl+V instead.");
        }
    }

    function start() {
        if (state.started || !$("vcForm")) {
            return;
        }
        state.started = true;
        $("vcForm").addEventListener("submit", submit);
        $("vcText").addEventListener("input", () => { updateCount(); showError(""); });
        $("vcReset").addEventListener("click", reset);
        $("vcPaste").addEventListener("click", paste);
        $("vcResult").addEventListener("click", event => {
            if (event.target.closest("[data-vc='retry']")) {
                $("vcForm").requestSubmit();
            }
        });
        $("vcHistory").addEventListener("click", async event => {
            const item = event.target.closest("[data-check]");
            if (!item) {
                return;
            }
            try {
                const result = await api(`/api/v1/content-checks/${encodeURIComponent(item.dataset.check)}`);
                $("vcText").value = result.text || "";
                updateCount();
                renderResult(result);
                $("vcResult").scrollIntoView({ block: "start", behavior: "smooth" });
            }
            catch (error) {
                showError(error.message);
            }
        });
    }

    function show() {
        start();
        updateCount();
        loadHistory();
    }

    return { show, renderResult };
})();
