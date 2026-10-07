"""A stand-in quiz writer for browser tests (no language model needed).

For each FACT the quiz engine assigns, it writes a multiple-choice
question whose correct option is that fact, in the JSON the local model
is asked for, so the engine's local checks and the blind answer check
all run unchanged. Used by server.py when NEXORA_TEST_FAKE_QUIZ is set.
"""

import json
import re
import time

import learning
import quiz
from llm import LLMResult, LLMUnavailable

# A question per kind of question (quiz.KIND_TEXT), as a model writes them.
TEMPLATES = {
    "what": "What does the explanation mean by {kw}?",
    "why": "Why does {kw} matter, according to the explanation?",
    "applying": "How would you apply {kw} in a small example?",
    "a short": "In a realistic situation, how does {kw} decide the outcome?",
    "the cause": "What follows from {kw}?",
    "how": "How does {kw} differ from the related idea?",
    "when": "When is {kw} useful in practice?",
}


def _negate(sentence):
    if " not " in sentence:
        return sentence.replace(" not ", " ", 1)
    for old, new in ((" is ", " is not "), (" are ", " are not "), (" can ", " cannot "),
                     (" has ", " never has "), (" uses ", " never uses ")):
        if old in sentence:
            return sentence.replace(old, new, 1)
    return "It is not true that " + sentence[0].lower() + sentence[1:]


class FakeQuizLLM:
    name = "fake-quiz"
    model = "fake-quiz-writer"

    def __init__(self, delay=0.0, fail=False):
        self.delay = delay
        self.fail = fail
        self.keys = {}

    def is_available(self):
        return True

    def _write(self, prompt):
        lines = re.findall(r"^FACT \d+ \([^;]*; ask about ([^)]*)\): (.*)$", prompt, re.MULTILINE)
        lesson = quiz.lesson_sentences(prompt.split("EXPLANATION:", 1)[1])
        questions = []
        for number, (kind, fact) in enumerate(lines, 1):
            words = [w for w in re.findall(r"[A-Za-z0-9-]+", fact) if w.lower() not in learning.STOPWORDS]
            template = next(v for k, v in TEMPLATES.items() if kind.startswith(k))
            others = [s for s in lesson if quiz._overlap(s, fact) < 0.5]
            others = (others[number % max(1, len(others)):] + others)[:2]
            options = [fact, _negate(fact)] + [_negate(o) for o in others]
            question = template.format(kw=" ".join(words[:4]).lower())
            questions.append({"fact": number, "question": question, "options": options,
                              "answer_index": 0, "explanation": fact,
                              "concept": " ".join(words[:3]).lower()})
            self.keys[question] = fact
        return {"questions": questions, "next_topics": ["Related idea one", "Related idea two"]}

    def _solve(self, prompt):
        answers, current, options, number = [], None, [], None
        for line in prompt.split("QUESTIONS:", 1)[1].splitlines() + ["9999. end"]:
            head = re.match(r"^(\d+)\. (.*)$", line)
            option = re.match(r"^   ([A-D])\. (.*)$", line)
            if head:
                if number is not None:
                    right = self.keys.get(current)
                    answers.append({"number": number,
                                    "correct": [chr(65 + i) for i, o in enumerate(options) if o == right]})
                number, current, options = int(head.group(1)), head.group(2), []
            elif option:
                options.append(option.group(2))
        return {"answers": answers}

    def chat(self, messages, temperature=0.3, max_tokens=800, json_schema=None):
        if self.fail:
            raise LLMUnavailable("test failure: the quiz writer is switched off")
        if self.delay:
            time.sleep(self.delay)
        prompt = messages[-1]["content"]
        data = self._write(prompt) if json_schema is quiz.QUIZ_SCHEMA else self._solve(prompt)
        return LLMResult(text=json.dumps(data), model=self.model, latency_ms=5)
