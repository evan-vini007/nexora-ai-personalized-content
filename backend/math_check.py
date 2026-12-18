# ============================================================
# NEXORA - DETERMINISTIC MATHS CHECKS
# ============================================================
#
# The language model writes the explanation; SymPy does the maths.
#
#   1. The question is solved independently, when its maths can be
#      read: equations ("Solve 2x + 3 = 11"), percentages ("15% of
#      240"), plain arithmetic ("What is 17 * 23?"), derivatives and
#      integrals of a single expression.
#   2. The answer's final result is compared with that solution. For
#      equations the stated value is substituted back into the original
#      equation, so any correct form of the answer is accepted.
#   3. Every arithmetic step written in the answer ("240 × 0.15 = 36")
#      is recomputed exactly, and for equation questions every
#      rearranged equation must keep the original solutions.
#
# Maths that cannot be read is reported as not checked, never as
# correct.

import re
from fractions import Fraction

import sympy
from sympy.parsing.sympy_parser import (
    convert_xor,
    factorial_notation,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

TRANSFORMS = standard_transformations + (implicit_multiplication_application, convert_xor, factorial_notation)

MAX_STEPS = 40
PARSE_MAX_CHARS = 120

# Letters accepted as variables in a question's equation.
VARIABLE_LETTERS = set("abcmnpqrstuvwxyz")


# ------------------------------------------------------------
# TEXT -> MATHS
# ------------------------------------------------------------

LATEX_REPLACEMENTS = (
    (r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"(\1)/(\2)"),
    (r"\\sqrt\s*\{([^{}]*)\}", r"sqrt(\1)"),
    (r"\\(?:times|cdot|ast)", "*"),
    (r"\\div", "/"),
    (r"\\(?:left|right|,|;|!|quad|qquad)", " "),
    (r"\\text\s*\{[^{}]*\}", " "),
    (r"\\(?:approx|simeq)", "≈"),
    (r"\\\(|\\\)|\\\[|\\\]|\$", " "),
    (r"\^\{([^{}]*)\}", r"^(\1)"),
)

UNICODE_REPLACEMENTS = {
    "×": "*", "·": "*", "÷": "/", "−": "-", "–": "-", "²": "^2", "³": "^3",
    "√": "sqrt", "**": "^",
}


def normalise(text):
    """Markdown/LaTeX/Unicode maths -> plain ASCII expressions."""

    # Bold and code marks; a single "*" is multiplication.
    text = re.sub(r"\*\*|__|`", " ", text)
    for pattern, replacement in LATEX_REPLACEMENTS:
        text = re.sub(pattern, replacement, text)
    for old, new in UNICODE_REPLACEMENTS.items():
        text = text.replace(old, new)
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)                   # 1,200 -> 1200
    text = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*of\s+(\d+(?:\.\d+)?)", r"(\1/100*\2)", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", text)
    return text


def parse(expression, variables=(), evaluate=True):
    """A SymPy expression, or None when the text is not clearly maths."""

    expression = expression.strip().rstrip(".")
    if not expression or len(expression) > PARSE_MAX_CHARS:
        return None

    letters = set(re.findall(r"[a-z]+", expression)) - {"sqrt"}
    if any(len(word) > 1 or word not in variables for word in letters):
        return None

    try:
        return parse_expr(
            expression, transformations=TRANSFORMS,
            local_dict={v: sympy.Symbol(v) for v in variables} | {"sqrt": sympy.sqrt},
            evaluate=evaluate,
        )
    except Exception:  # noqa: BLE001 - anything unparseable is "not maths"
        return None


# A run of maths: numbers, single-letter variables, operators, brackets.
MATH_RUN = re.compile(
    r"(?:(?<![A-Za-z])(?:sqrt|[a-z])(?![A-Za-z])|\d+(?:\.\d+)?!?|[ \t+\-*/^()=≈.])+"
)


# Two operands separated only by a space are two expressions, not a
# product: "8 + 3 = 11 11 = 11" is two lines joined. "2x" and "2(4)"
# (no space) are still products.
ADJACENT_OPERANDS = re.compile(r"(?<=[\w)])\s+(?=[\w(])")


def math_runs(line):
    for match in MATH_RUN.finditer(line):
        for run in ADJACENT_OPERANDS.split(match.group(0)):
            # A "!" ending the run is punctuation ("so x = 4!"), not 4!.
            run = run.strip(" \t.").rstrip("!").strip()
            if "=" in run or "≈" in run:
                yield run


def _decimals(text):
    match = re.search(r"\.(\d+)\s*$", text.strip())
    return len(match.group(1)) if match else 0


