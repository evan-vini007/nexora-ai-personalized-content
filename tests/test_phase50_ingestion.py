"""PS4 data ingestion: the five official files, rejected rows, the reference
mastery kept apart, dry runs, and the synthetic official-format sample."""

import importlib.util
import json
import os

import pytest

import config
import content_embedding
import content_index
import ingest
import learner_store as store
import mastery

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def empty_store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LEARNERS_PATH", str(tmp_path / "learners.db"))
    monkeypatch.setattr(config, "CATALOG_PATH", str(tmp_path / "none.json"))
    store._catalog_cache.update(topics=None, content=None)
    content_index._index.update(key=None)
    content_embedding.reset()
    yield
    store._catalog_cache.update(topics=None, content=None)
    content_index._index.update(key=None)
    content_embedding.reset()


def write(path, text):
    path.write_text(text.strip() + "\n", encoding="utf-8")
    return str(path)


def official_files(tmp_path):
    """A small export in the official names and columns, with some bad rows."""

    return {
        "students": write(tmp_path / "students.csv", """
student_id,cohort,grade,enrollment_date
S1,2026-A,UG1,2026-06-01
S2,2026-B,UG2,2026-06-02
,2026-B,UG2,2026-06-02
"""),
        "content": write(tmp_path / "content_catalog.csv", """
content_id,title,topic,subtopic,difficulty,format,duration_minutes
C1,Binary search on a sorted array,Searching,binary search,2,video,12
C2,Linear search step by step,Searching,linear search,1,article,8
C3,Search practice set,Searching,practice,4,exercise,25
C4,Loops in Java,Loops,for loops,3,video,15
C5,Broken row,Loops,x,9,video,10
C5b,No topic,,x,2,video,10
C1,Duplicate id,Loops,x,2,video,10
C6,Odd duration,Loops,while loops,5,Article,abc
"""),
        "assessments": write(tmp_path / "assessment_scores.csv", """
student_id,content_id,topic_id,score,max_score,attempt_number,timestamp
S1,C1,,6,10,1,2026-09-01 10:00
S1,C3,,9,10,2,2026-09-03 10:00
S2,,Loops,3,5,1,2026-09-02T09:00:00Z
S2,,Nowhere,3,5,1,2026-09-02
S2,C4,,3,0,1,2026-09-02
S2,C4,,3,5,1,yesterday
"""),
        "engagement": write(tmp_path / "engagement_logs.csv", """
student_id,content_id,event_type,timestamp,time_spent_seconds
S1,C1,view,2026-09-01 09:00,120
S1,C1,completed,2026-09-01 09:10,600
S1,C1,view,2026-09-02 09:00,90
S1,C2,skip,2026-09-02 09:05,10
S2,C4,complete,2026-09-02 08:00,900
S2,C9,view,2026-09-02 08:00,10
S2,C4,teleport,2026-09-02 08:00,10
S2,C4,view,2026-09-02 08:30,-5
"""),
        "topic_mastery": write(tmp_path / "topic_mastery.csv", """
student_id,topic_id,mastery_level,last_updated
S1,Searching,0.91,2026-09-04
S2,Loops,0.12,2026-09-04
S2,Nowhere,0.5,2026-09-04
S2,Loops,1.7,2026-09-04
"""),
    }


