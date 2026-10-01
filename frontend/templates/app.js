// ============================================================
// AI PERSONALIZED CONTENT - FRONTEND
// ============================================================

console.log("AI Personalized Content frontend loaded.");


// ============================================================
// GET ELEMENTS
// ============================================================

const generateBtn = document.getElementById("generateBtn");

const topicInput = document.getElementById("topic");
const levelInput = document.getElementById("level");
const styleInput = document.getElementById("style");
const interestsInput = document.getElementById("interests");

const contentOutput = document.getElementById("content");

const hallucinationStatus =
    document.getElementById("hallucinationStatus");

const hallucinationScore =
    document.getElementById("hallucinationScore");

const issuesList =
    document.getElementById("issues");

const reliabilityScore =
    document.getElementById("reliabilityScore");

const riskLevel =
    document.getElementById("riskLevel");


// ============================================================
// CHECK ELEMENTS
// ============================================================

if (!generateBtn) {
    console.error("Generate button not found.");
}

if (!topicInput) {
    console.error("Topic input not found.");
}


// ============================================================
// FORMAT GENERATED CONTENT
// ============================================================

function formatGeneratedContent(content) {

    if (!content) {
        return "No content generated.";
    }


    // --------------------------------------------------------
    // If backend already returns plain text
    // --------------------------------------------------------

    if (typeof content === "string") {
        return content;
    }


    // --------------------------------------------------------
    // Safety check
    // --------------------------------------------------------

    if (typeof content !== "object") {
        return String(content);
    }


    let output = [];


    // ========================================================
    // TITLE
    // ========================================================

    if (content.Topic) {

        output.push(
            content.Topic.toUpperCase()
        );

        output.push(
            "═".repeat(
                Math.min(
                    content.Topic.length,
                    45
                )
            )
        );
    }


    // ========================================================
    // QUESTION TYPE
    // ========================================================

    if (content.QuestionType) {

        output.push(
            "Question Type: " +
            formatQuestionType(
                content.QuestionType
            )
        );

        output.push("");
    }


    // ========================================================
    // INTRODUCTION
    // ========================================================

    addSection(
        output,
        "Introduction",
        content.Introduction
    );


    // ========================================================
    // EXPLANATION
    // ========================================================

    addSection(
        output,
        "Explanation",
        content.Explanation
    );


    // ========================================================
    // DEFINITION
    // ========================================================

    addSection(
        output,
        "Definition",
        content.Definition
    );


    // ========================================================
    // HOW IT WORKS
    // ========================================================

    addSection(
        output,
        "How It Works",
        content["How It Works"]
    );


    // ========================================================
    // STEPS
    // ========================================================

    addListSection(
        output,
        "Steps",
        content.Steps
    );


    // ========================================================
    // ADVANTAGES
    // ========================================================

    addListSection(
        output,
        "Advantages",
        content.Advantages
    );


    // ========================================================
    // DISADVANTAGES
    // ========================================================

    addListSection(
        output,
        "Disadvantages",
        content.Disadvantages
    );


    // ========================================================
    // EXAMPLE
    // ========================================================

    addSection(
        output,
        "Example",
        content.Example
    );


    // ========================================================
    // CODE
    // ========================================================

    if (content["Code Example"]) {

        output.push("");
        output.push("Java / Code Example");
        output.push("───────────────────");
        output.push(
            content["Code Example"]
        );
        output.push("");
    }


    // ========================================================
    // WALKTHROUGH
    // ========================================================

    addSection(
        output,
        "Step-by-Step Walkthrough",
        content.Walkthrough
    );


    // ========================================================
    // VISUAL REPRESENTATION
    // ========================================================

    addSection(
        output,
        "Visual Representation",
        content["Visual Representation"]
    );


    // ========================================================
    // KEY POINTS
    // ========================================================

    addListSection(
        output,
        "Key Takeaways",
        content["Key Points"]
    );


    // ========================================================
    // KNOWN CONCEPT
    // ========================================================

    addSection(
        output,
        "Known Concept",
        content["Known Concept"]
    );


    // ========================================================
    // PERSONALIZATION
    // ========================================================

    addSection(
        output,
        "Personalized Connection",
        content["Personalized Connection"]
    );


    // ========================================================
    // LEARNING GUIDANCE
    // ========================================================

    addSection(
        output,
        "Learning Guidance",
        content["Learning Guidance"]
    );


    // ========================================================
    // SUMMARY
    // ========================================================

    addSection(
        output,
        "In Short",
        content.Summary
    );


    // ========================================================
    // METADATA
    // ========================================================

    if (
        content["Learning Level"] ||
        content["Preferred Style"] ||
        content.Interests
    ) {

        output.push("");
        output.push("Personalization");
        output.push("───────────────");

        if (content["Learning Level"]) {

            output.push(
                "Learning Level: " +
                capitalize(
                    content["Learning Level"]
                )
            );
        }

        if (content["Preferred Style"]) {

            output.push(
                "Learning Style: " +
                capitalize(
                    content["Preferred Style"]
                )
            );
        }

        if (content.Interests) {

            output.push(
                "Interests: " +
                content.Interests
            );
        }
    }


    return output.join("\n");
}