def numbers_equal(exact, written_text, written, approximate):
    """Whether a written number is the exact value (or a rounding of it)."""

    try:
        difference = abs(float(exact) - float(written))
    except (TypeError, ValueError):
        return False

    if difference <= 1e-9 * max(1.0, abs(float(exact))):
        return True

    places = _decimals(written_text)
    if approximate or places:
        return difference <= 0.5 * 10 ** -max(places, 0) + 1e-12

    return False


def show(expression):
    """3*x**2 + 2 -> 3x^2 + 2"""

    text = str(expression).replace("**", "^")
    text = re.sub(r"(?<=\d)\*(?=\d)", " × ", text)
    return re.sub(r"(\d)\*(?=[a-z(])", r"\1", text)


def pretty(value):
    value = sympy.nsimplify(value) if isinstance(value, float) else value
    if getattr(value, "is_Rational", False) and not value.is_Integer:
        return f"{value} ≈ {float(value):.4g}"
    if getattr(value, "is_number", False) and not value.is_Rational:
        return f"{show(value)} ≈ {float(value):.4g}" if value.is_real else show(value)
    return show(value)


# ------------------------------------------------------------
# THE QUESTION
# ------------------------------------------------------------

def _equation_parts(text, variables):
    sides = [s for s in re.split(r"=", text) if s.strip()]
    if len(sides) != 2:
        return None
    left, right = parse(sides[0], variables), parse(sides[1], variables)
    if left is None or right is None:
        return None
    return sympy.Eq(left, right, evaluate=False)


ARITHMETIC_CUE = re.compile(
    r"\b(calculate|compute|evaluate|work out|what is|what's|how much|solve|find|simplify)\b"
    r"|^[\d\s+\-*/^().=?]+$"
)


def read_question(question):
    """
    The maths problem in the question, solved:
    {"kind": "equation" | "arithmetic" | "derivative" | "integral",
     "problem": str, "variables": [...], "solutions": [...] | "value": expr}
    or None.
    """

    text = normalise(question)
    lowered = text.lower()

    # Derivative / integral of one expression in x.
    calculus = re.search(
        r"(derivative|differentiate|integral|integrate)\s+(?:of\s+)?(.+?)"
        r"(?:\s+(?:with respect to|w\.?r\.?t\.?|dx)\b.*)?[?.]?\s*$",
        lowered,
    )
    if calculus:
        expression = parse(calculus.group(2).replace("dx", ""), ("x",))
        if expression is not None and expression.free_symbols <= {sympy.Symbol("x")}:
            x = sympy.Symbol("x")
            derivative = calculus.group(1).startswith(("deriv", "differ"))
            return {
                "kind": "derivative" if derivative else "integral",
                "problem": f"{'d/dx' if derivative else '∫'} {show(expression)}" + ("" if derivative else " dx"),
                "variables": ["x"],
                "expression": expression,
                "value": sympy.diff(expression, x) if derivative else sympy.integrate(expression, x),
            }

    # Equations: every maths run with "=" whose letters are variables.
    letters = {l for l in re.findall(r"(?<![a-z])([a-z])(?![a-z])", lowered)} & VARIABLE_LETTERS
    equations = []
    for run in math_runs(lowered):
        if run.count("=") == 1 and re.search(r"[a-z]", run):
            equation = _equation_parts(run, letters)
            if equation is not None:
                equations.append((run, equation))

    if equations:
        symbols = sorted({s for _, e in equations for s in e.free_symbols}, key=str)
        try:
            solutions = sympy.solve([e for _, e in equations], symbols, dict=True)
        except Exception:  # noqa: BLE001
            solutions = None
        if solutions is not None:
            return {
                "kind": "equation",
                "problem": " and ".join(run for run, _ in equations),
                "equations": [e for _, e in equations],
                "variables": [str(s) for s in symbols],
                "solutions": solutions,
            }

    # Arithmetic: the longest number-only run with an operator, only when
    # the question asks for a value ("2-3 trees" is not a subtraction).
    if not ARITHMETIC_CUE.search(lowered):
        return None

    candidates = [
        m.group(0).strip(" .")
        for m in re.finditer(r"[\d(][\d\s+\-*/^().]*", text)
        if re.search(r"\d\s*[-+*/^]\s*[\d(]|\)\s*[-+*/^]", m.group(0))
    ]
    for candidate in sorted(candidates, key=len, reverse=True):
        value = parse(candidate)
        if value is not None and value.is_number:
            percent = re.search(r"\d+(?:\.\d+)?\s*%\s*of\s+[\d,]+(?:\.\d+)?", question)
            shown = percent.group(0) if percent else re.sub(r"\s*\*\s*", " × ", " ".join(candidate.split()))
            return {"kind": "arithmetic", "problem": shown, "variables": [], "value": value}

    return None


