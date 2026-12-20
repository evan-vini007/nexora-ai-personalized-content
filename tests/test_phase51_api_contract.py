"""Phase 51: the official PS2 / PS4 API contracts, over HTTP.

Every test runs through the Flask test client and, when httpx is installed,
through the FastAPI server (backend/fastapi_app.py) with starlette's
TestClient: the same /api/v1 handlers must answer the same way on both.

PS2  POST /api/v1/verify      {response_text, source_context?} ->
     {reliability_score, hallucination_probability, verdict (4 values), flagged_spans[{text, reason}]}
PS4  POST /api/v1/recommend   {student_id, top_k, context{current_topic?}} ->
     {student_id, generated_at (ISO-8601), recommendations[{content_id, title, score 0-1, reason}]}
     GET  /api/v1/students/{id}/mastery, GET /api/v1/students/{id}/adaptive-plan, GET /api/v1/health

A fake NLI and a small catalogue stand in for the models and the real data
(as in tests/test_phase19_ps2_ps4.py).
"""

import sys
import types
from datetime import datetime

import pytest

import api_v1
import app as app_module
import config
import content_index
import learner_store as store
import mastery
import recommender
import trust

try:
    import httpx  # noqa: F401  (starlette's TestClient needs it)
    from fastapi.testclient import TestClient
    HAVE_FASTAPI_CLIENT = True
except ImportError:  # pragma: no cover - depends on the environment
    HAVE_FASTAPI_CLIENT = False

OFFICIAL_VERDICTS = {"trustworthy", "partially_reliable", "misleading", "fabricated"}

CATALOG = {
    "topics": [
        {"topic_id": "vars", "name": "Variables", "subject": "Java", "prerequisites": [], "aliases": ["variables"]},
        {"topic_id": "loops", "name": "Loops", "subject": "Java", "prerequisites": ["vars"], "aliases": ["for loop"]},
        {"topic_id": "methods", "name": "Methods", "subject": "Java", "prerequisites": ["loops"],
         "aliases": ["functions"]},
        {"topic_id": "recursion", "name": "Recursion", "subject": "Java", "prerequisites": ["methods"],
         "aliases": ["recursion", "recursive", "base case"]},
        {"topic_id": "photo", "name": "Photosynthesis", "subject": "Biology", "prerequisites": [],
         "aliases": ["photosynthesis", "chloroplast"]},
    ],
    "content": [],
}
for _tid in ("vars", "loops", "methods", "recursion", "photo"):
    for _i, (_fmt, _d, _m) in enumerate([("video", 0.25, 8), ("exercise", 0.55, 20), ("article", 0.8, 15)], 1):
        CATALOG["content"].append({"content_id": f"{_tid}-{_i}", "title": f"{_tid} {_fmt}", "topic_id": _tid,
                                   "difficulty": _d, "level": "x", "format": _fmt, "duration_min": _m,
                                   "prerequisites": []})

CONTEXT = ["Photosynthesis takes place in the chloroplasts of plant cells. Oxygen is released as a by-product."]


class ContextNLI:
    """Entails what the premise says word for word; contradicts a planted false fact."""
    model_name, device, loaded = "fake-nli", "cpu", True

    def is_installed(self):
        return True

    def predict(self, pairs):
        rows = []
        for premise, hypothesis in pairs:
            h = hypothesis.rstrip(".").lower()
            pair = h + " " + premise.lower()
            if "mitochondria" in pair and "chloroplast" in pair:
                rows.append({"entailment": 0.01, "neutral": 0.02, "contradiction": 0.97})
            elif h in premise.lower():
                rows.append({"entailment": 0.98, "neutral": 0.01, "contradiction": 0.01})
            else:
                rows.append({"entailment": 0.05, "neutral": 0.9, "contradiction": 0.05})
        return rows


