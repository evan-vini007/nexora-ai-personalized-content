"""
Stabilisation audit (2026-10-20): the connected lesson of a combined quiz.

Found with the real models (tools/check_combined_quiz.py): a lambda-functions
lesson written by the local model had its first sentence removed as
contradicted, which left "They are an extension of Python functions ...";
a question then asked about classes with the key "Classes extend
functions ...", and the NLI key check passed it, since "They" could be
anything. The lesson's own verdict was "fabricated".

- a sentence that refers back to a removed sentence is removed with it
- a lesson whose verdict is "fabricated" is not used at all, unless that
  verdict rests on a single contradiction
"""

import connect
import quiz
import trust
from test_phase5_verification import FakeNLI, P


LESSON = ("Lambda functions are a kind of loop in Python. "
          "They are defined with the lambda keyword. "
          "They are an extension of Python functions. "
          "Lambda functions are often used for short operations. "
          "This makes code shorter.")


def fake_report(verdict, contradicted=()):
    def verify_text(text, use_knowledge_base=True, subject=""):
        return {"verdict": verdict,
                "claims": [{"text": t, "status": "CONTRADICTED"} for t in contradicted]
                + [{"text": "Lambda functions are often used for short operations.", "status": "SUPPORTED"}]}
    return verify_text


def test_sentences_referring_to_a_removed_sentence_go_with_it(monkeypatch):
    monkeypatch.setattr(trust, "verify_text", fake_report(
        "misleading", ["Lambda functions are a kind of loop in Python."]))

    lesson, summary = connect.verify_lesson(LESSON, "Lambda functions")

    # both "They ..." sentences followed the removed one; "This ..." follows a kept one
    assert lesson == "Lambda functions are often used for short operations. This makes code shorter."
    assert summary["removed"] == 3
    assert not summary.get("rejected")


def test_a_referring_sentence_after_a_kept_sentence_stays(monkeypatch):
    monkeypatch.setattr(trust, "verify_text", fake_report("trustworthy"))

    lesson, summary = connect.verify_lesson(LESSON, "Lambda functions")

    assert lesson == LESSON
    assert summary["removed"] == 0


def test_a_fabricated_lesson_is_not_used(monkeypatch):
    monkeypatch.setattr(trust, "verify_text", fake_report(
        "fabricated", ["Lambda functions are a kind of loop in Python.",
                       "Lambda functions are often used for short operations."]))

    lesson, summary = connect.verify_lesson(LESSON, "Lambda functions")

    assert lesson == ""
    assert summary["rejected"] is True and summary["verdict"] == "fabricated"


def test_one_contradiction_does_not_reject_a_lesson(monkeypatch):
    # real: 1 contradicted of 2 decided claims made a correct lesson "fabricated"
    monkeypatch.setattr(trust, "verify_text", fake_report(
        "fabricated", ["Lambda functions are a kind of loop in Python."]))

    lesson, summary = connect.verify_lesson(LESSON, "Lambda functions")

    assert lesson == "Lambda functions are often used for short operations. This makes code shorter."
    assert not summary.get("rejected")


REC = "Recursion is a technique where a Java method calls itself to solve a smaller version of a problem."
KEY = "A technique where a method calls itself to solve a smaller version of a problem"
SAME = "A technique where a function calls itself to solve a smaller version of a problem"
OPPOSITE = "A technique where a method calls itself to solve a larger version of a problem"


def question(options, answer=0, text="What does recursion mean in Java?"):
    return {"question": text, "options": options, "answer_index": answer, "explanation": options[answer]}


def test_an_option_saying_the_same_as_the_key_makes_the_question_ambiguous():
    nli = FakeNLI(rules=[("method calls itself", "method calls itself", P(0.97, 0.01)),
                         ("method calls itself", "function calls itself", P(0.92, 0.01))])
    q = question([KEY, SAME, "A loop that repeats", "A variable"])

    verdicts, ran = quiz.nli_check([q], REC, nli)

    assert ran and q["key_check"] == "ambiguous"
    assert verdicts == ["another option says the same as the key"]


def test_a_near_copy_that_says_the_opposite_is_a_good_distractor():
    nli = FakeNLI(rules=[("method calls itself to solve a smaller", "smaller", P(0.97, 0.01)),
                         ("smaller", "larger", P(0.01, 0.97))])
    q = question([KEY, OPPOSITE, "A loop that repeats", "A variable"])

    verdicts, _ = quiz.nli_check([q], REC, nli)

    assert q["key_check"] == "supported" and verdicts == [None]


def test_a_near_copy_the_lesson_seems_to_support_is_still_a_good_distractor():
    # real NLI: "...a Java method calls itself to solve a smaller version"
    # entailed "...calls itself to solve a larger version" (word overlap);
    # only key <-> option decides for a near-copy
    nli = FakeNLI(one_way=[("Java method", "smaller version", P(0.97, 0.01)),
                           ("Java method", "larger version", P(0.95, 0.01))])
    q = question([KEY, OPPOSITE, "A loop that repeats", "A variable"])

    verdicts, _ = quiz.nli_check([q], REC, nli)

    assert q["key_check"] == "supported" and verdicts == [None]


def test_options_unlike_the_key_are_not_compared_with_it():
    nli = FakeNLI(rules=[("method calls itself", "method calls itself", P(0.97, 0.01))])
    q = question([KEY, "A base case", "A loop that repeats", "A variable"])

    quiz.nli_check([q], REC, nli)

    compared = [pair for call in nli.calls for pair in call if pair[0] == KEY]
    assert compared == []


