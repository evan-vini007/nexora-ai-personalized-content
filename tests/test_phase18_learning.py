"""Learner profile, knowledge map, MCQ quizzes and recommendations: one loop.

answer -> quiz -> grade -> profile -> map -> recommendation -> next answer
"""

import json
import random
import re
import sqlite3
import time

import pytest

import answering
import app as app_module
import config
import history
import learning
import quiz
from conftest import claim_quiz
from llm import LLMResult, LLMUnavailable
from prompts import build_answer_messages

# 7 distinct facts: a short answer (5 questions)
JAVA_LESSON = (
    "Inheritance in Java lets a subclass reuse the fields and methods of a superclass. "
    "A subclass is declared with the extends keyword, and Java allows a class to extend "
    "only one superclass. Method overriding lets a subclass replace a superclass method "
    "with the same signature. The super keyword calls the superclass constructor or one "
    "of its methods. Constructor chaining means every constructor first calls a "
    "superclass constructor, either explicitly with super or implicitly. Private members "
    "are not inherited directly. Inheritance models an is-a relationship, for example a "
    "Dog is an Animal."
)

# 9 distinct facts (6 questions)
ML_LESSON = (
    "Supervised learning trains a model on labelled examples with known correct outputs. "
    "The model learns a mapping from inputs to outputs during training. "
    "A separate test set measures how well the model works on unseen data. "
    "Classification predicts discrete categories such as spam or not spam. "
    "Regression predicts continuous numbers such as house prices. "
    "Overfitting happens when a model memorises noise in the training data. "
    "Regularisation penalises complex models to reduce overfitting. "
    "Collecting more labelled data usually improves generalisation. "
    "Accuracy, precision and recall are common metrics for classifiers."
)

# 14 distinct facts (8 questions)
NETWORK_LESSON = (
    "TCP establishes a connection with a three-way handshake before sending data. "
    "UDP sends datagrams without establishing any connection first. "
    "TCP retransmits lost segments until the receiver acknowledges them. "
    "UDP never retransmits lost datagrams on its own. "
    "TCP delivers bytes to the application in the order they were sent. "
    "Flow control in TCP stops a fast sender from overwhelming a slow receiver. "
    "Congestion control in TCP slows sending when the network drops packets. "
    "The UDP header is only eight bytes long. "
    "Video calls often use UDP because late packets are useless anyway. "
    "Web pages are loaded over TCP because every byte must arrive. "
    "DNS queries usually travel over UDP to keep lookups fast. "
    "Port numbers let one computer run many network services at once. "
    "A socket combines an IP address with a port number. "
    "Firewalls can block traffic by protocol and port."
)

# the same facts said twice (a Key Takeaways list repeating the text)
REPEATED_LESSON = JAVA_LESSON + "\n\n### Key Takeaways\n" + "\n".join([
    "- Inheritance in Java lets a subclass reuse fields and methods of a superclass.",
    "- Java allows a class to extend only one superclass, using the extends keyword.",
    "- Private members are not inherited directly.",
])


def _negate(sentence):
    if " not " in sentence:
        return sentence.replace(" not ", " ", 1)
    for old, new in ((" is ", " is not "), (" are ", " are not "), (" can ", " cannot "),
                     (" lets ", " never lets "), (" calls ", " never calls "),
                     (" sends ", " never sends "), (" means ", " never means ")):
        if old in sentence:
            return sentence.replace(old, new, 1)
    return "It is not true that " + sentence[0].lower() + sentence[1:]


# A question per kind of question, as a model writes them.
TEMPLATES = {
    "what": "What does the term {kw} mean here?",
    "why": "Why does {kw} matter in this case?",
    "applying": "How would you apply {kw} in a small program?",
    "a short": "In a realistic project, how does {kw} decide the outcome?",
    "the cause": "What results from {kw} in practice?",
    "how": "How does {kw} differ from the related idea?",
    "when": "When would a developer rely on {kw}?",
}


class FactLLM:
    """
    A scripted local model. For every FACT in the prompt it writes a
    multiple-choice question whose correct option is that fact. The
    blind answer check answers with the key, except for questions that
    contain a text in `disagree`.

    broken: {(write call number, fact number): function(question) -> question}
            to make a question invalid on purpose
    """

    name = "fake"
    model = "fake-model"

    def __init__(self, broken=None, disagree=(), available=True, fail_writes=False,
                 classification=None, delay=0.0, letters=False):
        self.broken = dict(broken or {})
        self.letters = letters          # reply as {"A": ...} with a correct_answer letter
        self.disagree = tuple(disagree)
        self.available = available
        self.fail_writes = fail_writes
        self.classification = classification
        self.delay = delay
        self.keys = {}
        self.writes = []          # the facts of each write call
        self.calls = []

    def is_available(self):
        return self.available

    def _write(self, prompt):
        lines = re.findall(r"^FACT \d+ \([^;]*; ask about ([^)]*)\): (.*)$", prompt, re.MULTILINE)
        facts = [fact for _, fact in lines]
        kinds = [next(v for k, v in TEMPLATES.items() if kind.startswith(k)) for kind, _ in lines]
        lesson = quiz.lesson_sentences(prompt.split("EXPLANATION:", 1)[1])
        call = len(self.writes)
        self.writes.append(facts)
        questions = []
        for number, fact in enumerate(facts, 1):
            words = [w for w in re.findall(r"[A-Za-z-]+", fact) if w.lower() not in learning.STOPWORDS]
            others = [s for s in lesson if quiz._overlap(s, fact) < 0.5][:12]
            others = (others[number % max(1, len(others)):] + others)[:2]
            question = {
                "fact": number,
                "question": kinds[number - 1].format(kw=" ".join(words[:3]).lower()),
                "options": [fact, _negate(fact)] + [_negate(o) for o in others],
                "answer_index": 0,
                "explanation": fact,
                "concept": " ".join(words[:3]).lower(),
            }
            transform = self.broken.get((call, number))
            if transform:
                question = transform(question)
            if self.letters:
                # the format the prompt asks for: the fact as option C
                options = question["options"]
                ordered = options[1:3] + [options[0]] + options[3:]
                question = {"question": question["question"],
                            "options": dict(zip("ABCD", ordered)), "correct_answer": "C",
                            "explanation": question["explanation"], "concept": question["concept"]}
                self.keys[question["question"]] = options[0]
                questions.append(question)
                continue
            questions.append(question)
            options = question.get("options") or []
            index = question.get("answer_index")
            if isinstance(index, int) and 0 <= index < len(options):
                self.keys[question["question"]] = options[index]
        return {"questions": questions, "next_topics": ["Polymorphism", "Abstraction"]}

    def _solve(self, prompt):
        answers, number, question, options = [], None, None, []

        def finish():
            if number is None:
                return
            right = self.keys.get(question)
            letters = [chr(65 + i) for i, o in enumerate(options) if o == right]
            if any(text in question or text in (right or "") for text in self.disagree):
                letters = [chr(65 + i) for i, o in enumerate(options) if o != right][:1]
            answers.append({"number": number, "correct": letters})

        for line in prompt.split("QUESTIONS:", 1)[1].splitlines():
            head = re.match(r"^(\d+)\. (.*)$", line)
            option = re.match(r"^   ([A-D])\. (.*)$", line)
            if head:
                finish()
                number, question, options = int(head.group(1)), head.group(2), []
            elif option:
                options.append(option.group(2))
        finish()
        return {"answers": answers}

    def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None):
        self.calls.append({"messages": messages, "json_schema": json_schema})
        if self.delay:
            time.sleep(self.delay)
        if json_schema is quiz.QUIZ_SCHEMA:
            if self.fail_writes:
                raise LLMUnavailable("the model is down")
            text = json.dumps(self._write(messages[-1]["content"]))
        elif json_schema is quiz.SOLVE_SCHEMA:
            text = json.dumps(self._solve(messages[-1]["content"]))
        elif json_schema is not None:
            text = json.dumps(self.classification or {})
        else:
            text = "Answer."
        return LLMResult(text=text, model=self.model, latency_ms=7)


