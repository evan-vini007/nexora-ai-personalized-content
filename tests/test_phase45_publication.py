"""The publication decision for generated answers (backend/publication.py):
what is still contradicted after the sentence corrections is repaired with
its section (verified again) or held back from the published text and
listed with its evidence; claims without decisive evidence are left alone;
bounded model calls; course lessons may hold back at most two statements.
"""

import json

import course_prep
import publication
from llm import LLMResult

EVIDENCE = [{"chunk_id": "e1", "doc_id": "e1", "title": "Java", "heading": "Java",
             "text": "Java was released by Sun Microsystems in 1995.", "source_label": "Notes: Java",
             "origin": "curated", "url": None, "license": None, "term_coverage": 1.0, "matched_terms": [],
             "method": "bm25"}]

ANSWER = """Java is a programming language used for many kinds of software.

## History
Java was released by Microsoft in 1991. It was designed to run on many devices.

## Running programs
Java programs run on the Java Virtual Machine. The JVM loads compiled bytecode.
"""


class EvidenceNLI:
    model_name, device, loaded = "fake-nli", "cpu", True

    def is_installed(self):
        return True

    def predict(self, pairs):
        rows = []
        for premise, hypothesis in pairs:
            joined = f"{premise} {hypothesis}".lower()
            if "microsoft" in joined and "sun microsystems" in joined:
                rows.append({"entailment": 0.01, "neutral": 0.02, "contradiction": 0.97})
            elif hypothesis.rstrip(".").lower() in premise.lower():
                rows.append({"entailment": 0.96, "neutral": 0.02, "contradiction": 0.02})
            else:
                rows.append({"entailment": 0.05, "neutral": 0.9, "contradiction": 0.05})
        return rows


class SectionLLM:
    name, model = "fake", "fake-model"

    def __init__(self, section):
        self.section = section
        self.calls = 0

    def is_available(self):
        return True

    def chat(self, messages, **kwargs):
        self.calls += 1
        return LLMResult(text=json.dumps({"section": self.section}), model="fake-model", latency_ms=3)


def claim(cid, text, status, section="", evidence=None):
    return {"id": cid, "text": text, "source_sentence": text, "section": section, "block": "paragraph",
            "status": status, "reason": "test", "evidence": evidence, "signals": {"absolute_terms": []},
            "contradiction_score": 0.97 if status == "CONTRADICTED" else 0.02}


def result_with(claims, available=True, content=ANSWER, edits=()):
    return {"content": content, "claims": {"claims": claims, "skipped": []},
            "verification": {"available": available, "counts": {}}, "consistency": [],
            "correction": {"edits": list(edits)}}


WRONG = claim("c2", "Java was released by Microsoft in 1991.", "CONTRADICTED", "History",
              {"text": EVIDENCE[0]["text"], "source_label": "Notes: Java", "title": "Java"})
FINE = claim("c3", "Java programs run on the Java Virtual Machine.", "SUPPORTED", "Running programs")
UNSURE = claim("c4", "It was designed to run on many devices.", "UNCERTAIN", "History")


def decide(result, llm=None):
    return publication.decide(result, "Java", EVIDENCE, llm, EvidenceNLI(), search=lambda q, k=5, min_coverage=None: [])


# ------------------------------------------------------------
# NOTHING LEFT TO FIX
# ------------------------------------------------------------

def test_an_answer_with_nothing_contradicted_is_published_as_verified():
    record = decide(result_with([FINE, UNSURE]))
    assert record["status"] == "verified" and record["held_back"] == []


def test_an_answer_fixed_by_the_sentence_corrections_says_so():
    record = decide(result_with([FINE], edits=[{"action": "rewritten"}]))
    assert record["status"] == "corrected" and record["corrected_sentences"] == 1


def test_an_unverified_answer_is_never_published_as_verified():
    record = decide(result_with([FINE], available=False))
    assert record["status"] == "unverified" and "not as verified" in record["explanation"]


# ------------------------------------------------------------
# SECTION REPAIR
# ------------------------------------------------------------

def test_a_contradicted_section_is_repaired_and_verified_again():
    repaired = ("## History\nJava was released by Sun Microsystems in 1995. It was designed to run on many "
                "devices.")
    result = result_with([dict(WRONG), dict(FINE), dict(UNSURE)])
    llm = SectionLLM(repaired)
    record = decide(result, llm)
    assert record["status"] == "corrected" and len(record["sections_repaired"]) == 1
    assert "Sun Microsystems in 1995" in result["content"] and "Microsoft" not in result["content"]
    assert not any(c["status"] == "CONTRADICTED" for c in result["claims"]["claims"])
    assert any(c.get("repaired") and c["status"] == "SUPPORTED" for c in result["claims"]["claims"])
    assert llm.calls == 1


def test_a_repair_that_adds_facts_is_rejected_and_the_sentence_held_back():
    invented = ("## History\nJava was created at a secret laboratory on the moon by robots in 2050, with "
                "quantum compilers. It was designed to run on many devices.")
    result = result_with([dict(WRONG), dict(FINE), dict(UNSURE)])
    record = decide(result, SectionLLM(invented))
    assert record["status"] == "held_back"
    assert "neither the section nor the evidence" in " ".join(record["repairs_rejected"][0]["why"])
    held = record["held_back"][0]
    assert held["sentence"] == WRONG["text"] and held["evidence"]["text"] == EVIDENCE[0]["text"]
    assert "Microsoft" not in result["content"] and "moon" not in result["content"]
    assert [c["id"] for c in result["claims"]["claims"]] == ["c3", "c4"]           # its claim left the answer
    assert result["verification"]["counts"]["CONTRADICTED"] == 0


