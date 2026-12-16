"""
Stabilisation audit (2026-10-21), Phase 4: course recommendations.

Found: a learner who had completed a course was recommended nothing at all
(/api/v1/me/recommendations was empty): courses to start were offered only
before the first enrollment, so C Programming never led to C++ or
Operating Systems, which build on it.
"""

import app as app_module
import courses
import knowledge_graph as kg
import progress
from test_phase29_assessments import ME, fresh, lesson_text  # noqa: F401

C = "c-programming"


def complete(course_id):
    """Every lesson studied, every module assessment and the final passed."""

    progress.enroll(ME, course_id)
    course = courses.get_course(course_id)
    for module in course["modules_detail"]:
        for lesson in module["lessons"]:
            text = lesson_text(lesson)
            iid = app_module.save_interaction({
                "status": "success", "topic": lesson["question"], "preferences": {"level": "intermediate"},
                "understanding": {"subject": lesson["title"]}, "content": {"content": text},
                "levels": ["intermediate"], "selected_level": "intermediate",
                "variants": {"intermediate": {"status": "ready", "content": {"content": text}}}})["interaction_id"]
            progress.start_lesson(ME, course_id, module["id"], lesson["id"], iid)
            progress.complete_lesson(ME, course_id, module["id"], lesson["id"])
        progress.record_attempt(ME, course_id, "module", 6, 6, module_id=module["id"], ref=f"pass-{module['id']}")
    final = course["rules"]["final_assessment"]["questions"]
    progress.record_attempt(ME, course_id, "final", final, final, ref="final-pass")
    assert progress.course_view(ME, course_id)["completed"]


def test_completing_a_course_leads_to_the_courses_that_build_on_it():
    complete(C)
    items = kg.recommend(ME, limit=10)
    keys = [i["key"] for i in items]
    unlocked = ["start:course:cpp-programming", "start:course:operating-systems"]
    assert set(unlocked) <= set(keys)
    cpp = items[keys.index(unlocked[0])]
    assert cpp["reason"] == "It builds on C Programming, which you have completed."
    # before courses that need nothing first
    others = [k for k in keys if k.startswith("start:") and k not in unlocked]
    assert others and max(keys.index(k) for k in unlocked) < min(keys.index(k) for k in others)


def test_a_course_in_progress_is_not_crowded_by_unrelated_new_courses():
    progress.enroll(ME, C)
    items = kg.recommend(ME, limit=10)
    assert items and not any(i["kind"] == "start_course" for i in items)


def test_a_course_is_not_offered_before_its_earlier_course_is_completed():
    progress.enroll(ME, "python-programming")
    items = kg.recommend(ME, limit=20)
    assert not any(i["key"] in ("start:course:cpp-programming", "start:course:operating-systems")
                   for i in items)
