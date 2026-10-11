"""Phase 6 of the platform: visual explanations chosen for the concept
(backend/visuals.py), grounded in the answer, never blank, and made on
demand for a saved answer (POST /visuals).
"""

import json

import pytest

import answering
import app as app_module
import config
import identity
import visuals
from llm import LLMResult

INHERITANCE = (
    "## Inheritance in Java\n"
    "A **superclass** called Animal has the fields name and age and the method eat(). "
    "A **subclass** Dog extends Animal and adds the method bark(). "
    "Another subclass Cat extends Animal and adds the method meow(). "
    "Every subclass inherits the fields name and age and the method eat() from Animal."
)
SCHEDULING = (
    "With first come first served scheduling, P1 runs from 0 to 5 ms, P2 runs from 5 to 8 ms "
    "and P3 runs from 8 to 14 ms. The burst time decides how long each process holds the CPU."
)


class VisualLLM:
    """A scripted local model: the format it chooses, then its draft."""

    name, model = "fake", "fake-model"

    def __init__(self, kind, draft, reason="it shows how the classes relate", delay=0.0):
        self.kind, self.draft, self.reason = kind, draft, reason
        self.calls = []

    def is_available(self):
        return True

    def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None):
        self.calls.append(json_schema)
        if json_schema is visuals.CHOOSE_SCHEMA:
            return LLMResult(text=json.dumps({"type": self.kind, "reason": self.reason}), model="fake", latency_ms=1)
        return LLMResult(text=json.dumps(self.draft), model="fake", latency_ms=1)


HIERARCHY = {"parent": {"name": "Animal", "members": ["name", "age", "eat()"]},
             "children": [{"name": "Dog", "members": ["bark()"]}, {"name": "Cat", "members": ["meow()"]}]}


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    visuals._cache.clear()
    answering.clear_cache()
    yield
    visuals._cache.clear()


# ------------------------------------------------------------
# CHOOSING THE FORMAT
# ------------------------------------------------------------

@pytest.mark.parametrize("question, kind", [
    ("TCP vs UDP: what is the difference?", "comparison"),
    ("Explain inheritance in Java with subclasses.", "hierarchy"),
    ("Show FCFS scheduling with burst time.", "timeline"),
    ("Explain normalization to 3NF.", "table_split"),
    ("How do the stack and heap memory differ?", "comparison"),
    ("What is a memory layout of a process with stack and heap?", "memory"),
    ("Explain the layers of a full-stack web architecture.", "layers"),
    ("What is a user journey map?", "journey"),
    ("Explain the water cycle.", "cycle"),
    ("What do a function's parameters and return value do?", "pipeline"),
])
def test_structural_cues_choose_a_format_without_the_model(question, kind):
    assert visuals.rules_type(question, "")[0] == kind


def test_with_no_cue_the_answer_structure_decides():
    assert visuals.rules_type("What is a binary tree?", "A binary tree has nodes.")[0] in ("flowchart", "concept")


# ------------------------------------------------------------
# GROUNDING
# ------------------------------------------------------------

def test_a_hierarchy_keeps_what_the_answer_says():
    visual, grounding = visuals.ground("hierarchy", HIERARCHY, INHERITANCE)
    assert visual["parent"]["name"] == "Animal"
    assert [c["name"] for c in visual["children"]] == ["Dog", "Cat"]
    assert grounding["removed"] == []


def test_labels_the_answer_does_not_support_are_removed():
    draft = {**HIERARCHY, "children": HIERARCHY["children"] + [{"name": "Penguin", "members": ["swim()"]}]}
    visual, grounding = visuals.ground("hierarchy", draft, INHERITANCE)
    assert "Penguin" in grounding["removed"] and len(visual["children"]) == 2


def test_a_draft_that_invents_too_much_is_not_used():
    draft = {"parent": {"name": "Vehicle", "members": ["wheels", "engine"]},
             "children": [{"name": "Truck", "members": ["cargo"]}, {"name": "Dog", "members": ["bark()"]}]}
    assert visuals.ground("hierarchy", draft, INHERITANCE)[0] is None


