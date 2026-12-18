"""Code execution and deterministic maths checks (spec §12, §13)."""

import shutil

import pytest

import code_check
from app import app
from code_check import check_code
from deterministic import code_claims, math_claims, run_checks
from math_check import check_math, check_sentence, read_question
from reliability import calculate_reliability

AVAILABLE = {"available": True}


@pytest.fixture
def client():
    app.config["TESTING"] = True
    return app.test_client()


def fence(language, code):
    return f"Some text.\n\n```{language}\n{code}\n```\n"


# ------------------------------------------------------------
# CODE
# ------------------------------------------------------------

def test_python_code_is_run_and_its_output_recorded():
    [block] = check_code(fence("python", "def add(a, b):\n    return a + b\nprint(add(2, 3))"))

    assert block["syntax"]["ok"] is True
    assert block["executed"]["ok"] is True
    assert block["executed"]["output"] == "5"
    assert block["status"] == "ran"


def test_python_syntax_error_is_not_run():
    [block] = check_code(fence("python", "def f(:\n    pass"))

    assert block["syntax"]["ok"] is False
    assert block["executed"] is None
    assert block["status"] == "failed"
    assert "syntax error" in block["summary"]


def test_python_runtime_error_is_a_failure():
    [block] = check_code(fence("python", "raise ValueError('bad input')"))

    assert block["status"] == "failed"
    assert "ValueError: bad input" in block["executed"]["error"]


def test_code_touching_files_or_input_is_not_run():
    for code in ("import os\nprint(os.listdir('.'))",
                 "name = input()\nprint(name)",
                 "with open('x.txt', 'w') as f:\n    f.write('x')"):
        [block] = check_code(fence("python", code))
        assert block["executed"] is None
        assert block["status"] == "not_run"
        assert block["syntax"]["ok"] is True


def test_long_running_code_is_stopped(monkeypatch):
    monkeypatch.setattr(code_check, "RUN_TIMEOUT_SECONDS", 1)

    [block] = check_code(fence("python", "x = 0\nwhile x >= 0:\n    x += 1"))

    assert block["executed"]["ok"] is False
    assert "did not finish within 1 s" in block["executed"]["error"]
    # Slow is not wrong: the run is inconclusive, not a failure.
    assert block["status"] == "not_run"


def test_code_runs_in_an_empty_temporary_folder():
    [block] = check_code(fence("python", "import pathlib\n"))   # screened: not run
    assert block["status"] == "not_run"

    [block] = check_code(fence("python", "print(__file__.endswith('answer.py'))"))
    assert block["executed"]["output"] == "True"


def test_execution_can_be_turned_off():
    [block] = check_code(fence("python", "print(1)"), execute=False)

    assert block["executed"] is None
    assert block["status"] == "not_run"


def test_unknown_languages_and_plain_fences_are_ignored():
    assert check_code("```\nls -la\n```\n```bash\necho hi\n```") == []


@pytest.mark.skipif(not shutil.which("javac"), reason="javac not installed")
def test_java_is_compiled_then_run():
    code = (
        "public class BinarySearch {\n"
        "    static int search(int[] a, int t) {\n"
        "        int lo = 0, hi = a.length - 1;\n"
        "        while (lo <= hi) { int m = (lo + hi) / 2;\n"
        "            if (a[m] == t) return m; if (a[m] < t) lo = m + 1; else hi = m - 1; }\n"
        "        return -1;\n"
        "    }\n"
        "    public static void main(String[] args) {\n"
        "        System.out.println(search(new int[]{1, 3, 5, 7}, 5));\n"
        "    }\n"
        "}"
    )
    [block] = check_code(fence("java", code))

    assert block["compiled"]["ok"] is True
    assert block["executed"]["output"] == "2"
    assert block["status"] == "ran"