def test_a_rejected_lesson_gives_no_connected_topic(monkeypatch):
    # off the learning path: the model picks the topic and writes the lesson
    import json
    from types import SimpleNamespace

    class LLM:
        def chat(self, messages, **kwargs):
            return SimpleNamespace(text=json.dumps({
                "topic": "Lambda functions", "reason": "Related to functions.", "lesson": LESSON}))

    monkeypatch.setattr(trust, "verify_text", fake_report(
        "fabricated", ["Lambda functions are a kind of loop in Python."]))
    monkeypatch.setattr(connect.paths, "find_topic", lambda *a, **k: (None, None, None))
    monkeypatch.setattr(connect.paths, "_learner_topics", lambda student: ([], []))

    connector = connect.make_connector({"topic": "Explain Python functions.",
                                        "understanding": {"subject": "Python functions"}},
                                       "intermediate", "local-learner", LLM())

    assert connector(3) is None


# ------------------------------------------------------------
# Facts that name a keyword are not code
# ------------------------------------------------------------

def test_prose_about_def_and_return_is_a_fact_but_code_is_not():
    lesson = ("A function in Python is defined with the def keyword followed by its name and parameters. "
              "Calling a function runs its body with the arguments passed in by the caller. "
              "The return statement sends a value back to the code that called the function.")

    assert len(quiz.knowledge_targets(lesson)) == 3
    for code in ["def area(radius): gives back the area of the circle for the radius",
                 "return n * factorial(n - 1) when n is larger than the base case value",
                 "if n is zero then\nreturn one as the result of the whole recursive method"]:
        assert quiz.CODE_LIKE.search(code), code


# ------------------------------------------------------------
# A fact opening with a pronoun: the question names what it is about
# ------------------------------------------------------------

CLASSES = ("Python classes are a blueprint for creating objects. "
           "They define attributes for the object's state and methods for its behavior. "
           "They allow for the creation of complex data structures and encapsulation of functionality.")
ALLOW = "They allow for the creation of complex data structures and encapsulation of functionality."


def raw(question, key):
    return {"question": question, "options": {"A": key, "B": "A loop over a list", "C": "A variable",
                                              "D": "A module import"},
            "correct_answer": "A", "explanation": "", "concept": ""}


def slot_for(target, lesson, topic):
    slot = quiz.make_slots([target], ["medium"])[0]
    slot["refers_to"] = quiz.referent(target, lesson)
    slot["subject"] = quiz.other_subject(slot["refers_to"], topic)
    return slot


def test_a_pronoun_fact_refers_to_the_last_sentence_that_names_its_subject():
    assert quiz.referent(ALLOW, CLASSES) == "Python classes are a blueprint for creating objects."
    assert quiz.referent("Python classes are a blueprint for creating objects.", CLASSES) is None
    # never across a section heading of a combined lesson
    assert quiz.referent("They run in order.", "Loops repeat code.\n\n## Methods\n\nThey run in order.") is None


def test_the_subject_is_checked_only_when_it_is_not_the_quiz_topic():
    assert quiz.other_subject("Python classes are a blueprint for creating objects.", "Python functions") == ("classe",)
    assert quiz.other_subject("Photosynthesis is how plants make glucose.", "Explain photosynthesis.") == ()
    # no auxiliary verb: the subject cannot be told without a tagger
    assert quiz.other_subject("Photosynthesis takes place in the chloroplasts.", "Python") == ()


def test_a_question_about_another_subject_is_dropped():
    slot = slot_for(ALLOW, CLASSES, "Python functions")
    lesson_words = quiz._words(CLASSES)

    bad, why = quiz.check_question(raw("What does a function allow in Python?",
                                       "The creation of complex data structures"), slot, lesson_words)
    good, _ = quiz.check_question(raw("What do Python classes allow?",
                                      "The creation of complex data structures"), slot, lesson_words)

    assert bad is None and "does not name what its fact is about" in why
    assert good is not None


def test_the_model_is_shown_what_a_pronoun_fact_follows():
    slot = slot_for(ALLOW, CLASSES, "Python functions")
    prompt = quiz._prompt("Python functions", CLASSES, "intermediate", [slot])
    assert "(follows: Python classes are a blueprint for creating objects.)" in prompt


# ------------------------------------------------------------
# A wrong option that contains the correct answer, or is part of it
# ------------------------------------------------------------

STACK_KEY = "The method calls itself repeatedly until the base case is reached."
STACK = ("Each recursive call is placed on the call stack until the base case returns a value. "
         "The method calls itself repeatedly until the base case is reached.")


def stack_question(*wrong):
    return {"question": "What happens on the call stack during a recursive method?",
            "options": {"A": STACK_KEY, **dict(zip("BCD", wrong))},
            "correct_answer": "A", "explanation": "", "concept": ""}


def test_a_wrong_option_saying_the_key_and_more_is_dropped():
    # real quiz: both options were arguably right
    slot = quiz.make_slots([STACK_KEY], ["medium"])[0]
    q, why = quiz.check_question(stack_question(
        "The method calls itself repeatedly until the base case is reached, then the stack is cleared.",
        "The method calls itself once, then the stack is cleared.",
        "The stack is cleared before the first call."), slot, quiz._words(STACK))
    assert q is None and "contains the correct answer" in why


def test_a_wrong_option_that_is_part_of_the_key_is_dropped():
    assert quiz.contains_the_other(STACK_KEY, "The method calls itself repeatedly")


def test_contained_options_that_are_still_fair_distractors():
    # turned around by "never"/"not"
    assert not quiz.contains_the_other(STACK_KEY, "The method never calls itself repeatedly until the base case is reached.")
    assert not quiz.contains_the_other("Binary search requires a sorted array",
                                       "Binary search does not require a sorted array")
    # too short to say more than a name
    assert not quiz.contains_the_other("A function", "A function's parameters")
    # same frame, one word different
    assert not quiz.contains_the_other("Base case and recursive case", "Base case and loop")
