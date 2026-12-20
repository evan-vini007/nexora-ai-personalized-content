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
    assert "after the statements of the earlier code blocks" in results[1]["compiled"]["detail"]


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