def interaction(subject="Java inheritance", domain="Computer Science",
                area="Object-Oriented Programming", lesson=JAVA_LESSON,
                question="Explain Java inheritance", level="intermediate"):
    body = {
        "status": "success",
        "topic": question,
        "preferences": {"level": level, "style": "simple", "interests": []},
        "understanding": {"subject": subject, "domain": domain, "subdomain": area,
                          "intent": "explanation"},
        "content": {"content": lesson},
        "levels": [level],
        "variants": {level: {"status": "ready", "content": {"content": lesson}}},
    }
    return app_module.save_interaction(body)


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HISTORY_PATH", str(tmp_path / "history.db"))
    answering.clear_cache()
    yield
    answering.clear_cache()


def take(level="intermediate", llm=None, saved=None, nli=None, lesson=JAVA_LESSON):
    saved = saved or interaction(level=level, lesson=lesson)
    made = quiz.create(saved, level, llm or FactLLM(), nli=nli, rng=random.Random(1))
    return saved, made


def answer_key(made, wrong=0):
    """Answers with the first `wrong` questions answered wrongly."""

    answers = {}
    for index, q in enumerate(made["questions"]):
        right = q["answer_index"]
        answers[q["id"]] = (right + 1) % len(q["options"]) if index < wrong else right
    return answers


def writes(llm):
    return [c for c in llm.calls if c["json_schema"] is quiz.QUIZ_SCHEMA]


# ------------------------------------------------------------
# PROFILE: ONLY REAL DATA
# ------------------------------------------------------------

def test_a_new_learner_has_no_invented_numbers():
    snap = learning.snapshot()
    profile = snap["profile"]
    assert profile["has_data"] is False
    assert profile["accuracy"] is None and profile["questions"] == 0
    assert profile["usual_level"] is None
    assert profile["repeated_mistakes"] == [] and profile["improvement"] == []
    assert profile["by_difficulty"] == []
    assert snap["map"] == []
    assert snap["recommendations"][0]["action"] == "start"


def test_an_answered_question_is_recorded_once():
    saved = interaction()
    # a later update of the same interaction does not count again
    learning.record_study(saved)
    snap = learning.snapshot()
    assert snap["profile"]["questions"] == 1
    topic = snap["map"][0]["areas"][0]["topics"][0]
    assert topic["name"] == "Java inheritance" and topic["state"] == "LEARNING"
    assert snap["recommendations"][0]["action"] == "quiz"


def test_one_topic_under_different_wordings():
    assert learning.topic_key("Java inheritance") == learning.topic_key("Inheritance in Java")
    assert learning.topic_key("Recursions") == learning.topic_key("recursion")
    interaction(subject="Java inheritance")
    interaction(subject="Inheritance in Java", question="What is inheritance in Java?")
    profile = learning.snapshot()["profile"]
    assert profile["topics_studied"] == 1 and profile["questions"] == 2
    assert profile["revisited"] == [{"name": "Inheritance in Java", "questions": 2}]


def test_generate_records_the_question_in_the_profile():
    client = app_module.app.test_client()
    response = client.post("/generate", json={"topic": "What is recursion?",
                                              "preferences": {"level": "beginner"}})
    assert response.status_code == 200
    snap = client.get("/learning").get_json()
    assert snap["profile"]["questions"] == 1
    assert snap["profile"]["usual_level"]["value"] == "beginner"


# ------------------------------------------------------------
# KNOWLEDGE TARGETS AND QUIZ SIZE
# ------------------------------------------------------------

def test_quiz_size_follows_the_distinct_facts():
    # never fewer than five (phase 42)
    assert [quiz.quiz_size(n) for n in (2, 3, 4, 5, 8, 9, 10, 11, 30)] == [0, 0, 0, 5, 5, 6, 7, 8, 8]
    assert len(quiz.knowledge_targets(JAVA_LESSON)) == 7
    assert len(quiz.knowledge_targets(ML_LESSON)) == 9
    assert len(quiz.knowledge_targets(NETWORK_LESSON)) == 14


def test_repeated_information_is_one_target():
    # Key Takeaways repeating the text add no targets
    assert quiz.knowledge_targets(REPEATED_LESSON) == quiz.knowledge_targets(JAVA_LESSON)


def test_meta_sentences_and_misconceptions_are_not_targets():
    lesson = JAVA_LESSON + (" Imagine you are building a zoo app for your class project today. "
                            "Misconception: thinking that a subclass can extend two superclasses. "
                            "Now, let us look at a small example of this in real code.")
    assert quiz.knowledge_targets(lesson) == quiz.knowledge_targets(JAVA_LESSON)


