# ============================================================
# NEXORA - APP EVENTS INTO THE LEARNER STORE (PS4 <-> app)
# ============================================================
#
# The NEXORA app records its learner's activity in the PS4 learner
# store, so the recommender and the mastery tracker use what the
# learner actually does:
#
#   answered question  -> engagement event "question" on the matched topic,
#                         and the profile (level, style, interests)
#   submitted quiz     -> assessment (score / number of questions) on the
#                         matched topic, then mastery is recomputed
#
# A topic is matched to the catalog by content_index.match_topic; a
# topic the catalog does not have becomes an "app-" topic of its own
# (no prerequisites known). Every event carries a ref (interaction or
# quiz id), so it is counted once.

import config
import identity
import content_index
import learner_store as store
import learning
import mastery


def _student():
    return identity.current()


def topic_for(name, question="", subject=None):
    """(topic_id, matched to the catalog?) for an app topic name."""

    store.ensure_catalog()
    topic_id, _ = content_index.match_topic(f"{name} {question}".strip())
    if topic_id is None:
        topic_id, _ = content_index.match_topic(name)
    if topic_id:
        return topic_id, True
    topic_id = content_index.app_topic_id(name)
    store.ensure_topic(topic_id, learning.clean_name(name) or name, subject)
    return topic_id, False


def sync_profile(preferences, student_id=None):
    preferences = preferences or {}
    store.upsert_student(student_id or _student(),
                         level=preferences.get("level"),
                         learning_style=preferences.get("style"),
                         interests=preferences.get("interests") or [])


def record_question(body, student_id=None):
    """An answered question (a saved interaction). Returns the topic id or None."""

    if not body.get("interaction_id"):
        return None
    student = student_id or _student()
    sync_profile(body.get("preferences"), student)
    understanding = body.get("understanding") or {}
    name = understanding.get("subject") or body.get("topic") or ""
    if not str(name).strip():
        return None
    topic_id, _ = topic_for(name, body.get("topic", ""), understanding.get("domain"))
    store.add_engagement(student, "question", topic_id=topic_id, source="app",
                         ref=f"interaction:{body['interaction_id']}")
    return topic_id


def record_quiz(quiz, result, student_id=None, recorded_on=None):
    """
    A submitted quiz: an assessment on its topic, then fresh mastery.
    recorded_on: a topic this quiz is already evidence on (a lesson's own
    quiz: course_assessments.record_lesson_quiz), not counted twice.
    """

    student = student_id or _student()
    store.upsert_student(student)
    topic_id, matched = topic_for(quiz.get("topic", ""), quiz.get("question_text") or "", quiz.get("domain"))
    if topic_id != recorded_on:
        store.add_assessment(student, topic_id, result["correct"], result["total"], kind="quiz",
                             taken_at=result.get("submitted_at"), source="app", ref=f"quiz:{quiz['id']}")
    values = mastery.refresh(student)
    info = values.get(topic_id, {})
    return {"topic_id": topic_id, "catalog_topic": matched,
            "topic": store.topics().get(topic_id, {}).get("name"),
            "mastery": info.get("mastery"), "state": info.get("state")}
