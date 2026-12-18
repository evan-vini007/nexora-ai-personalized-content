"""Diagrams for the Visual explanation style."""

import json

import pytest

import answering
import history
from app import app
from diagram import build_diagram, choose_kind, from_answer, normalise, validate
from llm import LLMUnavailable

LEVELS = ["beginner", "intermediate", "advanced"]

STEPS_ANSWER = """A Java program runs in four stages.

### How It Works, Step by Step
1. **Write the source code**: the programmer writes a .java file.
2. **Compile the source code**: the javac compiler turns it into bytecode.
3. **Load the bytecode**: the JVM class loader loads the .class file.
4. **Execute the bytecode**: the JVM runs the program and prints the output.
"""

CONCEPT_ANSWER = """Inheritance lets one class reuse another class.

### Key Ideas
- **Superclass**: the class whose fields and methods are inherited.
- **Subclass**: the class that extends the superclass.

### Benefits
- **Code reuse**: shared code is written once.
- **Hierarchy**: classes form a clear hierarchy.
"""


def node_labels(diagram):
    return [n["label"] for n in diagram["nodes"]]


def edge_pairs(diagram):
    labels = {n["id"]: n["label"] for n in diagram["nodes"]}
    return [(labels[e["source"]], labels[e["target"]]) for e in diagram["edges"]]


# ------------------------------------------------------------
# VALIDATION
# ------------------------------------------------------------

def test_malformed_data_never_raises():
    for raw in (None, "text", [], {"nodes": "x", "edges": 5}, {"nodes": [None, 3], "edges": [None]}):
        diagram, notes = validate(raw, STEPS_ANSWER)
        assert diagram is None
        assert notes


def test_ids_are_unique_and_edges_point_at_existing_nodes():
    raw = {"kind": "flowchart", "title": "Java", "nodes": [
        {"id": "a", "label": "Write the source code", "type": "process"},
        {"id": "a", "label": "Duplicate id", "type": "process"},
        {"id": "b", "label": "Compile the source code", "type": "unknown-type"},
        {"id": "c", "label": "Execute the bytecode", "type": "process"},
        {"id": "", "label": "No id", "type": "process"},
    ], "edges": [
        {"from": "a", "to": "b"}, {"from": "b", "to": "c"},
        {"from": "c", "to": "missing"}, {"from": "a", "to": "a"}, {"from": "a", "to": "b"},
    ]}
    diagram, _ = validate(raw, STEPS_ANSWER)

    ids = [n["id"] for n in diagram["nodes"]]
    assert len(ids) == len(set(ids)) == 3
    assert {n["type"] for n in diagram["nodes"]} == {"process"}     # unknown type replaced
    assert edge_pairs(diagram) == [("Write the source code", "Compile the source code"),
                                   ("Compile the source code", "Execute the bytecode")]


def test_boxes_not_worded_in_the_answer_are_removed_and_neighbours_joined():
    raw = {"kind": "flowchart", "nodes": [
        {"id": "1", "label": "Write the source code", "type": "process"},
        {"id": "2", "label": "Quantum entanglement accelerator", "type": "process"},
        {"id": "3", "label": "Compile the source code", "type": "process"},
        {"id": "4", "label": "Execute the bytecode", "type": "process"},
    ], "edges": [{"from": "1", "to": "2"}, {"from": "2", "to": "3"}, {"from": "3", "to": "4"}]}
    diagram, notes = validate(raw, STEPS_ANSWER)

    assert "Quantum entanglement accelerator" not in node_labels(diagram)
    assert ("Write the source code", "Compile the source code") in edge_pairs(diagram)
    assert diagram["grounding"] == {"checked": 4, "supported": 3,
                                    "removed": ["Quantum entanglement accelerator"]}
    assert any("left out" in n for n in notes)


def test_edge_labels_with_facts_not_in_the_answer_are_dropped():
    raw = {"kind": "concept", "nodes": [
        {"id": "i", "label": "Inheritance", "type": "concept"},
        {"id": "s", "label": "Superclass", "type": "concept"},
        {"id": "b", "label": "Subclass", "type": "concept"},
    ], "edges": [{"from": "i", "to": "s", "label": "invented in 1967"},
                 {"from": "s", "to": "b", "label": "extends"}]}
    diagram, _ = validate(raw, CONCEPT_ANSWER)
    assert [e["label"] for e in diagram["edges"]] == ["", "extends"]