def test_targets_are_spread_over_the_answer_and_recent_ones_go_last():
    targets = quiz.knowledge_targets(NETWORK_LESSON)
    chosen, spares = quiz.choose_targets(targets, 5)
    assert chosen[0] == targets[0] and chosen[-1] == targets[-1]
    assert len(set(chosen)) == 5 and set(chosen).isdisjoint(spares)
    again, _ = quiz.choose_targets(targets, 5, used=chosen)
    assert set(again).isdisjoint(chosen)


# ------------------------------------------------------------
# NORMALIZE AND VALIDATE ONE QUESTION (tests A-G)
# ------------------------------------------------------------

INHERITANCE = "A class to acquire properties and methods from another class"
SLOT = {"target": "Inheritance lets a class acquire properties and methods from another class.",
        "kind": "concept", "difficulty": "basic"}
LESSON_WORDS = quiz._words(JAVA_LESSON + " " + SLOT["target"])


def mcq(**changes):
    question = {
        "question": "What does inheritance allow in Java?",
        "options": {"A": INHERITANCE, "B": "A program to run without a JVM",
                    "C": "A variable to store multiple data types", "D": "A method to execute automatically"},
        "correct_answer": "A",
        "explanation": "Inheritance lets a class acquire properties and methods from another class.",
    }
    question.update(changes)
    return question


def validated(raw):
    return quiz.check_question(raw, SLOT, LESSON_WORDS)


def test_a_normal_mcq_passes():
    question, why = validated(mcq())
    assert why is None
    assert question["options"][question["answer_index"]] == INHERITANCE
    assert len(question["options"]) == 4 and question["type"] == "multiple_choice"


@pytest.mark.parametrize("key, value", [
    ("correct_answer", 0), ("correct_answer", "0"), ("correct_answer", "a"), ("correct_answer", "(A)"),
    ("correct_answer", "Option A"), ("correct_answer", "A."), ("correct", "A"), ("answer", "A"),
    ("correct_option", "A"), ("answer_index", 0), ("correct_answer", ["A"]),
])
def test_b_the_key_is_normalized_from_any_usual_form(key, value):
    raw = mcq()
    del raw["correct_answer"]
    raw[key] = value
    question, why = validated(raw)
    assert why is None and question["options"][question["answer_index"]] == INHERITANCE


@pytest.mark.parametrize("value", [INHERITANCE, INHERITANCE.lower() + ".", "A) " + INHERITANCE,
                                   "**" + INHERITANCE + "**"])
def test_c_the_key_can_be_the_option_text(value):
    question, why = validated(mcq(correct_answer=value))
    assert why is None and question["options"][question["answer_index"]] == INHERITANCE


@pytest.mark.parametrize("options", [
    [INHERITANCE, "A program to run without a JVM", "A variable to store multiple data types",
     "A method to execute automatically"],
    ["A) " + INHERITANCE, "B) A program to run without a JVM", "C) A variable to store multiple data types",
     "D) A method to execute automatically"],
    [{"label": INHERITANCE}, {"label": "A program to run without a JVM"},
     {"label": "A variable to store multiple data types"}, {"label": "A method to execute automatically"}],
    {"a": INHERITANCE, "b": "A program to run without a JVM", "c": "A variable to store multiple data types",
     "d": "A method to execute automatically"},
])
def test_options_are_normalized_from_any_usual_form(options):
    question, why = validated(mcq(options=options))
    assert why is None
    assert question["options"][0] == INHERITANCE and question["answer_index"] == 0


def test_markdown_and_long_questions_are_fine():
    question, why = validated(mcq(question="In Java, what does **inheritance** (the `extends` keyword) allow "
                                           "a class to do when it builds on another, larger class?"))
    assert why is None


def test_d_the_same_question_twice_keeps_the_first():
    first, _ = validated(mcq())
    second, _ = validated(mcq(question="What does inheritance allow in Java?!"))
    assert quiz.repeats(first, [], topic="Java inheritance") is None
    assert quiz.repeats(second, [first], topic="Java inheritance") is not None
    reworded, _ = validated(mcq(question="In Java, what is inheritance allowing?"))
    assert quiz.repeats(reworded, [first], topic="Java inheritance") is not None


def test_e_different_questions_on_the_same_topic_both_pass():
    first, _ = validated(mcq(question="What is inheritance in Java?"))
    second, _ = validated(mcq(
        question="Why is inheritance useful in object-oriented programming?",
        options={"A": "It lets classes reuse code instead of repeating it", "B": "It makes programs run without memory",
                 "C": "It removes the need for methods", "D": "It turns every class into an interface"},
        correct_answer="A", explanation="Inheritance lets a subclass reuse the fields and methods of a superclass."))
    assert first and second
    assert quiz.repeats(second, [first], topic="Java inheritance") is None


def test_the_same_options_and_answer_is_a_repeat():
    # traced with qwen2.5:3b: two questions, identical options, same answer
    options = {"A": "You check the smallest element in the list.", "B": "You check the middle element in the list.",
               "C": "You check the largest element in the list.", "D": "You check the target element directly."}
    slot = {"target": "You start with the middle element and check it.", "kind": "concept",
            "difficulty": "basic"}
    words = quiz._words("binary search middle element list check target find")
    first, _ = quiz.check_question({"question": "In binary search, what do you do first?", "options": options,
                                    "correct_answer": "B", "explanation": "You check the middle element."},
                                   slot, words)
    second, _ = quiz.check_question({"question": "What do you do until you find the target?", "options": options,
                                     "correct_answer": "B", "explanation": "You check the middle element."},
                                    slot, words)
    assert quiz.repeats(second, [first], topic="Binary search") == \
        "the same options and answer as another question"


def test_one_repeated_concept_label_is_not_a_repeat():
    # the cause of "Only 0 of the questions...": the model gave every
    # question the same long concept label
    label = ("binary search algorithm in Java implementation and explanation in the provided code and "
             "example, key takeaways about efficiency")
    first, _ = validated(mcq(concept=label))
    second, _ = validated(mcq(
        question="How many classes can a Java class extend?",
        options={"A": "Only one", "B": "Two", "C": "Any number", "D": "None"},
        correct_answer="A", explanation="Java allows a class to extend only one superclass.", concept=label))
    assert first["concept"] == "" and second["concept"] == ""       # not a concept name
    assert quiz.repeats(second, [first], topic="Java inheritance") is None