def test_timeline_numbers_must_be_in_the_answer():
    draft = {"unit": "ms", "rows": [{"label": "P1", "start": 0, "end": 5}, {"label": "P2", "start": 5, "end": 8},
                                    {"label": "P3", "start": 8, "end": 99}]}
    visual, grounding = visuals.ground("timeline", draft, SCHEDULING)
    assert [r["label"] for r in visual["rows"]] == ["P1", "P2"]
    assert any("P3" in r for r in grounding["removed"])


@pytest.mark.parametrize("kind, draft", [
    ("pipeline", {"inputs": ["name"], "steps": [], "outputs": []}),
    ("cycle", {"steps": ["Dog", "Cat"]}),
    ("layers", {"layers": [{"name": "Animal", "detail": ""}]}),
    ("comparison", {"left": {"name": "Dog", "points": []}, "right": {"name": "Cat", "points": []}, "shared": []}),
])
def test_too_little_to_draw_is_rejected(kind, draft):
    assert visuals.ground(kind, draft, INHERITANCE)[0] is None


# ------------------------------------------------------------
# BUILDING
# ------------------------------------------------------------

def test_the_model_chooses_and_drafts_the_format():
    llm = VisualLLM("hierarchy", HIERARCHY)
    result = visuals.build_visual(INHERITANCE, "Explain inheritance in Java", "Inheritance", llm=llm)
    assert result["available"] and result["kind"] == "hierarchy" and result["method"] == "model"
    assert result["reason"] == "it shows how the classes relate" and result["within_deadline"]


def test_the_same_answer_is_drawn_once():
    llm = VisualLLM("hierarchy", HIERARCHY)
    visuals.build_visual(INHERITANCE, "Explain inheritance in Java", "Inheritance", llm=llm)
    again = visuals.build_visual(INHERITANCE, "Explain inheritance in Java", "Inheritance", llm=llm)
    assert again.get("cached") is True and len(llm.calls) == 2


def test_an_unusable_draft_falls_back_to_a_simpler_picture():
    llm = VisualLLM("hierarchy", {"parent": {"name": "Vehicle", "members": []}, "children": []})
    result = visuals.build_visual(INHERITANCE, "Explain inheritance in Java", "Inheritance", llm=llm)
    assert result["available"] and result["kind"] != "hierarchy"
    assert any("simpler picture" in n for n in result["notes"])


def test_past_the_deadline_no_draft_is_requested():
    llm = VisualLLM("hierarchy", HIERARCHY)
    result = visuals.build_visual(INHERITANCE, "Explain inheritance in Java", "Inheritance", llm=llm, deadline_s=0)
    assert result["available"] and result["kind"] != "hierarchy"
    assert llm.calls == [visuals.CHOOSE_SCHEMA]


def test_without_the_model_the_rules_still_draw_something():
    result = visuals.build_visual(INHERITANCE, "Explain inheritance in Java", "Inheritance", llm=None)
    assert result["available"] and result["method"] == "rules"


def test_never_blank_while_there_is_an_answer():
    plain = "TCP is a protocol. It is reliable and ordered. It is used by the web."
    result = visuals.build_visual(plain, "What is TCP?", "TCP", llm=None)
    assert result["available"] and result["kind"] == "key_ideas" and result["visual"]["ideas"]


def test_no_answer_no_picture():
    assert visuals.build_visual("  ", "What is TCP?")["available"] is False


# ------------------------------------------------------------
# ON DEMAND FOR A SAVED ANSWER
# ------------------------------------------------------------

def saved(level="beginner", content=INHERITANCE, owner=None):
    body = {"status": "success", "topic": "Explain inheritance in Java", "preferences": {"level": level},
            "understanding": {"subject": "Inheritance"}, "content": {"content": content}, "levels": [level],
            "selected_level": level, "variants": {level: {"status": "ready", "content": {"content": content}}}}
    if owner:
        with identity.acting_as(owner):
            return app_module.save_interaction(body)["interaction_id"]
    return app_module.save_interaction(body)["interaction_id"]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app_module, "get_backend", lambda: VisualLLM("hierarchy", HIERARCHY))
    return app_module.app.test_client()