@pytest.fixture(autouse=True)
def fresh_store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    monkeypatch.setattr(config, "CATALOG_PATH", str(tmp_path / "none.json"))
    store._catalog_cache.update(topics=None, content=None)
    content_index._index.update(key=None)
    store.load_catalog(CATALOG)
    monkeypatch.setattr("api_v1.get_nli", lambda: ContextNLI())
    yield
    store._catalog_cache.update(topics=None, content=None)
    content_index._index.update(key=None)


class Reply:
    """One shape for both clients' responses."""

    def __init__(self, status, data, content_type):
        self.status, self.data, self.content_type = status, data, content_type


class FlaskClient:
    name = "flask"

    def __init__(self):
        self.client = app_module.app.test_client()

    def request(self, method, path, json=None, data=None, content_type=None):
        kwargs = {"json": json} if data is None else {"data": data, "content_type": content_type}
        r = self.client.open(path, method=method, **kwargs)
        return Reply(r.status_code, r.get_json(silent=True), r.headers.get("content-type", ""))


class FastAPIClient:
    name = "fastapi"

    def __init__(self):
        import fastapi_app
        self.client = TestClient(fastapi_app.api)

    def request(self, method, path, json=None, data=None, content_type=None):
        if data is None:
            r = self.client.request(method, path, json=json)
        else:
            r = self.client.request(method, path, content=data, headers={"content-type": content_type})
        try:
            payload = r.json()
        except ValueError:
            payload = None
        return Reply(r.status_code, payload, r.headers.get("content-type", ""))


CLIENTS = ["flask", pytest.param("fastapi", marks=pytest.mark.skipif(
    not HAVE_FASTAPI_CLIENT, reason="httpx is not installed: starlette's TestClient is unavailable"))]


@pytest.fixture(params=CLIENTS)
def client(request):
    return FlaskClient() if request.param == "flask" else FastAPIClient()


def post(client, path, body):
    return client.request("POST", path, json=body)


def get(client, path):
    return client.request("GET", path)


def is_probability(value):
    return isinstance(value, float) and 0.0 <= value <= 1.0


def assert_error(reply, status):
    assert reply.status == status, (reply.status, reply.data)
    assert reply.content_type.startswith("application/json")
    assert isinstance(reply.data, dict) and isinstance(reply.data.get("error"), str) and reply.data["error"]


def quiz(student, topic, *scores):
    store.upsert_student(student)
    for score in scores:
        store.add_assessment(student, topic, score, 10)
    mastery.refresh(student)


# ------------------------------------------------------------
# PS2: POST /api/v1/verify
# ------------------------------------------------------------

def assert_official_report(data):
    assert {"reliability_score", "hallucination_probability", "verdict", "flagged_spans"} <= set(data)
    assert is_probability(data["reliability_score"]), data["reliability_score"]
    assert is_probability(data["hallucination_probability"]), data["hallucination_probability"]
    assert data["verdict"] in OFFICIAL_VERDICTS
    assert isinstance(data["flagged_spans"], list)
    for span in data["flagged_spans"]:
        assert isinstance(span["text"], str) and isinstance(span["reason"], str)


def test_verify_supported_text_meets_the_contract(client):
    reply = post(client, "/api/v1/verify", {
        "response_text": "Photosynthesis takes place in the chloroplasts of plant cells.",
        "source_context": CONTEXT, "use_knowledge_base": False})
    assert reply.status == 200, reply.data
    assert_official_report(reply.data)
    assert reply.data["verdict"] == "trustworthy" and reply.data["scores_available"] is True
    assert reply.data["classification"] == "trustworthy"


def test_verify_contradicted_text_flags_the_span(client):
    reply = post(client, "/api/v1/verify", {
        "response_text": "Photosynthesis takes place in the mitochondria of plant cells. "
                         "Oxygen is released as a by-product.",
        "source_context": CONTEXT, "use_knowledge_base": False})
    assert reply.status == 200
    assert_official_report(reply.data)
    assert reply.data["verdict"] in ("misleading", "fabricated")
    assert any("mitochondria" in s["text"] and s["reason"] for s in reply.data["flagged_spans"])


