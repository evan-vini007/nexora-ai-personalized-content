"""The FastAPI server (backend/fastapi_app.py): typed endpoints with
validation and consistent errors, the same pipeline as the web app, and the
web app itself mounted under it.

The brief's Tests 1-7 are here with the rule-based backend and a fake
verifier (unit tests never need a model server); the same tests with the
real local models are run by tools/check_fastapi.py.
"""

import json

import pytest
from fastapi.testclient import TestClient

import app as web
import fastapi_app
from hallucination import analyze_input_claim

MISLEADING = "Java recursion is 100% guaranteed to be faster than loops and can never cause memory problems."


@pytest.fixture()
def api():
    return TestClient(fastapi_app.api)


def generate(api, topic, preferences=None, route="/generate", **extra):
    body = {"topic": topic, **extra}
    if preferences is not None:
        body["preferences"] = preferences
    return api.post(route, json=body)


def shown(body):
    """The variant of the level the learner asked for."""
    return body["variants"][body["selected_level"]]


def topic_of(body):
    understanding = body.get("understanding") or shown(body).get("understanding") or {}
    return f"{understanding.get('subject', '')} {understanding.get('domain', '')}".lower()


def answer_text(body):
    return str((shown(body).get("content") or {}).get("content") or "").lower()


# ------------------------------------------------------------
# TEST 1 - A NORMAL QUESTION
# ------------------------------------------------------------

def test_1_a_normal_question(api):
    reply = generate(api, "What is recursion in Java?", {"level": "beginner", "style": "simple"})
    assert reply.status_code == 200, reply.json()
    body = reply.json()
    assert body["status"] == "success" and body["topic"] == "What is recursion in Java?"
    assert "recursion" in topic_of(body) and "recursion" in answer_text(body)
    assert body["preferences"]["level"] == "beginner" and body["preferences"]["style"] == "simple"
    # a question makes no claim of its own; the answer has its own analysis
    assert body["input_claim_analysis"]["claim_detected"] is False
    assert "reliability" in shown(body) and "claims" in shown(body)


# ------------------------------------------------------------
# TEST 2 - AN EXAGGERATED INPUT CLAIM
# ------------------------------------------------------------

def test_2_an_exaggerated_claim_is_flagged_apart_from_the_answer(api):
    reply = generate(api, MISLEADING)
    assert reply.status_code == 200, reply.json()
    body = reply.json()

    # the input: flagged for its wording
    flagged = body["input_claim_analysis"]
    assert flagged["claim_detected"] is True and flagged["risk"] in ("MEDIUM", "HIGH")
    issues = " ".join(flagged["issues"]).lower()
    assert "strong certainty" in issues and "absolute performance" in issues

    # the topic stays Java recursion, and the answer is about it
    assert "recursion" in topic_of(body) and "recursion" in answer_text(body)

    # the answer's reliability is its own: computed from its claims, not from the input's risk
    variant = shown(body)
    assert body["reliability_score"] == variant["reliability"]["reliability_score"]
    assert body["risk_level"] == variant["reliability"]["risk_level"]
    assert "input_claim_analysis" not in variant["reliability"]


def test_2_the_input_analysis_alone(api):
    reply = api.post("/analyze/input", json={"text": MISLEADING, "use_knowledge_base": False})
    assert reply.status_code == 200
    body = reply.json()
    assert body["wording"]["claim_detected"] is True and body["wording"]["risk"] in ("MEDIUM", "HIGH")
    assert body["evidence_check"] is None and "not a fact check" in body["note"]


# ------------------------------------------------------------
# TEST 3 - AN UNRELATED TOPIC
# ------------------------------------------------------------

def test_3_another_topic_is_not_switched(api):
    reply = generate(api, "Explain machine learning.")
    # without the local model, a topic the offline notes do not cover is a clear 503, never a crash
    assert reply.status_code in (200, 503), reply.json()
    body = reply.json()
    if reply.status_code == 200:
        assert "machine learning" in topic_of(body) and "recursion" not in answer_text(body)
    else:
        assert body["status"] == "error" and "model" in body["message"].lower()


# ------------------------------------------------------------
# TEST 4 - EMPTY AND INVALID INPUT
# ------------------------------------------------------------