def test_a_visual_is_made_for_a_saved_answer_and_saved_with_it(client):
    iid = saved()
    first = client.post("/visuals", json={"interaction_id": iid, "level": "beginner"}).get_json()
    assert first["diagram"]["kind"] == "hierarchy" and first["saved"] is False
    stored = client.get(f"/history/{iid}").get_json()
    assert stored["variants"]["beginner"]["diagram"]["kind"] == "hierarchy"
    again = client.post("/visuals", json={"interaction_id": iid, "level": "beginner"}).get_json()
    assert again["saved"] is True


def test_visual_requests_follow_the_owner_and_the_level(client):
    other = saved(owner="guest-" + "9" * 32)
    assert client.post("/visuals", json={"interaction_id": other, "level": "beginner"}).status_code == 404
    mine = saved()
    assert client.post("/visuals", json={"interaction_id": mine, "level": "advanced"}).status_code == 409


def test_time_marks_are_ignored_not_counted_as_invented():
    draft = {"unit": "ms", "rows": [{"label": "0", "start": 0, "end": 0}, {"label": "P1", "start": 0, "end": 5},
                                    {"label": "5", "start": 5, "end": 5}, {"label": "P2", "start": 5, "end": 8}]}
    visual, grounding = visuals.ground("timeline", draft, SCHEDULING)
    assert [r["label"] for r in visual["rows"]] == ["P1", "P2"] and grounding["removed"] == []


def test_snake_case_names_in_the_answer_ground_their_labels():
    answer = ("A table Orders has order_id, customer_name, customer_city and product. It is split into "
              "Customers with customer_id, customer_name and customer_city, and Orders with order_id, "
              "customer_id and product.")
    draft = {"before": {"name": "Orders", "columns": ["order_id", "customer_name", "customer_city", "product"]},
             "after": [{"name": "Customers", "columns": ["customer_id", "customer_name", "customer_city"]},
                       {"name": "Orders", "columns": ["order_id", "customer_id", "product"]}]}
    visual, grounding = visuals.ground("table_split", draft, answer)
    assert visual and grounding["removed"] == []


# ------------------------------------------------------------
# THE DEADLINE REACHES EVERY MODEL CALL
# ------------------------------------------------------------