@pytest.mark.parametrize("raw, reason", [
    (mcq(options={"A": "a1", "B": "b1", "C": "c1"}, correct_answer="A"), "3 options instead of 4"),
    (mcq(options=["one", "two", "three"]), "3 options instead of 4"),
    (mcq(options=[INHERITANCE, "x", "y", "z", "w"]), "5 options instead of 4"),
    (mcq(correct_answer="E"), "the correct answer is not A-D"),
    (mcq(correct_answer=4), "the correct answer is not A-D"),
    (mcq(correct_answer="Something else entirely"), "matches no option"),
    (mcq(correct_answer=["A", "B"]), "not exactly one correct answer"),
    ({k: v for k, v in mcq().items() if k != "correct_answer"}, "no correct answer"),
    (mcq(options={"A": INHERITANCE, "B": INHERITANCE + ".", "C": "c c", "D": "d d"}), "two options are the same"),
    (mcq(options={"A": INHERITANCE, "B": "", "C": "c c", "D": "d d"}), "an empty option"),
    (mcq(options={"A": "True", "B": "False", "C": "Maybe", "D": "Never"}), "true/false"),
    (mcq(options={"A": INHERITANCE, "B": "b b", "C": "c c", "D": "All of the above"}), "all/none of the above"),
    (mcq(question=""), "no question text"),
    (mcq(question="Which planet is the largest?", options={"A": "Jupiter", "B": "Mars", "C": "Venus", "D": "Earth"},
         explanation="Jupiter is the largest planet."), "not about the answer"),
    ("not a question", "missing"),
])
def test_f_g_invalid_questions_are_rejected_with_the_rule(raw, reason):
    question, why = validated(raw)
    assert question is None and reason in why


# ------------------------------------------------------------
# THE QUIZ: 5 FIRST, ONLY INVALID ONES REPLACED, 6-8 OPTIONAL (test H)
# ------------------------------------------------------------

def test_h_five_valid_questions_are_returned_at_once():
    llm = FactLLM()
    _, made = take(llm=llm)
    assert len(made["questions"]) == 5
    for q in made["questions"]:
        assert q["type"] == "multiple_choice" and len(q["options"]) == 4
        assert q["options"][q["answer_index"]] == q["source"]
    # one call writes 5 questions, one checks the keys: nothing else
    assert [len(w) for w in llm.writes] == [5]
    assert made["generator"]["model_calls"] == 2
    assert len({q["source"] for q in made["questions"]}) == 5
    assert len({q["kind"] for q in made["questions"]}) == 5


def test_the_model_reply_in_the_new_format_is_accepted():
    llm = FactLLM(letters=True)          # options {"A": ...}, correct_answer "C"
    _, made = take(llm=llm)
    assert len(made["questions"]) == 5


def test_richer_answers_get_up_to_three_more_questions_afterwards():
    llm = FactLLM()
    _, six = take(lesson=ML_LESSON, llm=llm)
    assert len(six["questions"]) == 6 and [len(w) for w in llm.writes] == [5, 1]
    llm = FactLLM()
    _, eight = take(lesson=NETWORK_LESSON, llm=llm)
    assert len(eight["questions"]) == 8 and [len(w) for w in llm.writes] == [5, 3]
    assert len({q["source"] for q in eight["questions"]}) == 8


def test_extra_questions_that_fail_are_left_out():
    llm = FactLLM(broken={(1, 1): _three_options, (1, 2): _three_options})
    _, made = take(lesson=NETWORK_LESSON, llm=llm)
    assert len(made["questions"]) == 6                # 5 + the one extra that passed
    assert len(llm.writes) == 2                       # no replacement for extras


def test_no_extra_questions_after_the_time_budget(monkeypatch):
    monkeypatch.setattr(quiz, "TIME_BUDGET_S", 0)
    llm = FactLLM()
    _, made = take(lesson=NETWORK_LESSON, llm=llm)
    assert len(made["questions"]) == 5 and len(llm.writes) == 1


def test_the_key_stays_hidden_until_submission():
    _, made = take()
    shown = quiz.public(made)
    for q in shown["questions"]:
        assert not {"answer_index", "explanation", "source", "answer_check", "key_check"} & set(q)
    assert shown["topic"] == "Java inheritance"


def test_options_are_shuffled_but_the_key_follows():
    _, made = take(lesson=NETWORK_LESSON)
    positions = {q["answer_index"] for q in made["questions"]}
    assert len(positions) > 1                      # not always the first option
    assert all(q["options"][q["answer_index"]] == q["source"] for q in made["questions"])


def _three_options(q):
    return dict(q, options=q["options"][:3])


def test_only_invalid_questions_are_replaced():
    # Q2 and Q5 invalid: Q1, Q3, Q4 are kept, and only two are written again
    llm = FactLLM(broken={(0, 2): _three_options, (0, 5): lambda q: dict(q, answer_index=9)})
    _, made = take(llm=llm)
    assert len(made["questions"]) == 5
    first, second = llm.writes
    assert len(first) == 5 and len(second) == 2
    assert not set(second) & set(first)                 # on unused facts
    dropped = " | ".join(made["generator"]["dropped"])
    assert "question 2" in dropped and "3 options instead of 4" in dropped
    assert "question 5" in dropped and "not A-D" in dropped


def test_a_repeated_question_is_rejected_and_replaced():
    llm = FactLLM()
    original = llm._write

    def write(prompt):
        data = original(prompt)
        if len(llm.writes) == 1:
            # the model writes question 1 again in place of question 4
            data["questions"][3] = dict(data["questions"][0], fact=4)
        return data

    llm._write = write
    _, made = take(llm=llm)
    assert len(made["questions"]) == 5
    # one new attempt for it, plus the margin, on the 2 unused facts
    assert len(llm.writes[1]) == min(1 + quiz.REPLACEMENT_MARGIN, 2)
    assert "question 4" in " ".join(made["generator"]["dropped"])
    signatures = [q["question"] + q["options"][q["answer_index"]] for q in made["questions"]]
    assert len(set(signatures)) == 5


