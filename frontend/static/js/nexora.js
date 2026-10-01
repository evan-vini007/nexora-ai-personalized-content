
/* =========================================================
   NEXORA FRONTEND
   ========================================================= */


/* ================= STATE ================= */

const state = {

    level: "beginner",

    style: "story-based",

    interests: ["AI"],

    lastQuestion: "",

    lastResponse: null

};


/* ================= DOM ================= */

const topicInput =
    document.getElementById("topic");

const generateBtn =
    document.getElementById("generateBtn");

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

function updateDNA() {

    const interestText =
        state.interests.length > 0
            ? state.interests.join(", ")
            : "General";

    document.getElementById("dnaText").textContent =
        `${capitalize(state.level)} · ${capitalize(state.style)} · Interested in ${interestText}`;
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


/* ================= QUICK PROMPTS ================= */

document.querySelectorAll(".quick-btn").forEach(button => {

    button.type = "button";

    button.addEventListener("click", () => {

        topicInput.value =
            button.dataset.question;

        hideFieldError();

        topicInput.focus();

    });

});


/* ================= ENTER KEY ================= */

topicInput.addEventListener("keydown", event => {

    if (event.key === "Enter") {

        event.preventDefault();

        generateContent();

    }

});


topicInput.addEventListener("input", () => {

    if (topicInput.value.trim()) {

        hideFieldError();

    }

});


/* ================= PIPELINE ================= */

function resetPipeline() {

    for (let i = 1; i <= 5; i++) {

        const step =
            document.getElementById(`step${i}`);

        step.classList.remove("active");
        step.classList.remove("done");
        step.removeAttribute("aria-current");

    }

}


function setPipelineStep(number) {

    for (let i = 1; i < number; i++) {

        document
            .getElementById(`step${i}`)
            .classList.remove("active");

        document
            .getElementById(`step${i}`)
            .classList.add("done");

        document
            .getElementById(`step${i}`)
            .removeAttribute("aria-current");

    }


    const current =
        document.getElementById(`step${number}`);

    current.classList.add("active");

    current.setAttribute("aria-current", "step");

}


function completePipeline() {

    for (let i = 1; i <= 5; i++) {

        const step =
            document.getElementById(`step${i}`);

        step.classList.remove("active");
        step.classList.add("done");
        step.removeAttribute("aria-current");

    }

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


/* ================= MARKDOWN PARSER ================= */

function parseGeneratedContent(rawContent) {

    const parsed = {

        Introduction: "",

        Explanation: "",

        "Personalized Connection": "",

        "Key Points": "",

        Example: "",

        Visual: "",

        Code: "",

        Summary: ""

    };


    if (!rawContent) {

        return parsed;

    }


    let text =
        String(rawContent)
            .replace(/\r\n/g, "\n")
            .trim();


    const sections =
        text.split(
            /(?=^###\s+.+$)/gm
        );


    let currentHeading = "";


    sections.forEach(section => {

        section =
            section.trim();


        if (!section) {
            return;
        }


        const headingMatch =
            section.match(
                /^###\s+(.+?)(?:\n|$)/
            );


        if (headingMatch) {

            currentHeading =
                headingMatch[1]
                    .trim()
                    .toLowerCase();


            const value =
                section
                    .replace(
                        /^###\s+.+?(?:\n|$)/,
                        ""
                    )
                    .trim();


            if (
                currentHeading === "your story" ||
                currentHeading === "introduction"
            ) {

                parsed.Introduction =
                    value;

            }


            else if (
                currentHeading === "the idea" ||
                currentHeading === "explanation" ||
                currentHeading === "simple explanation" ||
                currentHeading.startsWith("what is ") ||
                currentHeading.startsWith("what are ")
            ) {

                if (!parsed.Explanation) {

                    parsed.Explanation =
                        value;

                }
                else {

                    parsed.Explanation +=
                        "\n\n" + value;

                }

            }


            else if (
                currentHeading === "connect it to you" ||
                currentHeading === "personalized connection"
            ) {

                parsed["Personalized Connection"] =
                    value;

            }


            else if (
                currentHeading === "key takeaways" ||
                currentHeading === "key points"
            ) {

                parsed["Key Points"] =
                    value;

            }


            else if (
                currentHeading === "example" ||
                currentHeading === "examples"
            ) {

                parsed.Example =
                    value;

            }


            else if (
                currentHeading === "visual representation" ||
                currentHeading === "visual"
            ) {

                parsed.Visual =
                    value;

            }


            else if (
                currentHeading === "code example" ||
                currentHeading === "code"
            ) {

                parsed.Code =
                    value;

            }


            else if (
                currentHeading === "in short" ||
                currentHeading === "summary"
            ) {

                parsed.Summary =
                    value;

            }


            else if (
                currentHeading === "how it works" ||
                currentHeading === "steps" ||
                currentHeading === "walkthrough" ||
                currentHeading === "process"
            ) {

                if (!parsed.Explanation) {

                    parsed.Explanation =
                        value;

                }
                else {

                    parsed.Explanation +=
                        "\n\n" + value;

                }

            }


            else if (
                currentHeading === "advantages" ||
                currentHeading === "disadvantages"
            ) {

                if (!parsed["Key Points"]) {

                    parsed["Key Points"] =
                        value;

                }
                else {

                    parsed["Key Points"] +=
                        "\n\n" + value;

                }

            }


            else {

                if (!parsed.Explanation) {

                    parsed.Explanation =
                        value;

                }
                else {

                    parsed.Explanation +=
                        "\n\n" + value;

                }

            }

        }

        else {

            if (!parsed.Introduction) {

                parsed.Introduction =
                    section;

            }

        }

    });


    const hasContent =
        Object.values(parsed)
            .some(value =>
                value &&
                value.trim()
            );


    if (!hasContent) {

        parsed.Explanation =
            text;

    }


    return parsed;

}


/* ================= LIST FORMATTER ================= */

function extractList(text) {

    if (!text) {
        return "";
    }


    const lines =
        text
            .split("\n")
            .map(line => line.trim())
            .filter(Boolean);


    let html = "<ul>";

    let foundList = false;


    lines.forEach(line => {

        if (
            line.startsWith("- ") ||
            line.startsWith("* ") ||
            /^\d+\.\s+/.test(line)
        ) {

            foundList = true;

            let item =
                line
                    .replace(/^[-*]\s+/, "")
                    .replace(/^\d+\.\s+/, "");

            item =
                formatInlineMarkdown(item);

            html += `<li>${item}</li>`;

        }

    });


    html += "</ul>";


    if (foundList) {

        return html;

    }


    return formatText(text);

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


/* ================= TEXT FORMATTER ================= */

function formatText(text) {

    if (!text) {

        return `
            <p>
                No additional information available.
            </p>
        `;

    }


    const lines =
        String(text)
            .split("\n");


    let html = "";

    let paragraph = [];


    function flushParagraph() {

        if (paragraph.length === 0) {
            return;
        }


        const joined =
            paragraph.join(" ").trim();


        if (joined) {

            html +=
                `<p>${formatInlineMarkdown(joined)}</p>`;

        }


        paragraph = [];

    }


    lines.forEach(line => {

        const trimmed =
            line.trim();


        if (!trimmed) {

            flushParagraph();

            return;

        }


        if (
            trimmed.startsWith("- ") ||
            trimmed.startsWith("* ") ||
            /^\d+\.\s+/.test(trimmed)
        ) {

            flushParagraph();

            return;

        }


        paragraph.push(trimmed);

    });


    flushParagraph();


    const listLines =
        lines.filter(line => {

            const value =
                line.trim();

            return (
                value.startsWith("- ") ||
                value.startsWith("* ") ||
                /^\d+\.\s+/.test(value)
            );

        });


    if (listLines.length > 0) {

        html += "<ul>";

        listLines.forEach(line => {

            let item =
                line
                    .trim()
                    .replace(/^[-*]\s+/, "")
                    .replace(/^\d+\.\s+/, "");

            html +=
                `<li>${formatInlineMarkdown(item)}</li>`;

        });

        html += "</ul>";

    }


    return html || `
        <p>
            ${formatInlineMarkdown(text)}
        </p>
    `;

}


/* ================= CODE CLEANER ================= */

function cleanCode(text) {

    if (!text) {

        return "No code example available.";

    }


    let code =
        String(text).trim();


    code =
        code.replace(
            /^```[a-zA-Z0-9_+-]*\s*/i,
            ""
        );


    code =
        code.replace(
            /```$/i,
            ""
        );


    return code.trim();

}


/* ================= VISUAL ================= */

function formatVisual(text) {

    if (!text) {

        return `
            No visual representation available.
        `;

    }


    return formatInlineMarkdown(
        text
    ).replace(
        /\n/g,
        "<br>"
    );

}


/* ================= INPUT CLAIM ANALYSIS ================= */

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


    console.log(
        "Raw generated content:",
        rawContent
    );


    const parsed =
        parseGeneratedContent(
            rawContent
        );


    console.log(
        "Parsed content:",
        parsed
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
        contentData.question_type ||
        data.question_type ||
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
        capitalize(level);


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
        capitalize(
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


    /*
     * =========================
     * CONTENT
     * =========================
     */

    document.getElementById(
        "introduction"
    ).innerHTML =
        formatText(
            parsed.Introduction
        );


    document.getElementById(
        "explanation"
    ).innerHTML =
        formatText(
            parsed.Explanation
        );


    document.getElementById(
        "connection"
    ).innerHTML =
        formatText(
            parsed["Personalized Connection"]
        );


    document.getElementById(
        "keyPoints"
    ).innerHTML =
        extractList(
            parsed["Key Points"]
        );


    document.getElementById(
        "example"
    ).innerHTML =
        formatText(
            parsed.Example
        );


    document.getElementById(
        "visual"
    ).innerHTML =
        formatVisual(
            parsed.Visual
        );


    document.getElementById(
        "code"
    ).textContent =
        cleanCode(
            parsed.Code
        );


    document.getElementById(
        "summary"
    ).innerHTML =
        formatText(
            parsed.Summary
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


    const hallucination =
        data.hallucination ||
        data.generated_content_analysis ||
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


    const claims =
        reliability.claims_checked ??
        hallucination.claims_checked ??
        data.generated_content_analysis?.claims_checked ??
        data.claims_checked ??
        0;


    const issues =
        reliability.issues_count ??
        (
            hallucination.issues
                ? hallucination.issues.length
                : 0
        );


    document.getElementById(
        "reliabilityScore"
    ).textContent =
        isVerified
            ? reliabilityScore
            : "—";


    const riskElement =
        document.getElementById(
            "riskLevel"
        );

    const riskUpper =
        String(risk).toUpperCase();

    riskElement.textContent =
        riskUpper === "UNVERIFIED"
            ? "NOT VERIFIED"
            : `${riskUpper} RISK`;

    riskElement.classList.remove(
        "risk-medium",
        "risk-high"
    );

    if (
        riskUpper === "MEDIUM" ||
        riskUpper === "UNVERIFIED"
    ) {

        riskElement.classList.add("risk-medium");

    }

    else if (riskUpper !== "LOW") {

        riskElement.classList.add("risk-high");

    }


    document.getElementById(
        "claimsChecked"
    ).textContent =
        claims;


    document.getElementById(
        "issuesFound"
    ).textContent =
        issues;


    /*
     * =========================
     * GENERATED CONTENT ISSUES
     * =========================
     */

    const issuesBox =
        document.getElementById(
            "issues"
        );


    const issueList =
        hallucination.issues ||
        reliability.issues ||
        data.generated_content_analysis?.issues ||
        [];


    if (
        issueList &&
        issueList.length > 0
    ) {

        issuesBox.innerHTML =
            issueList
                .map(issue => `

                    <div class="issue-item">
                        ${formatInlineMarkdown(
                            typeof issue === "string"
                                ? issue
                                : JSON.stringify(issue)
                        )}
                    </div>

                `)
                .join("");


        issuesBox.classList.add("show");

    }

    else {

        issuesBox.innerHTML = "";

        issuesBox.classList.remove("show");

    }


    /*
     * =========================
     * SAVE RESPONSE
     * =========================
     */

    state.lastResponse =
        data;


    /*
     * =========================
     * SHOW RESULTS
     * =========================
     */

    results.classList.add("show");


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


/* ================= GENERATE ================= */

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


    state.lastQuestion =
        question;


    generateBtn.disabled = true;


    showLoading(
        "Understanding your question..."
    );


    try {

        /*
         * STEP 1
         */

        setPipelineStep(1);

        loadingText.textContent =
            "Understanding your question...";


        await delay(250);


        /*
         * STEP 2
         */

        setPipelineStep(2);

        loadingText.textContent =
            "Applying your learning preferences...";


        await delay(250);


        /*
         * STEP 3
         */

        setPipelineStep(3);

        loadingText.textContent =
            "Generating personalized content...";


        /*
         * BACKEND REQUEST
         */

        const response =
            await fetch(
                "/generate",
                {
                    method: "POST",

                    headers: {
                        "Content-Type":
                            "application/json"
                    },

                    body: JSON.stringify({

                        topic: question,

                        preferences: {

                            level:
                                state.level,

                            style:
                                state.style,

                            interests:
                                state.interests

                        }

                    })

                }
            );


        if (!response.ok) {

            const errorText =
                await response.text();

            throw new Error(
                `Server returned ${response.status}: ${errorText}`
            );

        }


        const data =
            await response.json();


        console.log(
            "Backend data:",
            data
        );


        /*
         * STEP 4
         */

        setPipelineStep(4);

        loadingText.textContent =
            "Checking input claims and generated content...";


        await delay(350);


        /*
         * STEP 5
         */

        setPipelineStep(5);

        loadingText.textContent =
            "Calculating reliability score...";


        await delay(350);


        /*
         * COMPLETE
         */

        completePipeline();

        hideLoading();


        renderResults(data);

    }

    catch (error) {

        console.error(
            "NEXORA generation error:",
            error
        );


        hideLoading();


        showError(
            `Unable to generate content. ${error.message}`
        );

    }

    finally {

        generateBtn.disabled =
            false;

    }

}


/* ================= ADAPT ================= */

async function adaptContent() {

    if (!state.lastQuestion) {

        return;

    }


    hideError();

    resetPipeline();


    const button =
        document.getElementById(
            "adaptBtn"
        );


    const buttonLabel =
        document.getElementById(
            "adaptBtnLabel"
        );


    button.disabled = true;

    buttonLabel.textContent =
        "Adapting...";


    showLoading(
        "Adapting the explanation to your learning style..."
    );


    try {

        setPipelineStep(1);

        await delay(200);

        setPipelineStep(2);

        await delay(200);

        setPipelineStep(3);


        const response =
            await fetch(
                "/adapt",
                {
                    method: "POST",

                    headers: {
                        "Content-Type":
                            "application/json"
                    },

                    body: JSON.stringify({

                        topic:
                            state.lastQuestion,

                        preferences: {

                            level:
                                state.level,

                            style:
                                state.style,

                            interests:
                                state.interests

                        }

                    })

                }
            );


        if (!response.ok) {

            throw new Error(
                `Server returned ${response.status}`
            );

        }


        const data =
            await response.json();


        setPipelineStep(4);

        await delay(250);

        setPipelineStep(5);

        await delay(250);

        completePipeline();

        hideLoading();

        renderResults(data);

    }

    catch (error) {

        console.error(
            "Adapt error:",
            error
        );


        hideLoading();


        showError(
            `Unable to adapt content. ${error.message}`
        );

    }

    finally {

        button.disabled =
            false;

        buttonLabel.textContent =
            "Adapt Content";

    }

}


/* ================= DELAY ================= */

function delay(ms) {

    return new Promise(
        resolve => setTimeout(resolve, ms)
    );

}


/* ================= BUTTON EVENTS ================= */

generateBtn.addEventListener(
    "click",
    generateContent
);


document.getElementById(
    "adaptBtn"
).addEventListener(
    "click",
    adaptContent
);


/* ================= INITIALIZE ================= */

syncPressedState();

updateDNA();


console.log(
    "NEXORA frontend loaded successfully."
);