def test_a_decision_needs_two_branches():
    raw = {"kind": "flowchart", "nodes": [
        {"id": "1", "label": "Write the source code", "type": "decision"},
        {"id": "2", "label": "Compile the source code", "type": "process"},
        {"id": "3", "label": "Execute the bytecode", "type": "process"},
    ], "edges": [{"from": "1", "to": "2"}, {"from": "2", "to": "3"}]}
    diagram, _ = validate(raw, STEPS_ANSWER)
    assert diagram["nodes"][0]["type"] == "process"


def test_too_few_boxes_is_not_a_diagram():
    raw = {"kind": "flowchart", "nodes": [
        {"id": "s", "label": "Start", "type": "start"},
        {"id": "1", "label": "Compile the source code", "type": "process"},
        {"id": "e", "label": "End", "type": "end"},
    ], "edges": [{"from": "s", "to": "1"}, {"from": "1", "to": "e"}]}
    diagram, notes = validate(raw, STEPS_ANSWER)
    assert diagram is None and notes


def test_long_labels_are_shortened():
    raw = {"kind": "flowchart", "nodes": [
        {"id": str(i), "label": f"{word} the javac compiler turns the source code into bytecode "
                                "for the JVM class loader to load and execute", "type": "process"}
        for i, word in enumerate(("Write", "Compile", "Load"))
    ], "edges": [{"from": "0", "to": "1"}, {"from": "1", "to": "2"}]}
    diagram, _ = validate(raw, STEPS_ANSWER)
    assert all(len(label.split()) <= 10 and label.endswith("…") for label in node_labels(diagram))


# ------------------------------------------------------------
# NORMALISATION OF MODEL DRAFTS
# ------------------------------------------------------------

def test_concept_maps_have_no_start_or_end():
    draft = normalise({"kind": "concept", "nodes": [
        {"id": "s", "label": "Start", "type": "concept"},
        {"id": "i", "label": "Inheritance", "type": "process"},
        {"id": "b", "label": "Subclass", "type": "concept"},
        {"id": "e", "label": "End", "type": "concept"},
    ], "edges": [{"from": "s", "to": "i"}, {"from": "i", "to": "b", "label": "concept"},
                 {"from": "b", "to": "e"}]})
    assert [n["id"] for n in draft["nodes"]] == ["i", "b"]
    assert {n["type"] for n in draft["nodes"]} == {"concept"}
    assert draft["edges"] == [{"source": "i", "target": "b", "label": ""}]


def test_a_repeat_box_becomes_an_edge_back():
    draft = normalise({"kind": "flowchart", "nodes": [
        {"id": "s", "label": "Start", "type": "start"},
        {"id": "f", "label": "Forward pass", "type": "process"},
        {"id": "u", "label": "Weight update", "type": "process"},
        {"id": "r", "label": "Repeat", "type": "process"},
        {"id": "e", "label": "End", "type": "end"},
    ], "edges": [{"from": "s", "to": "f"}, {"from": "f", "to": "u"},
                 {"from": "u", "to": "r"}, {"from": "r", "to": "e"}]})
    assert "r" not in [n["id"] for n in draft["nodes"]]
    assert {"source": "u", "target": "f", "label": "Repeat"} in draft["edges"]
    assert {"source": "u", "target": "e", "label": ""} in draft["edges"]


def test_start_and_end_are_added_and_a_mid_flow_end_becomes_a_step():
    draft = normalise({"kind": "flowchart", "nodes": [
        {"id": "a", "label": "Calculate middle index", "type": "process"},
        {"id": "b", "label": "End while loop", "type": "end"},
        {"id": "c", "label": "Return -1", "type": "output"},
    ], "edges": [{"from": "a", "to": "b", "label": "process"}, {"from": "b", "to": "c"}]})
    types = {n["id"]: n["type"] for n in draft["nodes"]}
    assert types["b"] == "process"
    assert types["__start"] == "start" and types["__end"] == "end"
    assert {"source": "__start", "target": "a", "label": ""} in draft["edges"]
    assert {"source": "c", "target": "__end", "label": ""} in draft["edges"]
    assert all(e["label"] == "" for e in draft["edges"])          # "process" is not a label


