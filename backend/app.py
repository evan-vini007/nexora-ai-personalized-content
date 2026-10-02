from flask import Flask, request, jsonify, render_template
from flask_cors import CORS
import sys
import os
import threading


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

from werkzeug.utils import secure_filename

import config
import evidence
from answering import answer_question, clear_cache
from evidence.documents import SUPPORTED_EXTENSIONS
from llm import get_backend
from nli import get_nli
from hallucination import analyze_input_claim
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

app.config["MAX_CONTENT_LENGTH"] = config.MAX_UPLOAD_BYTES


# ============================================================
# MODEL WARM-UP
# ============================================================
# Importing torch and loading the NLI model takes over a minute on a
# cold start, and Ollama needs a few seconds to load the language
# model. Doing both in the background at startup keeps that delay off
# the first question.

def warm_up_models():

    def run():
        nli = get_nli()
        if nli is not None and nli.is_installed():
            try:
                nli.warm_up()
                print(f"NLI model ready on {nli.device}.")
            except Exception as error:  # noqa: BLE001 - reported per request later
                print("NLI warm-up failed:", error)

        llm = get_backend()
        if llm is not None and llm.is_available():
            try:
                llm.chat([{"role": "user", "content": "Reply with OK."}],
                         max_tokens=2)
                print(f"Language model {llm.model} ready.")
            except Exception as error:  # noqa: BLE001
                print("Language model warm-up failed:", error)

    threading.Thread(target=run, name="model-warm-up", daemon=True).start()


warm_up_models()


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

    llm = get_backend()

    return jsonify({
        "status": "success",
        "message": "AI Personalized Content System is running!",
        "llm": {
            "backend": llm.name if llm else "rules",
            "model": llm.model if llm else None,
            "available": llm.is_available() if llm else False
        },
        "knowledge": evidence.get_store().stats()
    })


# ============================================================
# KNOWLEDGE / EVIDENCE
# ============================================================

@app.route("/knowledge/stats", methods=["GET"])
def knowledge_stats():

    return jsonify({
        "status": "success",
        **evidence.get_store().stats()
    })


@app.route("/evidence/search", methods=["GET"])
def evidence_search():

    query = request.args.get("q", "").strip()

    if not query:
        return error_response("Query parameter q is required.", 400)

    try:
        k = max(1, min(int(request.args.get("k", 5)), 20))
    except ValueError:
        k = 5

    return jsonify({
        "status": "success",
        "query": query,
        "results": evidence.search(query, k=k)
    })


@app.route("/knowledge/upload", methods=["POST"])
def knowledge_upload():
    """
    Adds a user document (.md or .txt) to knowledge/user/ and
    indexes it, so it can serve as evidence for later answers.
    """

    file = request.files.get("file")

    if file is None or not file.filename:
        return error_response("Attach a file in the 'file' field.", 400)

    filename = secure_filename(file.filename)

    if not filename.lower().endswith(SUPPORTED_EXTENSIONS):
        return error_response(
            "Only " + ", ".join(SUPPORTED_EXTENSIONS) + " files are supported.",
            400
        )

    raw = file.read()

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return error_response("The file must be UTF-8 text.", 400)

    if len(text.split()) < 20:
        return error_response("The document is too short to be useful as evidence.", 400)

    folder = os.path.join(config.KNOWLEDGE_DIR, "user")
    os.makedirs(folder, exist_ok=True)

    with open(os.path.join(folder, filename), "w", encoding="utf-8") as handle:
        handle.write(text)

    report = evidence.sync_knowledge(evidence.get_store())

    # Cached answers were produced without this document.
    clear_cache()

    return jsonify({
        "status": "success",
        "filename": filename,
        "sync": report,
        **evidence.get_store().stats()
    })


@app.errorhandler(413)
def upload_too_large(_error):
    return error_response(
        f"File is larger than {config.MAX_UPLOAD_BYTES // 1024} KB.", 413
    )


# ============================================================
# COMMON GENERATION FUNCTION
# ============================================================

def process_generation(topic, preferences):
    """
    question -> understanding -> answer -> claims -> verification
             -> reliability
    """

    # Wording signals in the user's own input (absolute terms, numbers,
    # appeals to authority). Shown next to the evidence check of the
    # input when the input is a statement.
    input_claim_result = analyze_input_claim(topic, topic)

    generated_content = answer_question(topic, preferences)

    if not isinstance(generated_content, dict):
        raise ValueError("Generator returned invalid content format.")

    claims = (generated_content.get("claims") or {}).get("claims", [])

    try:
        reliability_result = calculate_reliability(
            claims,
            verification=generated_content.get("verification"),
            conflicts=generated_content.get("consistency"),
            generator=generated_content.get("generator"),
        )
    except Exception as e:  # noqa: BLE001 - never fabricate a score
        print("Reliability calculation error:", str(e))
        reliability_result = {
            "reliability_score": None,
            "verification_confidence": None,
            "verification_label": "Not calculated",
            "risk_level": "UNVERIFIED",
            "factors": [],
            "warnings": ["The reliability calculation failed."],
            "counts": {},
            "claims_checked": 0,
            "claims_total": len(claims),
        }

    input_claim_result["evidence_check"] = generated_content.get("input_claim")

    return {
        "content": generated_content,
        "understanding": generated_content.get("understanding"),
        "generator": generated_content.get("generator"),
        "evidence": generated_content.get("evidence", []),
        "evidence_error": generated_content.get("evidence_error"),
        "claims": generated_content.get("claims"),
        "verification": generated_content.get("verification"),
        "consistency": generated_content.get("consistency", []),
        "correction": generated_content.get("correction"),
        "input_claim_analysis": input_claim_result,
        "reliability": reliability_result,
        "reliability_score": reliability_result.get("reliability_score"),
        "verification_confidence": reliability_result.get("verification_confidence"),
        "risk_level": reliability_result.get("risk_level", "UNVERIFIED"),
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