class TimedLLM(VisualLLM):
    """A model that accepts a per-call limit and records it."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.limits = []

    def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None, deadline_s=None):
        self.limits.append(deadline_s)
        return super().chat(messages, temperature, max_tokens, json_schema)


def test_each_model_call_gets_the_time_left():
    llm = TimedLLM("hierarchy", HIERARCHY)
    visuals.build_visual(INHERITANCE, "Explain inheritance in Java", "Inheritance", llm=llm, deadline_s=90)
    assert len(llm.limits) == 2 and all(limit and limit <= 90 for limit in llm.limits)
    assert llm.limits[0] <= 30


def test_the_diagram_fallback_is_limited_too():
    llm = TimedLLM("flowchart", {})
    visuals.build_visual("First the request arrives. Then it is checked. Finally it is answered.",
                         "How is a request handled?", "Requests", llm=llm, deadline_s=60)
    assert llm.limits and all(limit is not None and limit <= 60 for limit in llm.limits)


def test_a_step_over_its_limit_falls_back_quickly():
    from llm import LLMUnavailable

    class Slow(TimedLLM):
        def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None, deadline_s=None):
            if json_schema is not visuals.CHOOSE_SCHEMA:
                raise LLMUnavailable("The time limit of 5 s for this step was reached.", "deadline")
            return super().chat(messages, temperature, max_tokens, json_schema, deadline_s)

    result = visuals.build_visual(INHERITANCE, "Explain inheritance in Java", "Inheritance",
                                  llm=Slow("hierarchy", HIERARCHY), deadline_s=90)
    assert result["available"] and result["within_deadline"] and result["kind"] != "hierarchy"


def test_ollama_call_deadline_is_its_own_kind_and_not_remembered(monkeypatch):
    import threading
    import time as _time

    import requests
    from llm.ollama_backend import OllamaBackend
    from llm import LLMUnavailable

    class Hanging:
        status_code = 200

        def __init__(self):
            self.closed = threading.Event()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def raise_for_status(self):
            pass

        def close(self):
            self.closed.set()

        def iter_lines(self):
            yield b""
            self.closed.wait(10)
            raise requests.ConnectionError("closed")

    monkeypatch.setattr(requests, "post", lambda *a, **k: Hanging())
    backend = OllamaBackend("http://127.0.0.1:1", "fake-model")
    started = _time.perf_counter()
    with pytest.raises(LLMUnavailable) as caught:
        backend.chat([{"role": "user", "content": "hi"}], deadline_s=1)
    assert caught.value.kind == "deadline" and _time.perf_counter() - started < 5
    assert not backend._thread_failed()


def test_key_ideas_do_not_repeat_the_subject():
    card = visuals.key_ideas("## TCP\nTCP is **reliable** and **ordered**.\n## Uses\nWeb pages use it.", "TCP")
    assert card["center"] == "TCP" and "TCP" not in card["ideas"] and "reliable" in card["ideas"]


def test_a_long_reason_is_cut_at_a_word():
    reason = "The explanation describes the stages a user goes through " * 6
    llm = VisualLLM("journey", {}, reason=reason)
    kind, said = visuals.choose_type("What is a user journey?", "stages", llm)
    assert len(said) <= 161 and said.endswith("…") and not said[:-1].endswith(" ")


def test_children_listed_as_parent_members_are_moved_out():
    draft = {"parent": {"name": "Animal", "members": ["name", "Dog", "Cat", "eat()"]},
             "children": [{"name": "Dog", "members": ["bark()"]}, {"name": "Cat", "members": ["meow()"]}]}
    visual, _ = visuals.ground("hierarchy", draft, INHERITANCE)
    assert visual["parent"]["members"] == ["name", "eat()"] and len(visual["children"]) == 2


TOPIC_ON_TOP = {"parent": {"name": "Inheritance in Java", "members": ["subclass", "superclass"]},
                "children": [{"name": "Animal", "members": ["name", "eat()"]}, {"name": "Dog", "members": ["bark()"]},
                             {"name": "Cat", "members": ["meow()"]}]}


def test_the_topic_is_not_a_parent():
    assert visuals.topic_parent({"parent": {"name": "Inheritance in Java"}}, "Explain inheritance in Java",
                                "Inheritance", INHERITANCE) == "Inheritance in Java"
    assert visuals.topic_parent({"parent": {"name": "Animal"}}, "Explain inheritance in Java",
                                "Inheritance", INHERITANCE) is None


class Rebasing(VisualLLM):
    """Puts the topic on top; with its names limited to the answer's, drafts `second` (or the same again)."""

    def __init__(self, second):
        super().__init__("hierarchy", TOPIC_ON_TOP)
        self.second, self.enums = second, []

    def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None):
        names = json_schema and json_schema.get("properties", {}).get("parent", {}).get("properties", {}) \
            .get("name", {}).get("enum")
        if names:
            self.enums.append(names)
            return LLMResult(text=json.dumps(self.second), model="fake", latency_ms=1)
        return super().chat(messages, temperature, max_tokens, json_schema)


def test_the_things_an_answer_names_leave_out_the_topic():
    names = visuals.named_things(INHERITANCE, "Inheritance in Java")
    assert {"Animal", "Dog", "Cat"} <= set(names) and "Java" not in names and "Inheritance" not in names


def test_a_topic_on_top_is_drafted_again_with_the_answers_names():
    llm = Rebasing(HIERARCHY)
    result = visuals.build_visual(INHERITANCE, "Explain inheritance in Java", "Inheritance", llm=llm)
    assert result["kind"] == "hierarchy" and result["visual"]["parent"]["name"] == "Animal"
    assert len(llm.enums) == 1 and "Animal" in llm.enums[0]


def test_a_topic_on_top_twice_falls_back():
    result = visuals.build_visual(INHERITANCE, "Explain inheritance in Java", "Inheritance",
                                  llm=Rebasing(TOPIC_ON_TOP))
    assert result["available"] and result["kind"] != "hierarchy"