# ------------------------------------------------------------
# THE ANSWER
# ------------------------------------------------------------

CODE_SPAN = re.compile(r"```.*?(?:```|$)|`[^`\n]*`", re.DOTALL)


def without_code(answer):
    """Code is not maths: "7 / 2 = 3" is right in Java."""

    return CODE_SPAN.sub(lambda m: " " * len(m.group(0)), answer or "")


LIST_NUMBER = re.compile(r"(?m)^\s*\d{1,2}[.)]\s+(?=\S)")


def find_steps(answer, variables=()):
    """
    Every "left = right" written in the answer that parses as maths:
    [{"text", "left", "right", "right_text", "approximate", "position"}]
    Chains "a = b = c" give one step per neighbouring pair.
    """

    steps = []
    # "1. 2x + 3 = 11": list numbers are not part of the maths.
    text = LIST_NUMBER.sub(lambda m: " " * len(m.group(0)), normalise(without_code(answer)))

    for line_start, line in _lines(text):
        for run in math_runs(line):
            parts = re.split(r"(=|≈)", run)
            sides = parts[0::2]
            signs = parts[1::2]
            for i in range(len(sides) - 1):
                left_text, right_text = sides[i].strip(), sides[i + 1].strip()
                if not left_text or not right_text:
                    continue
                # Unevaluated, so "8/2 = 4" is still a step and not "4 = 4".
                left = parse(left_text, variables, evaluate=False)
                right = parse(right_text, variables, evaluate=False)
                if left is None or right is None:
                    continue
                steps.append({
                    "text": f"{left_text} {signs[i]} {right_text}",
                    "left": left, "right": right, "right_text": right_text,
                    "approximate": signs[i] == "≈" or bool(re.search(r"approx", line, re.I)),
                    "position": line_start + line.find(left_text),
                    "line": line_start,
                })
                if len(steps) >= MAX_STEPS:
                    return steps

    return steps


SENTENCE_BREAK = re.compile(r"\n|(?<=[.!?:])\s+(?=[A-Z])")


def _lines(text):
    """(start, sentence) pairs: a "line" is a line or a sentence in it."""

    position = 0
    for match in SENTENCE_BREAK.finditer(text + "\n"):
        yield position, text[position:match.start()]
        position = match.end()


def bold_numbers(answer):
    """Numbers the answer highlights as its result (**36**, "answer is 36")."""

    found = []
    for match in re.finditer(
        r"\*\*[^*\d-]*(-?[\d,]+(?:\.\d+)?)[^*]*\*\*|"
        r"(?:answer|result)\s+is\s*:?\s*\**\s*(-?[\d,]+(?:\.\d+)?)", answer, re.I
    ):
        number = (match.group(1) or match.group(2)).replace(",", "")
        found.append((match.start(), number))
    return found


def calculus_results(answer, explicit_only=False):
    """
    Expressions in x written after "=" or "is" ("the derivative is
    3x^2 + 2"). explicit_only: only "the derivative/integral/answer is".
    """

    pattern = (r"\b(?:derivative|integral|antiderivative|answer|result)\s+(?:of\s+[^\n]*?\s+)?is\s*:?\s*([^\n=,;]+)"
               if explicit_only else r"(?:=|\bis\b|\bequals\b)\s*:?\s*([^\n=,;]+)")
    found = []
    for match in re.finditer(pattern, normalise(answer), re.I):
        text = re.sub(r"\+\s*C\b", "", match.group(1)).strip(" .")
        text = re.split(r"\s+(?:because|since|which|so|and|where)\b", text)[0]
        expression = parse(text, ("x", "C"))
        if expression is not None and sympy.Symbol("x") in expression.free_symbols:
            found.append(expression)
    return found


def _is_arithmetic(step):
    return step["left"].is_number and step["right"].is_number and not step["left"].is_Number


def check_steps(steps):
    """Recompute arithmetic steps. Returns (correct, wrong) lists."""

    correct, wrong = [], []

    for step in steps:
        if not _is_arithmetic(step):
            continue
        exact = sympy.nsimplify(step["left"], rational=True) if step["left"].has(sympy.Float) else step["left"]
        try:
            value = sympy.N(exact, 15)
        except Exception:  # noqa: BLE001
            continue
        if not value.is_real:
            continue
        ok = numbers_equal(value, step["right_text"], step["right"], step["approximate"])
        entry = {"text": step["text"], "correct_value": pretty(sympy.simplify(exact)),
                 "position": step["position"]}
        (correct if ok else wrong).append(entry)

    return correct, wrong