def test_type_words_and_empty_boxes_from_the_model_are_cleaned_up():
    # As drafted by qwen2.5:3b for "How does a Java program execute?"
    draft = normalise({"kind": "flowchart", "nodes": [
        {"id": "s", "label": "Start", "type": "start"},
        {"id": "a", "label": "Input: .java file", "type": "input"},
        {"id": "b", "label": "Process: javac compiler", "type": "process"},
        {"id": "c", "label": "Output: .class file", "type": "output"},
        {"id": "y", "label": "Yes", "type": "process"},
        {"id": "o", "label": "Output", "type": "output"},
        {"id": "e", "label": "End", "type": "end"},
    ], "edges": [{"from": "s", "to": "e"}, {"from": "a", "to": "b"}, {"from": "b", "to": "c"},
                 {"from": "c", "to": "y"}, {"from": "y", "to": "o"}, {"from": "o", "to": "e"}]})
    labels = {n["id"]: n["label"] for n in draft["nodes"]}

    assert labels == {"s": "Start", "a": ".java file", "b": "javac compiler", "c": ".class file", "e": "End"}
    pairs = {(e["source"], e["target"]): e["label"] for e in draft["edges"]}
    assert ("s", "e") not in pairs                     # no shortcut past every step
    assert ("s", "a") in pairs                         # Start leads to the first step
    assert pairs[("c", "e")] == ""                     # "Yes" only leaves a decision


def test_nothing_leaves_end_and_a_demoted_decision_loses_yes_no():
    draft = normalise({"kind": "flowchart", "nodes": [
        {"id": "s", "label": "Start", "type": "start"},
        {"id": "a", "label": "Write the source code", "type": "decision"},
        {"id": "b", "label": "Compile the source code", "type": "process"},
        {"id": "c", "label": "Execute the bytecode", "type": "process"},
        {"id": "e", "label": "End", "type": "end"},
    ], "edges": [{"from": "s", "to": "a"}, {"from": "a", "to": "b", "label": "No"},
                 {"from": "b", "to": "c"}, {"from": "c", "to": "e"},
                 {"from": "e", "to": "a", "label": "Repeat"}]})
    assert not any(e["source"] == "e" for e in draft["edges"])
    diagram, _ = validate(draft, STEPS_ANSWER)
    assert all(e["label"] == "" for e in diagram["edges"])