def test_the_five_official_files_load_with_counts_and_reasons(tmp_path):
    report = ingest.ingest(**official_files(tmp_path), source="amypo")

    assert report["loaded"] == {"topics": 2, "content": 5, "students": 2, "assessments": 3, "engagement": 5,
                                "topic_mastery": 2}
    assert report["created_topics"] == 2 and report["difficulty_scale"] == "1-5"
    assert report["dropped"] == {
        "student: missing student_id": 1,
        "content: difficulty outside 1-5": 1,
        "content: missing id, topic or difficulty": 1,
        "content: duplicate content_id": 1,
        "assessment: unknown topic": 1,
        "assessment: missing or invalid score / max_score": 1,
        "assessment: missing or unreadable timestamp": 1,
        "engagement: unknown content": 1,
        "engagement: missing student_id or unknown event_type": 1,
        "engagement: negative time spent": 1,
        "topic_mastery: unknown topic": 1,
        "topic_mastery: mastery_level missing or outside 0-1": 1,
    }
    assert report["warnings"] == {"content: unreadable duration (kept without one)": 1}
    assert report["rejected_total"] == sum(report["dropped"].values()) == len(report["rejected"])
    # every rejected row says where it is: file and data row number
    assert {"file": "content_catalog.csv", "row": 5, "reason": "content: difficulty outside 1-5"} \
        in report["rejected"]
    assert {"file": "students.csv", "row": 3, "reason": "student: missing student_id"} in report["rejected"]


def test_official_content_keeps_its_fields_on_the_store_scale(tmp_path):
    ingest.ingest(**official_files(tmp_path), source="amypo")
    items = {c["content_id"]: c for c in store.content()}

    assert items["C1"]["topic_id"] == "Searching" and items["C1"]["subtopic"] == "binary search"
    # 1-5 -> value / 5: the bundled catalog's easiest is 0.2
    assert items["C2"]["difficulty"] == 0.2 and items["C2"]["difficulty_raw"] == 1
    assert items["C3"]["difficulty"] == 0.8 and items["C3"]["level"] == "advanced"
    assert items["C1"]["duration_min"] == 12 and items["C1"]["duration_minutes"] == 12
    assert items["C6"]["format"] == "article" and items["C6"]["duration_min"] is None
    assert store.topics()["Searching"]["name"] == "Searching"
    assert store.get_student("S1")["enrolled_at"].startswith("2026-06-01")
    # an assessment by content_id gets the content's topic
    assert {r["topic_id"] for r in store.assessments("S1")} == {"Searching"}


def test_an_existing_topic_is_found_by_name_and_not_duplicated(tmp_path):
    store.load_catalog({"topics": [{"topic_id": "algo-search", "name": "Searching", "aliases": ["search"]}],
                        "content": []})
    files = official_files(tmp_path)
    report = ingest.ingest(content=files["content"], topic_mastery=files["topic_mastery"], source="amypo")
    items = {c["content_id"]: c for c in store.content()}
    assert items["C1"]["topic_id"] == "algo-search"
    assert report["created_topics"] == 1          # only "Loops" was new
    assert store.reference_mastery("S1") == {"S1": {"algo-search": 0.91}}


def test_reference_mastery_never_feeds_computed_mastery(tmp_path):
    report = ingest.ingest(**official_files(tmp_path), source="amypo")
    assert report["loaded"]["topic_mastery"] == 2

    assert store.reference_mastery() == {"S1": {"Searching": 0.91}, "S2": {"Loops": 0.12}}
    # computed mastery comes from S1's two scores (0.6, 0.9) only, not the reference 0.91
    computed = mastery.compute("S1")["Searching"]
    assert computed["evidence"] == 2
    assert computed["mastery"] == mastery.topic_mastery([0.6, 0.9], mastery.DEFAULT_PRIOR)[0]
    assert store.stored_mastery("S1")["Searching"]["mastery"] == computed["mastery"]
    # S2 has a reference for Loops (0.12) and one score of 3/5: computed from the score
    assert mastery.compute("S2")["Loops"]["mastery"] == mastery.topic_mastery([0.6], mastery.DEFAULT_PRIOR)[0]
    # a reference row alone gives no evidence
    store.save_reference_mastery([("S3", "Loops", 0.99, None)], "amypo")
    assert mastery.compute("S3")["Loops"]["evidence"] == 0
    assert "Loops" not in store.stored_mastery("S3")


def test_a_dry_run_reports_everything_and_writes_nothing(tmp_path):
    report = ingest.ingest(**official_files(tmp_path), source="amypo", dry_run=True)
    assert report["dry_run"] is True
    assert report["loaded"]["content"] == 5 and report["loaded"]["assessments"] == 3
    assert report["dropped"]["content: duplicate content_id"] == 1
    assert store.counts() == {"students": 0, "topics": 0, "content": 0, "assessments": 0, "engagement": 0}
    assert store.reference_mastery() == {}
    assert store.stored_mastery("S1") == {}