def test_generation_is_bounded_and_fails_cleanly():
    # every question invalid: two writing calls at most, then a clear error
    llm = FactLLM(broken={(c, n): _three_options for c in range(5) for n in range(1, 9)})
    started = time.monotonic()
    with pytest.raises(quiz.QuizError, match="could verify only 0"):
        take(llm=llm)
    assert len(llm.writes) == 2
    assert time.monotonic() - started < 5


def test_a_slow_first_call_still_gets_its_replacement(monkeypatch):
    monkeypatch.setattr(quiz, "TIME_BUDGET_S", 0)
    llm = FactLLM(broken={(0, 1): _three_options})
    _, made = take(llm=llm)
    assert len(made["questions"]) == 5 and len(llm.writes) == 2


def test_the_blind_answer_check_drops_a_disputed_key():
    target = quiz.knowledge_targets(JAVA_LESSON)[3]
    llm = FactLLM(disagree=[target])
    _, made = take(llm=llm)
    assert len(made["questions"]) == 5
    assert target not in [q["source"] for q in made["questions"]]
    assert "answer check chose another option" in " ".join(made["generator"]["dropped"])
    assert all(q["answer_check"] == "agreed" for q in made["questions"])


class SupportsAll:
    """Supports what the answer says word for word (the facts), nothing else."""

    def predict(self, pairs):
        return [{"entailment": 0.9 if h.rstrip(".") in p else 0.05, "neutral": 0.05, "contradiction": 0.05}
                for p, h in pairs]


def test_a_question_the_answer_check_skips_is_kept_only_if_supported():
    class Skipping(FactLLM):
        def _solve(self, prompt):
            data = super()._solve(prompt)
            data["answers"] = data["answers"][1:]          # question 1 not answered
            return data

    _, made = take(llm=Skipping(), nli=SupportsAll())
    assert len(made["questions"]) == 5
    assert sorted(q["answer_check"] for q in made["questions"]).count("skipped") == 1
    with pytest.raises(quiz.QuizError):
        # without the NLI model nothing vouches for the skipped ones
        class SkippingAll(FactLLM):
            def _solve(self, prompt):
                return {"answers": []}
        take(llm=SkippingAll())


def test_no_single_correct_option_is_rejected():
    class Unsure(FactLLM):
        solved = 0

        def _solve(self, prompt):
            data = super()._solve(prompt)
            self.solved += 1
            if self.solved == 1:
                data["answers"][0] = {"number": 1, "answer": "X"}
            return data

    _, made = take(llm=Unsure())
    assert "no single correct option" in " ".join(made["generator"]["dropped"])
    assert len(made["questions"]) == 5


def test_a_key_the_answer_does_not_support_is_dropped():
    class FakeNLI(SupportsAll):
        def predict(self, pairs):
            rows = super().predict(pairs)
            for (_, h), row in zip(pairs, rows):
                if "same signature" in h:
                    row["entailment"] = 0.05
            return rows

    _, made = take(nli=FakeNLI())
    assert len(made["questions"]) == 5
    assert all(q["key_check"] == "supported" for q in made["questions"])
    assert "does not support its key" in " ".join(made["generator"]["dropped"])
    assert "NLI model" in made["generator"]["key_check"]


def test_quiz_failures_are_reported_not_crashes():
    saved = interaction()
    with pytest.raises(quiz.QuizError):
        quiz.create(saved, "intermediate", FactLLM(fail_writes=True))
    with pytest.raises(quiz.QuizError, match="unavailable"):
        quiz.create(saved, "intermediate", FactLLM(available=False))
    with pytest.raises(quiz.QuizError, match="too short"):
        quiz.create(interaction(lesson="Too short."), "intermediate", FactLLM())
    few = "A cat is a mammal with fur and whiskers. " * 10
    with pytest.raises(quiz.QuizError, match="distinct facts"):
        quiz.create(interaction(lesson=few), "intermediate", FactLLM())


def test_difficulty_adapts_to_the_topic_record():
    mix, note = quiz.difficulty_mix("intermediate", None)
    assert mix == quiz.DIFFICULTY_PLANS["intermediate"] and note is None
    mix, note = quiz.difficulty_mix("intermediate", {"state": "NEEDS_PRACTICE",
                                                     "recent": {"correct": 1, "total": 5}})
    assert mix == quiz.DIFFICULTY_PLANS["beginner"] and "1/5" in note
    mix, _ = quiz.difficulty_mix("intermediate", {"state": "STRONG", "recent": {"correct": 5, "total": 5}})
    assert mix == quiz.DIFFICULTY_PLANS["advanced"]


def test_repeats_across_quizzes_are_found_without_the_model():
    other = {"question": "How many superclasses can one Java class extend?",
             "options": ["One", "Two", "Three", "Any number"], "answer_index": 0}
    assert quiz.repeats(other, [], avoid=[{"question": other["question"], "answer": "One"}]) \
        == "repeats a question from a recent quiz"
    assert quiz.repeats(other, [], avoid=[{"question": "What does the super keyword call?", "answer": "x"}]) is None


# ------------------------------------------------------------
# GRADING -> PROFILE -> MAP -> RECOMMENDATION
# ------------------------------------------------------------

def test_high_score_makes_the_topic_strong_and_suggests_what_is_next():
    _, made = take()
    result = quiz.submit(made["id"], answer_key(made, wrong=1))
    assert (result["correct"], result["total"], result["accuracy"]) == (4, 5, 80)
    assert result["state_before"] == "LEARNING" and result["state_after"] == "STRONG"
    assert len(result["weak_concepts"]) == 1

    snap = learning.snapshot()
    assert snap["profile"]["accuracy"] == 80
    assert snap["profile"]["strong"] == ["Java inheritance"]
    topics = {t["name"]: t for t in snap["map"][0]["areas"][0]["topics"]}
    assert topics["Java inheritance"]["state"] == "STRONG"
    assert topics["Polymorphism"]["state"] == "NOT_STARTED"
    nxt = [r for r in snap["recommendations"] if r["action"] == "learn_next"]
    assert nxt[0]["topic"] == "Polymorphism" and "4/5" in nxt[0]["reason"]


def test_low_score_marks_the_topic_and_its_concepts_for_practice():
    _, made = take()
    result = quiz.submit(made["id"], answer_key(made, wrong=3))
    assert (result["correct"], result["accuracy"]) == (2, 40)
    assert result["state_after"] == "NEEDS_PRACTICE"
    assert len(result["weak_concepts"]) == 3

    snap = learning.snapshot()
    assert snap["profile"]["needs_practice"] == ["Java inheritance"]
    first = snap["recommendations"][0]
    assert first["action"] == "revise" and "2/5" in first["reason"]
    assert first["level"] == "beginner"         # one level easier than the quiz
    assert not any(r["action"] == "learn_next" for r in snap["recommendations"])