def test_a_flow_that_ends_in_a_loop_still_gets_an_end():
    draft = normalise({"kind": "flowchart", "nodes": [
        {"id": "a", "label": "Executed by JVM", "type": "process"},
        {"id": "b", "label": "JIT compilation", "type": "process"},
    ], "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "a"}]})
    assert {"source": "b", "target": "__end", "label": ""} in draft["edges"]
    assert {"source": "__start", "target": "a", "label": ""} in draft["edges"]


def test_a_question_with_two_ways_out_is_a_decision():
    draft = normalise({"kind": "flowchart", "nodes": [
        {"id": "q", "label": "Is the element equal to the target?", "type": "process"},
        {"id": "y", "label": "Return the index", "type": "output"},
        {"id": "n", "label": "Search the other half", "type": "process"},
    ], "edges": [{"from": "q", "to": "y", "label": "yes"}, {"from": "q", "to": "n", "label": "no"}]})
    assert next(n for n in draft["nodes"] if n["id"] == "q")["type"] == "decision"
    assert [e["label"] for e in draft["edges"] if e["source"] == "q"] == ["Yes", "No"]


# ------------------------------------------------------------
# DETERMINISTIC EXTRACTION
# ------------------------------------------------------------

def test_numbered_steps_become_a_flowchart():
    draft = from_answer(STEPS_ANSWER, "Java program execution", "flowchart")
    assert draft["kind"] == "flowchart"
    assert [n["label"] for n in draft["nodes"]] == [
        "Start", "Write the source code", "Compile the source code",
        "Load the bytecode", "Execute the bytecode", "End"]


def test_an_arrow_chain_becomes_a_flowchart():
    answer = "The flow:\n\n```text\nSource code → Compiler → Bytecode → JVM → Output\n```\n"
    draft = from_answer(answer, "Java", "flowchart")
    assert [n["label"] for n in draft["nodes"]][1:-1] == ["Source code", "Compiler", "Bytecode", "JVM", "Output"]


def test_a_vertical_text_diagram_becomes_a_flowchart():
    answer = "```text\nCollect data\n   ↓\nTrain the model\n   ↓\nEvaluate the model\n```"
    draft = from_answer(answer, "ML", "flowchart")
    assert [n["label"] for n in draft["nodes"]][1:-1] == ["Collect data", "Train the model", "Evaluate the model"]


def test_steps_that_repeat_loop_back():
    answer = ("### Steps\n1. **Forward pass**: predict.\n2. **Error**: compare.\n"
              "3. **Update**: adjust the weights, and repeat for each epoch.\n")
    draft = from_answer(answer, "Training", "flowchart")
    assert {"source": "s3", "target": "s1", "label": "Repeat"} in draft["edges"]


def test_sections_become_a_concept_map():
    draft = from_answer(CONCEPT_ANSWER, "Inheritance", "concept")
    assert draft["kind"] == "concept"
    pairs = edge_pairs({**draft})
    assert ("Inheritance", "Key Ideas") in pairs
    assert ("Key Ideas", "Superclass") in pairs
    assert ("Benefits", "Code reuse") in pairs


def test_kind_follows_the_question():
    assert choose_kind("How does a Java program execute?", "") == "flowchart"
    assert choose_kind("Write binary search in Java", "", {"intent": "coding"}) == "flowchart"
    assert choose_kind("What is inheritance?", CONCEPT_ANSWER, {"intent": "definition"}) == "concept"
    assert choose_kind("What is a compiler?", STEPS_ANSWER, {"intent": "definition"}) == "flowchart"


# ------------------------------------------------------------
# BUILD (model first, rules as fallback)
# ------------------------------------------------------------

class FakeLLM:
    name = "fake"
    model = "fake-model"

    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def is_available(self):
        return True

    def chat(self, messages, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return type("Result", (), {"text": self.reply})()


GOOD_DRAFT = json.dumps({"nodes": [
    {"id": "s", "label": "Start", "type": "start"},
    {"id": "1", "label": "Write the source code", "type": "process"},
    {"id": "2", "label": "Compile the source code", "type": "process"},
    {"id": "3", "label": "Load the bytecode", "type": "process"},
    {"id": "4", "label": "Execute the bytecode", "type": "process"},
    {"id": "e", "label": "End", "type": "end"},
], "edges": [{"from": a, "to": b, "label": ""} for a, b in
             (("s", "1"), ("1", "2"), ("2", "3"), ("3", "4"), ("4", "e"))]})


def test_invalid_json_is_retried_once_with_more_room():
    class OnceBroken(FakeLLM):
        def chat(self, messages, **kwargs):
            self.calls.append(kwargs)
            text = '{"nodes": [' if len(self.calls) == 1 else GOOD_DRAFT
            return type("Result", (), {"text": text})()

    llm = OnceBroken()
    d = build_diagram(STEPS_ANSWER, "How does a Java program execute?", "Java program", llm=llm)
    assert d["method"] == "model"
    assert [c["max_tokens"] for c in llm.calls] == [900, 1300]


def test_action_verbs_do_not_count_against_grounding():
    raw = {"kind": "flowchart", "nodes": [
        {"id": "1", "label": "Check the source code", "type": "process"},
        {"id": "2", "label": "Compile the source code", "type": "process"},
        {"id": "3", "label": "Execute the bytecode", "type": "process"},
    ], "edges": [{"from": "1", "to": "2"}, {"from": "2", "to": "3"}]}
    diagram, _ = validate(raw, STEPS_ANSWER)
    assert diagram["grounding"]["removed"] == []


def test_a_grounded_model_draft_is_used():
    llm = FakeLLM(GOOD_DRAFT)
    d = build_diagram(STEPS_ANSWER, "How does a Java program execute?", "Java program", llm=llm)
    assert d["available"] and d["method"] == "model" and d["kind"] == "flowchart"
    assert node_labels(d)[1] == "Write the source code"
    assert llm.calls[0]["json_schema"]["properties"]["nodes"]["items"]["properties"]["type"]["enum"][0] == "start"


@pytest.mark.parametrize("llm", [
    FakeLLM("{not json"),
    FakeLLM(error=LLMUnavailable("Ollama is not running")),
    FakeLLM(error=RuntimeError("unexpected")),
    FakeLLM(json.dumps({"nodes": [{"id": str(i), "label": f"Invented fact number {i}", "type": "process"}
                                  for i in range(5)],
                        "edges": [{"from": str(i), "to": str(i + 1), "label": ""} for i in range(4)]})),
])
def test_an_unusable_model_draft_falls_back_to_the_answer_structure(llm):
    d = build_diagram(STEPS_ANSWER, "How does a Java program execute?", "Java program", llm=llm)
    assert d["available"] and d["method"] == "rules" and d["basis"] == "numbered steps"
    assert d["notes"] and "answer's structure" in d["notes"][0]


def test_an_answer_without_structure_reports_why():
    d = build_diagram("TCP is a protocol. It is reliable.", "What is TCP?", "TCP")
    assert d["available"] is False
    assert "no steps" in d["error"]
    assert build_diagram("", "q")["available"] is False


def test_every_box_of_a_rule_diagram_is_worded_in_the_answer():
    d = build_diagram(STEPS_ANSWER, "How does a Java program execute?", "Java")
    assert d["grounding"]["removed"] == []
    assert d["grounding"]["supported"] == d["grounding"]["checked"]


# ------------------------------------------------------------
# PIPELINE, LEVELS AND HISTORY
# ------------------------------------------------------------

@pytest.fixture
def client():
    app.config["TESTING"] = True
    answering.clear_cache()
    history.clear()
    return app.test_client()


def generate(client, style, level="intermediate", question="Explain recursion in Java"):
    return client.post("/generate", json={
        "topic": question,
        "preferences": {"level": level, "style": style, "interests": ["Java"]},
    }).get_json()


def test_visual_style_gives_every_level_its_own_diagram(client):
    data = generate(client, "visual")

    for level in LEVELS:
        variant = data["variants"][level]
        diagram = variant["diagram"]
        assert diagram["available"], level
        # drawn from this level's own answer
        answer = variant["content"]["content"]
        assert diagram["grounding"]["removed"] == []
        assert all(label in answer for label in node_labels(diagram) if label not in ("Start", "End"))

    assert data["diagram"] == data["variants"]["intermediate"]["diagram"]


@pytest.mark.parametrize("style", ["story-based", "practical", "simple"])
def test_other_styles_have_no_diagram(client, style):
    data = generate(client, style)
    assert data["diagram"] is None
    assert all(data["variants"][level]["diagram"] is None for level in LEVELS)


def test_a_question_with_nothing_to_draw_keeps_its_answer_and_shows_its_key_ideas(client):
    # Phase 6: the visual area is never blank - an answer without steps or
    # sections gets the card of its own key ideas, saying why
    data = generate(client, "visual", question="What is TCP?")
    for level in LEVELS:
        variant = data["variants"][level]
        assert variant["status"] == "ready"
        assert variant["content"]["content"]
        visual = variant["diagram"]
        assert visual["available"] is True and visual["kind"] == "key_ideas"
        assert visual["visual"]["ideas"] and visual["notes"]


def test_saved_interactions_keep_each_levels_diagram(client):
    data = generate(client, "visual", level="advanced")
    saved = client.get(f"/history/{data['interaction_id']}").get_json()

    assert client.get("/history").get_json()["total"] == 1
    assert saved["preferences"]["style"] == "visual"
    assert saved["preferred_level"] == "advanced"
    for level in LEVELS:
        assert saved["variants"][level]["diagram"] == data["variants"][level]["diagram"]


def test_the_stream_reports_the_diagram_stage(client):
    response = client.post("/generate/stream", json={
        "topic": "Explain recursion in Java",
        "preferences": {"level": "beginner", "style": "visual", "interests": []},
    })
    body = response.get_data(as_text=True)
    assert '"stage": "diagram", "status": "done"' in body
    assert "flowchart" in body
