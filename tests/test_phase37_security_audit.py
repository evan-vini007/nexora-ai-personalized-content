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