@pytest.mark.parametrize("extra", [{}, {"source_context": None}, {"source_context": []}],
                         ids=["absent", "null", "empty"])
def test_source_context_is_optional_and_null_safe(client, extra):
    reply = post(client, "/api/v1/verify", {"response_text": "Photosynthesis takes place in the chloroplasts.",
                                            "use_knowledge_base": False, **extra})
    assert reply.status == 200, reply.data
    assert_official_report(reply.data)


def test_a_text_without_claims_keeps_the_contract(client):
    # trust calls this "unverifiable" with no scores: the API still answers the 4-value enum and numbers
    reply = post(client, "/api/v1/verify", {"response_text": "Hello! How are you today?",
                                            "use_knowledge_base": False})
    assert reply.status == 200
    assert_official_report(reply.data)
    if reply.data["classification"] == "unverifiable":
        assert reply.data["verdict"] == "partially_reliable"
    if not reply.data["scores_available"]:
        assert reply.data["score_note"]


def test_a_non_enum_verdict_is_mapped_and_kept_in_classification(client, monkeypatch):
    # the old trust.py: verdict "unverifiable", no scores, no classification
    def old_trust(text, context, **kwargs):
        return {"reliability_score": None, "hallucination_probability": None, "verdict": "unverifiable",
                "decision": "review", "claims_total": 2,
                "flagged_spans": [{"text": "A claim.", "reason": None, "type": "unverified"}]}
    monkeypatch.setattr(trust, "verify_text", old_trust)
    reply = post(client, "/api/v1/verify", {"response_text": "A claim. Another claim."})
    assert reply.status == 200
    assert_official_report(reply.data)
    assert reply.data["verdict"] == "partially_reliable" and reply.data["classification"] == "unverifiable"
    assert reply.data["reliability_score"] == 0.5 and reply.data["hallucination_probability"] == 0.5
    assert reply.data["scores_available"] is False and reply.data["decision"] == "review"
    assert reply.data["flagged_spans"][0]["reason"] == ""


def test_the_new_trust_fields_pass_through(client, monkeypatch):
    # the I-PS2 report: verdict official, classification five-way; both reach the client unchanged
    def new_trust(text, context, **kwargs):
        return {"reliability_score": 0.2, "hallucination_probability": 0.1, "verdict": "partially_reliable",
                "classification": "unverifiable", "decision": "review", "claims_total": 3,
                "citations": [{"text": "[1]", "kind": "numeric", "status": "unverified", "reason": "r",
                               "matched_source": None}],
                "methodology": {"calibrated": False, "note": "heuristic"},
                "flagged_spans": [{"text": "x", "reason": "y", "classification": "fact",
                                   "verification_verdict": "UNCERTAIN", "source_reference": None,
                                   "explanation": "e", "confidence": 0.4, "evidence": []}]}
    monkeypatch.setattr(trust, "verify_text", new_trust)
    data = post(client, "/api/v1/verify", {"response_text": "x"}).data
    assert data["classification"] == "unverifiable" and data["verdict"] == "partially_reliable"
    assert data["citations"][0]["kind"] == "numeric" and data["methodology"]["calibrated"] is False
    assert data["flagged_spans"][0]["verification_verdict"] == "UNCERTAIN"
    assert data["reliability_score"] == 0.2 and data["scores_available"] is True


@pytest.mark.parametrize("payload", [
    {}, {"response_text": ""}, {"response_text": "   "}, {"response_text": 42}, {"response_text": None},
    {"response_text": ["a"]}, {"response_text": "x" * 20001},
    {"response_text": "x", "source_context": [1]}, {"response_text": "x", "source_context": {"a": "b"}},
    {"response_text": "x", "source_context": 5}, {"response_text": "x", "source_context": ["p"] * 51},
    {"response_text": "x", "subject": 3},
    ["response_text"], "response_text", 7, None,
], ids=lambda p: repr(p)[:40])
def test_verify_rejects_wrong_types_with_a_json_400(client, payload):
    assert_error(post(client, "/api/v1/verify", payload), 400)


