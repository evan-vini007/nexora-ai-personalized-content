from flask import Flask, request, jsonify, render_template
from flask_cors import CORS
import sys
import os


# ============================================================
# PROJECT PATH
# ============================================================

BASE_DIR = os.path.dirname(
    os.path.dirname(
        os.path.abspath(__file__)
    )
)

BACKEND_DIR = os.path.join(
    BASE_DIR,
    "backend"
)

if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


# ============================================================
# IMPORTS
# ============================================================

from generator import generate_content
from hallucination import (
    detect_hallucinations,
    analyze_input_claim
)
from reliability import calculate_reliability
from personalization import (
    personalize_preferences,
    apply_adaptation
)


# ============================================================
# FLASK APP
# ============================================================

app = Flask(
    __name__,
    template_folder=os.path.join(
        BASE_DIR,
        "frontend",
        "templates"
    ),
    static_folder=os.path.join(
        BASE_DIR,
        "frontend",
        "static"
    )
)

CORS(app)


# ============================================================
# HOME
# ============================================================

@app.route("/")
def home():
    return render_template("index.html")


# ============================================================
# HEALTH CHECK
# ============================================================

@app.route("/health", methods=["GET"])
def health():

    return jsonify({
        "status": "success",
        "message": "AI Personalized Content System is running!"
    })


# ============================================================
# COMMON GENERATION FUNCTION
# ============================================================

def process_generation(topic, preferences):

    # --------------------------------------------------------
    # 1. ANALYZE ORIGINAL USER INPUT
    # --------------------------------------------------------

    input_claim_result = analyze_input_claim(
        topic,
        topic
    )

    # --------------------------------------------------------
    # 2. GENERATE PERSONALIZED CONTENT
    # --------------------------------------------------------

    generated_content = generate_content(
        topic,
        preferences
    )

    if not isinstance(generated_content, dict):

        raise ValueError(
            "Generator returned invalid content format."
        )

    # --------------------------------------------------------
    # 3. CONVERT GENERATED CONTENT INTO TEXT
    # --------------------------------------------------------

    text_parts = []

    for key, value in generated_content.items():

        if key in [
            "success",
            "topic",
            "level",
            "style",
            "interests",
            "question_type"
        ]:
            continue

        if isinstance(value, list):

            text_parts.extend(
                [
                    str(item)
                    for item in value
                ]
            )

        elif isinstance(value, dict):

            text_parts.extend(
                [
                    str(item)
                    for item in value.values()
                ]
            )

        else:

            text_parts.append(
                str(value)
            )

    generated_text = " ".join(
        text_parts
    )

    # --------------------------------------------------------
    # 4. GENERATED CONTENT HALLUCINATION DETECTION
    # --------------------------------------------------------

    try:

        hallucination_result = detect_hallucinations(
            generated_text,
            topic
        )

    except Exception as e:

        print(
            "Hallucination detection error:",
            str(e)
        )

        hallucination_result = {
            "hallucination_detected": True,
            "score": 0.50,
            "issues": [
                "Hallucination detection could not be completed."
            ],
            "claims_checked": 0
        }

    # --------------------------------------------------------
    # 5. COMBINE INPUT CLAIM FINDINGS
    #    WITH GENERATED CONTENT FINDINGS
    # --------------------------------------------------------

    combined_issues = []

    combined_issues.extend(
        input_claim_result.get(
            "issues",
            []
        )
    )

    combined_issues.extend(
        hallucination_result.get(
            "issues",
            []
        )
    )

    combined_claims_checked = (
        input_claim_result.get(
            "claims_checked",
            0
        )
        +
        hallucination_result.get(
            "claims_checked",
            0
        )
    )

    # Use the lower score when the input contains
    # a strong questionable claim.
    input_score = input_claim_result.get(
        "score",
        1.0
    )

    generated_score = hallucination_result.get(
        "score",
        0.0
    )

    combined_score = min(
        input_score,
        generated_score
    )

    combined_hallucination = {
        "hallucination_detected": (
            len(combined_issues) > 0
        ),
        "score": combined_score,
        "issues": combined_issues,
        "claims_checked": combined_claims_checked,

        # False when the generator had no knowledge for the
        # topic, so there was nothing to verify against.
        "verifiable": generated_content.get(
            "knowledge_available",
            True
        ),

        # Keep the two signals separately visible
        # for debugging/demo purposes.
        "input_claim_analysis": input_claim_result,
        "generated_content_analysis": hallucination_result
    }

    # --------------------------------------------------------
    # 6. RELIABILITY CALCULATION
    # --------------------------------------------------------

    try:

        reliability_result = calculate_reliability(
            combined_hallucination
        )

    except Exception as e:

        print(
            "Reliability calculation error:",
            str(e)
        )

        reliability_result = {
            "reliability_score": None,
            "risk_level": "UNVERIFIED",
            "issues_count": len(
                combined_issues
            ),
            "claims_checked":
                combined_claims_checked
        }

    # --------------------------------------------------------
    # 7. FINAL RESPONSE
    # --------------------------------------------------------

    return {

        "content":
            generated_content,

        "hallucination":
            combined_hallucination,

        "input_claim_analysis":
            input_claim_result,

        "generated_content_analysis":
            hallucination_result,

        "reliability":
            reliability_result,

        "hallucination_detected":
            combined_hallucination.get(
                "hallucination_detected",
                False
            ),

        "hallucination_score":
            combined_hallucination.get(
                "score",
                0.0
            ),

        "reliability_score":
            reliability_result.get(
                "reliability_score"
            ),

        "risk_level":
            reliability_result.get(
                "risk_level",
                "UNVERIFIED"
            )
    }