def test_a_repair_still_contradicted_is_rejected():
    still = "## History\nJava was released by Microsoft in 1991. It was designed to run on many devices."
    result = result_with([dict(WRONG), dict(FINE)])
    record = decide(result, SectionLLM(still))
    assert record["status"] == "held_back" and "still contradicted" in " ".join(record["repairs_rejected"][0]["why"])


def test_a_repair_may_not_change_the_heading_or_touch_code():
    renamed = "## Background\nJava was released by Sun Microsystems in 1995. It was designed to run on many devices."
    assert "the heading changed" in publication.acceptable(renamed, "## History\nJava was released by Microsoft in "
                                                                    "1991. It was designed to run on many devices.",
                                                           [EVIDENCE[0]["text"]], "Java")
    code = "## Example\n```java\nclass A {}\n```\nJava was released by Microsoft in 1991."
    assert any("code" in w for w in publication.acceptable(code.replace("Microsoft in 1991", "Sun in 1995"), code,
                                                           [EVIDENCE[0]["text"]], "Java"))


def test_without_a_model_contradicted_sentences_are_held_back_not_published():
    result = result_with([dict(WRONG), dict(FINE), dict(UNSURE)])
    record = decide(result, llm=None)
    assert record["status"] == "held_back" and len(record["held_back"]) == 1
    assert "It was designed to run on many devices." in result["content"]     # uncertain: kept


def test_uncertain_claims_are_never_held_back():
    result = result_with([dict(UNSURE), dict(FINE)])
    decide(result, llm=None)
    assert "It was designed to run on many devices." in result["content"]


def test_section_repair_is_bounded():
    many = "\n".join(f"## Part {n}\nJava was released by Microsoft in 199{n}." for n in range(5))
    claims = [claim(f"w{n}", f"Java was released by Microsoft in 199{n}.", "CONTRADICTED", f"Part {n}",
                    {"text": EVIDENCE[0]["text"]}) for n in range(5)]
    llm = SectionLLM("nonsense")
    record = decide(result_with(claims, content=many), llm)
    assert llm.calls == publication.MAX_SECTIONS
    assert len(record["held_back"]) == 5


# ------------------------------------------------------------
# COURSE LESSONS
# ------------------------------------------------------------

def _body(held):
    variant = {"status": "ready", "content": {"content": "x"}, "generator": {"backend": "ollama"},
               "verification": {"available": True, "counts": {"SUPPORTED": 3}},
               "reliability": {"validation": {"verdict": "partially_reliable"}}, "reliability_score": 0.8,
               "correction": {}, "publication": {"status": "held_back" if held else "verified",
                                                 "held_back": [{"sentence": "s"}] * held, "sections_repaired": []}}
    return {"topic": "q", "variants": {lv: dict(variant) for lv in ("beginner", "intermediate", "advanced")}}


def test_a_course_lesson_may_hold_back_at_most_two_statements():
    ok, checks = course_prep.publishable(_body(2), "q")
    assert ok and checks["beginner"]["held_back"] == 2 and checks["beginner"]["publication"] == "held_back"
    ok, why = course_prep.publishable(_body(3), "q")
    assert not ok and "at most 2" in why


# ------------------------------------------------------------
# SELF-CONTRADICTIONS AND RETRIES
# ------------------------------------------------------------

class PairNLI(EvidenceNLI):
    """Two statements of the answer contradict each other."""

    def predict(self, pairs):
        rows = super().predict(pairs)
        for k, (a, b) in enumerate(pairs):
            if {"1995" in a + b, "2001" in a + b} == {True} and "released" in a and "released" in b:
                rows[k] = {"entailment": 0.01, "neutral": 0.02, "contradiction": 0.97}
        return rows


def test_of_two_claims_contradicting_each_other_the_unsupported_one_is_held_back():
    content = "## History\nJava was released in 1995 by Sun.\n\n## Later\nJava was released in 2001 by Sun."
    first = claim("a", "Java was released in 1995 by Sun.", "SUPPORTED", "History")
    second = claim("b", "Java was released in 2001 by Sun.", "UNCERTAIN", "Later")
    result = result_with([first, second], content=content)
    result["consistency"] = [{"a": "a", "b": "b", "contradiction": 0.97}]
    record = publication.decide(result, "Java", EVIDENCE, None, PairNLI(), search=lambda q, k=5, min_coverage=None: [])
    assert record["status"] == "held_back" and record["held_back"][0]["sentence"] == second["text"]
    assert "contradicts another statement" in record["held_back"][0]["reason"]
    assert "2001" not in result["content"] and "1995" in result["content"]
    assert result["consistency"] == []


def test_an_answer_with_problems_is_not_cached_so_asking_again_tries_again():
    import answering
    answering.clear_cache()
    answering._cache_put(("q", "beginner", "simple", (), (), (), None), {"x": 1})
    answering.forget("Q")
    assert answering._cache == {}



def test_a_held_back_table_row_is_removed_whole():
    content = ("## Access modifiers\n| Modifier | Access |\n| --- | --- |\n| public | Accessible everywhere |\n"
               "| private | Accessible from the moon |\n")
    row = claim("t1", "private | Accessible from the moon", "CONTRADICTED", "Access modifiers",
                {"text": "Private members are accessible only inside their class."})
    row["block"] = "table_row"
    result = result_with([row], content=content)
    record = decide(result, llm=None)
    assert record["status"] == "held_back"
    assert "moon" not in result["content"] and "| public | Accessible everywhere |" in result["content"]
    assert result["content"].count("|") == content.count("|") - 3