// ============================================================
// ADD NORMAL SECTION
// ============================================================

function addSection(
    output,
    title,
    value
) {

    if (
        value === undefined ||
        value === null ||
        value === ""
    ) {
        return;
    }


    output.push("");

    output.push(title);

    output.push(
        "─".repeat(
            Math.max(
                5,
                Math.min(
                    title.length,
                    45
                )
            )
        )
    );


    if (Array.isArray(value)) {

        value.forEach(
            function (item) {

                output.push(
                    "• " + item
                );

            }
        );

    } else {

        output.push(
            String(value)
        );
    }


    output.push("");
}


// ============================================================
// ADD LIST SECTION
// ============================================================

function addListSection(
    output,
    title,
    items
) {

    if (
        !items ||
        !Array.isArray(items) ||
        items.length === 0
    ) {
        return;
    }


    output.push("");

    output.push(title);

    output.push(
        "─".repeat(
            Math.max(
                5,
                Math.min(
                    title.length,
                    45
                )
            )
        )
    );


    items.forEach(
        function (item, index) {

            output.push(
                `${index + 1}. ${item}`
            );

        }
    );


    output.push("");
}


// ============================================================
// QUESTION TYPE FORMATTER
// ============================================================

function formatQuestionType(type) {

    if (!type) {
        return "General";
    }


    const names = {

        definition: "Definition",

        how: "How It Works",

        why: "Why / Reason",

        comparison: "Comparison",

        advantages: "Advantages",

        disadvantages: "Disadvantages",

        example: "Example",

        code: "Code / Program",

        explanation: "Explanation",

        general: "General"

    };


    return (
        names[type] ||
        capitalize(type)
    );
}


// ============================================================
// CAPITALIZE
// ============================================================

function capitalize(text) {

    if (!text) {
        return "";
    }


    return String(text)
        .charAt(0)
        .toUpperCase() +
        String(text)
            .slice(1);
}


// ============================================================
// GENERATE BUTTON
// ============================================================