def test_a_quiz_counts_once():
    _, made = take()
    first = quiz.submit(made["id"], answer_key(made, wrong=2))
    again = quiz.submit(made["id"], answer_key(made, wrong=0))
    assert first["already_submitted"] is False and again["already_submitted"] is True
    assert again["correct"] == first["correct"] == 3
    profile = learning.snapshot()["profile"]
    assert profile["quizzes"] == 1 and profile["answers"] == {"correct": 3, "total": 5}


def test_an_incomplete_submission_is_rejected_and_not_counted():
    _, made = take()
    answers = answer_key(made)
    answers.pop("q3")
    with pytest.raises(quiz.InvalidSubmission):
        quiz.submit(made["id"], answers)
    with pytest.raises(quiz.InvalidSubmission):
        quiz.submit(made["id"], {**answer_key(made), "q1": 7})
    assert learning.snapshot()["profile"]["quizzes"] == 0


def test_another_quiz_adds_to_the_record_instead_of_overwriting_it():
    llm = FactLLM()
    saved, first = take(llm=llm)
    quiz.submit(first["id"], answer_key(first, wrong=4))                  # 1/5
    assert learning.topic_state(first["topic_key"])["state"] == "NEEDS_PRACTICE"

    _, second = take(saved=saved, llm=llm)
    assert second["adaptation"].startswith("Easier mix")
    quiz.submit(second["id"], answer_key(second))                         # 5/5
    state = learning.topic_state(first["topic_key"])
    assert state["recent"] == {"correct": 6, "total": 10, "quizzes": 2}
    assert state["state"] == "DEVELOPING"
    assert [h["correct"] for h in state["history"]] == [1, 5]

    _, third = take(saved=saved, llm=llm)
    quiz.submit(third["id"], answer_key(third))                           # 5/5
    state = learning.topic_state(first["topic_key"])
    assert state["state"] == "STRONG"                                     # last two: 10/10
    profile = learning.snapshot()["profile"]
    assert profile["answers"] == {"correct": 11, "total": 15} and profile["quizzes"] == 3
    assert profile["improvement"][0]["first"] == {"correct": 1, "total": 5}
    assert profile["improvement"][0]["latest"] == {"correct": 5, "total": 5}
    assert profile["improvement"][0]["change"] == 80
    assert sum(d["total"] for d in profile["by_difficulty"]) == 15
    assert sum(d["correct"] for d in profile["by_difficulty"]) == 11


def test_a_concept_missed_twice_is_a_repeated_mistake():
    llm = FactLLM()
    saved, first = take(llm=llm)
    _, second = take(saved=saved, llm=llm)
    common = {q["concept"] for q in first["questions"]} & {q["concept"] for q in second["questions"]}
    assert common
    concept = sorted(common)[0]

    def missing(made):
        return {q["id"]: (q["answer_index"] + 1) % 4 if q["concept"] == concept else q["answer_index"]
                for q in made["questions"]}

    quiz.submit(first["id"], missing(first))
    quiz.submit(second["id"], missing(second))
    mistakes = learning.snapshot()["profile"]["repeated_mistakes"]
    assert mistakes == [{"topic": "Java inheritance", "concept": concept, "times": 2,
                         "still_missed": True}]


def test_a_new_quiz_asks_about_other_parts_of_the_answer():
    llm = FactLLM()
    saved, first = take(lesson=NETWORK_LESSON, llm=llm)
    _, second = take(saved=saved, llm=llm)
    targets = quiz.knowledge_targets(NETWORK_LESSON)
    first_facts = {fact for write in llm.writes[:2] for fact in write}
    second_facts = set(llm.writes[2])
    # the second quiz starts with facts the first did not use
    assert len(second_facts) == 5 and not second_facts & first_facts
    assert second_facts <= set(targets)
    assert len(second["questions"]) >= 5
    # and no question of the first quiz comes back
    asked = [{"question": q["question"], "answer": q["options"][q["answer_index"]]}
             for q in first["questions"]]
    assert not any(quiz.repeats(q, [], avoid=asked) for q in second["questions"])


def test_subjects_stay_separate():
    _, java = take()
    quiz.submit(java["id"], answer_key(java))
    ml = interaction(subject="Supervised learning", domain="Machine Learning", area="",
                     lesson=ML_LESSON, question="What is supervised learning?")
    snap = learning.snapshot()
    domains = {d["name"]: d for d in snap["map"]}
    assert set(domains) == {"Computer Science", "Machine Learning"}
    assert domains["Machine Learning"]["areas"][0]["topics"][0]["state"] == "LEARNING"
    assert domains["Computer Science"]["counts"]["STRONG"] == 1
    assert ml["interaction_id"]


def test_damaged_rows_do_not_break_the_profile():
    _, made = take()
    quiz.submit(made["id"], answer_key(made))
    with sqlite3.connect(config.HISTORY_PATH) as db:
        db.execute("UPDATE quiz_attempts SET result = '{broken'")
        db.execute("UPDATE quizzes SET quiz = 'nope'")
    snap = learning.snapshot()
    assert snap["profile"]["quizzes"] == 1 and snap["profile"]["accuracy"] == 100


def test_strong_without_suggestions_recommends_the_next_level():
    llm = FactLLM()
    llm_write = llm._write

    def no_topics(prompt):
        data = llm_write(prompt)
        data["next_topics"] = []
        return data

    llm._write = no_topics
    _, made = take(level="beginner", llm=llm)
    quiz.submit(made["id"], answer_key(made))
    recs = learning.snapshot()["recommendations"]
    assert recs[0]["action"] == "level_up" and recs[0]["level"] == "intermediate"
    assert "at simple level" in recs[0]["reason"] and "intermediate level" in recs[0]["reason"]


# ------------------------------------------------------------
# THE LOOP CLOSES: THE NEXT ANSWER ADAPTS
# ------------------------------------------------------------

def system_prompt_for(question):
    preferences = app_module.with_learner_context(question, {"level": "beginner", "style": "simple"})
    return preferences, build_answer_messages("q", {"intent": "explanation"}, preferences)[0]["content"]


