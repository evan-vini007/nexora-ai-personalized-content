from flask import Flask, Response, jsonify, render_template, request, stream_with_context
from flask_cors import CORS
import json
import os
import queue
import sys
import threading
from contextlib import contextmanager
import time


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

import cancellation
import priority
import quiz_prep
import course_prep
import answering
import config
import evidence
import history
import connect as topic_connect
from visuals import build_visual
import identity
import learning
import multilevel
import paths
import quiz as quiz_engine
import trust
from answering import answer_question, clear_cache
from evidence.documents import SUPPORTED_EXTENSIONS
from llm import get_backend
from llm import new_request as llm_new_request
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

# Only the app's own addresses may call it from another origin (the same
# list as fastapi_app.py, NEXORA_CORS_ORIGINS); "*" would let any web page
# open in the learner's browser read the imported learners' data
CORS(app, origins=[o.strip() for o in os.environ.get(
    "NEXORA_CORS_ORIGINS",
    "http://127.0.0.1:8000,http://localhost:8000,http://127.0.0.1:5000,http://localhost:5000").split(",") if o.strip()],
    supports_credentials=True)

# Public API v1 (PS2 /verify, PS4 /recommend, mastery, health)
from api_v1 import api as api_v1  # noqa: E402
import learner_events  # noqa: E402
import course_assessments  # noqa: E402

app.register_blueprint(api_v1)

# Accounts, guest sessions and the identity of every request (accounts.py)
import accounts  # noqa: E402
accounts.init_app(app)

# The public certificate verification page (/verify/<id>)
import certificates  # noqa: E402
certificates.init_app(app)


