
/* =========================================================
   NEXORA FRONTEND
   ========================================================= */


/* ================= STATE ================= */

const state = {

    level: "beginner",

    style: "story-based",

    // optional: none chosen gives a neutral answer
    interests: [],

    lastQuestion: "",

    lastResponse: null,

    // Results already on screen from the live answer stream; the final
    // render then updates in place instead of scrolling again.
    streamingShown: false,

    streamText: ""

};


/* ================= DOM ================= */

const topicInput =
    document.getElementById("topic");

const generateBtn =
    document.getElementById("generateBtn");

const stopBtn =
    document.getElementById("stopBtn");

/*
 * The running generation, or null. Each Generate / Adapt starts a new
 * run; a stopped run's late events are ignored (run !== activeRun), so
 * they can never overwrite a newer question.
 */
let activeRun = null;

const loading =
    document.getElementById("loading");

const loadingText =
    document.getElementById("loadingText");

const errorBox =
    document.getElementById("errorBox");

const results =
    document.getElementById("results");

const topicError =
    document.getElementById("topicError");

const prefersReducedMotion =
    window.matchMedia("(prefers-reduced-motion: reduce)");


/* ================= ICONS ================= */

function iconSvg(name) {

    return `<svg class="icon" aria-hidden="true"><use href="#i-${name}"></use></svg>`;

}


/* ================= PERSONALIZATION ================= */

// Learning levels: stored as beginner / intermediate / advanced, shown
// as Simple / Intermediate / Advanced.
const LEVELS = ["beginner", "intermediate", "advanced"];

const LEVEL_LABELS = {
    beginner: "Simple",
    intermediate: "Intermediate",
    advanced: "Advanced"
};

function levelLabel(level) {
    return LEVEL_LABELS[level] || capitalize(level || "");
}

const GENERAL_INTEREST = "General Knowledge";


// The interests this page offers (older saved choices such as "AI" are
// not offered any more and are left out).
function knownInterests(values) {
    const offered = new Set(Array.from(
        document.querySelectorAll('[data-group="interest"]'), b => b.dataset.value));
    const kept = (values || []).filter(v => offered.has(v));
    return kept.includes(GENERAL_INTEREST) && kept.length > 1
        ? kept.filter(v => v !== GENERAL_INTEREST)
        : kept;
}


function interestSummary(interests) {
    if (!interests.length) {
        return "No interests chosen";
    }
    if (interests.length === 1 && interests[0] === GENERAL_INTEREST) {
        return "General knowledge";
    }
    return `Interested in ${interests.join(", ")}`;
}


function updateDNA() {

    // Visual style: say that a diagram comes with each answer.
    document.getElementById("visualHint").hidden = state.style !== "visual";

    document.getElementById("dnaText").textContent =
        `${levelLabel(state.level)} · ${capitalize(state.style)} · ${interestSummary(state.interests)}`;
}


function capitalize(value) {

    if (!value) {
        return "";
    }

    return value.charAt(0).toUpperCase() +
        value.slice(1);

}


/* ================= OPTIONS ================= */

function syncPressedState() {

    document.querySelectorAll(".option").forEach(btn => {

        btn.setAttribute(
            "aria-pressed",
            btn.classList.contains("active") ? "true" : "false"
        );

    });

}


document.querySelectorAll(".option").forEach(button => {

    button.type = "button";

    button.addEventListener("click", () => {

        const group =
            button.dataset.group;

        const value =
            button.dataset.value;


        if (group === "level") {

            document
                .querySelectorAll('[data-group="level"]')
                .forEach(btn =>
                    btn.classList.remove("active")
                );

            button.classList.add("active");

            state.level = value;
        }


        else if (group === "style") {

            document
                .querySelectorAll('[data-group="style"]')
                .forEach(btn =>
                    btn.classList.remove("active")
                );

            button.classList.add("active");

            state.style = value;
        }


        else if (group === "interest") {

            button.classList.toggle("active");

            // General Knowledge (broad, everyday examples) and the
            // particular interests exclude each other.
            if (button.classList.contains("active")) {
                const general = value === GENERAL_INTEREST;
                document.querySelectorAll('[data-group="interest"].active').forEach(other => {
                    if (other !== button && (general || other.dataset.value === GENERAL_INTEREST)) {
                        other.classList.remove("active");
                    }
                });
            }

            const selected =
                document.querySelectorAll(
                    '[data-group="interest"].active'
                );

            state.interests =
                Array.from(selected)
                    .map(btn => btn.dataset.value);
        }


        syncPressedState();

        updateDNA();

    });

});


/* ================= MODEL STATUS ================= */

async function pollModelStatus() {

    const dot = document.getElementById("statusDot");
    const text = document.getElementById("statusText");
    let delay = 30000;

    try {

        const health =
            await (await fetch("/health")).json();

        const llm = health.llm || {};
        const verifier = health.verifier || {};
        const loading = llm.warm === "loading" || verifier.warm === "loading";

        dot.classList.remove("loading", "offline");

        if (loading) {
            dot.classList.add("loading");
            text.textContent = "Loading local models…";
            delay = 3000;
        }
        else if (!llm.available) {
            dot.classList.add("offline");
            text.textContent = {
                service_unreachable: "Local AI model offline: start Ollama",
                model_missing: `Model ${llm.model || ""} not installed in Ollama`,
                rules_mode: "Running without the local AI model",
            }[llm.state] || "Local AI model unavailable";
            text.title = llm.detail || "";
            delay = 5000;          // notice quickly when it is back
        }
        else if (!verifier.installed) {
            dot.classList.add("offline");
            text.textContent = `Ready · ${llm.model} · claims not verified`;
        }
        else {
            text.textContent = `Ready · ${llm.model}${llm.state === "busy" ? " (busy)" : ""}`;
            text.title = "";
        }

    }

    catch (error) {

        dot.classList.remove("loading");
        dot.classList.add("offline");
        text.textContent = "Server not reachable";
        delay = 5000;

    }

    setTimeout(pollModelStatus, delay);

}

pollModelStatus();


/* ================= QUESTION BOX SIZE ================= */

/*
 * The question box is as tall as its text, between the CSS min-height
 * and max-height; beyond that it scrolls inside. Called whenever the
 * text changes (typing, pasting, deleting, or set by the page).
 */
// Height the placeholder needs at a given width (it wraps on phones). A
// short question keeps that height, so the box does not jump at the
// first key.
const placeholderFit = { width: 0, height: 0 };

function fitQuestionBox() {

    const box = topicInput;

    // hidden (another page is shown): measured when it is shown again
    if (!box.clientWidth) {
        return;
    }

    // measure the text's own height, not the current box's
    box.style.height = "auto";

    const borders = box.offsetHeight - box.clientHeight;
    let wanted = box.scrollHeight + borders;
    const max = parseFloat(getComputedStyle(box).maxHeight) || Infinity;

    if (!box.value) {
        placeholderFit.width = box.clientWidth;
        placeholderFit.height = wanted;
    }
    else if (placeholderFit.width === box.clientWidth) {
        wanted = Math.max(wanted, placeholderFit.height);
    }

    box.style.height = `${Math.min(wanted, max)}px`;
    box.style.overflowY = wanted > max ? "auto" : "hidden";

}


// Refit when the box's width changes: a resized window, the sidebar
// collapsing, or the page becoming visible.
if ("ResizeObserver" in window) {
    let lastWidth = 0;
    new ResizeObserver(() => {
        if (topicInput.clientWidth !== lastWidth) {
            lastWidth = topicInput.clientWidth;
            fitQuestionBox();
        }
    }).observe(topicInput);
}
else {
    window.addEventListener("resize", fitQuestionBox);
}

if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(fitQuestionBox);
}

fitQuestionBox();


/* ================= QUICK PROMPTS ================= */

document.querySelectorAll(".quick-btn").forEach(button => {

    button.type = "button";

    button.addEventListener("click", () => {

        topicInput.value =
            button.dataset.question;

        fitQuestionBox();
        hideFieldError();

        topicInput.focus();

    });

});


/* ================= ENTER KEY ================= */

topicInput.addEventListener("keydown", event => {

    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {

        event.preventDefault();

        // one generation at a time: Stop first to ask something else
        if (!activeRun) {
            generateContent();
        }

    }

});


topicInput.addEventListener("input", () => {

    fitQuestionBox();

    if (topicInput.value.trim()) {

        hideFieldError();

    }

});


/* ================= PIPELINE ================= */

const STAGE_ORDER = [
    "understanding",
    "evidence",
    "generation",
    "claims",
    "verification",
    "correction",
    "checks",
    "diagram",
    "reliability"
];