@pytest.mark.skipif(not shutil.which("javac"), reason="javac not installed")
def test_java_compile_error_names_the_line_without_the_temp_path():
    [block] = check_code(fence("java", "class A {\n  void f() { int x = }\n}"))

    assert block["compiled"]["ok"] is False
    assert block["compiled"]["detail"].startswith("line 2:")
    assert "nexora-code-" not in block["summary"]


@pytest.mark.skipif(not shutil.which("javac"), reason="javac not installed")
def test_java_without_main_compiles_but_is_not_run():
    [block] = check_code(fence("java", "public class Shape {\n  double area() { return 0; }\n}"))

    assert block["compiled"]["ok"] is True
    assert block["status"] == "compiled"


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_javascript_is_checked_and_run():
    [block] = check_code(fence("js", "console.log([1, 2, 3].map(x => x * 2).join(','))"))
    assert block["executed"]["output"] == "2,4,6"

    [block] = check_code(fence("javascript", "let x = ;"))
    assert block["syntax"]["ok"] is False


# ------------------------------------------------------------
# MATHS: READING THE QUESTION
# ------------------------------------------------------------

def test_equations_are_solved():
    problem = read_question("Solve 2x + 3 = 11.")
    assert problem["kind"] == "equation"
    assert [s[next(iter(s))] for s in problem["solutions"]] == [4]


def test_systems_quadratics_percentages_and_calculus_are_read():
    assert len(read_question("Solve x^2 - 5x + 6 = 0")["solutions"]) == 2
    assert read_question("Solve x + y = 10 and x - y = 2")["variables"] == ["x", "y"]
    assert read_question("What is 15% of 240?")["value"] == 36
    assert read_question("Calculate 17 * 23")["value"] == 391
    assert read_question("What is the derivative of x^3 + 2x?")["kind"] == "derivative"
    assert read_question("Find the integral of 2x")["kind"] == "integral"


def test_non_maths_questions_are_not_read_as_maths():
    for question in ("Explain 2-3 trees", "Compare HTTP/1.1 and HTTP/2",
                     "Explain E = mc^2", "What is photosynthesis?",
                     "What is inheritance in Java?"):
        assert read_question(question) is None, question


# ------------------------------------------------------------
# MATHS: CHECKING THE ANSWER
# ------------------------------------------------------------

def test_correct_equation_answer_in_latex():
    answer = ("Subtract 3:\n\n\\[ 2x = 8 \\]\n\nDivide by 2:\n\n"
              "\\[ x = \\frac{8}{2} = 4 \\]\n\nSo **x = 4**.")
    result = check_math("Solve 2x + 3 = 11.", answer)

    assert result["final"]["status"] == "correct"
    assert result["wrong_steps"] == []
    assert result["steps_checked"] == 2


def test_wrong_equation_answer_and_wrong_step_are_found():
    result = check_math("Solve 2x + 3 = 11.", "2x = 14, so x = 7.")

    assert result["final"] == {"status": "wrong", "stated": "x = 7", "expected": "x = 4"}
    assert result["wrong_steps"][0]["text"] == "2x = 14"


def test_every_root_stated_together_is_checked():
    question = "Solve x^2 - 5x + 6 = 0"
    assert check_math(question, "So x = 2 or x = 3.")["final"]["status"] == "correct"
    assert check_math(question, "So x = 2 or x = 5.")["final"]["status"] == "wrong"
    # An earlier "try x = 1" is not the final result.
    assert check_math(question, "Try x = 1: no. The roots are x = 2 and x = 3.")["final"]["status"] == "correct"


def test_arithmetic_steps_are_recomputed():
    good = check_math("What is 15% of 240?", "15/100 = 0.15. Then 0.15 × 240 = 36. The answer is **36**.")
    assert good["final"]["status"] == "correct"
    assert good["steps_checked"] == 2 and not good["wrong_steps"]

    bad = check_math("What is 15% of 240?", "0.15 × 240 = 38. So the answer is 38.")
    assert bad["final"]["status"] == "wrong"
    assert bad["wrong_steps"] == [{"text": "0.15 * 240 = 38", "correct_value": "36"}]


