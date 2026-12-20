"""Phase 51: docs/openapi.yaml documents the API that exists.

- the YAML parses, and every /api/v1 route of api_v1.py (path and method)
  is in it; every documented /api/v1 path of api_v1.py exists
- the official PS2 / PS4 endpoints have full request and response schemas
  with the contract's required fields and enums, and examples
- every $ref resolves
- FastAPI's /docs (/openapi.json) shows the same /api/v1 specification
"""

import os
import re

import pytest

yaml = pytest.importorskip("yaml", reason="pyyaml is not installed: docs/openapi.yaml cannot be parsed")

import api_v1  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC_PATH = os.path.join(ROOT, "docs", "openapi.yaml")
METHODS = {"get", "post", "put", "delete", "patch"}


@pytest.fixture(scope="module")
def spec():
    with open(SPEC_PATH, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def shape(path):
    """A path with its parameter names erased: /a/<x>/b and /a/{y}/b are the same route."""
    return re.sub(r"\{[^}]+\}", "{}", re.sub(r"<(?:[^:>]+:)?[^>]+>", "{}", path))


def blueprint_routes():
    from flask import Flask
    app = Flask("openapi-check")
    app.register_blueprint(api_v1.api)
    routes = set()
    for rule in app.url_map.iter_rules():
        if rule.rule.startswith("/api/v1/"):
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                routes.add((shape(rule.rule), method.lower()))
    return routes


def documented(spec):
    return {(shape(p), m) for p, item in spec["paths"].items() for m in item if m in METHODS}


def resolve(spec, ref):
    assert ref.startswith("#/"), ref
    node = spec
    for part in ref[2:].split("/"):
        assert part in node, f"unresolved $ref {ref}"
        node = node[part]
    return node


def refs(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref":
                yield value
            else:
                yield from refs(value)
    elif isinstance(node, list):
        for value in node:
            yield from refs(value)


def schema_of(spec, node):
    return resolve(spec, node["$ref"]) if "$ref" in node else node


def test_the_yaml_parses(spec):
    assert spec["openapi"].startswith("3.") and spec["paths"]


def test_every_api_v1_route_is_documented(spec):
    missing = blueprint_routes() - documented(spec)
    assert not missing, f"routes of api_v1.py missing from docs/openapi.yaml: {sorted(missing)}"


def test_every_documented_blueprint_path_exists(spec):
    # auth routes come from accounts.py, not the blueprint: compare with the whole Flask app
    import app as app_module
    real = set()
    for rule in app_module.app.url_map.iter_rules():
        for method in rule.methods - {"HEAD", "OPTIONS"}:
            real.add((shape(rule.rule), method.lower()))
    extra = {r for r in documented(spec) if r[0].startswith("/api/v1/")} - real
    assert not extra, f"documented but not served: {sorted(extra)}"


def test_every_ref_resolves(spec):
    for ref in refs(spec):
        resolve(spec, ref)


def test_path_parameters_are_declared(spec):
    for path, item in spec["paths"].items():
        names = set(re.findall(r"\{([^}]+)\}", path))
        if not names:
            continue
        for method, operation in item.items():
            if method not in METHODS:
                continue
            declared = {schema_of(spec, p)["name"] for p in item.get("parameters", []) + operation.get("parameters", [])
                        if schema_of(spec, p).get("in") == "path"}
            assert names <= declared, (path, method, names - declared)


def test_verify_is_fully_specified(spec):
    operation = spec["paths"]["/api/v1/verify"]["post"]
    request = schema_of(spec, operation["requestBody"]["content"]["application/json"]["schema"])
    assert request["required"] == ["response_text"]
    assert request["properties"]["source_context"]["items"] == {"type": "string"}
    assert operation["requestBody"]["content"]["application/json"]["examples"]

    response = operation["responses"]["200"]["content"]["application/json"]
    report = schema_of(spec, response["schema"])
    assert set(report["required"]) == {"reliability_score", "hallucination_probability", "verdict", "flagged_spans"}
    props = report["properties"]
    assert set(props["verdict"]["enum"]) == set(api_v1.OFFICIAL_VERDICTS)
    assert set(props["classification"]["enum"]) == set(api_v1.OFFICIAL_VERDICTS) | {"unverifiable"}
    assert set(props["decision"]["enum"]) == {"accept", "review", "reject"}
    for score in ("reliability_score", "hallucination_probability"):
        assert props[score]["type"] == "number" and not props[score].get("nullable")
        assert (props[score]["minimum"], props[score]["maximum"]) == (0, 1)
    assert {"citations", "methodology", "claims"} <= set(props)

    span = schema_of(spec, props["flagged_spans"]["items"])
    assert set(span["required"]) == {"text", "reason"}
    assert {"classification", "verification_verdict", "type", "severity", "start", "end", "sentence", "evidence",
            "source_reference", "explanation", "confidence"} <= set(span["properties"])
    assert set(span["properties"]["verification_verdict"]["enum"]) == {"SUPPORTED", "CONTRADICTED", "UNCERTAIN"}
    citation = schema_of(spec, props["citations"]["items"])
    assert set(citation["properties"]["kind"]["enum"]) == {"url", "doi", "author_year", "numeric", "attribution"}
    assert set(citation["properties"]["status"]["enum"]) == {"verified", "unverified", "malformed", "contradicted"}

    # the example is itself a valid official report
    example = response["example"]
    assert example["verdict"] in api_v1.OFFICIAL_VERDICTS
    assert all({"text", "reason"} <= set(s) for s in example["flagged_spans"])
    assert {"400", "503"} <= set(operation["responses"])


def test_recommend_is_fully_specified(spec):
    operation = spec["paths"]["/api/v1/recommend"]["post"]
    request = schema_of(spec, operation["requestBody"]["content"]["application/json"]["schema"])
    assert request["required"] == ["student_id"]
    assert request["properties"]["top_k"] == {"type": "integer", "minimum": 1, "maximum": api_v1.TOP_K_MAX,
                                              "default": api_v1.TOP_K_DEFAULT}
    assert "current_topic" in request["properties"]["context"]["properties"]
    assert "current_topic" not in request["properties"]["context"].get("required", [])

    response = operation["responses"]["200"]["content"]["application/json"]
    result = schema_of(spec, response["schema"])
    assert set(result["required"]) == {"student_id", "generated_at", "recommendations"}
    assert result["properties"]["generated_at"]["format"] == "date-time"
    item = schema_of(spec, result["properties"]["recommendations"]["items"])
    assert set(item["required"]) == {"content_id", "title", "score", "reason"}
    assert (item["properties"]["score"]["minimum"], item["properties"]["score"]["maximum"]) == (0, 1)
    assert item["properties"]["reason"]["minLength"] == 1
    assert set(item["properties"]["kind"]["enum"]) == {"next_lesson", "practice", "revision", "supplementary",
                                                       "advanced"}
    assert {"topic_id", "difficulty", "format", "factors"} <= set(item["properties"])
    assert {"model", "version"} <= set(result["properties"]["ranking"]["properties"])
    assert all(r["reason"] for r in response["example"]["recommendations"])
    assert {"400", "403", "500"} <= set(operation["responses"])


def test_mastery_health_and_adaptive_plan_are_specified(spec):
    mastery = spec["paths"]["/api/v1/students/{student_id}/mastery"]["get"]
    body = schema_of(spec, mastery["responses"]["200"]["content"]["application/json"]["schema"])
    assert {"student_id", "topics", "gaps", "mastered", "thresholds"} <= set(body["properties"])
    assert "403" in mastery["responses"]

    health = spec["paths"]["/api/v1/health"]["get"]
    body = schema_of(spec, health["responses"]["200"]["content"]["application/json"]["schema"])
    assert body["properties"]["status"]["enum"] == ["ok", "degraded"]

    plan = spec["paths"]["/api/v1/students/{student_id}/adaptive-plan"]["get"]
    assert any(schema_of(spec, p).get("name") == "goal" and schema_of(spec, p)["in"] == "query"
               for p in plan["parameters"])
    body = schema_of(spec, plan["responses"]["200"]["content"]["application/json"]["schema"])
    assert set(body["required"]) == {"student_id", "generated_at", "diagnostic_needed", "diagnostic", "gaps",
                                     "sequence", "next"}
    step = schema_of(spec, body["properties"]["sequence"]["items"])
    assert set(step["properties"]["action"]["enum"]) == {"learn", "reinforce", "skip", "advance"}
    assert {"403", "404", "501"} <= set(plan["responses"])


def test_official_endpoints_are_tagged(spec):
    for path, method, tag in [("/api/v1/verify", "post", "PS2"), ("/api/v1/recommend", "post", "PS4"),
                              ("/api/v1/students/{student_id}/mastery", "get", "PS4"),
                              ("/api/v1/students/{student_id}/adaptive-plan", "get", "PS4"),
                              ("/api/v1/health", "get", "PS2")]:
        assert tag in spec["paths"][path][method]["tags"], (path, method)


def test_fastapi_docs_show_the_same_v1_specification(spec):
    pytest.importorskip("httpx", reason="httpx is not installed: starlette's TestClient is unavailable")
    from fastapi.testclient import TestClient
    import fastapi_app
    fastapi_app.api.openapi_schema = None               # rebuilt from the current docs/openapi.yaml
    client = TestClient(fastapi_app.api)
    served = client.get("/openapi.json").json()
    v1 = {p: item for p, item in spec["paths"].items() if p.startswith("/api/v1/")}
    for path, item in v1.items():
        assert served["paths"].get(path) == item, path
    # FastAPI's own typed endpoints are still there, and every $ref of the merged schema resolves
    assert {"/health", "/generate", "/adapt", "/analyze/input", "/analyze/content"} <= set(served["paths"])
    for ref in refs(served):
        resolve(served, ref)
    assert client.get("/docs").status_code == 200
