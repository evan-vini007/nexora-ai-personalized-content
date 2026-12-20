"""Phase 52: the PS2 evaluation harness and the official-dataset adapter.

No model is loaded: the verifier is a fake whose answers are known, so
every metric below is checked against a hand count.
"""

import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import eval_ps2  # noqa: E402
import official_data  # noqa: E402
from official_data import DatasetError  # noqa: E402


# ------------------------------------------------------------
# METRIC FORMULAS
# ------------------------------------------------------------

def test_binary_metrics_by_hand():
    m = eval_ps2.binary_metrics(tp=3, fp=1, fn=2, tn=4)
    assert m["accuracy"] == 0.7                    # (3 + 4) / 10
    assert m["precision"] == 0.75                  # 3 / 4
    assert m["recall"] == 0.6                      # 3 / 5
    assert m["f1"] == pytest.approx(0.667, abs=1e-3)   # 2*3 / (6 + 1 + 2)
    assert m["false_positive_rate"] == 0.2         # 1 / 5
    assert m["specificity"] == 0.8
    assert m["confusion_matrix"] == {"labelled_hallucinated": {"flagged": 3, "not_flagged": 2},
                                     "labelled_correct": {"flagged": 1, "not_flagged": 4}}


def test_binary_metrics_with_empty_classes_are_none_not_zero():
    m = eval_ps2.binary_metrics(0, 0, 0, 3)
    assert m["precision"] is None and m["recall"] is None and m["false_positive_rate"] == 0
    assert m["accuracy"] == 1.0


def test_calibration_bins_ece_and_brier_by_hand():
    pairs = [(0.05, False), (0.15, False), (0.85, True), (0.95, True), (0.95, False), (None, True)]
    c = eval_ps2.calibration(pairs)
    assert c["n"] == 5                                   # the None is left out
    assert [b["n"] for b in c["bins"]] == [1, 1, 1, 2]
    last = c["bins"][-1]
    assert last["range"] == [0.9, 1.0] and last["mean_predicted"] == 0.95 and last["observed_rate"] == 0.5
    # ECE = 1/5*.05 + 1/5*.15 + 1/5*.15 + 2/5*.45 = 0.25
    assert c["ece"] == pytest.approx(0.25, abs=1e-3)
    # Brier = (.0025 + .0225 + .0225 + .0025 + .9025) / 5
    assert c["brier"] == pytest.approx(0.191, abs=1e-3)
    assert "not" in c["note"] and "calibrated" in c["note"]


def test_calibration_puts_probability_one_in_the_last_bin_and_handles_no_data():
    assert eval_ps2.calibration([(1.0, True)])["bins"][0]["range"] == [0.9, 1.0]
    assert eval_ps2.calibration([])["ece"] is None


# ------------------------------------------------------------
# THE HARNESS WITH A FAKE VERIFIER
# ------------------------------------------------------------

def fake_report(verdict, p, spans=(), claims=2, classification=None):
    return {"verdict": verdict, "classification": classification or verdict, "decision": "review",
            "reliability_score": 1 - p, "hallucination_probability": p,
            "claims": [{"text": f"claim {i}"} for i in range(claims)], "flagged_spans": list(spans)}


SPAN_FULL = {"type": "contradicted", "text": "The moon is made of cheese.", "sentence": "The moon is made of cheese.",
             "reason": "contradicted by the source", "explanation": "The source says rock.",
             "evidence": [{"text": "The moon is rock.", "source": "ctx"}], "source_reference": "Provided source"}
SPAN_BARE = {"type": "contradicted", "text": "Water boils at 50 C.", "reason": "contradicted"}

ITEMS = [
    {"id": "h1", "response_text": "The moon is made of cheese. It orbits Earth.", "source_context": ["x"],
     "hallucinated": True, "false_sentences": ["moon is made of cheese"], "acceptable_verdicts": ["misleading"]},
    {"id": "h2", "response_text": "Paris is in Spain.", "source_context": [], "hallucinated": True,
     "false_sentences": ["Paris is in Spain"], "acceptable_verdicts": ["misleading", "fabricated"]},
    {"id": "c1", "response_text": "Water boils at 100 C at sea level.", "source_context": [],
     "hallucinated": False, "false_sentences": [], "acceptable_verdicts": ["trustworthy"]},
    {"id": "c2", "response_text": "Water boils at 50 C.", "source_context": [], "hallucinated": False,
     "false_sentences": [], "acceptable_verdicts": ["trustworthy"]},
    {"id": "u1", "response_text": "Our lab has 42 computers.", "source_context": [], "hallucinated": None,
     "false_sentences": [], "acceptable_verdicts": ["unverifiable", "partially_reliable"]},
]
ANSWERS = {
    "h1": fake_report("misleading", 0.9, [SPAN_FULL]),
    "h2": fake_report("partially_reliable", 0.4),                  # missed
    "c1": fake_report("trustworthy", 0.1),
    "c2": fake_report("misleading", 0.8, [SPAN_BARE], claims=1),    # a false positive
    "u1": fake_report("partially_reliable", 0.0, classification="unverifiable"),
}