@pytest.mark.parametrize("body, field", [
    ({}, "topic"), ({"topic": ""}, "topic"), ({"topic": "   \n "}, "topic"), ({"topic": None}, "topic"),
    ({"topic": "x" * 2001}, "topic"),
    ({"topic": "Q?", "preferences": {"level": "expert"}}, "preferences.level"),
    ({"topic": "Q?", "preferences": {"style": "dance"}}, "preferences.style"),
    ({"topic": "Q?", "preferences": {"interests": ["Sports"] * 14}}, "preferences.interests"),
    ({"topic": "Q?", "preferences": "beginner"}, "preferences"),
])
def test_4_invalid_requests_get_a_clear_422(api, body, field):
    reply = api.post("/generate", json=body)
    assert reply.status_code == 422
    data = reply.json()
    assert data["status"] == "error" and data["message"].startswith(field)
    assert data["errors"][0]["field"] == field


def test_4_a_body_that_is_not_json(api):
    reply = api.post("/generate", content="topic=recursion", headers={"Content-Type": "application/json"})
    assert reply.status_code == 422 and reply.json()["message"] == "the request body is not valid JSON"


def test_4_the_web_app_refuses_an_overlong_question_too():
    reply = web.app.test_client().post("/generate", json={"topic": "x" * 2001})
    assert reply.status_code == 400 and "2000 characters" in reply.get_json()["message"]


def test_4_an_unknown_adaptation(api):
    reply = api.post("/adapt", json={"topic": "What is recursion?", "adaptation": "louder"})
    assert reply.status_code == 422 and reply.json()["errors"][0]["field"] == "adaptation"


# ------------------------------------------------------------
# TEST 5 - MISSING PREFERENCES
# ------------------------------------------------------------

@pytest.mark.parametrize("preferences", [None, {}, {"level": None, "style": None}])
def test_5_missing_preferences_take_the_defaults(api, preferences):
    reply = generate(api, "What is inheritance in Java?", preferences)
    assert reply.status_code == 200, reply.json()
    assert reply.json()["preferences"] == {"level": "beginner", "style": "simple", "interests": []}


# ------------------------------------------------------------
# TEST 6 - DIFFERENT LEARNERS
# ------------------------------------------------------------

@pytest.mark.parametrize("sent, expected", [
    ({"level": "beginner", "style": "simple"}, ("beginner", "simple")),
    ({"level": "intermediate", "style": "story"}, ("intermediate", "story-based")),
    ({"level": "advanced", "style": "visual"}, ("advanced", "visual")),
    ({"level": "Intermediate", "style": "Practical", "interests": ["Sports"]}, ("intermediate", "practical")),
    ({"level": "basic", "style": "story based"}, ("beginner", "story-based")),
])
def test_6_each_learner_gets_their_level_and_style(api, sent, expected):
    reply = generate(api, "What is inheritance in Java?", sent)
    assert reply.status_code == 200, reply.json()
    body = reply.json()
    level, style = expected
    assert body["preferences"]["level"] == level and body["preferences"]["style"] == style
    assert body["selected_level"] == level
    assert set(body["variants"]) == {"beginner", "intermediate", "advanced"}
    assert all(v["status"] == "ready" for v in body["variants"].values())
    if sent.get("interests"):
        assert body["preferences"]["interests"] == sent["interests"]


def test_6_adapt_applies_its_change(api):
    reply = generate(api, "What is inheritance in Java?", {"level": "advanced", "style": "visual"},
                     route="/adapt", adaptation="simpler")
    assert reply.status_code == 200, reply.json()
    assert reply.json()["preferences"]["level"] == "beginner" and reply.json()["preferences"]["style"] == "simple"


# ------------------------------------------------------------
# TEST 7 - SUSPICIOUS CONTENT, CHECKED ON ITS OWN
# ------------------------------------------------------------

class ContextNLI:
    """Entails what the premise says word for word; contradicts a planted false fact."""
    model_name, device, loaded = "fake-nli", "cpu", True

    def is_installed(self):
        return True

    def predict(self, pairs):
        rows = []
        for premise, hypothesis in pairs:
            h = hypothesis.rstrip(".").lower()
            if "mitochondria" in (h + premise.lower()) and "chloroplast" in (h + premise.lower()):
                rows.append({"entailment": 0.01, "neutral": 0.02, "contradiction": 0.97})
            elif h in premise.lower():
                rows.append({"entailment": 0.98, "neutral": 0.01, "contradiction": 0.01})
            else:
                rows.append({"entailment": 0.05, "neutral": 0.9, "contradiction": 0.05})
        return rows


CONTEXT = ["Photosynthesis takes place in the chloroplasts of plant cells. Oxygen is released as a by-product."]