@pytest.mark.parametrize("data, content_type", [
    ("not json at all", "application/json"), ("{broken", "application/json"),
    ("response_text=hello", "application/x-www-form-urlencoded"), ("hello", "text/plain"),
])
def test_verify_rejects_a_body_that_is_not_json(client, data, content_type):
    assert_error(client.request("POST", "/api/v1/verify", data=data, content_type=content_type), 400)


def test_verify_without_a_verifier_is_a_json_503(client, monkeypatch):
    monkeypatch.setattr("api_v1.get_nli", lambda: None)
    assert_error(post(client, "/api/v1/verify", {"response_text": "A is B."}), 503)


# ------------------------------------------------------------
# PS4: POST /api/v1/recommend
# ------------------------------------------------------------

def assert_official_recommendations(data, student_id, top_k):
    assert {"student_id", "generated_at", "recommendations"} <= set(data)
    assert data["student_id"] == student_id
    when = datetime.fromisoformat(data["generated_at"])
    assert when.tzinfo is not None and when.utcoffset().total_seconds() == 0
    assert isinstance(data["recommendations"], list) and 0 < len(data["recommendations"]) <= top_k
    for item in data["recommendations"]:
        assert {"content_id", "title", "score", "reason"} <= set(item)
        assert isinstance(item["content_id"], str) and item["content_id"]
        assert isinstance(item["title"], str) and item["title"]
        assert is_probability(item["score"]), item["score"]
        assert isinstance(item["reason"], str) and item["reason"].strip(), item
    scores = [i["score"] for i in data["recommendations"]]
    assert all(0 <= s <= 1 for s in scores)


def test_recommend_meets_the_official_contract(client):
    quiz("api", "vars", 9)
    reply = post(client, "/api/v1/recommend", {"student_id": "api", "top_k": 5,
                                               "context": {"current_topic": "loops"}})
    assert reply.status == 200, reply.data
    assert_official_recommendations(reply.data, "api", 5)
    assert reply.data["known_student"] is True


@pytest.mark.parametrize("extra", [
    {}, {"context": None}, {"context": {}}, {"context": {"current_topic": None}},
    {"context": {"current_topic": ""}}, {"context": {"current_topic": "base case"}},
    {"top_k": None}, {"top_k": "3"}, {"top_k": 3.0}, {"top_k": 1}, {"top_k": 50},
], ids=lambda p: repr(p)[:50])
def test_recommend_optional_fields(client, extra):
    reply = post(client, "/api/v1/recommend", {"student_id": "demo-new", **extra})
    assert reply.status == 200, reply.data
    top_k = extra.get("top_k")
    assert_official_recommendations(reply.data, "demo-new", int(top_k) if top_k is not None else 5)
    assert reply.data["known_student"] is False


def test_a_numeric_student_id_is_taken_as_its_text(client):
    reply = post(client, "/api/v1/recommend", {"student_id": 1234, "top_k": 2})
    assert reply.status == 200 and reply.data["student_id"] == "1234"


@pytest.mark.parametrize("payload", [
    {}, {"student_id": ""}, {"student_id": "  "}, {"student_id": None}, {"student_id": ["a"]},
    {"student_id": {"id": "a"}}, {"student_id": True}, {"student_id": "x" * 201},
    {"student_id": "x", "top_k": 0}, {"student_id": "x", "top_k": 51}, {"student_id": "x", "top_k": -1},
    {"student_id": "x", "top_k": 2.5}, {"student_id": "x", "top_k": True}, {"student_id": "x", "top_k": "a"},
    {"student_id": "x", "top_k": [5]},
    {"student_id": "x", "context": []}, {"student_id": "x", "context": "loops"},
    {"student_id": "x", "context": {"current_topic": 5}}, {"student_id": "x", "context": {"current_topic": ["a"]}},
    {"student_id": "x", "context": {"current_topic": "t" * 201}},
    ["student_id"], "x", None,
], ids=lambda p: repr(p)[:40])
def test_recommend_rejects_wrong_types_with_a_json_400(client, payload):
    assert_error(post(client, "/api/v1/recommend", payload), 400)