def test_a_weak_topic_is_explained_more_simply_with_what_was_missed():
    _, made = take()
    result = quiz.submit(made["id"], answer_key(made, wrong=3))
    preferences, system = system_prompt_for("Explain inheritance in Java again")
    assert preferences["learner"]["state"] == "NEEDS_PRACTICE"
    assert "Explain more simply" in system and "extra concrete example" in system
    assert "answered questions on these points wrongly" in system
    assert all(c in system for c in result["weak_concepts"])
    # other topics are not affected
    assert learning.learner_context("What is photosynthesis?") is None
    # a different record is a different cached answer
    assert answering._cache_key("q", preferences) != answering._cache_key(
        "q", {"level": "beginner", "style": "simple"})


def test_repeated_strong_results_go_deeper():
    llm = FactLLM()
    saved, first = take(llm=llm)
    quiz.submit(first["id"], answer_key(first))
    _, second = take(saved=saved, llm=llm)
    quiz.submit(second["id"], answer_key(second))
    preferences, system = system_prompt_for("Explain inheritance in Java")
    assert preferences["learner"]["state"] == "STRONG"
    assert "go a little deeper" in system
    assert "Explain more simply" not in system


# ------------------------------------------------------------
# ROUTES
# ------------------------------------------------------------

def test_quiz_routes_full_loop(monkeypatch):
    llm = FactLLM()
    monkeypatch.setattr(app_module, "get_backend", lambda: llm)
    monkeypatch.setattr(app_module, "get_nli", lambda: None)
    client = app_module.app.test_client()
    saved = interaction()
    body = {"interaction_id": saved["interaction_id"], "level": "intermediate"}

    # prepared when the page asks for the state, handed over when opened (phase 42)
    made = claim_quiz(client, saved["interaction_id"], "intermediate")
    assert made.status_code == 201
    shown = made.get_json()["quiz"]
    assert len(shown["questions"]) == 5
    assert all(len(q["options"]) == 4 for q in shown["questions"])
    assert "answer_index" not in json.dumps(shown)

    # refresh: the unfinished quiz is reopened, not rewritten
    again = client.post("/learning/quiz", json=body)
    assert again.status_code == 200 and again.get_json()["quiz"]["id"] == shown["id"]
    latest = client.get(f"/learning/quiz/latest?interaction_id={saved['interaction_id']}&level=intermediate")
    assert latest.get_json()["quiz"]["id"] == shown["id"] and latest.get_json()["result"] is None

    stored, _ = learning.get_quiz(shown["id"])
    answers = answer_key(stored)
    submitted = client.post(f"/learning/quiz/{shown['id']}/submit", json={"answers": answers})
    assert submitted.status_code == 200
    result = submitted.get_json()["result"]
    assert result["correct"] == 5 and result["state_after"] == "STRONG"
    twice = client.post(f"/learning/quiz/{shown['id']}/submit", json={"answers": answers})
    assert twice.get_json()["result"]["already_submitted"] is True
    assert client.get("/learning").get_json()["profile"]["quizzes"] == 1

    reopened = client.get(f"/learning/quiz/{shown['id']}").get_json()
    assert reopened["result"]["correct"] == 5

    # the next quiz was prepared when this one was opened
    fresh = client.post("/learning/quiz", json={**body, "new": True})
    assert fresh.status_code == 201 and fresh.get_json()["quiz"]["id"] != shown["id"]


def test_route_errors_are_clean(monkeypatch):
    monkeypatch.setattr(app_module, "get_backend", lambda: FactLLM(available=False))
    client = app_module.app.test_client()
    assert client.post("/learning/quiz", data="nope", content_type="application/json").status_code == 400
    assert client.post("/learning/quiz", json={"level": "beginner"}).status_code == 400
    assert client.post("/learning/quiz", json={"interaction_id": "x", "level": "expert"}).status_code == 400
    assert client.post("/learning/quiz", json={"interaction_id": "0" * 32,
                                               "level": "beginner"}).status_code == 404
    saved = interaction()
    # the model is down: the preparation failed, no quiz is opened, nothing breaks
    failed = claim_quiz(client, saved["interaction_id"], "intermediate")
    assert failed.status_code == 409 and failed.get_json()["prep"]["state"] == "FAILED"
    assert client.get("/learning/quiz/" + "f" * 32).status_code == 404
    assert client.post("/learning/quiz/" + "f" * 32 + "/submit", json={"answers": {}}).status_code == 404
    assert client.delete("/learning", json={}).status_code == 400

    # the answer pipeline is untouched by a quiz failure
    answer = client.post("/generate", json={"topic": "What is recursion?"})
    assert answer.status_code == 200 and answer.get_json()["content"]


def test_reset_clears_learning_but_not_history():
    _, made = take()
    quiz.submit(made["id"], answer_key(made))
    client = app_module.app.test_client()
    assert client.delete("/learning", json={"confirm": True}).status_code == 200
    assert learning.snapshot()["profile"]["has_data"] is False
    assert history.list_interactions()["total"] == 1


def test_when_unused_facts_run_out_a_failed_fact_is_asked_again():
    # 7 facts: 5 asked, 2 spare. Three invalid questions still get their
    # one new attempt each: two on the spares, one on its own fact.
    llm = FactLLM(broken={(0, n): _three_options for n in (1, 2, 3)})
    _, made = take(llm=llm)
    assert len(made["questions"]) == 5
    first, second = llm.writes
    assert len(second) == 3
    assert len(set(second) - set(first)) == 2 and len(set(second) & set(first)) == 1


def test_a_reply_cut_off_by_the_token_limit_keeps_its_complete_questions():
    # traced with qwen2.5:3b: a reply cut off in the middle of question 3
    full = json.dumps({"questions": [mcq(), mcq(question="How many superclasses can a class extend?",
                                                 options={"A": "One", "B": "Two", "C": "Three", "D": "Any"})]})
    cut = full[:-2] + ', {"question": "What does super do?", "options": {"A": "Calls the par'
    data = quiz._parse_json(cut)
    assert [q["question"] for q in data["questions"]] == [
        "What does inheritance allow in Java?", "How many superclasses can a class extend?"]
    fenced = "Here is the quiz:\n```json\n" + full + "\n```"
    assert len(quiz._parse_json(fenced)["questions"]) == 2
    with pytest.raises(LLMUnavailable):
        quiz._parse_json("I cannot write a quiz.")