def test_7_a_contradicted_claim_in_content_is_flagged(api, monkeypatch):
    monkeypatch.setattr("api_v1.get_nli", lambda: ContextNLI())
    reply = api.post("/analyze/content", json={
        "response_text": "Photosynthesis takes place in the mitochondria of plant cells.",
        "source_context": CONTEXT, "use_knowledge_base": False})
    assert reply.status_code == 200
    body = reply.json()
    assert body["verdict"] in ("misleading", "fabricated")
    assert any(s["type"] == "contradicted" and "mitochondria" in s["text"] for s in body["flagged_spans"])


def test_7_supported_content_is_not_flagged(api, monkeypatch):
    monkeypatch.setattr("api_v1.get_nli", lambda: ContextNLI())
    reply = api.post("/analyze/content", json={
        "response_text": "Photosynthesis takes place in the chloroplasts of plant cells.",
        "source_context": CONTEXT, "use_knowledge_base": False})
    assert reply.status_code == 200 and reply.json()["verdict"] == "trustworthy"
    assert reply.json()["flagged_spans"] == []


def test_7_content_analysis_without_a_verifier_is_a_clear_503(api, monkeypatch):
    monkeypatch.setattr("api_v1.get_nli", lambda: None)
    reply = api.post("/analyze/content", json={"response_text": "A is B."})
    assert reply.status_code == 503 and reply.json()["status"] == "error"


@pytest.mark.parametrize("text, issue", [
    ("Python is always the fastest language for every task.", "strong certainty"),
    ("Experts agree that this method is the best.", "experts"),
    ("Recursion is 100% faster than iteration in every case.", "absolute performance"),
])
def test_7_suspicious_wording_is_screened(text, issue):
    result = analyze_input_claim(text, text)
    assert result["claim_detected"] and issue in " ".join(result["issues"]).lower()


@pytest.mark.parametrize("text", [
    "What is recursion in Java?",
    "Recursion can be slower than iteration because each call adds a stack frame.",
    # questions ask, they do not claim
    "Is recursion always faster than loops?",
    "Can a stack overflow never happen in Java?",
    # "completely" alone is not certainty
    "Arrays and linked lists are completely different structures.",
])
def test_7_ordinary_wording_is_not_flagged(text):
    assert analyze_input_claim(text, text)["issues"] == []


@pytest.mark.parametrize("text, issue", [
    # found by the audit: missed before
    ("Experts agree that recursion is better.", "experts"),
    ("Research has shown that loops are slower.", "experts"),
    ("Everyone knows Python is slow.", "experts"),
    ("This algorithm is 100% correct.", "numerical"),                # "%" then a space
    ("Recursion is always faster, right?", "strong certainty"),       # a tagged statement still asserts
    ("This code is completely safe.", "strong certainty"),
])
def test_7_wording_the_screen_used_to_miss(text, issue):
    assert issue in " ".join(analyze_input_claim(text, text)["issues"]).lower()


def test_7_the_misleading_example_gets_all_its_signals():
    issues = " ".join(analyze_input_claim(MISLEADING, MISLEADING)["issues"]).lower()
    assert "strong certainty" in issues and "absolute performance" in issues and "numerical" in issues


# ------------------------------------------------------------
# FALSE ALARMS FOUND IN THE REAL-MODEL RUN (tools/check_fastapi.py)
# ------------------------------------------------------------
# Correct answers were called "misleading" by one wrongly flagged sentence.

def test_an_exclamation_is_not_a_claim():
    import claims
    assert claims.skip_reason("That's recursion in action!", "") == "exclamation"
    assert claims.skip_reason("And there you have it!", "") is not None
    # a factual sentence ending in "!" is still checked
    assert claims.skip_reason("Java recursion is not always faster than a loop!", "") is None


class AlwaysContradicts:
    model_name, device, loaded = "fake-nli", "cpu", True

    def is_installed(self):
        return True

    def predict(self, pairs):
        return [{"entailment": 0.0, "neutral": 0.01, "contradiction": 0.99} for _ in pairs]


def test_labelled_claims_about_different_things_do_not_contradict():
    import verification
    claims = [
        {"id": "c1", "text": "Overfitting: The model might perform well on the training data but poorly on new data."},
        {"id": "c2", "text": "Underfitting: The model is too simple to capture the patterns in the data."},
        {"id": "c3", "text": "This happens when the model is too complex and learns the noise in the data."},
        {"id": "c4", "text": "Method Overloading: Methods share a name but have different parameter lists."},
        {"id": "c5", "text": "Method Overriding: Methods share a name and have the same parameter list."},
    ]
    assert verification.check_consistency(claims, AlwaysContradicts()) == []