def test_rounded_results_are_accepted_when_marked_or_decimal():
    assert check_math("What is 10 / 3?", "10 / 3 ≈ 3.33")["final"]["status"] == "correct"
    assert check_math("What is 10 / 3?", "10 / 3 = 3.3333")["final"]["status"] == "correct"
    assert check_math("What is 10 / 3?", "10 / 3 = 4")["final"]["status"] == "wrong"


def test_calculus_results_are_compared_symbolically():
    assert check_math("What is the derivative of x^3 + 2x?",
                      "Using the power rule, the derivative is 3x^2 + 2.")["final"]["status"] == "correct"
    assert check_math("Find the integral of 2x", "∫2x dx = x^2 + C")["final"]["status"] == "correct"
    assert check_math("Differentiate x^3", "The derivative is 2x^2.")["final"]["status"] == "wrong"


def test_unreadable_calculus_is_missing_not_wrong():
    result = check_math("Differentiate x^3", "Bring the power down and reduce it by one.")
    assert result["final"]["status"] == "missing"


def test_code_is_not_checked_as_maths():
    # Integer division is right in Java even though 7/2 is 3.5.
    answer = "```java\nint half = 7 / 2; // = 3\n```\nIn Java, `7 / 2 = 3` because of integer division."
    assert check_math("Explain integer division", answer)["wrong_steps"] == []


# ------------------------------------------------------------
# CLAIMS AND RELIABILITY
# ------------------------------------------------------------

def text_claim(cid, text, status="UNCERTAIN"):
    return {"id": cid, "text": text, "source_sentence": text, "status": status,
            "support_score": 0.3, "contradiction_score": 0.1, "signals": {}}


def test_failed_code_becomes_a_contradicted_exact_claim():
    blocks = check_code(fence("python", "print(1/0)"))
    [claim] = code_claims(blocks)

    assert claim["status"] == "CONTRADICTED"
    assert claim["method"] == "deterministic" and claim["check"] == "code"
    assert "ZeroDivisionError" in claim["evidence"]["text"]


def test_code_that_ran_says_what_running_does_not_prove():
    [claim] = code_claims(check_code(fence("python", "print('ok')")))

    assert claim["status"] == "SUPPORTED"
    assert "not that it is correct for every input" in claim["reason"]


def test_sentence_with_maths_gets_the_exact_verdict():
    question = "What is 15% of 240?"
    claims = [text_claim("c1", "Multiplying gives 0.15 × 240 = 38 in total."),
              text_claim("c2", "Percent means per hundred.")]

    added = math_claims(question, check_math(question, "0.15 × 240 = 38. So the answer is 38."), claims)

    assert claims[0]["status"] == "CONTRADICTED" and claims[0]["method"] == "deterministic"
    assert claims[1]["status"] == "UNCERTAIN"
    # The final result is its own claim; the wrong step is not repeated.
    assert [c["text"] for c in added] == ["Final result: 15% of 240 gives 38."]
    assert added[0]["status"] == "CONTRADICTED"


def test_check_sentence_judges_stated_values_of_the_unknown():
    question = "Solve 2x + 3 = 11"
    assert check_sentence(question, "So x = 4.")["correct"]
    assert check_sentence(question, "So x = 5.")["wrong"][0]["correct_value"] == "x = 4"


def test_reliability_factors_report_exact_checks():
    claims = [
        {"id": "c1", "status": "SUPPORTED", "support_score": 0.9, "contradiction_score": 0.0, "signals": {}},
        *code_claims(check_code(fence("python", "print(1)") + fence("python", "raise SystemExit(3)"))),
    ]
    result = calculate_reliability(claims, AVAILABLE)
    code = next(f for f in result["factors"] if f["key"] == "code")

    assert code["value"] == 0.5
    assert code["detail"] == "1 of 2 code checks passed"
    assert any("check failed" in w for w in result["warnings"])
    assert result["risk_level"] != "LOW"