def test_recommend_rejects_a_body_that_is_not_json(client):
    assert_error(client.request("POST", "/api/v1/recommend", data="student_id=x",
                                content_type="application/x-www-form-urlencoded"), 400)


def fake_recommendations(items, generated_at="2026-12-20T10:00:00+00:00"):
    def recommend(student_id, top_k, context):
        return {"student_id": student_id, "generated_at": generated_at, "recommendations": items}
    return recommend


@pytest.mark.parametrize("item", [
    {"content_id": "vars-1", "title": "t", "score": 0.5, "reason": ""},
    {"content_id": "vars-1", "title": "t", "score": 0.5, "reason": "   "},
    {"content_id": "vars-1", "title": "t", "score": 0.5},
    {"content_id": "vars-1", "title": "t", "score": 0.5, "reason": None},
    {"content_id": "vars-1", "title": "t", "score": 1.5, "reason": "r"},
    {"content_id": "vars-1", "title": "t", "score": -0.1, "reason": "r"},
    {"content_id": "vars-1", "title": "t", "score": "0.5", "reason": "r"},
    {"content_id": "vars-1", "title": "", "score": 0.5, "reason": "r"},
    {"title": "t", "score": 0.5, "reason": "r"},
], ids=["empty-reason", "blank-reason", "no-reason", "null-reason", "score>1", "score<0", "score-str",
        "no-title", "no-id"])
def test_a_recommendation_that_breaks_the_contract_is_never_sent(client, monkeypatch, item):
    # not dropped, not patched: the reply is a 500 that names the problem
    good = {"content_id": "loops-1", "title": "loops video", "score": 0.7, "reason": "Next after variables."}
    monkeypatch.setattr(recommender, "recommend", fake_recommendations([good, item]))
    reply = post(client, "/api/v1/recommend", {"student_id": "demo-x"})
    assert_error(reply, 500)
    assert reply.data["reason"] == "contract_violation" and "recommendations[1]" in reply.data["detail"]


def test_an_integer_score_is_sent_as_a_float_and_a_naive_time_gets_utc(client, monkeypatch):
    items = [{"content_id": "vars-1", "title": "t", "score": 1, "reason": "r"},
             {"content_id": "vars-2", "title": "t", "score": 0, "reason": "r"}]
    monkeypatch.setattr(recommender, "recommend", fake_recommendations(items, "2026-12-20T10:00:00"))
    data = post(client, "/api/v1/recommend", {"student_id": "demo-x"}).data
    assert [i["score"] for i in data["recommendations"]] == [1.0, 0.0]
    assert all(isinstance(i["score"], float) for i in data["recommendations"])
    assert data["generated_at"] == "2026-12-20T10:00:00+00:00"


def test_the_new_recommendation_fields_pass_through(client, monkeypatch):
    item = {"content_id": "vars-1", "title": "t", "score": 0.4, "reason": "r", "kind": "practice",
            "topic_id": "vars", "difficulty": 0.55, "format": "exercise", "factors": {"gap": 0.2}}
    def recommend(student_id, top_k, context):
        return {"student_id": student_id, "generated_at": "2026-12-20T10:00:00Z", "recommendations": [item],
                "ranking": {"model": "logistic", "version": "1"}}
    monkeypatch.setattr(recommender, "recommend", recommend)
    data = post(client, "/api/v1/recommend", {"student_id": "demo-x"}).data
    assert data["recommendations"][0]["kind"] == "practice" and data["recommendations"][0]["factors"] == {"gap": 0.2}
    assert data["ranking"] == {"model": "logistic", "version": "1"}
    assert datetime.fromisoformat(data["generated_at"]).utcoffset().total_seconds() == 0


# ------------------------------------------------------------
# PS4: MASTERY, HEALTH, PRIVACY
# ------------------------------------------------------------