def fake_verify(text, context):
    item = next(i for i in ITEMS if i["response_text"] == text)
    return ANSWERS[item["id"]]


def test_evaluate_counts_every_metric_by_hand():
    m, rows = eval_ps2.evaluate(ITEMS, fake_verify, log=lambda line: None)
    r = m["response_level"]
    assert (r["tp"], r["fp"], r["fn"], r["tn"]) == (1, 1, 1, 1)
    assert r["accuracy"] == 0.5 and r["precision"] == 0.5 and r["recall"] == 0.5 and r["false_positive_rate"] == 0.5
    # correct statements flagged: 1 flagged span over the 2 + 1 claims of c1 and c2
    assert m["claim_level"] == {"claims_in_correct_responses": 3, "flagged_false": 1,
                                "false_positive_rate": pytest.approx(0.333, abs=1e-3)}
    # spans: the cheese span is a hit; the span on c2 is a false flag; Paris was never found
    assert m["span_level"]["precision"] == 0.5 and m["span_level"]["recall"] == 0.5
    # explainability: 2 flagged spans, only one with explanation / evidence / source
    assert m["explainability"] == {"flagged_spans": 2, "with_reason": 1.0, "with_explanation": 0.5,
                                   "with_evidence": 0.5, "with_source_reference": 0.5}
    # the unverifiable item is accepted by its classification and is never called false
    assert m["undecidable"] == {"items": 1, "called_false": 0}
    assert m["verdict_accuracy"] == 0.6           # h1, c1, u1
    assert m["verdict_in_official_enum"] == 1.0
    assert m["label_by_verdict"]["undecidable"] == {"unverifiable": 1}
    assert m["calibration"]["n"] == 4 and m["latency_s"]["max"] is not None
    assert [x["id"] for x in rows] == ["h1", "h2", "c1", "c2", "u1"]


def test_evaluate_counts_errors_and_keeps_going():
    def broken(text, context):
        if "Paris" in text:
            raise RuntimeError("boom")
        return fake_verify(text, context)

    m, rows = eval_ps2.evaluate(ITEMS, broken, log=lambda line: None)
    assert m["scored"] == 4 and len(m["errors"]) == 1 and "boom" in m["errors"][0]


def test_markdown_states_dataset_status_model_and_device():
    m, rows = eval_ps2.evaluate(ITEMS, fake_verify, log=lambda line: None)
    m.update(dataset={"name": "mini", "status": "INTERNAL", "path": "x.json"}, knowledge_base=False,
             verifier={"model": "fake-nli", "device": "cpu"}, run_at="2026-12-20T00:00:00+00:00")
    text = eval_ps2.markdown(m, rows)
    assert "(INTERNAL)" in text and "not the official benchmark" in text
    assert "fake-nli on cpu" in text and "Detection accuracy | 0.5" in text
    assert "| labelled correct | 1 | 1 |" in text and "ECE" in text
    m["dataset"]["status"] = "OFFICIAL"
    assert "**OFFICIAL benchmark dataset.**" in eval_ps2.markdown(m, rows)


# ------------------------------------------------------------
# DATASET ADAPTERS
# ------------------------------------------------------------

def test_internal_sets_load_unchanged():
    data = official_data.load_ps2(os.path.join(ROOT, "tests", "data", "ps2_responses_v2.json"))
    raw = json.load(open(os.path.join(ROOT, "tests", "data", "ps2_responses_v2.json"), encoding="utf-8"))["items"]
    assert data["status"] == "INTERNAL" and len(data["items"]) == len(raw) == 54
    for mine, theirs in zip(data["items"], raw):
        assert mine["hallucinated"] == theirs["hallucinated"]
        assert mine["false_sentences"] == theirs["false_sentences"]
        assert mine["acceptable_verdicts"] == theirs["acceptable_verdicts"]
        assert mine["source_context"] == theirs["source_context"]


def test_our_own_files_can_never_be_labelled_official(tmp_path):
    with pytest.raises(DatasetError, match="cannot be labelled official"):
        official_data.load_ps2(os.path.join(ROOT, "tests", "data", "ps2_responses_v1.json"), official=True)
    path = tmp_path / "bench.jsonl"
    path.write_text(json.dumps({"response": "A.", "label": "correct"}) + "\n", encoding="utf-8")
    assert official_data.load_ps2(str(path), official=True)["status"] == "OFFICIAL"
    with pytest.raises(DatasetError):
        official_data.dataset_status(str(path), official=True, synthetic=True)