const STAGE_ACTIVE_TEXT = {
    understanding: "Understanding your question…",
    evidence: "Searching the knowledge base…",
    generation: "Writing the answer with the local model…",
    claims: "Extracting factual claims…",
    verification: "Checking each claim against the evidence…",
    correction: "Correcting risky sentences…",
    checks: "Running the code and recomputing the maths…",
    diagram: "Drawing the diagram from the answer…",
    reliability: "Calculating reliability…"
};


function resetPipeline() {

    state.streamingShown = false;
    state.streamText = "";

    // The diagram step exists only for the Visual style; the visible
    // steps are numbered in order.
    const visual = state.style === "visual";
    document.getElementById("step-diagram").hidden = !visual;
    document.querySelector(".steps").classList.toggle("has-diagram", visual);
    let number = 0;
    STAGE_ORDER.forEach(stage => {
        const step = document.getElementById(`step-${stage}`);
        if (!step.hidden) {
            step.querySelector(".step-number").textContent = ++number;
        }
    });

    STAGE_ORDER.forEach(stage => {

        const step =
            document.getElementById(`step-${stage}`);

        step.className = "step";
        step.removeAttribute("aria-current");

        document.getElementById(`detail-${stage}`).textContent = "";
        document.getElementById(`time-${stage}`).textContent = "";

    });

}


function updateStage(event) {

    const step =
        document.getElementById(`step-${event.stage}`);

    if (!step) {
        return;
    }

    step.classList.remove("active", "done", "skipped", "failed");
    step.classList.add(event.status);

    if (event.status === "active") {
        step.setAttribute("aria-current", "step");
        loadingText.textContent =
            STAGE_ACTIVE_TEXT[event.stage] || "Working…";
    }

    else {
        step.removeAttribute("aria-current");
        document.getElementById(`time-${event.stage}`).textContent =
            `${(event.elapsed_ms / 1000).toFixed(1)} s`;
    }

    if (event.detail) {
        document.getElementById(`detail-${event.stage}`).textContent =
            event.detail;
    }

}


function markActiveStageStopped() {

    STAGE_ORDER.forEach(stage => {

        const step =
            document.getElementById(`step-${stage}`);

        if (step.classList.contains("active")) {
            step.classList.remove("active");
            step.classList.add("skipped");
            step.removeAttribute("aria-current");
            document.getElementById(`detail-${stage}`).textContent = "stopped";
        }

    });

}


function markActiveStageFailed() {

    STAGE_ORDER.forEach(stage => {

        const step =
            document.getElementById(`step-${stage}`);

        if (step.classList.contains("active")) {
            step.classList.remove("active");
            step.classList.add("failed");
            step.removeAttribute("aria-current");
        }

    });

}


/*
 * Runs the pipeline through /generate/stream and returns the final
 * result. Stage events update the pipeline as the backend reports
 * them; nothing here is simulated.
 */
async function runPipeline(payload, run) {

    const response =
        await fetch("/generate/stream", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
            signal: run.controller.signal
        });

    if (!response.ok) {

        let message = `Server returned ${response.status}`;

        try {
            message = (await response.json()).message || message;
        }
        catch (error) {
            // keep the status message
        }

        throw new Error(message);

    }

    const reader =
        response.body.getReader();

    const decoder =
        new TextDecoder();

    let buffer = "";
    let result = null;

    while (true) {

        const { value, done } =
            await reader.read();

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

            if (!fields.event || !fields.data) {
                continue;
            }

            // A stopped run shows nothing more.
            if (run.stopped) {
                return { stopped: true };
            }

            const data = JSON.parse(fields.data);

            if (fields.event === "started") {
                // the id that stops this generation on the server
                run.jobId = data.job_id;
            }
            else if (fields.event === "stage") {

                if (!generationIsShown()) {
                    continue;
                }

                if (data.status === "token") {
                    appendAnswerToken(data.detail);
                }
                else if (data.status === "revising") {
                    restartAnswerStream(data.detail);
                    updateStage({ ...data, status: "active" });
                }
                else if (data.stage === "answer") {
                    showFinishedAnswer(data.detail);
                }
                else {
                    updateStage(data);
                }

            }
            else if (fields.event === "variant") {
                // A learning level is ready (the first one is shown at once).
                // An earlier question's levels keep arriving after a new
                // question starts: they update that answer only.
                appHook("variantReady", data, run === activeRun);
            }
            else if (fields.event === "level_stage") {
                // Progress of the levels prepared in the background.
                if (run === activeRun) {
                    appHook("levelStage", data);
                }
            }
            else if (fields.event === "result") {
                result = data;
            }
            else if (fields.event === "cancelled") {
                // stopped on the server (this page or the reader's other tab)
                return { stopped: true, interaction: data.interaction };
            }
            else if (fields.event === "error") {
                throw new Error(data.message);
            }

        }

    }

    if (!result) {
        throw new Error("The connection closed before the answer was ready.");
    }

    return result;

}


/*
 * Hooks for the multi-page shell (nexora-app.js). The defaults keep this
 * file working on its own.
 */
function generationIsShown() {
    return typeof NexoraApp === "undefined" || NexoraApp.generationIsShown();
}

function appHook(name, ...args) {
    if (typeof NexoraApp !== "undefined" && typeof NexoraApp[name] === "function") {
        return NexoraApp[name](...args);
    }
    return undefined;
}


/* ================= LIVE ANSWER ================= */

let streamFrame = null;


function setPending(id, text) {
    const element = document.getElementById(id);
    if (element) {
        element.innerHTML = text ? `<span class="pending-note">${escapeHtml(text)}</span>` : "";
    }
}


/*
 * Shows the results area as soon as the answer starts arriving, with
 * every checking section marked as pending until the backend reports
 * its real result.
 */
function beginStreamingView() {

    if (state.streamingShown) {
        return;
    }

    state.streamingShown = true;
    state.streamText = "";

    hideLoading();

    document.getElementById("resultTopic").textContent =
        cleanDisplayTopic(state.lastQuestion);
    document.getElementById("resultLevel").textContent = levelLabel(state.level);
    document.getElementById("resultStyle").textContent = capitalize(state.style);
    document.getElementById("resultInterest").textContent =
        state.interests.length ? state.interests.join(" · ") : "No interests";
    document.getElementById("resultQuestionType").textContent = "Analysing…";

    ["uDomain", "uIntent", "uDifficulty", "uAnswerType"].forEach(id => {
        document.getElementById(id).textContent = "…";
    });
    document.getElementById("uSubdomain").textContent = "";
    document.getElementById("uFlags").innerHTML = "";
    document.getElementById("generatorNote").textContent = "The local model is writing the answer…";

    document.getElementById("claimAnalysisCard").style.display = "none";
    document.getElementById("answerCheckBanner").hidden = true;
    document.getElementById("checksCard").hidden = true;

    NexoraDiagram.pending(state.style === "visual");

    const answer = document.getElementById("answerBody");
    answer.classList.add("streaming");
    answer.setAttribute("aria-busy", "true");
    answer.innerHTML = "";

    // Reliability analysis and claims: honestly pending, no numbers yet.
    document.getElementById("gaugeValue").textContent = "…";
    document.getElementById("gaugeFill").setAttribute("stroke-dasharray", "0 100");
    document.getElementById("gaugeRisk").textContent = "CHECKING";
    document.getElementById("confValue").textContent = "…";
    document.getElementById("confFill").style.width = "0";
    document.getElementById("confCaption").textContent = "";
    document.getElementById("statusBar").innerHTML = "";
    document.getElementById("breakdownTotal").textContent = "";
    document.getElementById("statusLegend").innerHTML =
        `<tr><td><span class="pending-note">Claims are checked once the answer is complete.</span></td></tr>`;
    document.getElementById("factorList").innerHTML = "";
    document.getElementById("warningBox").hidden = true;

    setPending("correctionSummary", "Waiting for claim verification…");
    document.getElementById("correctionList").innerHTML = "";
    document.getElementById("originalAnswerBox").hidden = true;

    setPending("claimsNote", "Extracting and checking claims…");
    document.getElementById("claimList").innerHTML = "";
    document.getElementById("claimCounts").hidden = true;
    document.getElementById("skippedBox").hidden = true;

    setPending("evidenceNote", "Collecting the passages used…");
    document.getElementById("evidenceList").innerHTML = "";

    document.getElementById("reliabilityScore").textContent = "…";
    document.getElementById("riskLevel").textContent = "CHECKING";
    document.getElementById("verificationConfidence").textContent = "—";
    document.getElementById("verificationLabel").textContent = "";

    results.classList.add("show");

    // the answer starts: move to it, unless the reader scrolled away
    if (follow.on) {
        scrollToSection(results);
    }

}