def test_no_score_without_text_verification_even_with_exact_checks():
    claims = [text_claim("c1", "Something.", "NOT_VERIFIED"),
              *code_claims(check_code(fence("python", "print(1)")))]
    result = calculate_reliability(claims, {"available": False, "error": "off"})

    assert result["reliability_score"] is None
    assert next(f for f in result["factors"] if f["key"] == "code")["value"] == 1.0


def test_run_checks_skips_answers_without_code_or_maths():
    result = run_checks("What is photosynthesis?", {"requires_calculation": False},
                        "Plants turn light into chemical energy.", [])

    assert result == {"code": [], "math": None, "claims": [], "updated": 0, "ran": False}


# ------------------------------------------------------------
# END TO END (rule-based answer, no models)
# ------------------------------------------------------------

def test_generate_reports_checks_for_an_answer_with_code(client):
    data = client.post("/generate", json={"topic": "What is inheritance in Java?"}).get_json()

    checks = data["checks"]
    assert checks["ran"] is True
    assert checks["code"], "the rule-based Java answer contains code"
    exact = [c for c in data["claims"]["claims"] if c.get("method") == "deterministic"]
    assert len(exact) == len(checks["code"])


def test_library_methods_named_like_builtins_are_not_screened():
    [block] = check_code(fence("python", "class M:\n    def compile(self, **k):\n        return 'ok'\nprint(M().compile(loss='mse'))"))
    assert block["status"] == "ran"
    assert block["executed"]["output"] == "ok"


def test_missing_library_is_not_run_but_missing_name_is_a_failure():
    [block] = check_code(fence("python", "import nexora_no_such_module\nprint(1)"))
    assert block["status"] == "not_run"
    assert "nexora_no_such_module" in block["summary"]
    [claim] = code_claims([block])
    assert claim["status"] == "SUPPORTED" and "valid Python" in claim["text"]

    [block] = check_code(fence("python", "from json import load_spam"))
    assert block["status"] == "failed"


def test_factorials_are_read_but_a_final_exclamation_is_not():
    result = check_math("Explain dice odds",
                        "The chance is 6/6 × 5/5 × 4/4 × 3/3 × 2/2 × 1/1 = 1/6 × 5!/4! = 5/6.")
    assert [s["text"] for s in result["wrong_steps"]][0].endswith("5!/4!")

    assert check_math("Solve 2x + 3 = 11", "So x = 4!")["final"]["status"] == "correct"


def test_plots_do_not_open_windows():
    pytest.importorskip("matplotlib")
    code = "import matplotlib.pyplot as plt\nplt.plot([1, 2])\nplt.show()\nprint('done')"
    [block] = check_code(fence("python", code))
    assert block["status"] == "ran" and block["executed"]["output"] == "done"


@pytest.mark.skipif(not shutil.which("javac"), reason="javac not installed")
def test_several_public_classes_in_one_snippet_compile():
    code = (
        'public class Animal { void sound() { System.out.println("..."); } }\n'
        'public class Dog extends Animal { void sound() { System.out.println("Woof"); } }\n'
        'public class Main { public static void main(String[] a) { new Dog().sound(); } }'
    )
    [block] = check_code(fence("java", code))
    assert block["status"] == "ran" and block["executed"]["output"] == "Woof"


def test_list_numbers_are_not_read_as_maths():
    answer = "### Steps\n\n1. 2x + 3 = 11\n2. Subtract 3: 2x = 8\n3. Divide by 2: x = 4"
    result = check_math("Solve 2x + 3 = 11.", answer)
    assert result["wrong_steps"] == []
    assert result["final"]["status"] == "correct"
    assert check_sentence("Solve 2x + 3 = 11.", "1. 2x + 3 = 11")["wrong"] == []