def test_mastery_shape(client):
    quiz("api", "vars", 9)
    quiz("api", "recursion", 2, 3)
    reply = get(client, "/api/v1/students/api/mastery")
    assert reply.status == 200
    data = reply.data
    assert data["student_id"] == "api" and data["known_student"] is True
    assert datetime.fromisoformat(data["generated_at"]).tzinfo is not None
    assert {t["topic_id"] for t in data["topics"]} == {t["topic_id"] for t in CATALOG["topics"]}
    for topic in data["topics"]:
        assert 0 <= topic["mastery"] <= 1 and isinstance(topic["evidence"], int)
        assert topic["state"] in ("gap", "developing", "mastered", "not_assessed")
    assert "Recursion" in data["gaps"]
    assert {"gap_below", "mastered_at"} <= set(data["thresholds"])


def test_mastery_of_an_unknown_student_is_the_prior(client):
    data = get(client, "/api/v1/students/nobody/mastery").data
    assert data["known_student"] is False and all(t["evidence"] == 0 for t in data["topics"])


def test_health_shape(client):
    reply = get(client, "/api/v1/health")
    assert reply.status == 200
    data = reply.data
    assert data["status"] in ("ok", "degraded") and data["service"] == "nexora"
    assert datetime.fromisoformat(data["time"]).tzinfo is not None
    assert {"verifier", "generator", "knowledge_base", "learner_store", "courses"} <= set(data["components"])
    for component in data["components"].values():
        assert component["status"] in ("ok", "degraded", "unavailable", "error")


@pytest.mark.parametrize("other", ["user-someone-else", "guest-abc123"])
@pytest.mark.parametrize("method, path", [
    ("GET", "/api/v1/students/{id}/mastery"),
    ("GET", "/api/v1/students/{id}/adaptive-plan"),
    ("POST", "/api/v1/recommend"),
])
def test_another_accounts_student_is_forbidden(client, other, method, path):
    if method == "POST":
        reply = post(client, path, {"student_id": other, "top_k": 3})
    else:
        reply = get(client, path.format(id=other))
    assert_error(reply, 403)


def test_the_own_learner_is_allowed(client):
    reply = post(client, "/api/v1/recommend", {"student_id": config.LOCAL_STUDENT_ID, "top_k": 2})
    assert reply.status == 200 and reply.data["student_id"] == config.LOCAL_STUDENT_ID


# ------------------------------------------------------------
# PS4: GET /api/v1/students/{id}/adaptive-plan
# ------------------------------------------------------------

def test_adaptive_plan_is_501_without_the_planner(client, monkeypatch):
    monkeypatch.setitem(sys.modules, "adaptive", None)        # "import adaptive" fails
    reply = get(client, "/api/v1/students/demo-x/adaptive-plan")
    assert_error(reply, 501)
    assert reply.data["reason"] == "not_implemented"


@pytest.fixture
def fake_adaptive(monkeypatch):
    calls = []

    def plan(student_id, goal_topic=None):
        calls.append((student_id, goal_topic))
        return {"student_id": student_id, "generated_at": "2026-12-20T10:00:00", "diagnostic_needed": False,
                "diagnostic": [], "gaps": ["methods"],
                "sequence": [{"topic_id": "methods", "action": "reinforce", "reason": "weak", "mastery": 0.3},
                             {"topic_id": "recursion", "action": "learn", "reason": "goal", "mastery": None}],
                "next": []}

    module = types.ModuleType("adaptive")
    module.plan = plan
    monkeypatch.setitem(sys.modules, "adaptive", module)
    return calls


@pytest.mark.parametrize("query, goal_topic", [
    ("", None), ("?goal=recursion", "recursion"), ("?goal=base%20case", "recursion"), ("?goal=%20%20", None),
])
def test_adaptive_plan_calls_the_planner(client, fake_adaptive, query, goal_topic):
    reply = get(client, f"/api/v1/students/demo-x/adaptive-plan{query}")
    assert reply.status == 200, reply.data
    assert fake_adaptive == [("demo-x", goal_topic)]
    data = reply.data
    assert data["student_id"] == "demo-x" and data["generated_at"] == "2026-12-20T10:00:00+00:00"
    assert {"diagnostic_needed", "diagnostic", "gaps", "sequence", "next"} <= set(data)
    assert all(s["action"] in ("learn", "reinforce", "skip", "advance") for s in data["sequence"])