function renderStream() {

    streamFrame = null;

    document.getElementById("answerBody").innerHTML =
        renderMarkdown(state.streamText);

}


function appendAnswerToken(piece) {

    beginStreamingView();

    state.streamText += piece;

    if (streamFrame === null) {
        streamFrame = requestAnimationFrame(renderStream);
    }

}


function restartAnswerStream(detail) {

    beginStreamingView();

    state.streamText = "";
    document.getElementById("generatorNote").textContent =
        `The model is revising its answer (${detail.replace(/^revising: /, "")})…`;

}


function showFinishedAnswer(markdown) {

    beginStreamingView();

    if (streamFrame !== null) {
        cancelAnimationFrame(streamFrame);
        streamFrame = null;
    }

    state.streamText = markdown;

    const answer = document.getElementById("answerBody");
    answer.classList.remove("streaming");
    answer.setAttribute("aria-busy", "false");

    renderAnswer(markdown);

    document.getElementById("generatorNote").textContent =
        "Answer complete. Checking its claims against the evidence…";

}


/* ================= LOADING ================= */

function showLoading(message) {

    loadingText.textContent =
        message;

    loading.classList.add("show");

    results.classList.remove("show");

}


function hideLoading() {

    loading.classList.remove("show");

}


/* ================= ERROR ================= */

function showError(message) {

    errorBox.textContent =
        message;

    errorBox.classList.add("show");

}


function hideError() {

    errorBox.textContent = "";

    errorBox.classList.remove("show");

}


function showFieldError(message) {

    document.getElementById("topicErrorText").textContent =
        message;

    topicError.classList.add("show");

    topicInput.setAttribute("aria-invalid", "true");

}


function hideFieldError() {

    topicError.classList.remove("show");

    topicInput.removeAttribute("aria-invalid");

}


/* ================= INLINE MARKDOWN ================= */

function formatInlineMarkdown(text) {

    if (!text) {
        return "";
    }


    let result =
        String(text);


    result =
        result
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;");


    result =
        result.replace(
            /\*\*(.*?)\*\*/g,
            "<strong>$1</strong>"
        );


    result =
        result.replace(
            /`([^`]+)`/g,
            "<code>$1</code>"
        );


    return result;

}


/* ================= ANSWER RENDERING ================= */

const LANGUAGE_LABELS = {
    java: "Java",
    python: "Python",
    py: "Python",
    javascript: "JavaScript",
    js: "JavaScript",
    typescript: "TypeScript",
    cpp: "C++",
    "c++": "C++",
    c: "C",
    csharp: "C#",
    sql: "SQL",
    bash: "Shell",
    sh: "Shell",
    html: "HTML",
    css: "CSS",
    json: "JSON",
    text: "Diagram",
    plaintext: "Text"
};


function escapeHtml(text) {

    return String(text ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");

}


function humanize(value) {

    return capitalize(
        String(value || "")
            .replace(/_/g, " ")
            .trim()
    );

}


/*
 * Generated Markdown -> sanitized HTML.
 * DOMPurify runs on every answer because the text comes from a
 * language model and must never be trusted as markup.
 */
function renderMarkdown(markdown) {

    const libsLoaded =
        window.marked &&
        window.DOMPurify;

    if (!libsLoaded) {

        return `<pre>${escapeHtml(markdown)}</pre>`;

    }

    const html =
        window.marked.parse(
            String(markdown || ""),
            { gfm: true }
        );

    return window.DOMPurify.sanitize(html);

}


function wrapCodeBlock(code) {

    const pre =
        code.parentElement;

    const match =
        /language-([\w+#-]+)/.exec(code.className);

    const language =
        match ? match[1].toLowerCase() : "";

    if (
        window.hljs &&
        (!language || window.hljs.getLanguage(language))
    ) {

        window.hljs.highlightElement(code);

    }

    const frame =
        document.createElement("div");

    frame.className = "code-frame";

    const toolbar =
        document.createElement("div");

    toolbar.className = "code-toolbar";

    const label =
        document.createElement("span");

    label.textContent =
        LANGUAGE_LABELS[language] ||
        (language ? language : "Code");

    const copyButton =
        document.createElement("button");

    copyButton.type = "button";
    copyButton.className = "copy-btn";
    copyButton.textContent = "Copy";

    copyButton.addEventListener("click", async () => {

        try {

            await navigator.clipboard.writeText(code.textContent);
            copyButton.textContent = "Copied";

        }

        catch (error) {

            copyButton.textContent = "Copy failed";

        }

        setTimeout(() => {
            copyButton.textContent = "Copy";
        }, 1600);

    });

    toolbar.append(label, copyButton);

    pre.replaceWith(frame);

    frame.append(toolbar, pre);

}


function enhanceAnswer(container) {

    container
        .querySelectorAll("table")
        .forEach(table => {

            const wrap =
                document.createElement("div");

            wrap.className = "table-wrap";

            table.replaceWith(wrap);

            wrap.appendChild(table);

        });

    container
        .querySelectorAll("pre > code")
        .forEach(wrapCodeBlock);

}


function renderAnswer(markdown, publication) {

    const answerBody =
        document.getElementById("answerBody");

    answerBody.innerHTML =
        renderMarkdown(markdown) + publicationNote(publication);

    enhanceAnswer(answerBody);

}


// What NEXORA did not publish of its own answer (backend/publication.py):
// statements the evidence contradicted that could not be corrected are
// held back from the text and listed here with their evidence, never
// shown inside the answer as if they were part of the lesson.
function publicationNote(publication) {

    if (!publication || !publication.held_back || !publication.held_back.length) {
        return "";
    }
    const items = publication.held_back.map(item => `
        <li>
            <p class="pub-sentence">${escapeHtml(item.sentence)}</p>
            <p class="pub-reason">${escapeHtml(item.reason || "")}</p>
            ${item.evidence ? `<blockquote class="pub-evidence">${escapeHtml(item.evidence.text)}
                ${item.evidence.source ? `<cite>${escapeHtml(item.evidence.source)}</cite>` : ""}</blockquote>` : ""}
        </li>`).join("");
    return `
        <aside class="pub-note" role="note">
            <p class="pub-title">${escapeHtml(publication.explanation)}</p>
            <details><summary>Show the ${publication.held_back.length} held-back statement${publication.held_back.length === 1 ? "" : "s"}</summary>
                <ul class="pub-list">${items}</ul></details>
        </aside>`;

}


/* ================= UNDERSTANDING ================= */

const FLAG_LABELS = {
    requires_code: "Code",
    requires_calculation: "Calculation",
    requires_comparison: "Comparison",
    requires_steps: "Step-by-step"
};


function setUnderstandingValue(id, value, source) {

    const element =
        document.getElementById(id);

    element.textContent =
        value || "—";

    // Say where each value came from: model classifications are
    // estimates, rule-based ones are deterministic.
    element.title =
        source === "model"
            ? "Classified by the local language model"
            : source === "rules"
                ? "Detected by deterministic rules"
                : "Could not be assessed";

}


function renderUnderstanding(understanding, generator, cached) {

    const u =
        understanding || {};

    const sources =
        u.sources || {};

    setUnderstandingValue(
        "uDomain",
        u.domain,
        sources.domain
    );

    document.getElementById(
        "uSubdomain"
    ).textContent =
        u.subdomain || "";

    setUnderstandingValue(
        "uIntent",
        humanize(u.intent),
        sources.intent
    );

    setUnderstandingValue(
        "uDifficulty",
        humanize(u.difficulty),
        sources.difficulty
    );

    setUnderstandingValue(
        "uAnswerType",
        humanize(u.answer_type),
        "rules"
    );

    const flags =
        Object.entries(FLAG_LABELS)
            .filter(([key]) => u[key])
            .map(([, label]) =>
                `<span class="flag">${escapeHtml(label)}</span>`
            );

    document.getElementById(
        "uFlags"
    ).innerHTML =
        flags.join("");

    const note =
        document.getElementById("generatorNote");

    const g =
        generator || {};

    note.classList.toggle(
        "fallback",
        g.backend === "rules"
    );

    if (g.backend === "rules") {

        note.textContent =
            "Answered by the rule-based fallback generator. " +
            (g.fallback_reason || "");

    }

    else if (g.model) {

        const seconds =
            ((g.latency_ms || 0) / 1000).toFixed(1);

        note.textContent =
            `Generated locally by ${g.model} in ${seconds} s` +
            (g.truncated ? " · answer reached the length limit" : "") +
            (cached ? " · served from cache" : "") +
            ".";

    }

    else {

        note.textContent = "";

    }

}


/* ================= SELF-CORRECTION ================= */

const CORRECTION_ACTIONS = {
    rewritten: "Rewritten",
    removed: "Removed",
    kept: "Kept, still flagged"
};


function scoreText(value) {
    return typeof value === "number" ? `${value}%` : "—";
}


function correctionItemHtml(edit) {

    const action =
        edit.action || "kept";

    const checks =
        (edit.recheck || [])
            .map(check => {
                const info = STATUS_INFO[check.status] || STATUS_INFO.NOT_VERIFIED;
                return `<span class="claim-status status-${info.css}">
                            <span aria-hidden="true">${info.icon}</span> ${info.label}
                        </span>`;
            })
            .join("");

    const revised =
        action === "rewritten"
            ? `<ins class="correction-revised">${escapeHtml(edit.revised)}</ins>`
            : "";

    return `
        <li class="correction-item">
            <div class="correction-head">
                <span class="correction-action ${action}">${CORRECTION_ACTIONS[action] || action}</span>
                ${checks ? `<span class="correction-reason">re-checked:</span> ${checks}` : ""}
            </div>
            ${action === "kept"
                ? `<span class="correction-kept">${escapeHtml(edit.original)}</span>`
                : `<del class="correction-original">${escapeHtml(edit.original)}</del>`}
            ${revised}
            <div class="correction-note">
                ${(edit.reasons || []).map(escapeHtml).join(" ")}
                ${edit.note ? `<br>${escapeHtml(edit.note)}` : ""}
            </div>
        </li>
    `;

}


function renderCorrection(correction) {

    const log =
        correction || {};

    const summary =
        document.getElementById("correctionSummary");

    const list =
        document.getElementById("correctionList");

    const originalBox =
        document.getElementById("originalAnswerBox");

    const edits =
        log.edits || [];

    list.innerHTML =
        edits.map(correctionItemHtml).join("");

    if (!log.attempted) {

        summary.textContent =
            log.note || "No corrections were attempted.";

    }

    else {

        const count = action =>
            edits.filter(e => e.action === action).length;

        const before =
            log.before || {};

        const after =
            log.after || before;

        summary.innerHTML =
            `Nexora re-examined ${edits.length} flagged sentence${edits.length === 1 ? "" : "s"}: ` +
            `${count("rewritten")} rewritten, ${count("removed")} removed, ${count("kept")} kept. ` +
            (log.applied
                ? `Reliability <span class="score-change">${scoreText(before.reliability_score)} → ${scoreText(after.reliability_score)}</span>, ` +
                  `verification confidence <span class="score-change">${scoreText(before.verification_confidence)} → ${scoreText(after.verification_confidence)}</span>.`
                : "The answer was left unchanged.");

    }

    if (log.applied && log.original_content) {

        originalBox.hidden = false;

        const original =
            document.getElementById("originalAnswer");

        original.innerHTML =
            renderMarkdown(log.original_content);

        enhanceAnswer(original);

    }

    else {

        originalBox.hidden = true;

    }

}


/* ================= CLAIMS ================= */

const STATUS_INFO = {
    SUPPORTED: { label: "Supported", icon: "✓", css: "supported" },
    LIKELY_SUPPORTED: { label: "Likely supported", icon: "✓", css: "likely" },
    UNCERTAIN: { label: "Uncertain", icon: "?", css: "uncertain" },
    CONTRADICTED: { label: "Contradicted", icon: "✕", css: "contradicted" },
    NOT_VERIFIED: { label: "Not verified", icon: "–", css: "unverified" }
};

const STATUS_ORDER = [
    "SUPPORTED",
    "LIKELY_SUPPORTED",
    "UNCERTAIN",
    "CONTRADICTED",
    "NOT_VERIFIED"
];


function claimEvidenceHtml(claim) {

    const ev =
        claim.evidence;

    if (!ev) {
        return "";
    }

    const source =
        ev.url
            ? `<a href="${escapeHtml(ev.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(ev.source_label)}</a>`
            : escapeHtml(ev.source_label || "");

    return `
        <details class="claim-evidence">
            <summary>Evidence</summary>
            <blockquote>${escapeHtml(ev.text)}</blockquote>
            <div class="claim-evidence-meta">
                ${escapeHtml(ev.heading || "")} · ${source}
            </div>
        </details>
    `;

}


