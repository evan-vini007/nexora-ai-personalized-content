# ============================================================
# NEXORA - FASTAPI SERVER
# ============================================================
#
#   python backend/fastapi_app.py        (or, in backend/: python fastapi_app.py)
#   -> http://127.0.0.1:8000             the app, as with the Flask server
#   -> http://127.0.0.1:8000/docs        the API, documented and testable
#
# One server for everything:
#
#   typed endpoints (this file)  request and response models, validation,
#                                consistent errors, OpenAPI documentation:
#                                /health, /generate, /adapt, /analyze/input,
#                                /analyze/content
#   the web app (app.py)         every other route - the pages, streamed
#                                answers, accounts, courses, quizzes,
#                                certificates, the public API /api/v1
#                                (PS2, PS4) - mounted unchanged; /docs
#                                also shows /api/v1 from docs/openapi.yaml
#
# Who answers what: /health is the typed endpoint here (it runs app.py's
# /health view); /api/v1/health, /api/v1/verify, /api/v1/recommend and
# every other /api/v1 path are answered only by api_v1.py through the mount.
#
# The typed endpoints validate the request here and then run the same code
# as the web app (app.py's views, called in-process), so the pipeline exists
# once: the learner of the session cookie, the per-learner job limits and
# the saved history apply alike. /analyze/input is new: the learner's own
# statement on its own (wording signals + an evidence check).
#
# Nothing here calls a hosted AI service: the answers come from the local
# model (Ollama) and the checks from the local NLI verifier.

import json
import logging
import os
import sys
from contextlib import asynccontextmanager
from typing import Any, Literal

BACKEND = os.path.dirname(os.path.abspath(__file__))
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)          # the same imports from the project root or from backend/

from a2wsgi import WSGIMiddleware  # noqa: E402
from fastapi import FastAPI, Request  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from pydantic import BaseModel, ConfigDict, Field, field_validator  # noqa: E402
from starlette.exceptions import HTTPException as StarletteHTTPException  # noqa: E402
from werkzeug.test import EnvironBuilder, run_wsgi_app  # noqa: E402

import app as web  # noqa: E402  (the Flask app and the pipeline)
import api_v1  # noqa: E402
import personalization  # noqa: E402
from hallucination import analyze_input_claim  # noqa: E402

log = logging.getLogger("nexora.fastapi")

# Browsers on these addresses may call the API from another origin (the app
# itself is served from this server, so it needs none). In production, set
# NEXORA_CORS_ORIGINS to the site's own https:// address.
CORS_ORIGINS = [o.strip() for o in os.environ.get(
    "NEXORA_CORS_ORIGINS",
    "http://127.0.0.1:8000,http://localhost:8000,http://127.0.0.1:5000,http://localhost:5000").split(",") if o.strip()]


# ------------------------------------------------------------
# MODELS
# ------------------------------------------------------------

class Preferences(BaseModel):
    """How the answer is written. Missing fields take the defaults."""

    level: str | None = Field(personalization.DEFAULT_LEVEL, description="beginner, intermediate or advanced")
    style: str | None = Field(personalization.DEFAULT_STYLE, description="simple, story-based, visual or practical")
    interests: list[str] = Field(default_factory=list, max_length=personalization.MAX_INTERESTS,
                                 description="up to 13 interests the examples are drawn from")

    @field_validator("level")
    @classmethod
    def known_level(cls, value):
        level = str(value or personalization.DEFAULT_LEVEL).strip().lower()
        level = personalization.LEVEL_ALIASES.get(level, level)
        if level not in personalization.VALID_LEVELS:
            raise ValueError("level must be beginner, intermediate or advanced")
        return level

    @field_validator("style")
    @classmethod
    def known_style(cls, value):
        style = str(value or personalization.DEFAULT_STYLE).strip().lower()
        if style not in personalization.STYLE_MAPPING:
            raise ValueError("style must be simple, story-based, visual or practical")
        return personalization.STYLE_MAPPING[style]

    @field_validator("interests")
    @classmethod
    def short_interests(cls, value):
        if any(len(str(i)) > personalization.MAX_INTEREST_CHARS for i in value):
            raise ValueError(f"each interest is limited to {personalization.MAX_INTEREST_CHARS} characters")
        return value