def _same_number(a, b):
    try:
        return abs(complex(sympy.N(a)) - complex(sympy.N(b))) <= 1e-9 * max(1.0, abs(complex(sympy.N(b))))
    except (TypeError, ValueError):
        return a == b


def check_equation_steps(steps, problem):
    """Rearranged equations must keep the original solutions."""

    symbols = [sympy.Symbol(v) for v in problem["variables"]]
    if len(symbols) != 1 or not problem["solutions"]:
        return [], []
    x = symbols[0]
    expected = {s[x] for s in problem["solutions"] if x in s}

    correct, wrong = [], []
    for step in steps:
        expression = step["left"] - step["right"]
        if expression.free_symbols != {x}:
            continue
        # "x = 4" alone is a final result, judged separately.
        if step["left"] == x and step["right"].is_number:
            continue
        try:
            found = set(sympy.solve(sympy.Eq(step["left"], step["right"]), x))
        except Exception:  # noqa: BLE001
            continue
        entry = {"text": step["text"], "position": step["position"]}
        # Compared as numbers: 4.0 from "1.5x = 6" is the solution 4.
        if all(any(_same_number(e, f) for f in found) for e in expected) and \
                all(any(_same_number(f, e) for e in expected) for f in found):
            correct.append(entry)
        else:
            entry["correct_value"] = ", ".join(f"{x} = {pretty(v)}" for v in sorted(expected, key=str))
            wrong.append(entry)

    return correct, wrong


def final_result(problem, steps, answer):
    """
    Compare the answer's final result with the computed solution.
    Returns {"status": "correct" | "wrong" | "missing", "stated", "expected"}.
    """

    kind = problem["kind"]

    if kind == "equation":
        expected = " or ".join(
            ", ".join(f"{k} = {pretty(v)}" for k, v in sorted(s.items(), key=lambda kv: str(kv[0])))
            for s in problem["solutions"]
        ) or "no solution"

        # "x = 2 or x = 3": the result is every value stated on the last
        # line that states one; with several variables, the latest value
        # of each.
        statements = [s for s in steps
                      if s["left"].is_Symbol and str(s["left"]) in problem["variables"]
                      and s["right"].is_number]
        if not statements:
            return {"status": "missing", "stated": None, "expected": expected}

        if len(problem["variables"]) == 1:
            last_line = statements[-1]["line"]
            candidates = [{str(s["left"]): s} for s in statements if s["line"] == last_line]
        else:
            latest = {}
            for s in statements:
                latest[str(s["left"])] = s
            if set(latest) != set(problem["variables"]):
                return {"status": "missing", "stated": None, "expected": expected}
            candidates = [latest]

        def satisfies(assignment):
            values = {sympy.Symbol(k): sympy.nsimplify(s["right"]) for k, s in assignment.items()}
            for equation in problem["equations"]:
                difference = float(sympy.N((equation.lhs - equation.rhs).subs(values)))
                scale = max(1.0, abs(float(sympy.N(equation.rhs.subs(values)))))
                approximate = any(s["approximate"] or _decimals(s["right_text"]) for s in assignment.values())
                if abs(difference) > (1e-2 if approximate else 1e-9) * scale:
                    return False
            return True

        text = " or ".join(
            ", ".join(f"{k} = {s['right_text']}" for k, s in sorted(a.items())) for a in candidates
        )

        try:
            ok = all(satisfies(a) for a in candidates)
        except (TypeError, ValueError):
            return {"status": "missing", "stated": text, "expected": expected}

        result = {"status": "correct" if ok else "wrong", "stated": text, "expected": expected}
        if ok and len(candidates) < len(problem["solutions"]):
            result["incomplete"] = True
        return result

    expected = problem["value"]

    if kind in ("derivative", "integral"):
        x = sympy.Symbol("x")
        candidates = [s["right"] for s in steps if s["right"].free_symbols <= {x} and not s["right"].is_number]
        candidates += calculus_results(answer)
        for candidate in reversed(candidates):
            candidate = candidate.subs(sympy.Symbol("C"), 0)
            try:
                difference = sympy.simplify(
                    sympy.diff(candidate, x) - problem["expression"] if kind == "integral"
                    else candidate - expected
                )
            except Exception:  # noqa: BLE001
                continue
            if difference == 0:
                return {"status": "correct", "stated": show(candidate) + (" + C" if kind == "integral" else ""),
                        "expected": show(expected) + (" + C" if kind == "integral" else "")}
        # Prose calculus is hard to read reliably: "wrong" only when the
        # answer says plainly "the derivative is ..." and it is not.
        explicit = calculus_results(answer, explicit_only=True)
        if explicit:
            stated = explicit[-1].subs(sympy.Symbol("C"), 0)
            return {"status": "wrong", "stated": show(stated) + (" + C" if kind == "integral" else ""),
                    "expected": show(expected) + (" + C" if kind == "integral" else "")}
        return {"status": "missing", "stated": None,
                "expected": show(expected) + (" + C" if kind == "integral" else "")}

    # Arithmetic: the last number the answer gives as a result.
    stated = [(s["position"], s["right_text"], s["right"], s["approximate"])
              for s in steps if s["right"].is_Number]
    shift = len(normalise(answer)) / max(1, len(answer))
    stated += [(int(p * shift), t, sympy.Number(t), False) for p, t in bold_numbers(answer)]
    if not stated:
        return {"status": "missing", "stated": None, "expected": pretty(expected)}

    _, text, value, approximate = max(stated, key=lambda s: s[0])
    ok = numbers_equal(sympy.N(expected, 15), text, value, approximate)
    return {"status": "correct" if ok else "wrong", "stated": text, "expected": pretty(expected)}