def test_the_same_point_with_other_words_is_a_repeat():
    # traced with qwen2.5:3b on "How does a neural network learn?"
    slot = {"target": "The network adjusts the weights of its connections to reduce the error.",
            "kind": "concept", "difficulty": "basic"}
    words = quiz._words("neural network improve performance adjust weights connections prediction error time")
    first, _ = quiz.check_question({
        "question": "How does a neural network improve its performance over time?",
        "options": {"A": "By removing connections between neurons", "B": "By adjusting the weights of its connections",
                    "C": "By changing the number of neurons", "D": "By increasing the learning rate"},
        "correct_answer": "B", "explanation": "It adjusts the weights of its connections."}, slot, words)
    second, _ = quiz.check_question({
        "question": "What does a neural network do to improve its performance after making a prediction?",
        "options": {"A": "It adjusts the weights of its connections", "B": "It removes connections between neurons",
                    "C": "It increases the number of neurons", "D": "It resets all weights to zero"},
        "correct_answer": "A", "explanation": "It adjusts the weights of its connections."}, slot, words)
    assert quiz.repeats(second, [first], topic="Neural network") == "tests the same point as another question"


def test_a_second_supported_option_makes_a_question_ambiguous():
    lesson = "TCP is connection-oriented, while UDP is connectionless. TCP provides reliable, ordered delivery."
    question = {"question": "What is the main difference between TCP and UDP?",
                "options": ["TCP provides reliable, ordered delivery.", "TCP is connection-oriented, while UDP is connectionless.",
                            "Both protocols are connection-oriented ones.", "UDP is slower than TCP in every case."],
                "answer_index": 0, "explanation": "TCP provides reliable, ordered delivery."}
    verdicts, used = quiz.nli_check([question], lesson, SupportsAll())
    assert used and verdicts == ["another option is also supported by the answer"]



def test_only_statements_are_judged_as_second_right_options():
    assert quiz.is_statement("A class can implement multiple interfaces.")
    assert quiz.is_statement("TCP is connection-oriented, while UDP is connectionless.")
    for fragment in ("To override a superclass method", "That a subclass implements an interface",
                     "The number of neurons in the network", "By adjusting the weights", "While loop"):
        assert not quiz.is_statement(fragment)



def test_a_true_statement_can_still_be_a_wrong_answer():
    lesson = "A subclass uses extends to inherit from a superclass. A subclass can override a superclass method."
    question = {"question": "What does the extends keyword in Java indicate?",
                "options": ["A subclass inherits from a superclass.", "A subclass can override a superclass method.",
                            "A class is declared as abstract here.", "A method is declared as static here."],
                "answer_index": 0, "explanation": "A subclass uses extends to inherit from a superclass."}
    verdicts, _ = quiz.nli_check([question], lesson, SupportsAll())
    assert verdicts == [None]



def test_no_replacement_after_an_abnormally_slow_first_call(monkeypatch):
    monkeypatch.setattr(quiz, "REPLACE_WITHIN_S", 0)
    monkeypatch.setattr(quiz, "RESCUE_WITHIN_S", 0)
    llm = FactLLM(broken={(0, 1): _three_options})
    # no replacement round after the slow call; the 4 valid questions are a
    # short quiz (the answer has its five facts; user decision 2026-12-20)
    _, made = take(llm=llm)
    assert len(llm.writes) == 1
    assert len(made["questions"]) == 4 and made["short"] is True



def test_the_same_answer_to_a_slightly_different_question_is_a_repeat():
    # traced with qwen2.5:3b: both answers are "adjust the weights"
    slot = {"target": "The network adjusts the weights of its connections based on the error.",
            "kind": "concept", "difficulty": "basic"}
    words = quiz._words("neural network learning process adjust weights connections error predictions improve")
    first, _ = quiz.check_question({
        "question": "What is a neural network's learning process based on?",
        "options": {"A": "Training a class of students", "B": "Using a traditional algorithm",
                    "C": "Counting the neurons in each layer", "D": "Adjusting the weights of connections based on error"},
        "correct_answer": "D", "explanation": "Learning adjusts the weights of the connections."}, slot, words)
    second, _ = quiz.check_question({
        "question": "In a neural network, how does the network learn to improve its predictions?",
        "options": {"A": "By changing the number of neurons", "B": "By removing connections",
                    "C": "By increasing the input layer", "D": "By adjusting the weights of the connections"},
        "correct_answer": "D", "explanation": "It adjusts the weights of the connections."}, slot, words)
    assert quiz.repeats(second, [first], topic="Neural network") == "tests the same point as another question"



def test_the_replacement_call_lists_the_questions_already_in_the_quiz():
    llm = FactLLM(broken={(0, 2): _three_options})
    _, made = take(llm=llm)
    first, second = [c["messages"][1]["content"] for c in writes(llm)]
    assert "ALREADY IN THE QUIZ" not in first
    kept = [q["question"] for q in made["questions"] if q["source"] in llm.writes[0]]
    assert len(kept) == 4
    assert "ALREADY IN THE QUIZ" in second and all(q in second for q in kept)



def test_analogies_are_used_only_when_facts_run_out():
    lesson = NETWORK_LESSON + " This is like a mail carrier who checks every letter twice before delivery."
    targets = quiz.knowledge_targets(lesson)
    analogy = [t for t in targets if quiz.is_analogy(t)]
    assert len(analogy) == 1
    chosen, spares = quiz.choose_targets(targets, 5)
    assert analogy[0] not in chosen and spares[-1] == analogy[0] or analogy[0] in spares
    assert quiz.is_analogy("It's like breaking down a complex task into smaller parts.")
    assert quiz.is_analogy("You can think of this as a recursive function.")
    assert not quiz.is_analogy("Recursion in Java is when a function calls itself.")


def test_an_answer_with_few_distinct_points_says_so():
    llm = FactLLM()
    original = llm._write

    def same_every_time(prompt):
        data = original(prompt)
        first = data["questions"][0]
        data["questions"] = [dict(first, fact=n + 1) for n in range(len(data["questions"]))]
        return data

    llm._write = same_every_time
    with pytest.raises(quiz.QuizError, match="only a few distinct points"):
        take(llm=llm)