def test_claims_about_the_same_thing_are_still_compared():
    import verification
    claims = [
        {"id": "c1", "text": "Overfitting: The model learns the noise in the training data instead of the patterns."},
        {"id": "c2", "text": "Overfitting happens when the model learns only the patterns and none of the noise."},
    ]
    conflicts = verification.check_consistency(claims, AlwaysContradicts())
    assert [(c["a"], c["b"]) for c in conflicts] == [("c1", "c2")]


needs_jdk = pytest.mark.skipif(not __import__("shutil").which("javac"), reason="no JDK")

SPORT = "```java\npublic class Sport {\n    protected String name;\n    public Sport(String name) { this.name = name; }\n}\n```\n"


@needs_jdk
def test_a_java_block_may_use_a_class_from_an_earlier_block():
    import code_check
    football = "```java\npublic class Football extends Sport {\n    public Football(String n) { super(n); }\n}\n```\n"
    blocks = code_check.check_code(SPORT + "Then:\n" + football)
    assert blocks[0]["compiled"]["ok"] is True
    assert blocks[1]["compiled"]["ok"] is True and "earlier code blocks" in blocks[1]["compiled"]["detail"]


@needs_jdk
def test_a_java_block_with_a_real_missing_class_still_fails():
    import code_check
    broken = "```java\npublic class Cricket extends Game {\n    public Cricket() { }\n}\n```\n"
    blocks = code_check.check_code(SPORT + broken)
    assert blocks[1]["compiled"]["ok"] is False and "cannot find symbol" in blocks[1]["compiled"]["detail"]


def test_code_that_reads_its_own_data_file_is_not_wrong():
    import code_check
    import deterministic
    blocks = code_check.check_code("```python\nimport pandas as pd\ndf = pd.read_csv('customer_reviews.csv')\n"
                                   "print(df.head())\n```")
    block = blocks[0]
    if block["executed"] and "No module named" in (block["executed"].get("error") or ""):
        pytest.skip("pandas is not installed")
    assert block["status"] == "not_run" and "customer_reviews.csv" in block["summary"]
    claim = deterministic.code_claims(blocks)[0]
    assert claim["status"] != "CONTRADICTED"


def test_a_real_runtime_error_still_fails():
    import code_check
    import deterministic
    blocks = code_check.check_code("```python\ndef ratio(a, b):\n    return a / b\nprint(ratio(1, 0))\n```")
    assert blocks[0]["status"] == "failed"
    assert deterministic.code_claims(blocks)[0]["status"] == "CONTRADICTED"


@pytest.mark.parametrize("claim, names", [
    ("Python was created by James Gosling and first released in 1975.", ["Python"]),
    ("The Pacific Ocean is the smallest ocean on Earth.", ["Pacific Ocean", "Pacific"]),
    ("In 1991, Python was released.", ["Python"]),
    # found by the PS2 regression: a pronoun first names no subject
    # ("Its running time is O(n squared)" fetched the article "Running")
    ("Its running time is O(n squared).", []),
    ("It compares the target with the middle element.", []),
])
def test_the_subject_whose_article_is_looked_up(claim, names):
    import verification
    assert verification.subject_names(claim) == names


def test_the_subjects_article_reaches_the_verifier():
    import verification

    class LeadOnlyNLI:
        """Entails the claim only from the article's opening."""
        model_name, device, loaded = "fake-nli", "cpu", True

        def is_installed(self):
            return True

        def predict(self, pairs):
            return [{"entailment": 0.95, "neutral": 0.04, "contradiction": 0.01} if "Guido" in p
                    else {"entailment": 0.02, "neutral": 0.96, "contradiction": 0.02} for p, _ in pairs]

    lead = {"chunk_id": "lead", "doc_id": "py", "title": "Python (programming language)", "heading": "",
            "text": "Python is a programming language. It was made by Guido van Rossum in 1991.",
            "source_label": "Simple English Wikipedia", "origin": "wikipedia", "url": "", "license": ""}
    asked = []

    def title_search(name, query, k=3):
        asked.append(name)
        return [lead] if name == "Python" else []

    data = {"claims": [{"id": "c1", "text": "Python was created by Guido van Rossum in 1991.", "signals": {}}]}
    verification.verify_claims(data, [], LeadOnlyNLI(), search=lambda q, k=5, min_coverage=None: [],
                               title_search=title_search)
    assert asked == ["Python"] and data["claims"][0]["status"] == "SUPPORTED"