# ============================================================
# REQUEST HELPERS
# ============================================================

class RequestError(ValueError):
    pass


def read_request():
    """
    Returns (topic, raw_preferences, data) from the JSON body.

    The frontend sends preferences under "preferences";
    "user_preferences" is still accepted for older clients.
    """

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        raise RequestError("No JSON data received.")

    topic = str(
        data.get("topic", "")
    ).strip()

    if not topic:
        raise RequestError(
            "Please enter a question or topic."
        )

    preferences = data.get("preferences")

    if preferences is None:
        preferences = data.get("user_preferences", {})

    return topic, preferences, data


def error_response(message, status):

    return jsonify({
        "status": "error",
        "message": message
    }), status


# ============================================================
# GENERATE
# ============================================================

@app.route(
    "/generate",
    methods=["POST"]
)
def generate():

    try:

        topic, raw_preferences, _ = read_request()

        preferences = personalize_preferences(
            raw_preferences
        )

        result = process_generation(
            topic,
            preferences
        )

        return jsonify({
            "status": "success",
            "topic": topic,
            "preferences": preferences,
            **result
        })

    except RequestError as e:

        return error_response(str(e), 400)

    except Exception as e:

        print("ERROR:", str(e))

        return error_response(str(e), 500)


# ============================================================
# ADAPT LESSON
# ============================================================

@app.route(
    "/adapt",
    methods=["POST"]
)
def adapt():

    try:

        topic, raw_preferences, data = read_request()

        adaptation = data.get("adaptation", "")

        try:

            preferences = apply_adaptation(
                personalize_preferences(raw_preferences),
                adaptation
            )

        except ValueError as e:

            return error_response(str(e), 400)

        result = process_generation(
            topic,
            preferences
        )

        return jsonify({
            "status": "success",
            "topic": topic,
            "adaptation": adaptation,
            "preferences": preferences,
            **result
        })

    except RequestError as e:

        return error_response(str(e), 400)

    except Exception as e:

        print("ADAPT ERROR:", str(e))

        return error_response(str(e), 500)


# ============================================================
# RUN SERVER
# ============================================================

if __name__ == "__main__":

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=True
    )