# ------------------------------------------------------------
# PUBLIC API
# ------------------------------------------------------------

def check_math(question, answer):
    """
    {
      "problem": {"kind", "text"} | None,
      "final": {"status", "stated", "expected"} | None,
      "steps_checked": int, "wrong_steps": [{"text", "correct_value"}],
      "summary": str
    }
    """

    problem = read_question(question)
    variables = tuple(problem["variables"]) if problem else ()
    answer = without_code(answer)
    steps = find_steps(answer, variables)

    correct, wrong = check_steps(steps)
    if problem and problem["kind"] == "equation":
        eq_correct, eq_wrong = check_equation_steps(steps, problem)
        correct += eq_correct
        wrong += eq_wrong

    final = final_result(problem, steps, answer) if problem else None

    parts = []
    if final:
        if final["status"] == "correct":
            parts.append(f"The final result ({final['stated']}) matches SymPy's solution"
                         + (f", but the full solution is {final['expected']}." if final.get("incomplete") else "."))
        elif final["status"] == "wrong":
            parts.append(f"The final result ({final['stated']}) is wrong: SymPy gives {final['expected']}.")
        else:
            parts.append(f"No final result could be read from the answer; SymPy gives {final['expected']}.")
    checked = len(correct) + len(wrong)
    if checked:
        parts.append(f"{len(correct)} of {checked} written step{'s' if checked != 1 else ''} recomputed correctly.")

    return {
        "problem": {"kind": problem["kind"], "text": problem["problem"]} if problem else None,
        "final": final,
        "steps_checked": checked,
        "correct_steps": [{"text": s["text"]} for s in correct],
        "wrong_steps": [{k: s[k] for k in ("text", "correct_value")} for s in wrong],
        "summary": " ".join(parts) or "No calculation could be read from the question or the answer.",
    }


def check_sentence(question, sentence, problem="read"):
    """
    The maths in one sentence of the answer, for overriding its
    evidence-based verdict: {"correct": [...], "wrong": [...]} with each
    item {"text", "correct_value"?}. Values of the unknown ("so x = 7")
    count as steps for equation questions.
    """

    problem = read_question(question) if problem == "read" else problem
    variables = tuple(problem["variables"]) if problem else ()
    steps = find_steps(sentence, variables)

    correct, wrong = check_steps(steps)

    if problem and problem["kind"] == "equation":
        eq_correct, eq_wrong = check_equation_steps(steps, problem)
        correct += eq_correct
        wrong += eq_wrong

        if len(problem["variables"]) == 1 and problem["solutions"]:
            x = sympy.Symbol(problem["variables"][0])
            solutions = {sympy.nsimplify(s[x]) for s in problem["solutions"] if x in s}
            for step in steps:
                if step["left"] == x and step["right"].is_number:
                    value = sympy.nsimplify(step["right"])
                    entry = {"text": step["text"]}
                    if any(numbers_equal(sympy.N(s), step["right_text"], value, step["approximate"])
                           for s in solutions if s.is_real):
                        correct.append(entry)
                    else:
                        entry["correct_value"] = " or ".join(f"{x} = {pretty(s)}" for s in sorted(solutions, key=str))
                        wrong.append(entry)

    clean = lambda items: [{k: v for k, v in i.items() if k != "position"} for i in items]  # noqa: E731
    return {"correct": clean(correct), "wrong": clean(wrong)}