generateBtn.addEventListener(
    "click",
    async function () {

        // ----------------------------------------------------
        // Get user input
        // ----------------------------------------------------

        const topic =
            topicInput.value.trim();

        const level =
            levelInput.value;

        const style =
            styleInput.value;

        const interestsText =
            interestsInput.value.trim();


        // ----------------------------------------------------
        // Validate question
        // ----------------------------------------------------

        if (!topic) {

            alert(
                "Please enter a question or topic."
            );

            topicInput.focus();

            return;
        }


        // ----------------------------------------------------
        // Convert interests into array
        // ----------------------------------------------------

        const interests =
            interestsText
                ? interestsText
                    .split(",")
                    .map(
                        item =>
                            item.trim()
                    )
                    .filter(
                        item =>
                            item.length > 0
                    )
                : [];


        // ----------------------------------------------------
        // Loading state
        // ----------------------------------------------------

        generateBtn.disabled = true;

        generateBtn.textContent =
            "Generating...";


        contentOutput.textContent =
            "Understanding your question...\n\n" +
            "Generating personalized content...";


        hallucinationStatus.textContent =
            "Analyzing generated content...";


        hallucinationScore.textContent =
            "Hallucination Score: -";


        reliabilityScore.textContent =
            "Reliability Score: -";


        riskLevel.textContent =
            "Risk Level: -";


        issuesList.innerHTML =
            "<li>Checking generated content...</li>";


        try {

            // =================================================
            // SEND REQUEST
            // =================================================

            const response =
                await fetch(
                    "/generate",
                    {

                        method: "POST",

                        headers: {
                            "Content-Type":
                                "application/json"
                        },

                        body:
                            JSON.stringify({

                                topic: topic,

                                user_preferences: {

                                    level: level,

                                    style: style,

                                    interests: interests

                                }

                            })

                    }
                );


            // =================================================
            // READ RESPONSE
            // =================================================

            const result =
                await response.json();


            // =================================================
            // BACKEND ERROR
            // =================================================

            if (
                !response.ok ||
                result.status !== "success"
            ) {

                throw new Error(
                    result.message ||
                    "The backend returned an error."
                );
            }


            // =================================================
            // DISPLAY GENERATED CONTENT
            // =================================================

            contentOutput.textContent =
                formatGeneratedContent(
                    result.content
                );


            // =================================================
            // HALLUCINATION ANALYSIS
            // =================================================

            const hallucination =
                result.hallucination || {};


            const detected =
                Boolean(
                    hallucination
                        .hallucination_detected
                );


            // -------------------------------------------------
            // Status
            // -------------------------------------------------

            if (detected) {

                hallucinationStatus.textContent =
                    "⚠ Possible Heuristic Issue Detected";

            } else {

                hallucinationStatus.textContent =
                    "✓ No Significant Heuristic Issues";

            }


            // -------------------------------------------------
            // Score
            // -------------------------------------------------

            const hScore =
                hallucination.score !== undefined
                    ? hallucination.score
                    : "-";


            hallucinationScore.textContent =
                "Hallucination Score: " +
                hScore;


            // =================================================
            // ISSUES
            // =================================================

            issuesList.innerHTML = "";


            const issues =
                Array.isArray(
                    hallucination.issues
                )
                    ? hallucination.issues
                    : [];


            if (
                issues.length > 0
            ) {

                issues.forEach(
                    function (issue) {

                        const li =
                            document.createElement(
                                "li"
                            );


                        li.textContent =
                            "⚠ " + issue;


                        issuesList.appendChild(
                            li
                        );

                    }
                );

            } else {

                const li =
                    document.createElement(
                        "li"
                    );


                li.textContent =
                    "✓ No significant heuristic issues detected.";


                issuesList.appendChild(
                    li
                );
            }


            // =================================================
            // RELIABILITY
            // =================================================

            const reliability =
                result.reliability || {};


            const rScore =
                reliability
                    .reliability_score !== undefined
                    ? reliability.reliability_score
                    : "-";


            const risk =
                reliability.risk_level ||
                "UNKNOWN";


            reliabilityScore.textContent =
                "Reliability Score: " +
                rScore +
                "%";


            riskLevel.textContent =
                "Risk Level: " +
                risk;


            // =================================================
            // CONSOLE DEBUG
            // =================================================

            console.log(
                "Generation successful."
            );

            console.log(
                "Question:",
                topic
            );

            console.log(
                "Generated content:",
                result.content
            );

            console.log(
                "Hallucination:",
                hallucination
            );

            console.log(
                "Reliability:",
                reliability
            );

        }


        catch (error) {

            // =================================================
            // ERROR HANDLING
            // =================================================

            console.error(
                "Generation error:",
                error
            );


            contentOutput.textContent =
                "Unable to generate content.";


            hallucinationStatus.textContent =
                "Analysis unavailable";


            hallucinationScore.textContent =
                "Hallucination Score: -";


            reliabilityScore.textContent =
                "Reliability Score: -";


            riskLevel.textContent =
                "Risk Level: -";


            issuesList.innerHTML = "";


            const li =
                document.createElement(
                    "li"
                );


            li.textContent =
                error.message ||
                "Unable to communicate with the backend.";


            issuesList.appendChild(
                li
            );


            alert(
                "Unable to generate content.\n\n" +
                (
                    error.message ||
                    "Please check that Flask is running."
                )
            );

        }


        finally {

            // ------------------------------------------------
            // Restore button
            // ------------------------------------------------

            generateBtn.disabled = false;

            generateBtn.textContent =
                "Generate Content";

        }

    }
);


// ============================================================
// ENTER KEY SUPPORT
// ============================================================

topicInput.addEventListener(
    "keydown",
    function (event) {

        if (
            event.key === "Enter" &&
            !generateBtn.disabled
        ) {

            event.preventDefault();

            generateBtn.click();

        }

    }
);