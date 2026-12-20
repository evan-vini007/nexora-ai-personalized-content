"""Java teaching fragments (backend/code_check.py): a block that uses a
variable declared in an earlier block compiles with that block's statements;
a syntax template with placeholders is neither valid nor invalid code; real
errors are still reported. (Found preparing the Java course: lessons were
refused because "int count = 5;" and then "System.out.println(count);" were
checked as separate programs.)
"""

import shutil

import pytest

import code_check

pytestmark = pytest.mark.skipif(shutil.which("javac") is None, reason="javac is not installed")


def blocks(*codes):
    return "\n\n".join(f"```java\n{c}\n```" for c in codes)


def test_a_block_using_an_earlier_blocks_variable_compiles_with_it():
    results = code_check.check_code(blocks("int count = 5;", "System.out.println(count * 2);"), execute=False)
    assert [r["compiled"]["ok"] for r in results] == [True, True]
    assert "with the statements and methods of the earlier code blocks" in results[1]["compiled"]["detail"]


def test_a_syntax_template_is_not_judged_as_code():
    template = "for (initialization; condition; update) {\n    // code to execute\n}"
    result = code_check.check_code(blocks(template), execute=False)[0]
    assert result["status"] == "not_run" and "syntax template" in result["summary"]


def test_a_real_error_is_still_an_error():
    result = code_check.check_code(blocks("int count = 5\nSystem.out.println(count);"), execute=False)[0]
    assert result["status"] == "failed"
    result = code_check.check_code(blocks("System.out.println(total);"), execute=False)[0]
    assert result["status"] == "failed"                         # nothing earlier declares it


def test_one_placeholder_word_alone_does_not_excuse_broken_code():
    result = code_check.check_code(blocks("int update = 5\nSystem.out.println(update);"), execute=False)[0]
    assert result["status"] == "failed"


def test_a_claim_too_long_for_the_verifier_is_shortened_not_an_error():
    # found preparing Java: a lesson level failed on the tokenizer's
    # "Sequence to truncate too short to respect the provided max_length"
    import nli

    class Encoded(dict):
        def to(self, device):
            return self

    class Tokenizer:
        calls = []

        def __call__(self, premises, claims, truncation, **kwargs):
            self.calls.append(truncation)
            if truncation == "only_first":
                raise Exception("Sequence to truncate too short to respect the provided max_length")
            return Encoded()

    class Logits:
        def float(self):
            return self

    class Model:
        def __call__(self, **kwargs):
            return type("Out", (), {"logits": Logits()})()

    class Torch:
        @staticmethod
        def inference_mode():
            import contextlib
            return contextlib.nullcontext()

        @staticmethod
        def softmax(logits, dim):
            return type("P", (), {"cpu": lambda self: type("L", (), {"tolist": lambda s: [[0.1, 0.8, 0.1]]})()})()

    model = nli.NLIModel.__new__(nli.NLIModel)
    model.tokenizer, model.model, model._torch = Tokenizer(), Model(), Torch()
    model.batch_size, model.max_length, model.device = 32, 384, "cpu"
    model.labels = {0: "entailment", 1: "neutral", 2: "contradiction"}
    assert model._predict([("premise", "a very long claim")]) == [{"entailment": 0.1, "neutral": 0.8,
                                                                    "contradiction": 0.1}]
    assert Tokenizer.calls == ["only_first", "longest_first"]



def test_a_call_to_a_method_defined_in_an_earlier_block_compiles():
    define = "static int add(int a, int b) {\n    return a + b;\n}"
    call = "int sum = add(2, 3);\nSystem.out.println(sum);"
    results = code_check.check_code(blocks(define, call), execute=False)
    assert [r["compiled"]["ok"] for r in results] == [True, True]


def test_statements_and_methods_from_several_earlier_blocks_combine():
    results = code_check.check_code(blocks("int base = 10;", "static int twice(int x) { return 2 * x; }",
                                           "System.out.println(twice(base));"), execute=False)
    assert [r["compiled"]["ok"] for r in results] == [True, True, True]



def test_a_fragment_without_its_imports_compiles_but_a_program_without_them_does_not():
    fragment = "List<String> names = new ArrayList<>();\nnames.add(\"Ada\");\nSystem.out.println(names);"
    result = code_check.check_code(blocks(fragment), execute=False)[0]
    assert result["compiled"]["ok"] is True and "java.util and java.io imports" in result["compiled"]["detail"]
    program = ("public class Main {\n    public static void main(String[] args) {\n"
               "        List<String> names = new ArrayList<>();\n    }\n}")
    assert code_check.check_code(blocks(program), execute=False)[0]["status"] == "failed"


def test_a_fragment_catching_an_io_exception_compiles():
    fragment = ("try {\n    throw new IOException(\"disk\");\n} catch (IOException e) {\n"
                "    System.out.println(e.getMessage());\n}")
    result = code_check.check_code(blocks(fragment), execute=False)[0]
    assert result["compiled"]["ok"] is True