const BLOCK_LABELS = {
    paragraph: "Text",
    list_item: "List item",
    table_row: "Table",
    code: "Run",
    calculation: "Recomputed"
};

// Exact checks (code runs, recomputed maths) pass or fail; they are not
// "supported by evidence".
const EXACT_STATUS_INFO = {
    SUPPORTED: { label: "Passed exact check", icon: "✓", css: "supported" },
    CONTRADICTED: { label: "Failed exact check", icon: "✕", css: "contradicted" },
    NOT_VERIFIED: { label: "Not checked", icon: "–", css: "unverified" }
};


function claimItemHtml(claim) {

    const signals =
        claim.signals || {};

    const tags = [];

    (signals.absolute_terms || []).forEach(term => {
        tags.push(
            `<span class="claim-tag absolute" title="Absolute wording raises the bar for verification">absolute: ${escapeHtml(term)}</span>`
        );
    });

    if ((signals.numbers || []).length) {
        tags.push(
            `<span class="claim-tag" title="Contains numbers that need checking">numeric</span>`
        );
    }

    if ((signals.hedges || []).length) {
        tags.push(
            `<span class="claim-tag" title="Qualified wording">hedged: ${escapeHtml(signals.hedges.join(", "))}</span>`
        );
    }

    const origin =
        [
            claim.section,
            BLOCK_LABELS[claim.block]
        ].filter(Boolean).join(" · ");

    const exact =
        claim.method === "deterministic";

    const info =
        (exact ? EXACT_STATUS_INFO[claim.status] : null) ||
        STATUS_INFO[claim.status] || STATUS_INFO.NOT_VERIFIED;

    if (exact) {
        tags.push(
            `<span class="claim-tag exact" title="Checked by running or recomputing, not by comparing with text">exact check</span>`
        );
    }

    const confidence =
        typeof claim.confidence === "number" && !exact
            ? `<span class="claim-confidence">${Math.round(claim.confidence * 100)}% confidence</span>`
            : "";

    return `
        <li class="claim-item status-${info.css}">
            <span class="claim-id">${escapeHtml(claim.id.toUpperCase())}</span>
            <span class="claim-text">${escapeHtml(claim.text)}</span>
            <span class="claim-tags">
                <span class="claim-status status-${info.css}">
                    <span aria-hidden="true">${info.icon}</span> ${info.label}
                </span>
                ${confidence}
                ${tags.join("")}
                <span class="claim-origin">${escapeHtml(origin)}</span>
            </span>
            ${claim.reason ? `<span class="claim-reason">${escapeHtml(claim.reason)}</span>` : ""}
            ${claimEvidenceHtml(claim)}
        </li>
    `;

}