def test_csv_with_a_column_mapping_and_separator(tmp_path):
    path = tmp_path / "bench.csv"
    path.write_text("qid,answer,gold,reference,bad_spans\n"
                    "1,Paris is in Spain.,hallucinated,Paris is in France.||France is in Europe.,Paris is in Spain\n"
                    "2,Paris is in France.,factual,Paris is in France.,\n", encoding="utf-8")
    mapping = official_data.parse_mapping(["response=answer,label=gold", "context=reference,spans=bad_spans,id=qid"])
    data = official_data.load_ps2(str(path), mapping=mapping, context_separator="||")
    first, second = data["items"]
    assert first["id"] == "1" and first["hallucinated"] is True
    assert first["source_context"] == ["Paris is in France.", "France is in Europe."]
    assert first["false_sentences"] == ["Paris is in Spain"] and first["acceptable_verdicts"] == ["misleading", "fabricated"]
    assert second["hallucinated"] is False and second["false_sentences"] == []
    assert second["acceptable_verdicts"] == ["trustworthy", "partially_reliable"]


def test_jsonl_with_auto_detected_fields_and_offset_spans(tmp_path):
    path = tmp_path / "bench.jsonl"
    rows = [{"id": "a", "answer": "Rome is in Peru. Rome is old.", "is_hallucinated": 1,
             "context": ["Rome is in Italy."], "hallucinated_spans": [{"start": 0, "end": 16}]},
            {"id": "b", "answer": "Rome is old.", "is_hallucinated": 0, "context": "Rome is old."}]
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    data = official_data.load_ps2(str(path))
    assert data["fields"]["response"] == "answer" and data["fields"]["label"] == "is_hallucinated"
    assert data["items"][0]["false_sentences"] == ["Rome is in Peru."]
    assert data["items"][1]["source_context"] == ["Rome is old."] and data["items"][1]["hallucinated"] is False


def test_is_correct_labels_are_inverted(tmp_path):
    path = tmp_path / "b.json"
    path.write_text(json.dumps({"data": [{"text": "A.", "is_correct": True}, {"text": "B.", "is_correct": "no"}]}),
                    encoding="utf-8")
    data = official_data.load_ps2(str(path))
    assert data["label_means"] == "correct"
    assert [i["hallucinated"] for i in data["items"]] == [False, True]


def test_column_oriented_json_and_custom_label_values(tmp_path):
    path = tmp_path / "b.json"
    path.write_text(json.dumps({"response": ["A.", "B."], "label": ["HAL", "OK"]}), encoding="utf-8")
    with pytest.raises(DatasetError, match="not recognised"):
        official_data.load_ps2(str(path))
    data = official_data.load_ps2(str(path), positive=["HAL"], negative=["OK"])
    assert [i["hallucinated"] for i in data["items"]] == [True, False]


def test_missing_fields_are_clear_errors(tmp_path):
    path = tmp_path / "b.csv"
    path.write_text("foo,bar\nx,y\n", encoding="utf-8")
    with pytest.raises(DatasetError, match=r"No response field found\. Fields present: \['bar', 'foo'\]"):
        official_data.load_ps2(str(path))
    with pytest.raises(DatasetError, match="Mapped field 'answer' for 'response' is not in the data"):
        official_data.load_ps2(str(path), mapping={"response": "answer"})
    with pytest.raises(DatasetError, match="Unknown mapping role"):
        official_data.parse_mapping(["reponse=foo"])
    with pytest.raises(DatasetError, match="role=field"):
        official_data.parse_mapping(["response"])
    with pytest.raises(DatasetError, match="File not found"):
        official_data.load_ps2(str(tmp_path / "nope.csv"))


def test_every_unreadable_label_is_listed(tmp_path):
    path = tmp_path / "b.csv"
    path.write_text("response,label\nA.,maybe\nB.,\nC.,1\n", encoding="utf-8")
    with pytest.raises(DatasetError) as error:
        official_data.load_ps2(str(path))
    assert "2 row(s)" in str(error.value) and "row-1" in str(error.value) and "row-2" in str(error.value)


@pytest.mark.parametrize("value, means, expected", [
    (True, "hallucinated", True), (0, "hallucinated", False), ("Yes", "hallucinated", True),
    ("true", "correct", False), ("fabricated", "correct", True), ("Faithful", "hallucinated", False),
    ("not enough info", "hallucinated", None), (None, "hallucinated", None),
])
def test_normalize_label(value, means, expected):
    assert official_data.normalize_label(value, means) is expected


