"""A stand-in for the answer pipeline in browser tests of prepared courses
(server.py, NEXORA_TEST_PREPARED): three levels per lesson, marked as written
by the local model and verified, so course preparation's own checks, slides
and quizzes run on them. The text names the lesson so each lesson differs.
"""

import re

HIERARCHY = {"available": True, "kind": "hierarchy", "title": "Structure", "method": "model",
             "reason": "how the parts belong together",
             "visual": {"parent": {"name": "Program", "members": ["source code"]},
                        "children": [{"name": "Compiler", "members": ["bytecode"]},
                                     {"name": "Virtual machine", "members": ["runs bytecode"]}]},
             "grounding": {"checked": 4, "supported": 4, "removed": []}, "notes": [], "error": None}


def lesson_text(title, level):
    depth = {"beginner": "simple", "intermediate": "detailed", "advanced": "in-depth"}[level]
    return f"""{title} is explained here as a {depth} lesson of the course. Each part below states one idea.

## How {title.lower()} works
1. A program is written as source code in a text file.
2. The compiler turns the source code into bytecode for the virtual machine.
3. The virtual machine runs the bytecode on the computer.

## Code example
```java
public class Hello {{
    public static void main(String[] args) {{
        System.out.println("Hello");
    }}
}}
```
The main method is where the program starts running.

## Compared side by side
| Part | Role |
| --- | --- |
| Compiler | Turns source code into bytecode |
| Virtual machine | Runs the bytecode |

## Real-world uses
- Banks run large server programs written this way.
- Android apps are built from the same kind of source code.

## Key takeaways
- Source code is compiled before it runs.
- The same bytecode runs on many kinds of computers.
- Every program starts in its main method.
"""


def variant(text):
    return {"status": "ready", "content": {"content": text},
            "generator": {"backend": "ollama", "model": "fake-model"},
            "verification": {"available": True, "counts": {"SUPPORTED": 7, "UNCERTAIN": 2}},
            "reliability": {"validation": {"verdict": "partially_reliable", "reliability_score": 0.82,
                                           "claims_decided": 7, "claims_total": 9, "flagged_spans": []}},
            "reliability_score": 0.82, "correction": {"applied": False, "edits": []},
            "publication": {"status": "verified", "held_back": [], "sections_repaired": []}}


def fake_generate(question, preferences):
    found = re.search(r"“(.+?)”", question)
    title = found.group(1) if found else question
    variants = {lv: variant(lesson_text(title, lv)) for lv in ("beginner", "intermediate", "advanced")}
    first = preferences.get("level") or "beginner"
    return {"content": variants[first]["content"], "understanding": {"subject": title},
            "levels": ["beginner", "intermediate", "advanced"], "variants": variants, "variants_complete": True,
            "selected_level": first}