class GenerateRequest(BaseModel):
    topic: str = Field(..., description="the question, topic or statement to learn about",
                       examples=["What is recursion in Java?"])
    preferences: Preferences | None = Field(None, description="omitted: beginner, simple, no interests")

    @field_validator("topic")
    @classmethod
    def real_topic(cls, value):
        value = " ".join(str(value).split())
        if not value:
            raise ValueError("enter a question or topic")
        if len(value) > web.MAX_TOPIC_CHARS:
            raise ValueError(f"the question is limited to {web.MAX_TOPIC_CHARS} characters")
        return value


class AdaptRequest(GenerateRequest):
    adaptation: Literal["", "simpler", "practical", "story", "visual", "interests"] = Field(
        "", description="a one-click change on top of the preferences (empty: regenerate as they are)")


class InputAnalysisRequest(BaseModel):
    text: str = Field(..., description="a learner's statement or question",
                      examples=["Java recursion is 100% guaranteed to be faster than loops."])
    use_knowledge_base: bool = Field(True, description="also check the statement against the evidence")

    @field_validator("text")
    @classmethod
    def real_text(cls, value):
        value = " ".join(str(value).split())
        if not value:
            raise ValueError("enter the statement to analyse")
        if len(value) > web.MAX_TOPIC_CHARS:
            raise ValueError(f"the statement is limited to {web.MAX_TOPIC_CHARS} characters")
        return value


class ContentAnalysisRequest(BaseModel):
    response_text: str = Field(..., min_length=1, max_length=api_v1.MAX_RESPONSE_CHARS,
                               description="any answer text to check for unsupported or contradicted claims")
    source_context: list[str] = Field(default_factory=list, max_length=api_v1.MAX_CONTEXT_ITEMS,
                                      description="passages the answer should be grounded in (optional)")
    use_knowledge_base: bool = True
    subject: str = ""


class Loose(BaseModel):
    """A response with documented main fields; the pipeline adds more."""
    model_config = ConfigDict(extra="allow")


class GenerateResponse(Loose):
    status: str
    topic: str | None = None
    interaction_id: str | None = None
    reliability_score: float | None = Field(None, description="0-100, from the answer's own verified claims")
    risk_level: str | None = None
    input_claim_analysis: dict[str, Any] | None = Field(
        None, description="the learner's own input, analysed apart from the answer")
    variants: dict[str, Any] | None = None


class HealthResponse(Loose):
    status: str
    llm: dict[str, Any]
    verifier: dict[str, Any]
    knowledge: dict[str, Any]
    code_execution: bool


class InputAnalysisResponse(BaseModel):
    status: str = "success"
    text: str
    wording: dict[str, Any] = Field(description="rule-based signals: strong certainty, absolute claims, "
                                                "appeals to authority (screening, not verification)")
    evidence_check: dict[str, Any] | None = Field(
        None, description="the statement's claims checked against the knowledge base by the NLI verifier")
    note: str


class ErrorResponse(BaseModel):
    status: Literal["error"] = "error"
    message: str
    errors: list[dict[str, Any]] | None = None


ERRORS = {400: {"model": ErrorResponse}, 422: {"model": ErrorResponse}, 429: {"model": ErrorResponse},
          500: {"model": ErrorResponse}, 503: {"model": ErrorResponse}}


# ------------------------------------------------------------
# CALLING THE WEB APP'S VIEWS
# ------------------------------------------------------------

FORWARDED = ("cookie", "origin", "user-agent", "accept-language", "authorization")


def call_web_app(request: Request, method: str, path: str, body: dict | None = None) -> JSONResponse:
    """
    Runs one of app.py's views in-process for this request: the session
    cookie, origin and client address go with it (who is learning, the
    cross-site check, the job limits), and its cookies come back.
    """

    # A WSGI request built from this one, headers as they came (not Flask's
    # test client: it keeps its own cookie jar and drops a Cookie header,
    # which made every call a new guest and replaced the browser's session).
    host = request.headers.get("host", "127.0.0.1")
    headers = {k: v for k, v in request.headers.items() if k.lower() in FORWARDED}
    environ = EnvironBuilder(path=path, method=method, json=body, headers=headers,
                             base_url=f"{request.url.scheme}://{host}",
                             environ_base={"REMOTE_ADDR": request.client.host if request.client else "127.0.0.1"}
                             ).get_environ()
    chunks, status, reply_headers = run_wsgi_app(web.app, environ, buffered=True)
    status_code = int(status.split(" ", 1)[0])
    text = b"".join(chunks).decode("utf-8", "replace")
    try:
        payload = json.loads(text)
    except ValueError:
        payload = {"status": "error" if status_code >= 400 else "success", "message": text[:500]}
    if isinstance(payload, dict) and "error" in payload and "status" not in payload:
        # /api/v1 answers {"error": ...}: the same shape as every other error here
        payload = {"status": "error", "message": payload.pop("error"), **payload}
    response = JSONResponse(payload, status_code=status_code)
    for cookie in reply_headers.getlist("Set-Cookie"):
        response.headers.append("set-cookie", cookie)
    return response