def test_mapping_file_carries_options(tmp_path):
    mapping_file = tmp_path / "m.json"
    mapping_file.write_text(json.dumps({"response": "out", "label": "y", "label_means": "correct",
                                        "name": "Benchmark A"}), encoding="utf-8")
    data_file = tmp_path / "d.csv"
    data_file.write_text("out,y\nA.,1\nB.,0\n", encoding="utf-8")
    data = official_data.load_ps2(str(data_file), mapping=official_data.parse_mapping(None, str(mapping_file)))
    assert data["name"] == "Benchmark A" and [i["hallucinated"] for i in data["items"]] == [False, True]


# ------------------------------------------------------------
# THE COMMAND LINE, END TO END, WITH A FAKE VERIFIER
# ------------------------------------------------------------

class FakeNLI:
    model_name, device, loaded = "fake-nli", "cpu", True

    def is_installed(self):
        return True

    def warm_up(self):
        pass


def test_cli_runs_an_official_style_file_end_to_end(tmp_path, monkeypatch):
    import evidence
    import nli
    import trust

    data = tmp_path / "bench.csv"
    data.write_text("id,answer,label,ctx\n"
                    "1,The moon is made of cheese.,1,The moon is rock.\n"
                    "2,Water boils at 100 C at sea level.,0,\n", encoding="utf-8")
    calls = []

    def verify_text(text, context, use_knowledge_base=True, nli=None, subject=""):
        calls.append((text, context, use_knowledge_base))
        return fake_report("fabricated", 0.95, [SPAN_FULL]) if "cheese" in text else fake_report("trustworthy", 0.05)

    monkeypatch.setattr(nli, "get_nli", lambda: FakeNLI())
    monkeypatch.setattr(evidence, "get_store", lambda: None)
    monkeypatch.setattr(trust, "verify_text", verify_text)
    out_json, out_md = tmp_path / "r.json", tmp_path / "r.md"
    monkeypatch.setattr(sys, "argv", ["eval_ps2.py", "--data", str(data), "--official", "--name", "Mini bench",
                                      "--map", "response=answer,context=ctx", "--no-kb",
                                      "--json", str(out_json), "--markdown", str(out_md)])
    eval_ps2.main()
    report = json.load(open(out_json, encoding="utf-8"))["metrics"]
    assert report["dataset"]["status"] == "OFFICIAL" and report["dataset"]["name"] == "Mini bench"
    assert report["verifier"] == {"model": "fake-nli", "device": "cpu"}
    assert report["response_level"]["accuracy"] == 1.0 and report["response_level"]["false_positive_rate"] == 0
    assert calls[0] == ("The moon is made of cheese.", ["The moon is rock."], False) and calls[1][1] == []
    assert "Mini bench (OFFICIAL)" in out_md.read_text(encoding="utf-8")


def test_cli_check_only_never_loads_the_model(monkeypatch, capsys):
    import nli

    monkeypatch.setattr(nli, "get_nli", lambda: pytest.fail("the model must not be loaded"))
    monkeypatch.setattr(sys, "argv", ["eval_ps2.py", "--check-only",
                                      "--data", os.path.join(ROOT, "tests", "data", "ps2_responses_v1.json")])
    eval_ps2.main()
    summary = json.loads(capsys.readouterr().out)
    assert summary["status"] == "INTERNAL" and summary["items"] == 24


def test_cli_dataset_errors_exit_with_the_reason(tmp_path, monkeypatch):
    bad = tmp_path / "b.csv"
    bad.write_text("foo\nx\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["eval_ps2.py", "--check-only", "--data", str(bad)])
    with pytest.raises(SystemExit, match="Dataset error: No response field found"):
        eval_ps2.main()


def test_labelled_set_aside_and_conflicting_lists_are_kept_by_the_loader():
    # our own sets label opinions not to be judged and self-contradicting
    # pairs; losing them made two checks report "0 of 0"
    import json as _json
    import os as _os
    import official_data
    path = _os.path.join(_os.path.dirname(__file__), "data", "ps2_responses_v2.json")
    raw = _json.load(open(path, encoding="utf-8"))
    dataset = official_data.load_ps2(path) if hasattr(official_data, "load_ps2") else None
    items = dataset["items"] if isinstance(dataset, dict) else dataset
    want = sum(len(r.get("set_aside") or []) for r in (raw if isinstance(raw, list) else raw["items"]))
    assert want > 0
    assert sum(len(i["set_aside"]) for i in items) == want
    assert any(i["conflicting_sentences"] for i in items)