def test_a_story_based_answer_without_a_story_is_revised():
    import prompts
    understanding = {"intent": "definition"}
    plain = "Recursion is when a function calls itself. " * 30
    problems = prompts.unmet_requirements(plain, understanding, {"level": "beginner", "style": "story-based"})
    assert any("no story" in p for p in problems)
    told = "### A Quick Story\nMaya stacked boxes...\n\n" + plain
    assert not any("no story" in p for p in prompts.unmet_requirements(
        told, understanding, {"level": "beginner", "style": "story-based"}))
    # other styles are not asked for a story
    assert not any("no story" in p for p in prompts.unmet_requirements(
        plain, understanding, {"level": "beginner", "style": "simple"}))


# ------------------------------------------------------------
# THE WEB APP UNDER FASTAPI
# ------------------------------------------------------------

def test_the_web_app_is_served_through_fastapi(api):
    page = api.get("/")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert api.get("/api/v1/courses").json()["courses"]
    assert api.get("/history").status_code == 200


def test_a_streamed_answer_comes_through_the_mount(api):
    with api.stream("POST", "/generate/stream", json={"topic": "What is inheritance in Java?",
                                                      "preferences": {"level": "beginner"}}) as reply:
        assert reply.status_code == 200 and "text/event-stream" in reply.headers["content-type"]
        events = [line.split(":", 1)[1].strip() for line in reply.iter_lines() if line.startswith("event:")]
    assert events[0] == "started" and "variant" in events and events[-1] == "result"


def test_the_api_is_documented(api):
    schema = api.get("/openapi.json").json()
    assert {"/health", "/generate", "/adapt", "/analyze/input", "/analyze/content"} <= set(schema["paths"])
    generate_doc = schema["paths"]["/generate"]["post"]
    assert generate_doc["tags"] == ["learning content"] and "422" in generate_doc["responses"]
    assert api.get("/docs").status_code == 200


@pytest.mark.real_identity
def test_typed_endpoints_keep_the_browsers_learner():
    # found by the browser tests: the typed endpoints made every call a new guest
    # (Flask's test client dropped the Cookie header) and replaced the browser's session
    browser = TestClient(fastapi_app.api, base_url="http://127.0.0.1:8000")
    browser.get("/api/v1/auth/me")
    guest = browser.get("/api/v1/auth/me").json()
    assert browser.post("/api/v1/courses/object-oriented-programming/enroll").status_code in (200, 201)
    browser.get("/health")
    assert browser.post("/generate", json={"topic": "What is inheritance in Java?"}).status_code == 200
    me = browser.get("/api/v1/auth/me").json()
    assert me["authenticated"] == guest["authenticated"] and me["guest_has_data"] is True
    assert [c["course_id"] for c in browser.get("/api/v1/me/courses").json()["courses"]] == ["object-oriented-programming"]
    assert len(browser.get("/history").json()["items"]) == 1
    # another browser is another learner
    other = TestClient(fastapi_app.api, base_url="http://127.0.0.1:8000")
    assert other.get("/api/v1/me/courses").json()["courses"] == []


def test_health_has_the_same_fields_as_the_web_app(api):
    assert set(api.get("/health").json()) == set(web.app.test_client().get("/health").get_json())


def test_the_job_limit_answers_429_through_fastapi(api, monkeypatch):
    import cancellation
    import config
    import identity
    monkeypatch.setattr(config, "MAX_JOBS_PER_LEARNER", 1)
    with identity.acting_as(config.LOCAL_STUDENT_ID):
        job = cancellation.register(cancellation.CancelToken(), "elsewhere")
    try:
        reply = generate(api, "What is inheritance in Java?")
        assert reply.status_code == 429 and reply.json()["status"] == "error"
    finally:
        cancellation.release(job)


def test_cors_allows_the_local_app_only(api):
    allowed = api.options("/generate", headers={"Origin": "http://localhost:8000", "Access-Control-Request-Method": "POST"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:8000"
    other = api.options("/generate", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert other.headers.get("access-control-allow-origin") != "https://evil.example"


def test_responses_are_json_with_a_status(api):
    for reply in (api.get("/health"), api.post("/generate", json={})):
        assert reply.headers["content-type"].startswith("application/json")
        assert json.loads(reply.text)["status"] in ("success", "error")