@app.after_request
def security_headers(response):
    """No framing by other sites, no content-type guessing, no full addresses sent to other sites."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Content-Security-Policy",
                                "frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'")
    return response

app.config["MAX_CONTENT_LENGTH"] = config.MAX_UPLOAD_BYTES


# ============================================================
# MODEL WARM-UP
# ============================================================
# Importing torch and loading the NLI model takes over a minute on a
# cold start, and Ollama needs a few seconds to load the language
# model. Doing both in the background at startup keeps that delay off
# the first question.

# What the page shows while models load: "loading", "ready", "failed"
# or "off" for each model.
WARM_STATE = {"llm": "off", "nli": "off"}


def warm_up_models():

    nli = get_nli()
    llm = get_backend()

    if nli is not None and nli.is_installed():
        WARM_STATE["nli"] = "loading"
    if llm is not None and llm.is_available():
        WARM_STATE["llm"] = "loading"

    def run():
        if WARM_STATE["nli"] == "loading":
            try:
                nli.warm_up()
                WARM_STATE["nli"] = "ready"
                print(f"NLI model ready on {nli.device}.")
            except Exception as error:  # noqa: BLE001 - reported per request later
                WARM_STATE["nli"] = "failed"
                print("NLI warm-up failed:", error)

        if WARM_STATE["llm"] == "loading":
            try:
                llm.chat([{"role": "user", "content": "Reply with OK."}],
                         max_tokens=2)
                WARM_STATE["llm"] = "ready"
                print(f"Language model {llm.model} ready.")
            except Exception as error:  # noqa: BLE001
                WARM_STATE["llm"] = "failed"
                print("Language model warm-up failed:", error)

    threading.Thread(target=run, name="model-warm-up", daemon=True).start()
    # quiz preparations a restart interrupted are queued again (quiz_prep.py)
    quiz_prep.resume()
    # courses being prepared go on where they stopped (course_prep.py)
    if config.COURSE_PREP_ENABLED:
        course_prep.resume()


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

    nli = get_nli()

    # state: ready | busy | service_unreachable | model_missing | error | rules_mode
    state = llm.health() if llm else {"state": "rules_mode", "detail": "NEXORA_LLM_BACKEND=rules"}

    return jsonify({
        "status": "success",
        "message": "AI Personalized Content System is running!",
        "llm": {
            "backend": llm.name if llm else "rules",
            "model": llm.model if llm else None,
            "host": config.OLLAMA_HOST if llm else None,
            "available": state["state"] in ("ready", "busy"),
            "state": state["state"],
            "detail": state.get("detail"),
            "warm": WARM_STATE["llm"],
        },
        "verifier": {
            "installed": bool(nli and nli.is_installed()),
            "loaded": bool(nli and nli.loaded),
            "device": nli.device if nli else None,
            "warm": WARM_STATE["nli"],
        },
        "knowledge": evidence.get_store().stats(),
        "code_execution": config.CODE_EXECUTION,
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

# Generations run one at a time: every level uses the same local model
# and verifier, and two pipelines at once would only compete for the GPU.
GENERATION_LOCK = threading.Lock()

# The generation that is only preparing other levels of an answer already
# shown. A new question stops it rather than waiting for it (minutes with
# a local model): the levels it finished stay saved; the others are
# marked stopped.
_background = {"token": None}
_background_lock = threading.Lock()


def register_job(token):
    """A job id for a new generation, within the per-learner and per-address limits (TooManyJobs)."""
    return cancellation.register(token, request.remote_addr, config.MAX_JOBS_PER_LEARNER or None,
                                 config.MAX_JOBS_PER_ADDRESS or None)


def limited_generation(*args, **kwargs):
    """process_generation for a request that waits for the answer, counted against the job limits."""
    token = cancellation.CancelToken()
    job_id = register_job(token)
    try:
        return process_generation(*args, **kwargs)
    finally:
        cancellation.release(job_id)


def _preempt_background():
    with _background_lock:
        token = _background["token"]
        if token is not None and token is not cancellation.current():
            token.cancel()
            _background["token"] = None
            return True
    return False


def _set_background(token):
    with _background_lock:
        if token is None:
            if _background["token"] is cancellation.current():
                _background["token"] = None
            priority.unmark_background(cancellation.current())
        else:
            _background["token"] = token
            # its model calls let a waiting quiz go first (priority.py)
            priority.mark_background(token)


# a learner is waiting for this (a quiz): background levels pause between calls
quiz_priority = priority.foreground

# quizzes prepared in the background: written and checked with these backends
quiz_prep.configure(lambda: get_backend(), lambda: get_nli(), history.get)


@contextmanager
def preemptible(token):
    """
    A course preparation job (course_prep.py, priority P4) writing a lesson:
    a question asked meanwhile stops it at once (_preempt_background), as it
    stops an answer's background levels; the job is queued again.
    """
    with _background_lock:
        _background["token"] = token
    try:
        yield
    finally:
        with _background_lock:
            if _background["token"] is token:
                _background["token"] = None


# courses prepared before publication: the same pipeline as every answer,
# outside the P0 count (a learner is not waiting for it)
def _prepare_lesson(question, preferences):
    # every attempt is written afresh (a cached answer would repeat a failure)
    answering.forget(question)
    return _process_generation(question, preferences)


course_prep.configure(_prepare_lesson,
                      lambda: get_backend(), lambda: get_nli(), preemptible)


def prepare_quiz(body):
    """Queues the background quiz preparation for a finished answer (quiz_prep.py); never raises."""
    try:
        full = history.get(body.get("interaction_id")) if body and body.get("interaction_id") else None
        if full:
            quiz_prep.status(full, full.get("selected_level") or (full.get("preferences") or {}).get("level")
                             or "beginner")
    except Exception as error:  # noqa: BLE001 - the answer is unaffected
        print("QUIZ PREP: not queued:", error)


def analyse_level(topic, preferences, progress=None, shared=None, check_input=True,
                  min_words=0):
    """
    One learning level: answer -> claims -> verification -> correction
    -> checks -> reliability. Returns (answer_question result, reliability).
    """

    generated_content = answer_question(
        topic, preferences, progress=progress, shared=shared, check_input=check_input,
        min_words=min_words,
    )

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

    # The PS2 validation report (verdict, hallucination probability,
    # flagged spans, accept/review/reject), as /api/v1/verify gives it.
    try:
        reliability_result["validation"] = trust.report(
            claims, reliability_result, generated_content.get("consistency"),
            generated_content.get("verification"), str(generated_content.get("content") or ""))
    except Exception as e:  # noqa: BLE001 - the answer is still shown
        print("Validation report error:", str(e))
        reliability_result["validation"] = None

    if progress is not None:
        score = reliability_result.get("reliability_score")
        progress("reliability", "done",
                 f"{score}% · {reliability_result['risk_level'].replace('_', ' ').lower()}"
                 if score is not None else "no score: nothing could be checked")

    return generated_content, reliability_result


def process_generation(*args, **kwargs):
    """_process_generation, while counted as a lesson being written: quiz
    preparation (quiz_prep.py) waits for it at the local model."""
    with priority.lesson():
        return _process_generation(*args, **kwargs)


def _process_generation(topic, preferences, progress=None, levels=None,
                        level_progress=None, on_variant=None):
    """
    question -> understanding -> evidence, then for each learning level
    (the preferred one first): answer -> claims -> verification
    -> correction -> checks -> reliability. See multilevel.py.

    progress:       callable(stage, status, detail) for the first level
    level_progress: callable(level, stage, status, detail) for the others
    on_variant:     callable(level, body) after each level finishes
    levels:         the levels to produce (default: all three)
    """

    # Wording signals in the user's own input (absolute terms, numbers,
    # appeals to authority). Shown next to the evidence check of the
    # input when the input is a statement.
    input_claim_result = analyze_input_claim(topic, topic)

    # a timeout remembered from an earlier request on this thread does not count
    llm_new_request()

    order = multilevel.level_order(preferences.get("level"), levels)
    variants, generated, shared, body = {}, {}, None, None

    # An earlier question only preparing its other levels is stopped;
    # otherwise wait for it, unless this one is stopped meanwhile.
    if _preempt_background():
        print("An earlier question's background levels were stopped for a new question.")
    while not GENERATION_LOCK.acquire(timeout=0.25):
        cancellation.check()

    try:
        for index, level in enumerate(order):

            # From the second level on this generation runs in the
            # background of an answer already shown, and can be preempted.
            if index == 1 and cancellation.current() is not None:
                _set_background(cancellation.current())

            # A stopped generation starts no further level.
            try:
                cancellation.check()
            except cancellation.GenerationCancelled:
                body = _stopped(order, variants, generated, shared, input_claim_result,
                                on_variant, level)
                break

            if index == 0:
                report = progress
            elif level_progress is not None:
                report = (lambda stage, status, detail="", _level=level:
                          level_progress(_level, stage, status, detail))
            else:
                report = None

            try:
                result, reliability = analyse_level(
                    topic, {**preferences, "level": level}, progress=report,
                    shared=shared, check_input=shared is None,
                    min_words=deeper_than(level, generated),
                )
            except cancellation.GenerationCancelled:
                body = _stopped(order, variants, generated, shared, input_claim_result,
                                on_variant, level)
                break
            except Exception as error:  # noqa: BLE001 - reported per level
                print(f"LEVEL {level} FAILED:", str(error))
                variants[level] = multilevel.failed_variant(level, error)
            else:
                if shared is None:
                    shared = {key: result.get(key) for key in
                              ("understanding", "evidence", "evidence_error")}
                    input_claim_result["evidence_check"] = result.get("input_claim")
                variants[level] = multilevel.ready_variant(level, result, reliability)
                generated[level] = result

            body = multilevel.compose(order, variants, generated, shared, input_claim_result)

            if body is not None and on_variant is not None:
                on_variant(level, body)
    finally:
        _set_background(None)
        GENERATION_LOCK.release()

    if body is not None and body.get("cancelled"):
        return body

    if body is None:
        from answering import ModelUnavailableError
        errors = {v.get("error") for v in variants.values()}
        if len(errors) == 1 and all(v.get("public") for v in variants.values()):
            # The same cause, written for the learner, for every level: say it once.
            raise ModelUnavailableError(errors.pop(), next(iter(variants.values())).get("kind"))
        raise RuntimeError("No learning level could be generated: " + "; ".join(
            f"{level}: {v.get('error')}" for level, v in variants.items()))

    return body


def deeper_than(level, generated):
    """
    A higher level must be longer than the lower levels already written
    for the same question: the advanced answer goes deeper than the
    intermediate one. 0 when no lower level is ready yet. (Strictly
    longer, not by a margin: a revision costs 40-150 s with qwen2.5:3b.)
    """

    rank = multilevel.LEVELS.index(level)
    lower = [len(str((generated[other].get("content") or "")).split())
             for other in multilevel.LEVELS[:rank] if other in generated]
    return max(lower) + 1 if lower else 0


def _stopped(order, variants, generated, shared, input_claim, on_variant, level):
    """
    The response of a stopped generation: the finished levels as they
    were, the others "cancelled". Raises GenerationCancelled when no level
    had finished (there is nothing to keep).
    """

    if not generated:
        raise cancellation.GenerationCancelled()

    for other in order:
        if other not in variants:
            variants[other] = multilevel.cancelled_variant(other)

    body = multilevel.compose(order, variants, generated, shared, input_claim, cancelled=True)
    if on_variant is not None:
        on_variant(level, body)
    return body


# ============================================================
# REQUEST HELPERS
# ============================================================

class RequestError(ValueError):
    pass


# the longest course lesson question is ~230 characters; a question goes into
# the model's prompt, so a megabyte of "question" is refused
MAX_TOPIC_CHARS = 2000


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

    if len(topic) > MAX_TOPIC_CHARS:
        raise RequestError(f"The question is limited to {MAX_TOPIC_CHARS} characters.")

    preferences = data.get("preferences")

    if preferences is None:
        preferences = data.get("user_preferences", {})

    return topic, preferences, data


def save_interaction(body):
    """
    Saves a completed interaction once, here on the server, and adds its
    id to the body. A history failure is reported but never hides the
    answer the user just received.
    """

    try:
        body.update({**history.save(body), "history_error": None})
        body["interaction_id"] = body.pop("id")
    except Exception as error:  # noqa: BLE001 - reported to the client
        print("HISTORY SAVE ERROR:", str(error))
        body.update({"interaction_id": None, "created_at": None,
                     "history_error": f"The interaction could not be saved: {error}"})

    # The learner profile counts the question once, when it is first saved,
    # and the PS4 learner store records it as activity on its topic.
    try:
        learning.record_study(body)
    except Exception as error:  # noqa: BLE001 - never hides the answer
        print("LEARNING RECORD ERROR:", str(error))
    try:
        learner_events.record_question(body)
    except Exception as error:  # noqa: BLE001
        print("LEARNER STORE ERROR:", str(error))
    return body


def with_learner_context(topic, preferences):
    """
    Adds what the learner's quiz results say about this topic (see
    learning.learner_context), so the answer can dwell on what they
    missed. A learning-data failure never stops the answer.
    """

    try:
        context = learning.learner_context(topic)
    except Exception as error:  # noqa: BLE001
        print("LEARNER CONTEXT ERROR:", str(error))
        context = None
    if context:
        preferences = {**preferences, "learner": context}
    return preferences


def update_interaction(previous, body):
    """Stores a later state of an interaction already saved (same id)."""

    body.update({key: previous.get(key) for key in ("interaction_id", "created_at")})
    body["history_error"] = previous.get("history_error")

    try:
        history.update(body["interaction_id"], body)
    except Exception as error:  # noqa: BLE001 - reported to the client
        print("HISTORY UPDATE ERROR:", str(error))
        body["history_error"] = f"The other levels could not be saved: {error}"
    return body


def client_message(error, doing):
    """
    What a learner may read about a failure: messages written for them
    (a bad request, the local model not running), otherwise one plain
    sentence. The details go to the server log, never to the page.
    """

    from answering import ModelUnavailableError
    if isinstance(error, (RequestError, ModelUnavailableError)):
        return str(error)
    import traceback
    traceback.print_exception(error)
    return f"Something went wrong while {doing}. Please try again."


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

        preferences = with_learner_context(topic, personalize_preferences(
            raw_preferences
        ))

        result = limited_generation(
            topic,
            preferences
        )

        body = save_interaction({
            "status": "success",
            "topic": topic,
            "preferences": preferences,
            **result
        })
        prepare_quiz(body)
        return jsonify(body)

    except RequestError as e:

        return error_response(str(e), 400)

    except cancellation.TooManyJobs as e:

        return error_response(str(e), 429)

    except Exception as e:

        print("ERROR:", str(e))

        return error_response(client_message(e, "answering your question"), 500)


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

            preferences = with_learner_context(topic, apply_adaptation(
                personalize_preferences(raw_preferences),
                adaptation
            ))

        except ValueError as e:

            return error_response(str(e), 400)

        result = limited_generation(
            topic,
            preferences
        )

        body = save_interaction({
            "status": "success",
            "topic": topic,
            "adaptation": adaptation,
            "preferences": preferences,
            **result
        })
        prepare_quiz(body)
        return jsonify(body)

    except RequestError as e:

        return error_response(str(e), 400)

    except cancellation.TooManyJobs as e:

        return error_response(str(e), 429)

    except Exception as e:

        print("ADAPT ERROR:", str(e))

        return error_response(client_message(e, "adapting the answer"), 500)


# ============================================================
# STREAMING GENERATION
# ============================================================
# The same pipeline as /generate and /adapt, reported live as
# Server-Sent Events so the page can show each real stage:
#
#   event: started     data: {"job_id"}  (for POST /generate/cancel)
#   event: stage       data: {"stage", "status", "detail", "elapsed_ms"}
#   event: level_stage data: {"level", "stage", "status", "detail", "elapsed_ms"}
#   event: variant     data: {"level", "interaction"}  (a level finished)
#   event: result      data: {...same body as /generate...}
#   event: cancelled   data: {"interaction"}  (stopped; the finished levels,
#                                              or null when none had finished)
#   event: error       data: {"message"}
#   ": waiting" comment lines every second while nothing else is sent

def _sse(event, payload):
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n"


@app.route("/generate/cancel", methods=["POST"])
def generate_cancel():
    """Stops a running generation (its id comes in the stream's "started" event)."""

    data = request.get_json(silent=True) or {}
    job_id = str(data.get("job_id") or "")
    if not job_id:
        return error_response("No job_id given.", 400)
    stopped = cancellation.cancel(job_id)
    # Not running any more is not an error: it finished or was stopped.
    return jsonify({"status": "success", "job_id": job_id, "stopping": stopped})


@app.route("/generate/stream", methods=["POST"])
def generate_stream():

    try:
        topic, raw_preferences, data = read_request()
        adaptation = data.get("adaptation", "")
        preferences = with_learner_context(topic, apply_adaptation(
            personalize_preferences(raw_preferences), adaptation
        ))
    except (RequestError, ValueError) as e:
        return error_response(str(e), 400)

    events = queue.Queue()
    started = time.perf_counter()

    # The reader can stop this generation (POST /generate/cancel with this
    # id, or by closing the stream).
    token = cancellation.CancelToken()
    try:
        job_id = register_job(token)
    except cancellation.TooManyJobs as e:
        return error_response(str(e), 429)
    events.put(("started", {"job_id": job_id}))

    def elapsed():
        return round((time.perf_counter() - started) * 1000)

    def progress(stage, status, detail=""):
        events.put(("stage", {
            "stage": stage, "status": status, "detail": detail,
            "elapsed_ms": elapsed(),
        }))

    # The other levels are reported separately, without their tokens:
    # only the level being shown is streamed word by word.
    def level_progress(level, stage, status, detail=""):
        if status != "token":
            events.put(("level_stage", {
                "level": level, "stage": stage, "status": status,
                "detail": detail, "elapsed_ms": elapsed(),
            }))

    saved = {"body": None}

    # One history record per question: created when the first level is
    # ready, then updated as the other levels finish.
    def on_variant(level, body):
        full = {"status": "success", "topic": topic, "adaptation": adaptation,
                "preferences": preferences, **body}
        if saved["body"] is None or not saved["body"].get("interaction_id"):
            save_interaction(full)
        else:
            update_interaction(saved["body"], full)
        saved["body"] = full
        events.put(("variant", {"level": level, "interaction": full}))

    def run():
        cancellation.bind(token)
        try:
            body = process_generation(topic, preferences, progress=progress,
                                      level_progress=level_progress, on_variant=on_variant)
            if body.get("cancelled"):
                events.put(("cancelled", {"interaction": saved["body"]}))
            else:
                events.put(("result", saved["body"]))
                prepare_quiz(saved["body"])
        except cancellation.GenerationCancelled:
            # stopped before any level finished: nothing was saved
            events.put(("cancelled", {"interaction": None}))
        except Exception as e:  # noqa: BLE001 - reported to the client
            print("STREAM ERROR:", str(e))
            events.put(("error", {"message": client_message(e, "answering your question")}))
        finally:
            cancellation.bind(None)
            cancellation.release(job_id)
            events.put(None)

    # the requester's identity goes with the work: levels finishing after the
    # request returned are saved to the same learner
    identity.start_thread(run, name="generation")

    def stream():
        finished = False
        try:
            while True:
                try:
                    item = events.get(timeout=1)
                except queue.Empty:
                    # A comment line: lets the server notice a reader
                    # who has gone (the write fails and the stream closes).
                    yield ": waiting\n\n"
                    continue
                if item is None:
                    finished = True
                    return
                yield _sse(*item)
        finally:
            if not finished:
                # the reader left (or stopped): stop the work too
                token.cancel()

    return Response(
        stream_with_context(stream()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ============================================================
# HISTORY
# ============================================================
#   GET    /history?q=&limit=   saved interactions, newest first
#   GET    /history/<id>        one interaction, exactly as it was returned
#   DELETE /history/<id>        delete one
#   DELETE /history             delete all; requires {"confirm": true}
#
# Interactions are created by /generate, /adapt and /generate/stream
# when they finish, never by the page, so a re-render cannot add a
# duplicate.

@app.route("/history", methods=["GET"])
def history_list():
    try:
        limit = int(request.args.get("limit", history.MAX_LIST))
    except ValueError:
        return error_response("limit must be a number.", 400)
    return jsonify({"status": "success",
                    **history.list_interactions(request.args.get("q", ""), limit)})


@app.route("/history/<interaction_id>", methods=["GET"])
def history_get(interaction_id):
    item = history.get(interaction_id)
    if item is None:
        return error_response("This interaction is not in the history (it may have been deleted).", 404)
    return jsonify(item)


@app.route("/history/<interaction_id>", methods=["DELETE"])
def history_delete(interaction_id):
    if not history.delete(interaction_id):
        return error_response("This interaction is not in the history.", 404)
    return jsonify({"status": "success", "deleted": interaction_id})


@app.route("/history", methods=["DELETE"])
def history_clear():
    data = request.get_json(silent=True) or {}
    if data.get("confirm") is not True:
        return error_response('Clearing the history needs {"confirm": true}.', 400)
    return jsonify({"status": "success", "deleted": history.clear()})


# ============================================================
# LEARNING: PROFILE, KNOWLEDGE MAP, QUIZZES
# ============================================================
#   GET    /learning                      profile, knowledge map, recommendations
#   DELETE /learning                      reset learning data; {"confirm": true}
#   POST   /learning/quiz                 {interaction_id, level, new?} -> the unfinished
#                                         quiz on that answer (unless new), else the quiz
#                                         prepared in the background (quiz_prep.py); 409
#                                         with its state when none is ready (never written here)
#   GET    /learning/quiz/status?interaction_id=&level=   the preparation state
#   GET    /learning/quiz/latest?interaction_id=&level=
#   GET    /learning/quiz/<id>            the quiz (and its result once submitted)
#   POST   /learning/quiz/<id>/submit     {answers: {question id: option index}}
#
# The answer key stays on the server until the quiz is submitted.



def _quiz_payload(found, result):
    return {"status": "success", "quiz": quiz_engine.public(found), "result": result}


def _with_after(found, result):
    """A stored result with the topic's current state and recommendations."""

    if result is None:
        return None
    return {**result, "already_submitted": True, **quiz_engine.after(found)}


@app.route("/learning", methods=["GET"])
def learning_snapshot():
    try:
        return jsonify({"status": "success", **learning.snapshot()})
    except Exception as error:  # noqa: BLE001 - the rest of the app keeps working
        print("LEARNING ERROR:", str(error))
        return error_response(client_message(error, "reading your learning profile"), 500)


@app.route("/learning", methods=["DELETE"])
def learning_reset():
    data = request.get_json(silent=True) or {}
    if data.get("confirm") is not True:
        return error_response('Resetting the learning profile needs {"confirm": true}.', 400)
    return jsonify({"status": "success", "deleted": learning.reset()})


@app.route("/learning/quiz", methods=["POST"])
def learning_quiz_create():

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response("No JSON data received.", 400)
    interaction_id = str(data.get("interaction_id") or "")
    level = str(data.get("level") or "")
    if not interaction_id:
        return error_response("Choose a saved answer to make a quiz from.", 400)
    if level not in multilevel.LEVELS:
        return error_response("Unknown learning level.", 400)

    interaction = history.get(interaction_id)
    if interaction is None:
        return error_response("This answer is no longer in your history, so there is nothing "
                              "to make a quiz from. Ask the question again.", 404)

    # An unfinished quiz on this answer is reopened (refresh, second tab).
    if data.get("new") is not True:
        open_id = learning.latest_quiz(interaction_id, level)
        if open_id:
            existing, result = learning.get_quiz(open_id)
            if existing is not None and result is None:
                return jsonify(_quiz_payload(existing, None))

    # A quiz is never written here: it was prepared in the background
    # (quiz_prep.py) and is handed over when ready; otherwise the state.
    made = quiz_prep.claim(interaction, level)
    if made is not None:
        return jsonify(_quiz_payload(made, None)), 201
    prep = quiz_prep.status(interaction, level)
    return jsonify({"status": "not_ready", "prep": prep,
                    "message": PREP_MESSAGES.get(prep["state"], "The quiz is not ready yet.")}), 409


PREP_MESSAGES = {
    quiz_prep.NOT_ELIGIBLE: "This answer states fewer than five distinct facts, so it has no quiz.",
    quiz_prep.QUEUED: "The quiz on this answer is being prepared.",
    quiz_prep.PREPARING: "The quiz on this answer is being prepared.",
    quiz_prep.STALE: "The answer changed; its quiz is being prepared again.",
    quiz_prep.FAILED: "The quiz on this answer could not be prepared yet.",
}


@app.route("/learning/quiz/status", methods=["GET"])
def learning_quiz_status():
    """Whether a checked quiz is ready for this answer and level; queues one when it qualifies."""

    interaction_id = request.args.get("interaction_id", "")
    level = request.args.get("level", "")
    if not interaction_id or level not in multilevel.LEVELS:
        return error_response("interaction_id and level are required.", 400)
    interaction = history.get(interaction_id)
    if interaction is None:
        return error_response("This answer is no longer in your history.", 404)
    return jsonify({"status": "success", "prep": quiz_prep.status(interaction, level)})

@app.route("/learning/quiz/weak", methods=["POST"])
def learning_quiz_weak():
    """{topic}: a quiz on the facts the learner answered wrongly on that topic."""

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not str(data.get("topic") or "").strip():
        return error_response("Choose the topic to practise.", 400)
    key = learning.topic_key(str(data["topic"]))
    if not key:
        return error_response("Choose the topic to practise.", 400)
    try:
        llm_new_request()
        with quiz_priority():
            made = quiz_engine.create_weak(key, get_backend(), get_nli())
        return jsonify(_quiz_payload(made, None)), 201
    except quiz_engine.QuizError as e:
        if e.kind == "unavailable":
            return error_response(str(e), 422)
        return jsonify({"status": "too_few", "message": str(e), "reason": e.kind})
    except Exception as e:  # noqa: BLE001
        print("WEAK QUIZ ERROR:", str(e))
        return error_response(client_message(e, "making the quiz"), 500)


@app.route("/learning/quiz/latest", methods=["GET"])
def learning_quiz_latest():
    interaction_id = request.args.get("interaction_id", "")
    level = request.args.get("level", "")
    if not interaction_id or level not in multilevel.LEVELS:
        return error_response("interaction_id and level are required.", 400)
    quiz_id = learning.latest_quiz(interaction_id, level)
    found, result = learning.get_quiz(quiz_id) if quiz_id else (None, None)
    if found is None:
        return jsonify({"status": "success", "quiz": None, "result": None})
    return jsonify(_quiz_payload(found, _with_after(found, result)))


@app.route("/learning/quiz/<quiz_id>", methods=["GET"])
def learning_quiz_get(quiz_id):
    found, result = learning.get_quiz(quiz_id)
    if found is None:
        return error_response("This quiz no longer exists.", 404)
    return jsonify(_quiz_payload(found, _with_after(found, result)))


@app.route("/learning/quiz/<quiz_id>/submit", methods=["POST"])
def learning_quiz_submit(quiz_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response("No JSON data received.", 400)
    try:
        result = quiz_engine.submit(quiz_id, data.get("answers"))
    except LookupError as e:
        return error_response(str(e), 404)
    except quiz_engine.InvalidSubmission as e:
        return error_response(str(e), 400)
    except Exception as e:  # noqa: BLE001
        print("QUIZ SUBMIT ERROR:", str(e))
        return error_response(client_message(e, "grading the quiz"), 500)

    # PS4: the score is an assessment; mastery and recommendations follow it.
    # (Recorded once: a repeated submission finds the same quiz id.)
    try:
        found, _ = learning.get_quiz(quiz_id)
        if found.get("course_id"):
            # a course assessment: the attempt, per-lesson mastery (course_assessments.py)
            result.update(course_assessments.record_result(found, result))
            return jsonify({"status": "success", "result": result})
        # a lesson's own quiz is also evidence on that lesson
        lesson_topic = course_assessments.record_lesson_quiz(found, result)
        if found.get("path_id"):
            # a path assessment: a score per path topic, then the path again
            paths.record_assessment(found["path_id"], identity.current(),
                                    quiz_engine.per_topic_scores(found, result), f"quiz:{quiz_id}")
            result["path"] = paths.view(paths.get_path(found["path_id"]), identity.current())
            result["mastery_update"] = None
        else:
            result["mastery_update"] = learner_events.record_quiz(found, result, recorded_on=lesson_topic)
            combined = found.get("combined") or {}
            if combined.get("path_id"):
                # a combined quiz: a score for each of its two path topics; the
                # connected topic joins the path, with the lesson the learner read
                second = combined.get("second") or {}
                roles = {"current": combined["current"].get("topic_id"),
                         "connected": combined["connected"].get("topic_id"),
                         "second": second.get("topic_id")}
                scores = {roles[role]: score for role, score in
                          quiz_engine.per_topic_scores(found, result).items() if roles.get(role)}
                paths.record_assessment(combined["path_id"], identity.current(), scores, f"quiz:{quiz_id}")
                for role, info in (("second", second), ("connected", combined["connected"])):
                    if roles[role]:
                        paths.save_lesson(combined["path_id"], roles[role], info.get("lesson") or "",
                                          info.get("source"))
                        paths.mark_learned(combined["path_id"], roles[role], None, found.get("level"))
                path = paths.get_path(combined["path_id"])
                result["path"] = paths.view(path, identity.current(), roles["connected"]) if path else None
            else:
                mapped = _path_topic_of_interaction(found.get("interaction_id"))
                if mapped and result.get("total"):
                    # the answer's quiz is also evidence on its learning-path topic
                    paths.record_assessment(mapped[0], identity.current(),
                                            {mapped[1]: (result["correct"], result["total"])}, f"quiz:{quiz_id}")
                result["path"] = _path_of_interaction(found.get("interaction_id"))
    except Exception as e:  # noqa: BLE001 - the graded result is still returned
        print("LEARNER STORE ERROR:", str(e))
        result["mastery_update"] = None
    return jsonify({"status": "success", "result": result})


# ============================================================
# VISUAL EXPLANATIONS ON DEMAND
# ============================================================
#   POST /visuals {interaction_id, level}
#        the visual of one level of a saved answer (visuals.py), drawn
#        from the answer as it was saved - nothing is regenerated - and
#        saved with it; a second request returns the saved one

@app.route("/visuals", methods=["POST"])
def visual_for_answer():
    data = request.get_json(silent=True) or {}
    interaction_id = str(data.get("interaction_id") or "")
    item = history.get(interaction_id) if interaction_id else None
    if item is None:
        return error_response("This answer is not in your history.", 404)
    level = str(data.get("level") or "")
    variants = item.get("variants") or {}
    variant = variants.get(level) if variants else item
    if variants and (not variant or variant.get("status") != "ready"):
        return error_response("That level of the answer is not ready.", 409)
    content = (variant.get("content") or {}).get("content") if isinstance(variant.get("content"), dict) \
        else variant.get("content")
    if not str(content or "").strip() or (variant.get("content") or {}).get("knowledge_available") is False:
        return error_response("There is no explanation to draw.", 422)
    existing = variant.get("diagram")
    if existing and existing.get("available"):
        return jsonify({"status": "success", "diagram": existing, "saved": True})

    llm_new_request()
    understanding = item.get("understanding") or {}
    built = build_visual(str(content), str(item.get("topic") or ""), subject=understanding.get("subject", ""),
                         understanding=understanding, llm=get_backend())
    variant["diagram"] = built
    if not variants or item.get("selected_level") == level:
        item["diagram"] = built
    history.update(interaction_id, item)
    return jsonify({"status": "success", "diagram": built, "saved": False})


# ============================================================
# LEARNING PATHS
# ============================================================
#   POST /learning/path                       {interaction_id, path_id?, topic_id?}
#        the answered question's place in a learning path (made by the local
#        model for a new subject); the topic is marked learned
#   GET  /learning/paths                      the learner's paths with progress
#   GET  /learning/paths/<path_id>            one path
#   POST /learning/paths/<path_id>/assessment {kind: topic_check | module |
#        challenge | final} a cumulative assessment, once its milestone is reached

def _path_topic_of_interaction(interaction_id):
    """(path_id, topic_id) an interaction was mapped to, or None."""

    if not interaction_id:
        return None
    with paths.store.connect() as db:
        row = db.execute("SELECT path_id, topic_id FROM path_progress WHERE interaction_id = ?",
                         (interaction_id,)).fetchone()
    return (row["path_id"], row["topic_id"]) if row else None


def _path_of_interaction(interaction_id):
    """The path view an interaction was mapped to, without calling the model; or None."""

    mapped = _path_topic_of_interaction(interaction_id)
    path = paths.get_path(mapped[0]) if mapped else None
    return paths.view(path, identity.current(), mapped[1]) if path else None


@app.route("/learning/path", methods=["POST"])
def learning_path_for_answer():
    data = request.get_json(silent=True) or {}
    interaction_id = str(data.get("interaction_id") or "")
    interaction = history.get(interaction_id) if interaction_id else None
    if interaction is None:
        return error_response("This answer is not in your history.", 404)
    existing = _path_of_interaction(interaction_id)
    if existing is not None:
        return jsonify({"status": "success", "path": existing})
    llm_new_request()
    try:
        view = paths.path_for_interaction(interaction, identity.current(), get_backend(),
                                          explicit={"path_id": data.get("path_id"),
                                                    "topic_id": data.get("topic_id")})
    except paths.PathUnavailable as e:
        return error_response(str(e), 503)
    except Exception as e:  # noqa: BLE001 - the answer is unaffected
        print("LEARNING PATH ERROR:", str(e))
        return error_response(client_message(e, "making the learning path"), 500)
    return jsonify({"status": "success", "path": view})


@app.route("/learning/paths", methods=["GET"])
def learning_paths():
    return jsonify({"status": "success", "paths": paths.overview(identity.current())})


@app.route("/learning/paths/<path_id>", methods=["GET"])
def learning_path_get(path_id):
    path = paths.owned_path(path_id, identity.current())
    if path is None:
        return error_response("This learning path no longer exists.", 404)
    return jsonify({"status": "success", "path": paths.view(path, identity.current())})


@app.route("/learning/paths/<path_id>/topics/<topic_id>/lesson", methods=["GET"])
def learning_path_topic_lesson(path_id, topic_id):
    """
    The lesson a learner read on a path topic outside an answer (a combined
    quiz's connected topic), for reopening it from the checklist. Read-only:
    progress, completion and quiz history are not touched.
    """
    path = paths.owned_path(path_id, identity.current())
    if path is None:
        return error_response("This learning path no longer exists.", 404)
    topic = next((t for t in path["topics"] if t["id"] == topic_id), None)
    if topic is None:
        return error_response("This topic is not on the learning path.", 404)
    lesson = paths.get_lesson(path_id, topic_id)
    if not lesson:
        return jsonify({"status": "error", "reason": "no_lesson", "topic": topic["name"],
                        "message": "The saved lesson for this topic is no longer available."}), 404
    return jsonify({"status": "success", "topic": topic["name"], "lesson": lesson})


def _lessons(view):
    """{topic id: the learner's answer text} for the learned topics of a path view."""

    lessons = {}
    progress = paths.progress_rows(view["path_id"])
    for topic in view["topics"]:
        row = progress.get(topic["id"])
        interaction = history.get(row["interaction_id"]) if row and row.get("interaction_id") else None
        if not interaction:
            # learned through a combined quiz: the connected lesson it showed
            stored = paths.get_lesson(view["path_id"], topic["id"])
            if stored:
                lessons[topic["id"]] = stored
            continue
        text = quiz_engine.lesson_of(interaction, row.get("level") or "")
        if not text:
            for level in multilevel.LEVELS:
                text = quiz_engine.lesson_of(interaction, level)
                if text:
                    break
        if text:
            lessons[topic["id"]] = text
    return lessons


@app.route("/learning/paths/<path_id>/assessment", methods=["POST"])
def learning_path_assessment(path_id):
    data = request.get_json(silent=True) or {}
    kind = str(data.get("kind") or "")
    path = paths.owned_path(path_id, identity.current())
    if path is None:
        return error_response("This learning path no longer exists.", 404)
    view = paths.view(path, identity.current())
    milestone = next((m for m in view["milestones"] if m["key"] == kind), None)
    if milestone is None:
        return error_response("Unknown assessment.", 400)
    if not milestone["unlocked"]:
        return jsonify({"status": "locked", "milestone": milestone,
                        "recommendation": view["recommendation"]}), 409

    # an unfinished assessment of this kind is reopened (refresh, second tab)
    if data.get("new") is not True:
        for quiz_row in learning.recent_quizzes_for_path(path_id, kind):
            found, result = learning.get_quiz(quiz_row)
            if found is not None and result is None:
                return jsonify(_quiz_payload(found, None))

    llm_new_request()
    try:
        with quiz_priority():
            made = quiz_engine.create_assessment(
                view, kind, _lessons(view), get_backend(), get_nli(),
                level=(paths.store.get_student(identity.current()) or {}).get("level") or "intermediate",
                recent=learning.recent_questions(learning.topic_key(view["subject"])))
        return jsonify(_quiz_payload(made, None)), 201
    except quiz_engine.QuizError as e:
        if e.kind == "unavailable":
            return error_response(str(e), 422)
        print("ASSESSMENT: not yet:", str(e))
        return jsonify({"status": "too_few", "message": str(e), "reason": e.kind, "path": view})
    except Exception as e:  # noqa: BLE001
        print("ASSESSMENT ERROR:", str(e))
        return error_response(client_message(e, "making the assessment"), 500)


# ============================================================
# RUN SERVER
# ============================================================

if __name__ == "__main__":

    # Debug mode is opt-in (NEXORA_DEBUG=1). Its reloader runs this file
    # twice and restarts on every save, which loaded torch and the NLI
    # model into the GPU twice and re-loaded them after each edit.
    debug = os.environ.get("NEXORA_DEBUG", "0") == "1"

    # Warm the models only in the process that serves requests, not in
    # the reloader's watcher process.
    if not debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        warm_up_models()
        # the course catalogue from data/courses/ (invalid files are reported, not loaded)
        import courses
        courses.ensure_synced()
        print(f"Course catalogue: {len(courses.list_courses())} courses"
              + (f", {len(courses.catalog_errors())} file(s) with errors" if courses.catalog_errors() else ""))

    app.run(
        # this computer only, unless NEXORA_HOST says otherwise (0.0.0.0 in Docker)
        host=os.environ.get("NEXORA_HOST", "127.0.0.1"),
        port=5000,
        debug=debug
    )