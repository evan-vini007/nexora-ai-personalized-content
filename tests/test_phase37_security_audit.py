"""Stabilisation audit, Phase 6 (security): faults found by the audit,
each with its test.

Generated code that slips past code_check's pattern screen must still be
unable to read the app's files, write outside its folder, start
processes, open sockets or call native code itself (code_guard.py for
Python, Node's permission model for JavaScript).
"""

import os
import shutil

import pytest

import code_check

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECRET = os.path.join(ROOT, "backend", "config.py")       # any file of the app


def run(language, code):
    block = code_check.check_code(f"```{language}\n{code}\n```")[0]
    assert not block.get("not_run_reason"), "the probe must get past the pattern screen"
    return block["executed"]


@pytest.mark.parametrize("code", [
    f"import io\nf = getattr(io, 'op' + 'en')\nprint(f(r'{SECRET}').read()[:20])",
    f"import builtins\nf = getattr(builtins, 'op' + 'en')\nprint(f(r'{SECRET}', 'rb').read()[:20])",
    f"import importlib\nm = importlib.import_module('o' + 's')\nprint(m.listdir(r'{ROOT}'))",
])
def test_python_cannot_read_the_apps_files(code):
    result = run("python", code)
    assert result["ok"] is False and "PermissionError" in result["error"]
    assert "NEXORA" not in result["output"] and "backend" not in result["output"]


def test_python_cannot_write_outside_its_folder(tmp_path):
    target = tmp_path / "written.txt"
    result = run("python", f"import io\nf = getattr(io, 'op' + 'en')\nf(r'{target}', 'w').write('x')")
    assert result["ok"] is False and "PermissionError" in result["error"]
    assert not target.exists()


@pytest.mark.parametrize("code", [
    "import importlib\nsp = importlib.import_module('sub' + 'process')\nsp.run(['python', '--version'])",
    "import importlib\ns = importlib.import_module('soc' + 'ket')\ns.create_connection(('127.0.0.1', 9), 1)",
    "import importlib\nc = importlib.import_module('ct' + 'ypes')\nprint(c.string_at(id(1), 8))",
])
def test_python_cannot_start_processes_open_sockets_or_call_native_code(code):
    result = run("python", code)
    assert result["ok"] is False and "PermissionError" in result["error"]


def test_ordinary_examples_still_run():
    result = run("python", "import math, json\nfrom collections import Counter\n"
                           "print(math.factorial(5), json.dumps(Counter('aab').most_common(1)))")
    assert result["ok"] is True and result["output"].startswith("120")
    own = run("python", "import io\nf = getattr(io, 'op' + 'en')\nf('notes.txt', 'w').write('ok')\n"
                        "print(f('notes.txt').read())")
    assert own["ok"] is True and own["output"] == "ok"


def test_libraries_may_use_native_code_for_the_script():
    pytest.importorskip("numpy")
    result = run("python", "import numpy as np\nprint(np.arange(6).sum())")
    assert result["ok"] is True and result["output"] == "15"


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
@pytest.mark.parametrize("code", [
    f"const fs = globalThis['pro' + 'cess'].getBuiltinModule('fs');\n"
    f"console.log(fs.readFileSync(String.raw`{SECRET}`, 'utf8'));",
    "const cp = globalThis['pro' + 'cess'].getBuiltinModule('child_process');\nconsole.log(String(cp.execSync('echo x')));",
])
def test_javascript_cannot_read_files_or_start_processes(code):
    result = run("javascript", code)
    assert result["ok"] is False and "restricted" in result["error"]


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_ordinary_javascript_still_runs():
    assert run("javascript", "console.log([3, 1, 2].sort().join(','));")["output"] == "1,2,3"


def test_java_reflection_is_not_run():
    code = ('public class Main { public static void main(String[] a) throws Exception {\n'
            'Object r = Class.forName("java.lang." + "Run" + "time").getMethod("getRun" + "time").invoke(null);\n'
            '} }')
    assert code_check._not_run_reason("java", code)


# ------------------------------------------------------------
# JAVA: THE COMPILED CLASSES, NOT THE SPELLING
# ------------------------------------------------------------

def java_main(body):
    return "public class Main { public static void main(String[] a) throws Exception {\n" + body + "\n} }"


needs_java = pytest.mark.skipif(not (shutil.which("javac") and shutil.which("java")), reason="no JDK")


@needs_java
@pytest.mark.parametrize("body, used", [
    # \u escapes hide the names from the source screen, not from the class file
    (f'var r = new java.\\u0069o.BufferedReader(new java.\\u0069o.FileReader("{SECRET.replace(chr(92), "/")}"));\n'
     'System.out.println(r.readLine());', "java.io.FileReader"),
    ('var f = new java.util.Formatter("written.txt"); f.format("x"); f.close();', "java.util.Formatter"),
    ('\\u0052untime.get\\u0052untime().exec(new String[]{"cmd"});', "java.lang.Runtime"),
    ('Object o = Class.for\\u004eame("java.lang." + "Run" + "time");', "java.lang.Class.forName"),
    ('System.get\\u0065nv().forEach((k, v) -> System.out.println(k));', "java.lang.System.getenv"),
    ('new java.n\\u0065t.Socket("127.0.0.1", 9);', "java.net.Socket"),
])
def test_java_that_dodges_the_text_screen_is_still_not_run(body, used):
    block = code_check.check_code(f"```java\n{java_main(body)}\n```")[0]
    assert block["compiled"]["ok"] is True
    assert block["executed"] is None and used in block["not_run_reason"]


@needs_java
def test_ordinary_java_still_runs():
    body = ('record P(int x, String s) {}\n'
            'var l = new java.util.ArrayList<P>(); l.add(new P(2, "b")); l.add(new P(1, "a"));\n'
            'l.sort(java.util.Comparator.comparingInt(P::x));\n'
            'String out = ""; for (P p : l) out += p.s() + p.x();\n'
            'System.out.println(out + " " + java.util.stream.IntStream.range(0, 5).sum());')
    block = code_check.check_code(f"```java\n{java_main(body)}\n```")[0]
    assert block["executed"]["ok"] is True and block["executed"]["output"] == "a1b2 10"


# ------------------------------------------------------------
# MEMORY
# ------------------------------------------------------------

def test_python_memory_is_limited():
    result = run("python", "x = bytearray(2 * 1024 ** 3)\nprint(len(x))")
    assert result["ok"] is False and "MemoryError" in result["error"] and result["seconds"] < 5


@needs_java
def test_java_memory_is_limited():
    body = "var l = new java.util.ArrayList<long[]>(); for (;;) l.add(new long[1 << 20]);"
    result = code_check.check_code(f"```java\n{java_main(body)}\n```")[0]["executed"]
    assert result["ok"] is False and "OutOfMemoryError" in result["error"]


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_javascript_memory_is_limited():
    result = run("javascript", "const a = [];\nfor (let i = 0; i < 1e9; i++) a.push('x'.repeat(1000) + i);")
    assert result["ok"] is False and "heap" in result["error"] and result["seconds"] < 9