# ------------------------------------------------------------
# THE APP
# ------------------------------------------------------------

@asynccontextmanager
async def lifespan(_app):
    # as the Flask server does on start: models warmed, course catalogue loaded
    web.warm_up_models()
    import courses
    courses.ensure_synced()
    log.info("Course catalogue: %d courses", len(courses.list_courses()))
    yield


api = FastAPI(
    title="NEXORA API",
    version="2.0.0",
    description=(
        "Personalised learning content from a **local** language model, with every claim of the answer "
        "checked against a local knowledge base by a local NLI verifier. No hosted AI service is used.\n\n"
        "The learner's own input is analysed **separately** from the generated answer: a misleading "
        "question is flagged in `input_claim_analysis`, while `reliability_score` comes only from the "
        "answer's own verified claims.\n\n"
        "The web app is served from `/` by the same server."),
    lifespan=lifespan,
    openapi_tags=[
        {"name": "status", "description": "Is the server, its model and its verifier ready?"},
        {"name": "learning content", "description": "Personalised answers with their verification and reliability."},
        {"name": "analysis", "description": "Check a learner's statement or any answer text on its own."},
    ],
    responses=ERRORS,
)

api.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_credentials=True,
                   allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Content-Type"])


@api.exception_handler(RequestValidationError)
async def invalid_request(_request, exc):
    errors = [{"field": ".".join(str(p) for p in e["loc"] if p != "body" and not isinstance(p, int)),
               "message": "the request body is not valid JSON" if e["type"] == "json_invalid" else e["msg"]}
              for e in exc.errors()]
    first = errors[0] if errors else {"field": "", "message": "invalid request"}
    message = first["message"].removeprefix("Value error, ")
    return JSONResponse({"status": "error", "message": f"{first['field']}: {message}" if first["field"] else message,
                         "errors": errors}, status_code=422)


@api.exception_handler(StarletteHTTPException)
async def http_error(_request, exc):
    return JSONResponse({"status": "error", "message": str(exc.detail)}, status_code=exc.status_code)


@api.exception_handler(Exception)
async def unexpected(_request, exc):
    log.exception("Unhandled error")
    return JSONResponse({"status": "error", "message": web.client_message(exc, "handling this request")},
                        status_code=500)


@api.get("/health", tags=["status"], response_model=HealthResponse,
         summary="Server, model, verifier and knowledge base status")
def health(request: Request):
    return call_web_app(request, "GET", "/health")


@api.post("/generate", tags=["learning content"], response_model=GenerateResponse,
          summary="A personalised, verified answer (all three levels)")
def generate(body: GenerateRequest, request: Request):
    """
    Understands the question, retrieves evidence, writes the answer with the local model at
    beginner, intermediate and advanced level, extracts and verifies its claims, and scores its
    reliability. Takes from about a minute to several minutes on a small local model. Saved to the
    learner's history. At most 2 answers per learner and 4 per address are written at once (429).
    """
    preferences = (body.preferences or Preferences()).model_dump()
    return call_web_app(request, "POST", "/generate", {"topic": body.topic, "preferences": preferences})


@api.post("/adapt", tags=["learning content"], response_model=GenerateResponse,
          summary="The answer again, with a one-click adaptation")
def adapt(body: AdaptRequest, request: Request):
    """As /generate, with `adaptation` applied on top of the preferences (e.g. `simpler`, `story`)."""
    preferences = (body.preferences or Preferences()).model_dump()
    return call_web_app(request, "POST", "/adapt", {"topic": body.topic, "preferences": preferences,
                                                    "adaptation": body.adaptation})