def test_a_folder_is_read_by_official_names_and_aliases(tmp_path):
    official_files(tmp_path)
    found = ingest.find_files(str(tmp_path))
    assert {k: os.path.basename(v) for k, v in found.items()} == {
        "students": "students.csv", "content": "content_catalog.csv", "assessments": "assessment_scores.csv",
        "engagement": "engagement_logs.csv", "topic_mastery": "topic_mastery.csv"}
    older = tmp_path / "older"
    older.mkdir()
    write(older / "assessments.csv", "student_id,topic_id,score,max_score,timestamp\nA,t,1,2,2026-01-01")
    write(older / "engagement.csv", "student_id,content_id,event_type,timestamp\nA,c,view,2026-01-01")
    assert set(ingest.find_files(str(older))) == {"assessments", "engagement"}


def test_difficulty_scale_is_read_per_file():
    assert ingest.difficulty_scale([0.2, 0.5, 1.0]) == "0-1"
    assert ingest.difficulty_scale([1, 2, 3, 4, 5]) == "1-5"
    assert ingest.difficulty_scale([1, 1, 1]) == "1-5"           # 1 on a 1-5 file is the easiest
    assert ingest.difficulty_scale([2, 7, 9, 10]) == "1-10"


def test_event_type_synonyms_and_unknown_events():
    assert ingest.event_type("Completed") == "complete"
    assert ingest.event_type("opened") == "view"
    assert ingest.event_type("teleport") is None


def test_the_cli_dry_run_prints_a_report_and_writes_nothing(tmp_path, capsys):
    official_files(tmp_path)
    spec = importlib.util.spec_from_file_location("ingest_cli", os.path.join(ROOT, "tools",
                                                                           "ingest_learning_data.py"))
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    report = cli.main(["--dir", str(tmp_path), "--source", "amypo", "--dry-run", "--rejected", "3"])
    printed = json.loads(capsys.readouterr().out)
    assert printed["dry_run"] is True and len(printed["rejected"]) == 3
    assert printed["rejected_total"] == report["rejected_total"] == 12
    assert printed["files"]["content"] == "content_catalog.csv"
    assert store.counts()["content"] == 0


def test_the_synthetic_official_sample_loads_end_to_end(tmp_path):
    spec = importlib.util.spec_from_file_location("demo", os.path.join(ROOT, "tools", "make_demo_learners.py"))
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    out = tmp_path / "official_synthetic"
    paths = demo.write_official(str(out), n=6, seed=3)

    assert sorted(os.listdir(out)) == ["SYNTHETIC_DATA.txt", "assessment_scores.csv", "content_catalog.csv",
                                       "engagement_logs.csv", "students.csv", "topic_mastery.csv"]
    assert "SYNTHETIC" in (out / "SYNTHETIC_DATA.txt").read_text(encoding="utf-8")
    header = (out / "content_catalog.csv").read_text(encoding="utf-8").splitlines()[0]
    assert header == "content_id,title,topic,subtopic,difficulty,format,duration_minutes"

    report = ingest.ingest_dir(str(out), source="synthetic")
    assert report["dropped"] == {} and report["difficulty_scale"] == "1-5"
    catalog = json.load(open(demo.CATALOG, encoding="utf-8"))
    assert report["loaded"]["content"] == len(catalog["content"])
    assert report["loaded"]["students"] == 6
    assert report["loaded"]["topic_mastery"] == 6 * len(catalog["topics"])
    assert report["loaded"]["assessments"] > 0 and report["loaded"]["engagement"] > 0
    assert all(sid.startswith("SYN-") for sid in store.student_ids())
    sid = store.student_ids()[0]
    assert store.get_student(sid)["source"] == "synthetic"
    assert mastery.profile(sid)["engagement"]
