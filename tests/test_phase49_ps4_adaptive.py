"""
Phase 49 (PS4): the adaptive plan (I-REC adaptive.plan). Diagnostic for a
learner with no evidence on the goal's chain, gap identification,
prerequisite-ordered sequence with learn / reinforce / skip / advance,
and the feedback loop: a new assessment changes the plan.
"""

import mastery
import adaptive
import recommender
import learner_store as store
from test_phase49_ps4_recommender import brief_example, ps4_store, score, stable  # noqa: F401

KEYS = {"student_id", "generated_at", "diagnostic_needed", "diagnostic", "gaps", "sequence", "next"}


def actions(plan):
    return {s["topic_id"]: s["action"] for s in plan["sequence"]}


def test_a_new_learner_needs_a_diagnostic_on_the_goals_chain():
    plan = adaptive.plan("new", "java-collections")
    chain = mastery.prerequisite_chain("java-collections")
    assert KEYS <= set(plan) and plan["diagnostic_needed"] is True
    assert plan["diagnostic"][0] == chain[0] and plan["diagnostic"][-1] == "java-collections"
    assert 2 <= len(plan["diagnostic"]) <= adaptive.MAX_DIAGNOSTIC
    assert [t for t in chain if t in plan["diagnostic"]] == plan["diagnostic"]     # prerequisite order
    assert [s["topic_id"] for s in plan["sequence"]] == chain
    assert plan["gaps"] == [] and plan["next"]
    assert plan["goal"] == {"topic_id": "java-collections", "name": "Collections framework",
                            "chosen_from": "requested", "requested": "java-collections"}


def test_no_goal_and_no_data_assesses_every_subject_entry_point():
    plan = adaptive.plan("blank")
    assert plan["diagnostic_needed"] is True
    assert set(plan["diagnostic"]) == {t for t, v in store.topics().items() if not v["prerequisites"]}
    assert plan["next"]


def test_an_unknown_goal_invents_no_path():
    plan = adaptive.plan("x", "underwater basket weaving")
    assert plan["goal"]["topic_id"] is None and plan["goal"]["chosen_from"] == "unknown"
    assert plan["sequence"] == [] and plan["diagnostic_needed"] is False


def test_the_briefs_learner_gets_loops_then_arrays_as_prioritised_gaps():
    brief_example()
    plan = adaptive.plan("ex", "java-collections")
    assert plan["diagnostic_needed"] is False
    assert [g["topic_id"] for g in plan["gaps"]] == ["java-loops", "java-arrays"]
    steps = {s["topic_id"]: s for s in plan["sequence"]}
    assert steps["java-loops"]["priority"] == 1 and steps["java-arrays"]["priority"] == 2
    assert "45%" in steps["java-loops"]["reason"] and "35%" in steps["java-arrays"]["reason"]
    # resources for reinforcement are revision / practice / supplementary
    assert steps["java-loops"]["resources"]
    assert {r["kind"] for r in steps["java-loops"]["resources"]} <= {"revision", "practice", "supplementary"}
    # foundations that the passed Methods builds on are not repeated
    assert steps["java-operators"]["action"] == "skip" and "Methods" in steps["java-operators"]["reason"]
    for step in plan["sequence"]:
        assert step["action"] in adaptive.ACTIONS and step["reason"].strip()
    assert plan["next"][0]["topic_id"] == "java-loops"


def test_feedback_a_failing_score_means_reinforce_high_scores_mean_skip_and_advance():
    goal = "java-loops"
    first = adaptive.plan("fb", goal)
    assert first["diagnostic_needed"] is True and actions(first)[goal] == "learn"

    score("fb", goal, 30)                                   # fails the goal
    failed = adaptive.plan("fb", goal)
    assert failed["diagnostic_needed"] is False
    assert actions(failed)[goal] == "reinforce"
    assert [g["topic_id"] for g in failed["gaps"]] == [goal] and "30%" in failed["gaps"][0]["reason"]
    assert failed["next"][0]["topic_id"] == goal
    assert failed["next"][0]["kind"] in ("revision", "practice", "supplementary")

    for _ in range(3):
        score("fb", goal, 100)
    for topic in ("java-variables", "java-operators"):
        score("fb", topic, 100)
        score("fb", topic, 100)
    strong = adaptive.plan("fb", goal)
    acts = actions(strong)
    assert acts[goal] == "advance" and strong["gaps"] == []
    assert acts["java-variables"] == "skip" and acts["java-operators"] == "skip"
    assert acts["java-conditionals"] == "skip"           # not assessed, but Loops (built on it) is passed
    on_goal = [r for r in strong["next"] if r["topic_id"] == goal]
    assert on_goal and all(r["kind"] == "advanced" for r in on_goal)
    assert next(s for s in strong["sequence"] if s["topic_id"] == goal)["resources"][0]["kind"] == "advanced"


def test_rereads_turn_a_developing_topic_into_reinforcement():
    score("rr", "java-variables", 80)          # mastery 0.63: developing
    assert actions(adaptive.plan("rr", "java-variables"))["java-variables"] == "learn"
    for day in (1, 2, 3):
        store.add_engagement("rr", "view", content_id="java-variables-1", at=f"2026-11-0{day}T10:00:00+00:00")
    step = adaptive.plan("rr", "java-variables")["sequence"][0]
    assert step["action"] == "reinforce" and "re-read" in step["reason"]


def test_the_goal_defaults_to_the_learners_declared_goal_then_the_latest_activity():
    store.upsert_student("g", goals=["Recursion"])
    assert adaptive.plan("g")["goal"]["topic_id"] == "java-recursion"
    score("h", "net-ip", 50)
    assert adaptive.plan("h")["goal"]["topic_id"] == "net-ip"


def test_the_plan_is_deterministic_and_uses_the_recommenders_next():
    brief_example()
    first = adaptive.plan("ex", "java-arrays")
    again = adaptive.plan("ex", "java-arrays")
    assert stable(first) == stable(again)
    rec = recommender.recommend("ex", 5, {"topic_id": "java-arrays"}, log=False)["recommendations"]
    assert [r["content_id"] for r in first["next"]] == [r["content_id"] for r in rec]