@api.post("/analyze/input", tags=["analysis"], response_model=InputAnalysisResponse,
          summary="Analyse a learner's own statement")
def analyze_input(body: InputAnalysisRequest):
    """
    The wording signals of the statement (strong certainty such as "100% guaranteed" or "can never",
    absolute performance claims, appeals to authority) and, unless turned off, its claims checked
    against the knowledge base. Nothing is generated or saved.
    """
    wording = analyze_input_claim(body.text, body.text)
    evidence_check, note = None, ("Wording signals are a screening, not a fact check: they show "
                                  "how certain the statement sounds, not whether it is true.")
    if body.use_knowledge_base:
        nli = web.get_nli()
        if nli is None or not nli.is_installed():
            note += " The verifier is not installed, so the statement was not checked against evidence."
        else:
            import trust
            evidence_check = trust.verify_text(body.text, [], use_knowledge_base=True, nli=nli)
            note += " evidence_check shows what the knowledge base supports or contradicts."
    return InputAnalysisResponse(text=body.text, wording=wording, evidence_check=evidence_check, note=note)


@api.post("/analyze/content", tags=["analysis"], summary="Check any answer text for hallucinations")
def analyze_content(body: ContentAnalysisRequest, request: Request):
    """
    Extracts the text's claims and checks each against the given source context and the knowledge
    base: supported, contradicted, uncertain or not verifiable, with a verdict, a hallucination
    probability and the flagged spans (the same check as `POST /api/v1/verify`).
    """
    return call_web_app(request, "POST", "/api/v1/verify", body.model_dump())


# ------------------------------------------------------------
# /docs: THE PUBLIC API v1 TOO
# ------------------------------------------------------------
# /api/v1/* (PS2 /verify, PS4 /recommend, mastery, adaptive plan, health,
# ...) is answered by the Flask blueprint through the mount below: one
# handler per path, the same errors ({"error": ...}, 400 on a bad body) on
# both servers. FastAPI would not see those routes, so /docs would not show
# them; their specification is docs/openapi.yaml, merged here into the
# generated schema (paths and components; FastAPI's own entries win a name
# clash). Without the file or pyyaml, /docs shows the typed endpoints only.

OPENAPI_YAML = os.path.join(os.path.dirname(BACKEND), "docs", "openapi.yaml")


def documented_v1():
    """(paths, components) of docs/openapi.yaml for /api/v1, or ({}, {})."""
    try:
        import yaml
        with open(OPENAPI_YAML, encoding="utf-8") as handle:
            spec = yaml.safe_load(handle) or {}
    except Exception as exc:  # noqa: BLE001 - documentation never stops the server
        log.warning("docs/openapi.yaml not merged into /docs: %s", exc)
        return {}, {}
    paths = {p: item for p, item in (spec.get("paths") or {}).items() if p.startswith("/api/v1/")}
    return paths, spec.get("components") or {}


def openapi_schema():
    if api.openapi_schema:
        return api.openapi_schema
    from fastapi.openapi.utils import get_openapi
    schema = get_openapi(title=api.title, version=api.version, description=api.description,
                         routes=api.routes, tags=api.openapi_tags)
    paths, components = documented_v1()
    for path, item in paths.items():
        schema["paths"].setdefault(path, item)
    for section, entries in components.items():
        target = schema.setdefault("components", {}).setdefault(section, {})
        for name, value in (entries or {}).items():
            target.setdefault(name, value)
    api.openapi_schema = schema
    return schema


api.openapi = openapi_schema
api.openapi_tags = api.openapi_tags + [
    {"name": "PS2", "description": "Hallucination detection: POST /api/v1/verify (docs/openapi.yaml)."},
    {"name": "PS4", "description": "Personalised recommendations: /api/v1/recommend, mastery, adaptive plan."},
]


# everything else: the web app, unchanged (pages, streamed answers, accounts, courses, ...)
api.mount("/", WSGIMiddleware(web.app, workers=32))

app = api


if __name__ == "__main__":
    import uvicorn
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(api, host=os.environ.get("NEXORA_HOST", "127.0.0.1"),
                port=int(os.environ.get("NEXORA_FASTAPI_PORT", "8000")))