def test_adaptive_plan_rejects_an_unknown_or_overlong_goal(client, fake_adaptive):
    assert_error(get(client, "/api/v1/students/demo-x/adaptive-plan?goal=zzqxv%20wplk"), 404)
    assert_error(get(client, "/api/v1/students/demo-x/adaptive-plan?goal=" + "a" * 201), 400)
    assert fake_adaptive == []


class BrokenAdaptive:
    """A meta-path finder: adaptive.py exists but its own import of a dependency fails."""

    def find_spec(self, name, path=None, target=None):
        if name == "adaptive":
            raise ModuleNotFoundError("No module named 'missing_dependency'", name="missing_dependency")
        return None


def test_a_broken_planner_is_a_real_error_not_a_501(monkeypatch):
    monkeypatch.delitem(sys.modules, "adaptive", raising=False)
    monkeypatch.setattr(sys, "meta_path", [BrokenAdaptive()] + sys.meta_path)
    monkeypatch.setitem(app_module.app.config, "PROPAGATE_EXCEPTIONS", True)
    with pytest.raises(ModuleNotFoundError):
        app_module.app.test_client().get("/api/v1/students/demo-x/adaptive-plan")


# ------------------------------------------------------------
# ONE HANDLER PER OFFICIAL PATH
# ------------------------------------------------------------

def flask_rules(path):
    return [r for r in app_module.app.url_map.iter_rules() if r.rule == path]


def test_each_official_path_has_one_flask_handler():
    for path, method in [("/api/v1/health", "GET"), ("/api/v1/verify", "POST"), ("/api/v1/recommend", "POST"),
                         ("/api/v1/students/<student_id>/mastery", "GET"),
                         ("/api/v1/students/<student_id>/adaptive-plan", "GET"), ("/health", "GET")]:
        rules = [r for r in flask_rules(path) if method in r.methods]
        assert len(rules) == 1, (path, rules)
    assert flask_rules("/api/v1/health")[0].endpoint == "api_v1.health"


@pytest.mark.skipif(not HAVE_FASTAPI_CLIENT, reason="httpx is not installed")
def test_fastapi_leaves_the_official_v1_paths_to_the_flask_blueprint():
    import fastapi_app
    from fastapi.routing import APIRoute
    typed = {r.path for r in fastapi_app.api.routes if isinstance(r, APIRoute)}
    # /health is FastAPI's typed endpoint (it runs app.py's /health view); /api/v1/* only the blueprint
    assert "/health" in typed
    assert not {p for p in typed if p.startswith("/api/v1")}
    via_fastapi = TestClient(fastapi_app.api).get("/api/v1/health").json()
    via_flask = app_module.app.test_client().get("/api/v1/health").get_json()
    assert set(via_fastapi) == set(via_flask) == {"status", "service", "version", "time", "components"}


@pytest.mark.skipif(not HAVE_FASTAPI_CLIENT, reason="httpx is not installed")
def test_fastapi_analyze_content_gets_the_official_verdict_too(monkeypatch):
    import fastapi_app
    monkeypatch.setattr(trust, "verify_text", lambda text, context, **kw: {
        "reliability_score": None, "hallucination_probability": None, "verdict": "unverifiable",
        "claims_total": 0, "flagged_spans": []})
    data = TestClient(fastapi_app.api).post("/analyze/content", json={"response_text": "Hello."}).json()
    assert data["verdict"] == "partially_reliable" and data["classification"] == "unverifiable"
    assert data["reliability_score"] == 1.0 and data["hallucination_probability"] == 0.0


def test_api_constants_match_the_contract():
    assert set(api_v1.OFFICIAL_VERDICTS) == OFFICIAL_VERDICTS