function renderStatusCounts(claims, verification) {

    const box =
        document.getElementById("claimCounts");

    const checked =
        verification && verification.available;

    if (!claims.length || !checked) {
        box.innerHTML = "";
        box.hidden = true;
        return;
    }

    const counts = {};

    claims.forEach(claim => {
        counts[claim.status] = (counts[claim.status] || 0) + 1;
    });

    box.hidden = false;
    box.innerHTML =
        STATUS_ORDER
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


function renderClaims(claimData, verification) {

    const data =
        claimData || {};

    const claims =
        data.claims || [];

    const skipped =
        data.skipped || [];

    const exactCount =
        claims.filter(claim => claim.method === "deterministic").length;

    document.getElementById(
        "claimList"
    ).innerHTML =
        claims.map(claimItemHtml).join("");

    const method =
        data.method === "rules+model"
            ? "sentence rules refined by the local model (checked against the original sentences)"
            : "sentence rules";

    document.getElementById(
        "claimsNote"
    ).textContent =
        claims.length
            ? `${claims.length} factual claim${claims.length === 1 ? "" : "s"} ` +
              `found in ${data.sentences_considered} sentences using ${method}. ` +
              (verification && verification.available
                  ? `Each was checked against the local knowledge base with a ` +
                    `natural-language-inference model (${verification.model}).`
                  : `They have not been checked: ${verification?.error || "verification is unavailable"}`) +
              (data.truncated ? " Only the first claims are shown." : "") +
              (exactCount
                  ? ` ${exactCount} ${exactCount === 1 ? "is an exact check" : "are exact checks"}: ` +
                    `code that was run or maths that was recomputed, not compared with text.`
                  : "")
            : "No factual claims were found in this answer.";

    renderStatusCounts(
        claims,
        verification
    );

    const box =
        document.getElementById("skippedBox");

    box.hidden =
        skipped.length === 0;

    document.getElementById(
        "skippedSummary"
    ).textContent =
        `${skipped.length} sentence${skipped.length === 1 ? "" : "s"} not treated as claims`;

    document.getElementById(
        "skippedList"
    ).innerHTML =
        skipped
            .map(item => `
                <li>
                    <span class="skipped-reason">${escapeHtml(item.reason)}:</span>
                    ${escapeHtml(item.text)}
                </li>
            `)
            .join("");

}


/* ================= CODE & MATHS CHECKS ================= */

const CODE_STATUS = {
    ran: { label: "Ran", css: "supported", icon: "✓" },
    compiled: { label: "Compiles", css: "supported", icon: "✓" },
    syntax_ok: { label: "Valid syntax", css: "supported", icon: "✓" },
    failed: { label: "Failed", css: "contradicted", icon: "✕" },
    not_run: { label: "Not run", css: "unverified", icon: "–" }
};

const LANGUAGE_NAMES = {
    python: "Python",
    java: "Java",
    javascript: "JavaScript"
};

const FINAL_STATUS = {
    correct: { label: "Correct", css: "supported", icon: "✓" },
    wrong: { label: "Wrong", css: "contradicted", icon: "✕" },
    missing: { label: "Not found in answer", css: "unverified", icon: "–" }
};


function checkLevelsHtml(block) {

    // The three levels are shown separately: valid, compiled, ran.
    const level = (name, part) => {
        if (!part || part.ok === undefined) {
            return "";
        }
        const css =
            part.ok === true ? "pass" : part.ok === false ? "fail" : "skip";
        const mark =
            part.ok === true ? "✓" : part.ok === false ? "✕" : "–";
        return `<li class="check-level ${css}"><span aria-hidden="true">${mark}</span> ${name}</li>`;
    };

    const ran =
        block.executed
            ? level("Ran", block.executed)
            : `<li class="check-level skip"><span aria-hidden="true">–</span> Not run</li>`;

    return `
        <ul class="check-levels">
            ${level("Valid syntax", block.syntax)}
            ${level("Compiled", block.compiled)}
            ${ran}
        </ul>
    `;

}


function codeCheckHtml(block) {

    const info =
        CODE_STATUS[block.status] || CODE_STATUS.not_run;

    const executed =
        block.executed || {};

    const shown =
        [executed.output, executed.error].filter(Boolean).join("\n");

    const output =
        shown
            ? `<pre class="check-output">${escapeHtml(shown)}</pre>`
            : "";

    return `
        <li class="check-item status-${info.css}">
            <div class="check-head">
                <span class="claim-status status-${info.css}">
                    <span aria-hidden="true">${info.icon}</span> ${info.label}
                </span>
                <strong>${escapeHtml(LANGUAGE_NAMES[block.language] || block.language)} code</strong>
                <span class="check-meta">${block.lines} line${block.lines === 1 ? "" : "s"}</span>
            </div>
            ${checkLevelsHtml(block)}
            <p class="check-summary">${escapeHtml(block.summary)}</p>
            ${output}
        </li>
    `;

}


function mathCheckHtml(math) {

    const final =
        math.final;

    const info =
        final ? FINAL_STATUS[final.status] : FINAL_STATUS.missing;

    const steps =
        (math.wrong_steps || []).map(step => `
            <li class="check-level fail">
                <span aria-hidden="true">✕</span>
                ${escapeHtml(step.text)} <span class="check-meta">(correct: ${escapeHtml(step.correct_value)})</span>
            </li>`)
        .concat((math.correct_steps || []).map(step => `
            <li class="check-level pass">
                <span aria-hidden="true">✓</span> ${escapeHtml(step.text)}
            </li>`))
        .join("");

    return `
        <li class="check-item status-${info.css}">
            <div class="check-head">
                <span class="claim-status status-${info.css}">
                    <span aria-hidden="true">${info.icon}</span> ${math.problem ? info.label : "Steps only"}
                </span>
                <strong>${math.problem ? escapeHtml(math.problem.text) : "Calculations in the answer"}</strong>
                ${math.problem ? `<span class="check-meta">${escapeHtml(math.problem.kind)}</span>` : ""}
            </div>
            ${final ? `
                <dl class="check-result">
                    <dt>Answer says</dt><dd>${escapeHtml(final.stated || "—")}</dd>
                    <dt>SymPy gives</dt><dd>${escapeHtml(final.expected)}</dd>
                </dl>` : ""}
            ${steps ? `<ul class="check-levels steps">${steps}</ul>` : ""}
            <p class="check-summary">${escapeHtml(math.summary)}</p>
        </li>
    `;

}


function renderChecks(checks) {

    const card =
        document.getElementById("checksCard");

    const banner =
        document.getElementById("answerCheckBanner");

    const data =
        checks || {};

    const code =
        data.code || [];

    const math =
        data.math;

    card.hidden =
        !code.length && !math;

    document.getElementById(
        "checksList"
    ).innerHTML =
        code.map(codeCheckHtml).join("") +
        (math ? mathCheckHtml(math) : "");

    // A wrong result is said next to the answer itself, not only in
    // the analysis further down.
    const problems = [];

    if (math && math.final && math.final.status === "wrong") {
        problems.push(
            `The final result in this answer (${escapeHtml(math.final.stated)}) is wrong. ` +
            `Solving it independently with SymPy gives <strong>${escapeHtml(math.final.expected)}</strong>.`
        );
    }
    else if (math && (math.wrong_steps || []).length) {
        problems.push(
            `${math.wrong_steps.length} calculation step${math.wrong_steps.length === 1 ? " is" : "s are"} wrong ` +
            `(recomputed exactly). See Code &amp; Maths Checks.`
        );
    }

    code.filter(block => block.status === "failed").forEach(block => {
        problems.push(
            `The ${escapeHtml(LANGUAGE_NAMES[block.language] || block.language)} code fails: ` +
            `${escapeHtml(block.summary)}`
        );
    });

    banner.hidden =
        problems.length === 0;

    banner.innerHTML =
        problems.map(p => `<p><span aria-hidden="true">✕</span> ${p}</p>`).join("");

}


/* ================= EVIDENCE ================= */

const EVIDENCE_PREVIEW_WORDS = 45;


function evidenceItemHtml(item) {

    const words =
        String(item.text || "").split(/\s+/);

    const preview =
        words.slice(0, EVIDENCE_PREVIEW_WORDS).join(" ");

    const body =
        words.length > EVIDENCE_PREVIEW_WORDS
            ? `<details>
                   <summary>
                       <span class="evidence-preview">${escapeHtml(preview)}… </span>
                       <span class="evidence-more">Show full passage</span>
                   </summary>
                   ${escapeHtml(item.text)}
               </details>`
            : escapeHtml(item.text);

    const match =
        Math.round((item.term_coverage || 0) * 100);

    const source =
        item.url
            ? `<a href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.source_label)}</a>`
            : escapeHtml(item.source_label);

    const license =
        item.license
            ? ` · ${escapeHtml(item.license)}`
            : "";

    const terms =
        (item.matched_terms || []).join(", ");

    return `
        <li class="evidence-item">
            <div class="evidence-head">
                <span class="evidence-heading">${escapeHtml(item.heading || item.title)}</span>
                <span
                    class="evidence-match"
                    title="IDF-weighted share of the question's keywords found in this passage"
                >${match}% keyword match</span>
            </div>
            <div class="evidence-text">${body}</div>
            <div class="evidence-meta">
                ${source}${license}
                · matched: <span class="evidence-terms">${escapeHtml(terms)}</span>
            </div>
        </li>
    `;

}


function renderEvidence(evidence, generator, evidenceError) {

    const list =
        document.getElementById("evidenceList");

    const note =
        document.getElementById("evidenceNote");

    const items =
        Array.isArray(evidence) ? evidence : [];

    list.innerHTML =
        items.map(evidenceItemHtml).join("");

    note.classList.toggle(
        "empty",
        items.length === 0
    );

    if (evidenceError) {

        note.textContent =
            evidenceError;

    }

    else if (items.length === 0) {

        note.textContent =
            "No passage in the local knowledge base matched this question, " +
            "so this answer has no local evidence behind it.";

    }

    else {

        const usedByModel =
            generator && generator.evidence_in_prompt > 0;

        note.textContent =
            `Found by keyword search (BM25) in the local knowledge base` +
            (usedByModel ? " and given to the model as reference material" : "") +
            ". Each claim was also checked against evidence of its own; see Claim Verification.";

    }

}


async function uploadKnowledge() {

    const input =
        document.getElementById("knowledgeFile");

    const button =
        document.getElementById("uploadBtn");

    const status =
        document.getElementById("uploadStatus");

    status.classList.remove("error");

    if (!input.files || input.files.length === 0) {

        status.textContent = "Choose a .md or .txt file first.";
        status.classList.add("error");
        return;

    }

    const form =
        new FormData();

    form.append("file", input.files[0]);

    button.disabled = true;
    status.textContent = "Indexing…";

    try {

        const response =
            await fetch("/knowledge/upload", {
                method: "POST",
                body: form
            });

        const data =
            await response.json();

        if (!response.ok) {
            throw new Error(data.message || `Server returned ${response.status}`);
        }

        status.textContent =
            `Added ${data.filename}. The knowledge base now has ` +
            `${data.documents} documents (${data.chunks} passages). ` +
            "Ask again to use it.";

        input.value = "";

    }

    catch (error) {

        status.textContent = `Upload failed: ${error.message}`;
        status.classList.add("error");

    }

    finally {

        button.disabled = false;

    }

}


/* ================= INPUT CLAIM ANALYSIS ================= */

function renderInputEvidenceCheck(check) {

    const box =
        document.getElementById("inputEvidenceCheck");

    if (!check) {
        box.hidden = true;
        box.innerHTML = "";
        return;
    }

    const info =
        STATUS_INFO[check.status] || STATUS_INFO.NOT_VERIFIED;

    const confidence =
        typeof check.confidence === "number"
            ? ` · ${Math.round(check.confidence * 100)}% confidence`
            : "";

    const quote =
        check.evidence
            ? `<blockquote>${escapeHtml(check.evidence.text)}
                 <div class="claim-evidence-meta">${escapeHtml(check.evidence.heading || "")} · ${escapeHtml(check.evidence.source_label || "")}</div>
               </blockquote>`
            : "";

    box.hidden = false;
    box.className = `input-evidence status-${info.css}`;
    box.innerHTML = `
        <div class="input-evidence-head">
            Your statement, checked against evidence:
            <span class="claim-status status-${info.css}">
                <span aria-hidden="true">${info.icon}</span> ${info.label}
            </span>
            <span class="claim-confidence">${confidence.replace(" · ", "")}</span>
        </div>
        ${check.text ? `<p class="input-evidence-statement">“${escapeHtml(check.text)}”</p>` : ""}
        <div>${escapeHtml(check.reason || "")}</div>
        ${quote}
    `;

}



function renderInputClaimAnalysis(data) {

    const analysis =
        data.input_claim_analysis ||
        {};


    const detected =
        Boolean(
            analysis.claim_detected
        );


    const risk =
        String(
            analysis.risk || "LOW"
        ).toUpperCase();


    let score =
        Number(
            analysis.score
        );


    if (
        Number.isNaN(score)
    ) {

        score = detected
            ? 0.6
            : 1;

    }


    /*
     * Backend score is currently
     * represented between 0 and 1.
     *
     * Convert it to percentage.
     */

    if (score <= 1) {

        score =
            score * 100;

    }


    score =
        Math.max(
            0,
            Math.min(
                100,
                Math.round(score)
            )
        );


    const claimsChecked =
        analysis.claims_checked ?? 0;


    const issues =
        Array.isArray(
            analysis.issues
        )
            ? analysis.issues
            : [];


    const card =
        document.getElementById(
            "claimAnalysisCard"
        );


    const icon =
        document.getElementById(
            "claimIcon"
        );


    const badge =
        document.getElementById(
            "claimBadge"
        );


    const description =
        document.getElementById(
            "claimDescription"
        );


    const scoreElement =
        document.getElementById(
            "claimScore"
        );


    const progress =
        document.getElementById(
            "claimProgressBar"
        );


    const checked =
        document.getElementById(
            "claimChecked"
        );


    const issuesBox =
        document.getElementById(
            "claimIssues"
        );


    /*
     * Reset classes.
     */

    card.classList.remove(
        "claim-low",
        "claim-medium",
        "claim-high"
    );


    /*
     * LOW
     */

    if (risk === "LOW") {

        card.classList.add(
            "claim-low"
        );

        icon.innerHTML = iconSvg("check");

        badge.textContent =
            "LOW RISK";

        description.textContent =
            detected
                ? "No significant claim risk was detected in your input."
                : "Your input looks like a normal learning question with no strong or absolute claim.";

    }


    /*
     * MEDIUM
     */

    else if (risk === "MEDIUM") {

        card.classList.add(
            "claim-medium"
        );

        icon.innerHTML = iconSvg("alert");

        badge.textContent =
            "MEDIUM RISK";

        description.textContent =
            "NEXORA detected wording that may make the input claim unusually strong or absolute.";

    }


    /*
     * HIGH
     */

    else {

        card.classList.add(
            "claim-high"
        );

        icon.innerHTML = iconSvg("alert");

        badge.textContent =
            `${risk} RISK`;

        description.textContent =
            "NEXORA detected strong or potentially problematic claims in the input.";

    }


    scoreElement.textContent =
        `${score}%`;


    progress.style.width =
        `${score}%`;


    checked.textContent =
        `${claimsChecked} ${
            claimsChecked === 1
                ? "claim"
                : "claims"
        } checked`;


    /*
     * Render issues.
     */

    if (issues.length > 0) {

        issuesBox.innerHTML =
            issues
                .map(issue => {

                    const safeIssue =
                        formatInlineMarkdown(
                            typeof issue === "string"
                                ? issue
                                : JSON.stringify(issue)
                        );

                    return `
                        <div class="claim-issue">
                            ${safeIssue}
                        </div>
                    `;

                })
                .join("");

    }

    else {

        issuesBox.innerHTML = `
            <div class="claim-clean">
                ${iconSvg("check")}
                <span>No strong-certainty or absolute-performance
                warning signals were found in your input.</span>
            </div>
        `;

    }

}


/* ================= RELIABILITY PANEL ================= */

const RISK_GAUGE_COLOR = {
    LOW: "#238653",
    MEDIUM: "#D99128",
    HIGH: "#D94A55",
    INSUFFICIENT_EVIDENCE: "#A3ABA5",
    UNVERIFIED: "#A3ABA5"
};

const RISK_LABEL = {
    LOW: "LOW RISK",
    MEDIUM: "MEDIUM RISK",
    HIGH: "HIGH RISK",
    INSUFFICIENT_EVIDENCE: "INSUFFICIENT EVIDENCE",
    UNVERIFIED: "NOT VERIFIED"
};


function setRiskBadge(element, risk) {

    element.textContent = RISK_LABEL[risk] || risk;
    element.classList.remove("risk-medium", "risk-high");

    if (["MEDIUM", "UNVERIFIED", "INSUFFICIENT_EVIDENCE"].includes(risk)) {
        element.classList.add("risk-medium");
    }
    else if (risk === "HIGH") {
        element.classList.add("risk-high");
    }

}


function renderGauge(reliability) {

    const score =
        reliability.reliability_score;

    const risk =
        reliability.risk_level || "UNVERIFIED";

    const fill =
        document.getElementById("gaugeFill");

    const value =
        typeof score === "number" ? Math.max(0, Math.min(100, score)) : 0;

    fill.setAttribute("stroke-dasharray", `${value} 100`);
    fill.style.setProperty("--gauge-color", RISK_GAUGE_COLOR[risk] || "#238B50");
    fill.style.visibility = value > 0 ? "visible" : "hidden";

    document.getElementById("gaugeValue").textContent =
        typeof score === "number" ? `${score}%` : "—";

    setRiskBadge(document.getElementById("gaugeRisk"), risk);

}


function renderConfidenceMeter(reliability) {

    const value =
        reliability.verification_confidence;

    const checked =
        typeof value === "number";

    document.getElementById("confValue").textContent =
        checked ? `${value}%` : "—";

    document.getElementById("confFill").style.width =
        checked ? `${value}%` : "0";

    const meter =
        document.getElementById("confMeter");

    if (checked) {
        meter.setAttribute("aria-valuenow", value);
    }
    else {
        meter.removeAttribute("aria-valuenow");
    }

    document.getElementById("confCaption").textContent =
        reliability.verification_label
            ? `${reliability.verification_label}: how much of the answer the evidence could decide`
            : "";

}


function showTooltip(text, target) {

    const tooltip =
        document.getElementById("chartTooltip");

    tooltip.textContent = text;
    tooltip.hidden = false;

    const box = target.getBoundingClientRect();
    const tip = tooltip.getBoundingClientRect();

    const left =
        Math.min(
            Math.max(8, box.left + box.width / 2 - tip.width / 2),
            window.innerWidth - tip.width - 8
        );

    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${Math.max(8, box.top - tip.height - 8)}px`;

}


function hideTooltip() {
    document.getElementById("chartTooltip").hidden = true;
}


function renderStatusBreakdown(claims) {

    const bar =
        document.getElementById("statusBar");

    const legend =
        document.getElementById("statusLegend");

    const total =
        claims.length;

    const counts = {};

    claims.forEach(claim => {
        const status = claim.status || "NOT_VERIFIED";
        counts[status] = (counts[status] || 0) + 1;
    });

    document.getElementById("breakdownTotal").textContent =
        `${total} claim${total === 1 ? "" : "s"}`;

    bar.innerHTML = "";
    legend.innerHTML = "";

    if (!total) {
        legend.innerHTML = `<tr><td>No factual claims to check.</td></tr>`;
        return;
    }

    STATUS_ORDER
        .filter(status => counts[status])
        .forEach(status => {

            const info = STATUS_INFO[status];
            const count = counts[status];
            const share = Math.round((count / total) * 100);
            const description =
                `${info.label}: ${count} claim${count === 1 ? "" : "s"} (${share}%)`;

            const segment = document.createElement("span");
            segment.className = `status-segment status-${info.css}`;
            segment.style.flex = `${count} 1 0`;
            segment.tabIndex = 0;
            segment.setAttribute("role", "img");
            segment.setAttribute("aria-label", description);

            segment.addEventListener("mouseenter", () => showTooltip(description, segment));
            segment.addEventListener("focus", () => showTooltip(description, segment));
            segment.addEventListener("mouseleave", hideTooltip);
            segment.addEventListener("blur", hideTooltip);

            bar.appendChild(segment);

            const row = document.createElement("tr");
            row.className = `status-${info.css}`;
            row.innerHTML = `
                <td>
                    <span class="legend-swatch" aria-hidden="true"></span>
                    <span class="legend-icon" aria-hidden="true">${info.icon}</span>
                    ${info.label}
                </td>
                <td class="legend-count">${count}</td>
                <td class="legend-share">${share}%</td>
            `;
            legend.appendChild(row);

        });

}


function renderWarnings(warnings) {

    const box =
        document.getElementById("warningBox");

    const items =
        warnings || [];

    box.hidden = items.length === 0;

    document.getElementById("warningList").innerHTML =
        items.map(w => `<li>${escapeHtml(w)}</li>`).join("");

}


function renderDashboard(data) {

    const reliability =
        data.reliability || {};

    renderGauge(reliability);
    renderConfidenceMeter(reliability);
    renderStatusBreakdown(data.claims?.claims || []);
    renderFactors(reliability.factors || []);
    renderWarnings(reliability.warnings);

    // PS2 validation report (verdict, decision, flagged statements)
    if (typeof NexoraPath !== "undefined") {
        NexoraPath.renderValidation(reliability.validation);
    }

}


function renderConfidence(reliability) {

    const value =
        reliability.verification_confidence;

    document.getElementById(
        "verificationConfidence"
    ).textContent =
        typeof value === "number"
            ? `${value}%`
            : "—";

    document.getElementById(
        "verificationLabel"
    ).textContent =
        reliability.verification_label || "";

}


function renderFactors(factors) {

    document.getElementById(
        "factorList"
    ).innerHTML =
        factors
            .map(factor => {

                const checked =
                    typeof factor.value === "number";

                const percent =
                    checked
                        ? Math.round(factor.value * 100)
                        : null;

                return `
                    <li>
                        <div class="factor-head">
                            <span>${escapeHtml(factor.label)}</span>
                            <span class="factor-value ${checked ? "" : "unchecked"}">
                                ${checked ? `${percent}%` : "not checked"}
                            </span>
                        </div>
                        ${checked
                            ? `<div class="factor-bar" aria-hidden="true"><span style="width:${percent}%"></span></div>`
                            : ""}
                        <div class="factor-detail">${escapeHtml(factor.detail || "")}</div>
                    </li>
                `;

            })
            .join("");

}


/* ================= RENDER RESULTS ================= */

function renderResults(data) {

    console.log(
        "NEXORA response:",
        data
    );


    /*
     * =========================
     * CONTENT
     * =========================
     */

    const contentData =
        data.content &&
        typeof data.content === "object"
            ? data.content
            : {};


    const rawContent =
        contentData.content ||
        data.generated_content ||
        data.result ||
        (
            typeof data.content === "string"
                ? data.content
                : ""
        );


    /*
     * =========================
     * METADATA
     * =========================
     */

    const level =
        contentData.level ||
        data.preferences?.level ||
        state.level ||
        "beginner";


    const style =
        contentData.style ||
        data.preferences?.style ||
        state.style ||
        "story-based";


    const interests =
        contentData.interests ||
        data.preferences?.interests ||
        state.interests ||
        [];


    const topic =
        data.topic ||
        contentData.topic ||
        topicInput.value ||
        "Personalized Learning";


    const questionType =
        data.understanding?.intent ||
        contentData.question_type ||
        "general";


    /*
     * =========================
     * HEADER
     * =========================
     */

    document.getElementById(
        "resultTopic"
    ).textContent =
        cleanDisplayTopic(topic);


    document.getElementById(
        "resultLevel"
    ).textContent =
        levelLabel(level);


    document.getElementById(
        "resultStyle"
    ).textContent =
        capitalize(style);


    document.getElementById(
        "resultInterest"
    ).textContent =
        interests.length
            ? interests.join(" · ")
            : "General";


    document.getElementById(
        "resultQuestionType"
    ).textContent =
        humanize(
            questionType
        );


    /*
     * =========================
     * INPUT CLAIM ANALYSIS
     * =========================
     */

    renderInputClaimAnalysis(
        data
    );

    renderInputEvidenceCheck(
        data.input_claim_analysis?.evidence_check
    );

    // Only shown when there is something to say about the input.
    const inputAnalysis =
        data.input_claim_analysis || {};

    document.getElementById("claimAnalysisCard").style.display =
        (String(inputAnalysis.risk || "LOW").toUpperCase() === "LOW" &&
         !inputAnalysis.evidence_check)
            ? "none"
            : "";


    /*
     * =========================
     * UNDERSTANDING + ANSWER
     * =========================
     */

    renderUnderstanding(
        data.understanding,
        data.generator,
        contentData.cached
    );

    renderAnswer(
        rawContent,
        data.publication
    );

    // Visual style: this level's diagram (hidden for other styles).
    NexoraDiagram.show(data);


    renderCorrection(
        data.correction
    );

    renderChecks(
        data.checks
    );

    renderClaims(
        data.claims,
        data.verification
    );

    renderEvidence(
        data.evidence,
        data.generator,
        data.evidence_error
    );


    /*
     * =========================
     * GENERATED CONTENT
     * RELIABILITY
     * =========================
     */

    const reliability =
        data.reliability ||
        {};


    /*
     * The backend reports reliability_score as an integer 0-100,
     * or null when the content could not be verified at all.
     * Never substitute a default score: a missing score must be
     * shown as missing, not as 100%.
     */

    const rawScore =
        data.reliability_score ??
        reliability.reliability_score ??
        null;

    const isVerified =
        typeof rawScore === "number";

    const reliabilityScore =
        isVerified
            ? Math.round(rawScore)
            : null;


    const risk =
        data.risk_level ||
        reliability.risk_level ||
        "UNVERIFIED";


    const claimsTotal =
        reliability.claims_total ??
        data.claims?.claims?.length ??
        0;


    const claimsChecked =
        reliability.claims_checked ?? 0;


    const scoreBox =
        document.getElementById("reliabilityScore");

    scoreBox.textContent =
        isVerified
            ? reliabilityScore
            : "No score";

    scoreBox.classList.toggle("score-none", !isVerified);


    setRiskBadge(
        document.getElementById("riskLevel"),
        String(risk).toUpperCase()
    );


    document.getElementById(
        "claimsChecked"
    ).textContent =
        claimsTotal;


    document.getElementById(
        "claimsVerified"
    ).textContent =
        claimsChecked;


    renderConfidence(
        reliability
    );


    renderFactors(
        reliability.factors || []
    );


    /*
     * =========================
     * GENERATED CONTENT ISSUES
     * =========================
     */

    renderDashboard(
        data
    );


    /*
     * =========================
     * SAVE RESPONSE
     * =========================
     */

    state.lastResponse =
        data;

    appHook("afterRender", data);


    /*
     * =========================
     * SHOW RESULTS
     * =========================
     */

    results.classList.add("show");

    const answerBody = document.getElementById("answerBody");
    answerBody.classList.remove("streaming");
    answerBody.setAttribute("aria-busy", "false");

    // When the answer was already streamed in, the reader is reading it:
    // update in place instead of jumping back to the top. During a
    // generation the page moves only while it follows the answer.
    if (state.streamingShown || (activeRun && !follow.on)) {
        return;
    }

    setTimeout(() => {

        results.scrollIntoView({
            behavior: prefersReducedMotion.matches
                ? "auto"
                : "smooth",
            block: "start"
        });

        document
            .getElementById("resultTopic")
            .focus({ preventScroll: true });

    }, 100);

}


/* ================= TOPIC CLEANER ================= */

function cleanDisplayTopic(topic) {

    if (!topic) {
        return "Personalized Learning";
    }


    let value =
        String(topic).trim();


    value =
        value.replace(
            /[?]+$/,
            ""
        );


    return capitalize(value);

}


/* ================= FOLLOWING A NEW ANSWER ================= */

/*
 * After Generate the page follows the new answer: at once to the
 * progress card (just above the answer), then to the answer when it
 * starts to appear. Scrolling by the reader ends the following until
 * the next Generate, so the page never jumps under them; background
 * levels, level switches and Stop never scroll.
 */
const follow = { on: false };

function scrollToSection(element) {

    element.scrollIntoView({
        behavior: prefersReducedMotion.matches ? "auto" : "smooth",
        block: "start"
    });

}

// The progress of the generation that was just started: the pipeline
// card, or, where it is taller than most of the screen (phones, one
// step per row), the live status line right below it.
function revealProgress() {

    const pipeline = document.getElementById("pipelineCard");
    const tall = pipeline.getBoundingClientRect().height > window.innerHeight * 0.6;
    scrollToSection(pipeline.hidden || tall ? loading : pipeline);

}

function followGeneration() {

    follow.on = true;
    revealProgress();

}

function isFollowing() {
    return follow.on;
}

function stopFollowing() {
    follow.on = false;
}

["wheel", "touchmove"].forEach(type =>
    window.addEventListener(type, stopFollowing, { passive: true }));

window.addEventListener("keydown", event => {
    const scrolling = ["PageUp", "PageDown", "Home", "End", "ArrowUp", "ArrowDown", " "];
    if (scrolling.includes(event.key) && !event.target.closest("textarea, input, select, [contenteditable]")) {
        stopFollowing();
    }
});


/* ================= GENERATE / STOP ================= */

function setGenerating(on) {

    // Stop takes the place of Generate while a generation runs.
    generateBtn.hidden = on;
    generateBtn.disabled = on;
    stopBtn.hidden = !on;
    stopBtn.disabled = false;
    document.getElementById("adaptBtn").disabled = on;
    document.getElementById("pipelineStopped").hidden = true;

}


function startRun() {

    activeRun = {
        controller: new AbortController(),
        jobId: null,
        stopped: false
    };
    setGenerating(true);
    return activeRun;

}


function endRun(run) {

    // only the current run gives the buttons back (a stopped run already did)
    if (run === activeRun) {
        activeRun = null;
        setGenerating(false);
    }

}


/*
 * Stop Generating: the server stops the model and starts no further
 * level; the page is free at once for a new question. Levels that had
 * finished stay saved; nothing unfinished is.
 */
function stopGeneration() {

    const run = activeRun;

    if (!run) {
        return;
    }

    run.stopped = true;
    activeRun = null;

    if (run.jobId) {
        fetch("/generate/cancel", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ job_id: run.jobId }),
            keepalive: true
        }).catch(() => {
            // closing the stream below stops it as well
        });
    }

    // Closing the stream also stops the server (it notices within 1 s),
    // even before the job id arrived.
    run.controller.abort();

    if (streamFrame !== null) {
        cancelAnimationFrame(streamFrame);
        streamFrame = null;
    }

    setGenerating(false);
    showStopped();

    topicInput.focus();

}


function showStopped() {

    markActiveStageStopped();
    hideLoading();

    const answer = document.getElementById("answerBody");
    answer.classList.remove("streaming");
    answer.setAttribute("aria-busy", "false");

    // With the app shell: keep the finished levels, mark the others.
    const kept = appHook("generationStopped");

    const note = document.getElementById("pipelineStopped");
    note.textContent = kept
        ? "Generation stopped. The finished levels are kept; the others were not generated."
        : "Generation stopped before any level was finished, so nothing was saved.";
    note.hidden = false;

    if (!kept) {
        // a half-written answer is not shown as if it were one
        results.classList.remove("show");
    }

}


async function generateContent() {

    const question =
        topicInput.value.trim();

    if (!question) {

        showFieldError(
            "Please enter a question first."
        );

        topicInput.focus();

        return;

    }

    hideFieldError();
    hideError();
    resetPipeline();

    state.lastQuestion = question;

    // a question being dictated is complete once it is sent
    if (typeof NexoraVoice !== "undefined") {
        NexoraVoice.stop();
    }

    const run = startRun();

    appHook("generationStarted", question);

    showLoading(STAGE_ACTIVE_TEXT.understanding);

    followGeneration();

    try {

        const data =
            await runPipeline({
                topic: question,
                preferences: {
                    level: state.level,
                    style: state.style,
                    interests: state.interests
                }
            }, run);

        if (run === activeRun) {
            if (data.stopped) {
                stoppedElsewhere(run, data);
            }
            else {
                finishGeneration(data);
            }
        }

    }

    catch (error) {

        // Stopping aborts the request: not an error.
        if (!run.stopped && run === activeRun) {
            failGeneration(error, "Unable to generate content.");
        }

    }

    finally {

        endRun(run);

    }

}


/*
 * The answer is shown only if the reader is still looking at this
 * generation; otherwise the shell offers to open it (it is saved either
 * way, by the server).
 */
function finishGeneration(data) {

    const shown = generationIsShown();

    // With the app shell, the first level was already shown when it was
    // ready; the shell only updates the other levels then.
    const handled = appHook("generationFinished", data, shown);

    if (shown && handled !== true) {
        hideLoading();
        renderResults(data);
    }

}


// The server reported the stop (it was stopped by another request).
function stoppedElsewhere(run, data) {

    run.stopped = true;
    activeRun = null;
    setGenerating(false);
    appHook("adoptStopped", data.interaction);
    showStopped();

}


function failGeneration(error, prefix) {

    console.error("NEXORA generation error:", error);

    if (generationIsShown()) {
        markActiveStageFailed();
        hideLoading();
        showError(`${prefix} ${error.message}`);
    }

    appHook("generationFailed", error, prefix);

}


/* ================= ADAPT ================= */

/*
 * Regenerates the last question with the current level, style and
 * interests.
 */
async function adaptContent() {

    if (!state.lastQuestion) {
        return;
    }

    hideError();
    resetPipeline();

    const button =
        document.getElementById("adaptBtn");

    const buttonLabel =
        document.getElementById("adaptBtnLabel");

    if (activeRun) {
        return;
    }

    const run = startRun();
    buttonLabel.textContent = "Adapting...";

    appHook("generationStarted", state.lastQuestion);

    showLoading(STAGE_ACTIVE_TEXT.understanding);

    followGeneration();

    try {

        const data =
            await runPipeline({
                topic: state.lastQuestion,
                preferences: {
                    level: state.level,
                    style: state.style,
                    interests: state.interests
                }
            }, run);

        if (run === activeRun) {
            if (data.stopped) {
                stoppedElsewhere(run, data);
            }
            else {
                finishGeneration(data);
            }
        }

    }

    catch (error) {

        if (!run.stopped && run === activeRun) {
            failGeneration(error, "Unable to adapt content.");
        }

    }

    finally {

        buttonLabel.textContent = "Adapt Content";
        endRun(run);

    }

}


/* ================= BUTTON EVENTS ================= */

generateBtn.addEventListener(
    "click",
    generateContent
);


stopBtn.addEventListener(
    "click",
    stopGeneration
);


document.getElementById(
    "adaptBtn"
).addEventListener(
    "click",
    adaptContent
);


document.getElementById(
    "uploadBtn"
).addEventListener(
    "click",
    uploadKnowledge
);


/* ================= INITIALIZE ================= */

syncPressedState();

updateDNA();


console.log(
    "NEXORA frontend loaded successfully."
);

