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
            "reliability_score": 50,
            "risk_level": "HIGH",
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
                "reliability_score",
                0
            ),

        "risk_level":
            reliability_result.get(
                "risk_level",
                "HIGH"
            )
    }


# ============================================================
# GENERATE
# ============================================================

@app.route(
    "/generate",
    methods=["POST"]
)
def generate():

    try:

        data = request.get_json()

        if not data:

            return jsonify({
                "status": "error",
                "message": "No JSON data received."
            }), 400

        topic = str(
            data.get(
                "topic",
                ""
            )
        ).strip()

        if not topic:

            return jsonify({
                "status": "error",
                "message":
                    "Please enter a question or topic."
            }), 400

        preferences = data.get(
            "user_preferences",
            {}
        )

        if not isinstance(
            preferences,
            dict
        ):

            preferences = {}

        # ----------------------------------------------------
        # LEVEL
        # ----------------------------------------------------

        level = str(
            preferences.get(
                "level",
                "beginner"
            )
        ).strip().lower()

        if level not in [
            "beginner",
            "intermediate",
            "advanced"
        ]:

            level = "beginner"

        # ----------------------------------------------------
        # STYLE
        # ----------------------------------------------------

        style = str(
            preferences.get(
                "style",
                "story-based"
            )
        ).strip().lower()

        style_aliases = {

            "story":
                "story-based",

            "story based":
                "story-based",

            "story_based":
                "story-based",

            "story-based":
                "story-based",

            "simple":
                "simple",

            "practical":
                "practical",

            "visual":
                "visual"
        }

        style = style_aliases.get(
            style,
            "story-based"
        )

        # ----------------------------------------------------
        # INTERESTS
        # ----------------------------------------------------

        interests = preferences.get(
            "interests",
            []
        )

        if isinstance(
            interests,
            str
        ):

            interests = [
                item.strip()
                for item in interests.split(",")
                if item.strip()
            ]

        elif isinstance(
            interests,
            list
        ):

            interests = [
                str(item).strip()
                for item in interests
                if str(item).strip()
            ]

        else:

            interests = []

        # ----------------------------------------------------
        # FINAL PREFERENCES
        # ----------------------------------------------------

        user_preferences = {

            "level":
                level,

            "learning_level":
                level,

            "style":
                style,

            "learning_style":
                style,

            "interests":
                interests
        }

        # ----------------------------------------------------
        # PROCESS
        # ----------------------------------------------------

        result = process_generation(
            topic,
            user_preferences
        )

        # ----------------------------------------------------
        # RESPONSE
        # ----------------------------------------------------

        return jsonify({

            "status":
                "success",

            "topic":
                topic,

            "preferences": {

                "level":
                    level,

                "style":
                    style,

                "interests":
                    interests
            },

            **result

        })

    except Exception as e:

        print(
            "ERROR:",
            str(e)
        )

        return jsonify({

            "status":
                "error",

            "message":
                str(e)

        }), 500


# ============================================================
# ADAPT LESSON
# ============================================================

@app.route(
    "/adapt",
    methods=["POST"]
)
def adapt():

    try:

        data = request.get_json()

        if not data:

            return jsonify({
                "status": "error",
                "message":
                    "No JSON data received."
            }), 400

        topic = str(
            data.get(
                "topic",
                ""
            )
        ).strip()

        if not topic:

            return jsonify({
                "status": "error",
                "message":
                    "Topic is required."
            }), 400

        adaptation = str(
            data.get(
                "adaptation",
                ""
            )
        ).strip().lower()

        preferences = data.get(
            "user_preferences",
            {}
        )

        if not isinstance(
            preferences,
            dict
        ):

            preferences = {}

        # ----------------------------------------------------
        # CURRENT PREFERENCES
        # ----------------------------------------------------

        level = str(
            preferences.get(
                "level",
                "beginner"
            )
        ).strip().lower()

        if level not in [
            "beginner",
            "intermediate",
            "advanced"
        ]:

            level = "beginner"

        interests = preferences.get(
            "interests",
            []
        )

        if isinstance(
            interests,
            str
        ):

            interests = [
                item.strip()
                for item in interests.split(",")
                if item.strip()
            ]

        elif isinstance(
            interests,
            list
        ):

            interests = [
                str(item).strip()
                for item in interests
                if str(item).strip()
            ]

        else:

            interests = []

        # ----------------------------------------------------
        # STYLE
        # ----------------------------------------------------

        style = str(
            preferences.get(
                "style",
                "story-based"
            )
        ).strip().lower()

        # ----------------------------------------------------
        # ADAPTATION LOGIC
        # ----------------------------------------------------

        if adaptation == "simpler":

            level = "beginner"
            style = "simple"

        elif adaptation == "practical":

            style = "practical"

        elif adaptation == "story":

            style = "story-based"

        elif adaptation == "visual":

            style = "visual"

        elif adaptation == "interests":

            pass

        else:

            return jsonify({

                "status":
                    "error",

                "message":
                    "Unknown adaptation option."

            }), 400

        # ----------------------------------------------------
        # UPDATED PREFERENCES
        # ----------------------------------------------------

        adapted_preferences = {

            "level":
                level,

            "learning_level":
                level,

            "style":
                style,

            "learning_style":
                style,

            "interests":
                interests
        }

        # ----------------------------------------------------
        # GENERATE ADAPTED CONTENT
        # ----------------------------------------------------

        result = process_generation(
            topic,
            adapted_preferences
        )

        # ----------------------------------------------------
        # RESPONSE
        # ----------------------------------------------------

        return jsonify({

            "status":
                "success",

            "topic":
                topic,

            "adaptation":
                adaptation,

            "preferences":
                adapted_preferences,

            **result

        })

    except Exception as e:

        print(
            "ADAPT ERROR:",
            str(e)
        )

        return jsonify({

            "status":
                "error",

            "message":
                str(e)

        }), 500


# ============================================================
# RUN SERVER
# ============================================================

if __name__ == "__main__":

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=True
    )