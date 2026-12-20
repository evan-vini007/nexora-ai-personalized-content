# ============================================================
# NEXORA - CODE CHECKS
# ============================================================
#
# Code in an answer is checked at three separate levels, reported
# separately so "it looks right" is never presented as "it works":
#
#   syntax    Python is parsed; Java is compiled (javac); JavaScript
#             is checked with node --check
#   screened  code that touches files, the network, other processes or
#             needs keyboard input is not run
#   executed  otherwise it runs in a fresh temporary folder, with no
#             input, a minimal environment and a time limit; the exit
#             status and output are recorded
#
# Running code proves it runs, not that it is correct; the output is
# shown so the reader can judge.

import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import code_limits

RUN_TIMEOUT_SECONDS = 10
TIMED_OUT = "did not finish within"
COMPILE_TIMEOUT_SECONDS = 60
MAX_OUTPUT_CHARS = 1200
MAX_BLOCKS = 3

CODE_FENCE = re.compile(r"```([\w+#-]*)[^\n]*\n(.*?)```", re.DOTALL)

LANGUAGES = {
    "python": "python", "py": "python", "python3": "python",
    "java": "java",
    "javascript": "javascript", "js": "javascript", "node": "javascript",
}

# Reasons not to run a block. Matched against the source text; a match
# means "not run", never "unsafe code was run".
NOT_RUN_PATTERNS = {
    "python": [
        (r"\b(import|from)\s+(os|sys|subprocess|shutil|socket|requests|urllib|http|"
         r"pathlib|ctypes|multiprocessing|threading|asyncio|signal|pickle|tempfile|"
         r"glob|webbrowser|smtplib|ftplib)\b", "uses system, file or network modules"),
        (r"\bopen\s*\(", "opens files"),
        # Built-ins only: Keras's model.compile(...) is not compile().
        (r"(?<![\w.])(?<!def )(eval|exec|compile|__import__)\s*\(", "evaluates generated code"),
        (r"\binput\s*\(", "waits for keyboard input"),
        (r"\bwhile\s+True\b", "has an unbounded loop"),
    ],
    "java": [
        (r"\bjava\.(io|nio|net)\b|\bimport\s+java\.(io|nio|net)\.", "uses file or network APIs"),
        (r"\b(Runtime|ProcessBuilder|Thread|ExecutorService)\b", "starts processes or threads"),
        (r"\bScanner\s*\(\s*System\.in\b|\bSystem\.in\b", "waits for keyboard input"),
        (r"\bwhile\s*\(\s*true\s*\)", "has an unbounded loop"),
        (r"\bSystem\.exit\b", "exits the JVM"),
        (r"\b(Class\.forName|getRuntime|ProcessHandle|ClassLoader|MethodHandles?|VarHandle|Unsafe|ScriptEngine)\b"
         r"|\bjava\.lang\.(reflect|invoke)\b|\.(getMethod|getDeclaredMethod|getField|getDeclaredField|"
         r"getConstructor|getDeclaredConstructor|setAccessible|invoke|newInstance)\s*\(|\bSystem\.(load|loadLibrary|"
         r"getenv|getProperties|setProperty)\b|\bnative\b", "uses reflection, native code or the environment"),
    ],
    "javascript": [
        (r"\brequire\s*\(|\bimport\s+.*\bfrom\b|\bprocess\.|\bfetch\s*\(", "uses modules, the process or the network"),
        (r"(?<![\w.])eval\s*\(|\bnew\s+Function\s*\(", "evaluates generated code"),
        (r"\bwhile\s*\(\s*true\s*\)", "has an unbounded loop"),
    ],
}


LOCAL_PATH = re.compile(r"""\s*\(?(?:[A-Za-z]:\\|/(?:home|Users|usr)/)[^)'"\n]*\)?""")


def _clip(text):
    # File paths would reveal the user's folders (and user name) on the page.
    text = LOCAL_PATH.sub("", text or "").strip()
    return text if len(text) <= MAX_OUTPUT_CHARS else text[:MAX_OUTPUT_CHARS] + " …"


GUARD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "code_guard.py")
PLOT_CACHE = os.path.join(tempfile.gettempdir(), "nexora-plot-cache")     # code_guard.py may write here too


def _environment(folder=None):
    """Minimal environment: enough for the interpreter, nothing else."""

    keep = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "JAVA_HOME", "LANG")
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    # Plots are drawn off-screen: plt.show() must not open a window on
    # the machine running Nexora (it would also block until closed).
    env["MPLBACKEND"] = "Agg"
    # one maths thread: an example needs no more, and a thread per CPU (with
    # its memory reserved up front) does not fit the run's memory limit
    env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    if folder:
        # temporary files stay in the run's own folder; matplotlib's font
        # cache is shared between runs (building it takes seconds)
        env.update(TEMP=folder, TMP=folder, TMPDIR=folder, MPLCONFIGDIR=PLOT_CACHE)
    return env


def _run(command, folder, timeout, confined=False, address_limit=True):
    """
    confined: generated code itself runs (not a compiler): one process,
    limited memory (code_limits.py).
    """
    started = time.perf_counter()
    try:
        if confined:
            code_, out, err = code_limits.run(command, folder, _environment(folder), timeout,
                                              address_limit=address_limit)
            return code_, out, err, round(time.perf_counter() - started, 2)
        done = subprocess.run(
            command, cwd=folder, capture_output=True, text=True,
            timeout=timeout, stdin=subprocess.DEVNULL, env=_environment(folder),
        )
        return done.returncode, done.stdout, done.stderr, round(time.perf_counter() - started, 2)
    except subprocess.TimeoutExpired as error:
        return None, error.stdout or "", f"{TIMED_OUT} {timeout} s", timeout


_real = {}


def _real_java(java):
    """
    The JVM itself. On Windows `java` on PATH is often a launcher
    (Oracle's javapath) that starts the real one as a second process,
    which a confined run may not do.
    """
    if java not in _real:
        _real[java] = java
        code_, _, err, _ = _run([java, "-XshowSettings:properties", "-version"], tempfile.gettempdir(),
                                COMPILE_TIMEOUT_SECONDS)
        home = re.search(r"java\.home = (.+)", err or "")
        if code_ == 0 and home:
            for name in ("java.exe", "java"):
                path = os.path.join(home.group(1).strip(), "bin", name)
                if os.path.isfile(path):
                    _real[java] = path
                    break
    return _real[java]


def _python_command(folder, path):
    """
    The interpreter itself (a venv's python.exe on Windows is a launcher
    that starts it as a second process) with the venv's libraries passed
    to the guard, which adds them to the import path.
    """
    base = getattr(sys, "_base_executable", None) or sys.executable
    if not os.path.isfile(base):
        base = sys.executable
    libraries = [p for p in sys.path if p and os.path.isdir(p) and "site-packages" in p]
    return [base, "-I", GUARD, folder, path, *libraries]


def _strip_path(line, offset=0):
    """'C:/.../Main.java:3: error: x' -> 'line 3: error: x'"""

    return re.sub(r"^.*?\.(?:java|js):(\d+):\s*",
                  lambda m: f"line {max(1, int(m.group(1)) - offset)}: ", line.strip())


def _not_run_reason(language, code):
    for pattern, reason in NOT_RUN_PATTERNS.get(language, []):
        if re.search(pattern, code):
            return reason
    return None


# ------------------------------------------------------------
# PER LANGUAGE
# ------------------------------------------------------------

def _check_python(code, folder, execute):

    result = {"syntax": None, "compiled": None, "executed": None}

    try:
        ast.parse(code)
        result["syntax"] = {"ok": True, "detail": "parses"}
    except SyntaxError as error:
        result["syntax"] = {"ok": False, "detail": f"{error.msg} (line {error.lineno})"}
        return result

    if not execute:
        return result

    path = os.path.join(folder, "answer.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(code)

    # -I: isolated mode (no user site-packages, no environment hooks);
    # code_guard.py: files, processes and the network (see there)
    code_, out, err, seconds = _run(_python_command(folder, path), folder, RUN_TIMEOUT_SECONDS,
                                    confined=True)
    result["executed"] = {
        "ok": code_ == 0, "exit_code": code_, "seconds": seconds,
        "output": _clip(out), "error": _clip(err.splitlines()[-1] if err.strip() else ""),
    }
    return result


def _java_class_name(code):
    match = re.search(r"public\s+(?:final\s+|abstract\s+)?(?:class|interface|enum|record)\s+(\w+)", code)
    if match:
        return match.group(1)
    match = re.search(r"class\s+(\w+)[^{]*\{[^}]*public\s+static\s+void\s+main", code, re.DOTALL)
    return match.group(1) if match else "Main"


JAVA_IMPORT = re.compile(r"^\s*import\s+[\w.*]+\s*;\s*$", re.MULTILINE)
JAVA_TYPE = re.compile(r"\b(class|interface|enum|record)\s+\w+")
# placeholder words of a syntax template ("for (initialization; condition; update)",
# "dataType variableName = value;"): shown to teach the form, not to be compiled
JAVA_PLACEHOLDER = re.compile(
    r"\b(initiali[sz]ation|update|condition|dataType|data_type|variableName|variable_name|returnType|return_type|"
    r"methodName|method_name|ClassName|parameterList|parameters|expression|statement|statements|value1|value2|"
    r"code to (?:be )?execute[ds]?|code block)\b|\.\.\.|<[a-z][a-z ]+>")
JAVA_METHOD = re.compile(r"^\s*(?:(?:public|private|protected|static|final|abstract)\s+)*"
                         r"[\w<>\[\],\s]+\s+\w+\s*\([^)]*\)\s*(?:throws[\w\s,]+)?\{", re.MULTILINE)


TOP_LEVEL_PUBLIC = re.compile(
    r"^public\s+((?:abstract\s+|final\s+|sealed\s+)*(?:class|interface|enum|record)\s+(\w+))",
    re.MULTILINE,
)


def _one_public_type(code):
    """
    Tutorial snippets often put several public classes in one block
    (Animal, Dog, Main); Java wants one file each. Only the class with
    main (or the first) stays public, which changes nothing else.
    """

    types = TOP_LEVEL_PUBLIC.findall(code)
    if len(types) < 2:
        return code

    keep = _java_main_class(code, types[0][1])
    return TOP_LEVEL_PUBLIC.sub(
        lambda m: m.group(0) if m.group(2) == keep else m.group(1), code)


def _java_sources(code):
    """
    The source to compile, as (label, source, line_offset) attempts.
    Answers often show a method or a few statements rather than a whole
    program; those are compiled inside a wrapper class, and the result
    says so.
    """

    if JAVA_TYPE.search(code):
        return [("program", code, 0)]

    imports = "\n".join(JAVA_IMPORT.findall(code))
    body = JAVA_IMPORT.sub("", code)
    head = (imports + "\n") if imports else ""
    offset = head.count("\n") + 1

    as_members = ("method", f"{head}class Snippet {{\n{body}\n}}\n", offset)
    as_statements = ("statements", f"{head}class Snippet {{\npublic static void main(String[] args) "
                                   f"throws Exception {{\n{body}\n}}\n}}\n", offset + 1)

    return [as_members, as_statements] if JAVA_METHOD.search(body) else [as_statements, as_members]


def _javac(javac, folder, source, offset, earlier=()):
    """earlier: sources of the answer's earlier Java blocks, compiled with this one."""
    name = _java_class_name(source)
    path = os.path.join(folder, f"{name}.java")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(source)
    paths = [path]
    for other in earlier:
        other_path = os.path.join(folder, f"{_java_class_name(other)}.java")
        if other_path not in paths:
            with open(other_path, "w", encoding="utf-8") as handle:
                handle.write(other)
            paths.append(other_path)

    code_, out, err, seconds = _run([javac, "-d", folder, *paths], folder, COMPILE_TIMEOUT_SECONDS)
    lines = (err or out).strip().splitlines()
    detail = _strip_path(lines[0], offset)[:200] if lines else "javac failed"
    return code_ == 0, detail, seconds, err


# Teaching fragments often leave out the imports a whole program would have
# ("List<String> names = new ArrayList<>();"); a fragment is compiled with
# these too (never a whole program: there a missing import is a real error).
FRAGMENT_IMPORTS = ("import java.util.*;\nimport java.util.function.*;\nimport java.util.stream.*;\n"
                    "import java.io.*;\n")


def is_template(code):
    """A syntax template: two or more different placeholders (see JAVA_PLACEHOLDER)."""
    found = {m.group(0).lower() for m in JAVA_PLACEHOLDER.finditer(code)}
    return len(found) >= 2


def _check_java(code, folder, execute, earlier=(), fragments=()):
    """
    earlier: the answer's earlier Java blocks that compiled as programs;
    fragments: [(kind, code)] of its earlier blocks that compiled as
    "statements" or as a "method" (a lesson often declares a variable or
    defines a method in one block and uses it in the next).
    """

    result = {"syntax": None, "compiled": None, "executed": None}
    javac = shutil.which("javac")
    java = shutil.which("java")

    if not javac:
        result["compiled"] = {"ok": None, "detail": "javac is not installed"}
        return result

    attempts = _java_sources(_one_public_type(code))
    first_error = None

    for label, source, offset in attempts:
        ok, detail, seconds, err = _javac(javac, folder, source, offset)
        if ok:
            break
        first_error = first_error or (detail, err)

    # A block using a class from an earlier block of the same answer ("class
    # Football extends Sport" after the block defining Sport) compiles with it.
    with_earlier = False
    if not ok and earlier and "cannot find symbol" in (first_error[1] or ""):
        label, source, offset = attempts[0]
        ok, detail, seconds, err = _javac(javac, folder, source, offset, earlier)
        with_earlier = ok

    with_imports = False
    if not ok and not JAVA_TYPE.search(code) and "cannot find symbol" in (first_error[1] or ""):
        for label, source, offset in _java_sources(FRAGMENT_IMPORTS + _one_public_type(code)):
            ok, detail, seconds, err = _javac(javac, folder, source, offset)
            if ok:
                with_imports = True
                break

    # Statements using a variable declared in an earlier block of the lesson
    # compile with those blocks' statements before them.
    with_fragments = False
    if not ok and fragments and not JAVA_TYPE.search(code) and "cannot find symbol" in (first_error[1] or ""):
        texts = [f for _, f in fragments] + [code]
        imports = "\n".join(dict.fromkeys([*(i for t in texts for i in JAVA_IMPORT.findall(t)),
                                            *FRAGMENT_IMPORTS.strip().splitlines()]))
        head = (imports + "\n") if imports else ""
        members = [JAVA_IMPORT.sub("", f) for kind, f in fragments if kind == "method"]
        statements = [JAVA_IMPORT.sub("", f) for kind, f in fragments if kind == "statements"]
        this = JAVA_IMPORT.sub("", code)
        for as_kind in (("statements", "method") if not JAVA_METHOD.search(this) else ("method", "statements")):
            m = members + ([this] if as_kind == "method" else [])
            st = statements + ([this] if as_kind == "statements" else [])
            source = (f"{head}class Snippet {{\n" + "\n".join(m) +
                      f"\npublic static void main(String[] args) throws Exception {{\n" + "\n".join(st) +
                      "\n}\n}\n")
            ok, detail, seconds, err = _javac(javac, folder, source, head.count("\n") + 2)
            if ok:
                label, with_fragments = as_kind, True
                break

    if not ok and is_template(code):
        # a syntax template is not a program: neither valid nor invalid
        result["compiled"] = {"ok": None, "detail": "a syntax template with placeholders, not a program to compile"}
        result["program"] = None
        result["fragment"] = None
        return result

    if not ok:
        detail, err = first_error

    wrapped = label != "program"
    result["compiled"] = {
        "ok": ok, "seconds": seconds,
        "detail": ("compiles" + (f" (as a {label} inside a wrapper class)" if wrapped else "")
                   + (", together with the classes of the earlier code blocks" if with_earlier else "")
                   + (", with the statements and methods of the earlier code blocks" if with_fragments else "")
                   + (", with the standard java.util and java.io imports a fragment leaves out" if with_imports else "")
                   ) if ok else detail,
        "wrapped": wrapped if ok else None,
    }
    result["program"] = source if ok and not wrapped else None
    result["fragment"] = (label, code) if ok and label in ("statements", "method") else None
    result["syntax"] = {"ok": ok or "error:" not in (err or ""), "detail": result["compiled"]["detail"]}

    if not ok or not execute:
        return result

    if not re.search(r"public\s+static\s+void\s+main\s*\(", source):
        result["executed"] = {"ok": None, "detail": "no main method to run"}
        return result

    denied = java_denied_use(folder)
    if denied:
        result["not_run_reason"] = denied
        return result

    main_class = _java_main_class(source, _java_class_name(source))
    # -Xmx: the heap within the run's memory limit (code_limits.py)
    code_, out, err, seconds = _run([_real_java(java), "-Xmx256m", "-XX:+DisableAttachMechanism", "-cp", folder,
                                     main_class],
                                    folder, RUN_TIMEOUT_SECONDS, confined=True, address_limit=False)
    result["executed"] = {
        "ok": code_ == 0, "exit_code": code_, "seconds": seconds,
        "output": _clip(out), "error": _clip(err.splitlines()[0] if err.strip() else ""),
    }
    return result


# ------------------------------------------------------------
# JAVA: WHAT THE COMPILED CLASSES USE
# ------------------------------------------------------------
# Java has no sandbox since the Security Manager was removed, and text
# patterns can be dodged ("Run" + "time"). The compiled class files name
# every class, method and field the code uses (the constant pool), however
# the source spelled it, so they are checked before a run.

DENIED_CLASSES = re.compile(
    r"^(java/io/(File|RandomAccessFile|FileDescriptor|ObjectInputStream|ObjectOutputStream|Console)"
    r"|java/nio/(file|channels)/|java/net/|java/lang/reflect/|java/lang/(ClassLoader|Runtime|Process"
    r"|ProcessBuilder|ProcessHandle|Module|ModuleLayer|Thread|ThreadGroup|ScopedValue)\b|java/lang/foreign/"
    r"|java/lang/instrument/|java/lang/management/|java/util/(ServiceLoader|prefs/|zip/|jar/|logging/FileHandler)"
    r"|java/util/concurrent/(Executor|ForkJoin|ThreadPool|ScheduledThreadPool|CompletableFuture)"
    r"|java/sql/|java/rmi/|java/awt/|javax/|sun/|com/sun/|jdk/)")
# lambdas, string concatenation, records and pattern switches need these
ALLOWED_INVOKE = {"java/lang/invoke/LambdaMetafactory", "java/lang/invoke/StringConcatFactory",
                  "java/lang/invoke/ObjectMethods", "java/lang/runtime/ObjectMethods",
                  "java/lang/runtime/SwitchBootstraps", "java/lang/invoke/MethodHandles$Lookup"}
DENIED_MEMBERS = {
    "java/lang/System": {"load", "loadLibrary", "getenv", "exit", "setProperty", "setProperties", "getProperties",
                         "clearProperty", "mapLibraryName", "setIn", "setOut", "setErr", "console", "inheritedChannel"},
    "java/lang/Class": {"forName", "getMethod", "getMethods", "getDeclaredMethod", "getDeclaredMethods", "getField",
                        "getFields", "getDeclaredField", "getDeclaredFields", "getConstructor", "getConstructors",
                        "getDeclaredConstructor", "getDeclaredConstructors", "newInstance", "getClassLoader",
                        "getResource", "getResourceAsStream", "getModule", "getProtectionDomain"},
}
# constructors that open a file by its name
FILE_BY_NAME = re.compile(r"^(java/io/(PrintStream|PrintWriter)|java/util/Formatter)$")


def _constant_pool(data):
    """The class file's constant pool as {index: (tag, value)}."""

    import struct
    count = struct.unpack_from(">H", data, 8)[0]
    pool, offset, index = {}, 10, 1
    sizes = {3: 4, 4: 4, 5: 8, 6: 8, 7: 2, 8: 2, 9: 4, 10: 4, 11: 4, 12: 4, 15: 3, 16: 2, 17: 4, 18: 4, 19: 2, 20: 2}
    while index < count:
        tag = data[offset]
        if tag == 1:
            length = struct.unpack_from(">H", data, offset + 1)[0]
            pool[index] = (1, data[offset + 3: offset + 3 + length].decode("utf-8", "replace"))
            offset += 3 + length
        else:
            size = sizes[tag]
            raw = data[offset + 1: offset + 1 + size]
            pool[index] = (tag, struct.unpack(">HH", raw) if size == 4 and tag not in (3, 4) else
                           struct.unpack(">H", raw) if size == 2 else raw)
            offset += 1 + size
        index += 2 if tag in (5, 6) else 1
    return pool


def _java_uses(folder):
    """(classes, members) the compiled classes refer to: {"a/B"}, {("a/B", "name", "descriptor")}."""

    classes, members = set(), set()
    for name in os.listdir(folder):
        if not name.endswith(".class"):
            continue
        with open(os.path.join(folder, name), "rb") as handle:
            pool = _constant_pool(handle.read())

        def utf8(i):
            return pool[i][1]

        def class_name(i):
            return utf8(pool[i][1][0])

        for tag, value in pool.values():
            if tag == 7:
                classes.add(utf8(value[0]))
            elif tag in (9, 10, 11):
                owner, (name_index, type_index) = class_name(value[0]), pool[value[1]][1]
                members.add((owner, utf8(name_index), utf8(type_index)))
    return classes, members


def java_denied_use(folder):
    """Why the compiled classes may not run (files, network, reflection, ...), or None."""

    try:
        classes, members = _java_uses(folder)
    except (OSError, KeyError, IndexError, ValueError, TypeError):
        return "its compiled classes could not be read"
    for name in sorted(classes | {m[0] for m in members}):
        bare = name.lstrip("[").removeprefix("L").removesuffix(";")
        if DENIED_CLASSES.match(bare):
            return f"uses {bare.replace('/', '.')}"
        if bare.startswith("java/lang/invoke/") and bare not in ALLOWED_INVOKE and \
                any(m[0] == bare for m in members):
            return f"uses {bare.replace('/', '.')}"
    for owner, name, descriptor in sorted(members):
        if name in DENIED_MEMBERS.get(owner, ()):
            return f"uses {owner.replace('/', '.')}.{name}"
        if owner == "java/lang/invoke/MethodHandles$Lookup" and not name.startswith("lookupClass"):
            return "uses method handles"
        if name == "<init>" and FILE_BY_NAME.match(owner) and descriptor.startswith(("(Ljava/lang/String;",
                                                                                      "(Ljava/io/File;")):
            return f"writes a file ({owner.replace('/', '.')})"
    return None


def _java_main_class(code, default):
    for match in re.finditer(r"class\s+(\w+)", code):
        body_start = match.end()
        nxt = re.search(r"\bclass\s+\w+", code[body_start:])
        body = code[body_start: body_start + nxt.start()] if nxt else code[body_start:]
        if re.search(r"public\s+static\s+void\s+main\s*\(", body):
            return match.group(1)
    return default


def _check_javascript(code, folder, execute):

    result = {"syntax": None, "compiled": None, "executed": None}
    node = shutil.which("node")

    if not node:
        result["syntax"] = {"ok": None, "detail": "node is not installed"}
        return result

    path = os.path.join(folder, "answer.js")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(code)

    code_, out, err, _ = _run([node, "--check", path], folder, COMPILE_TIMEOUT_SECONDS)
    lines = (err or out).strip().splitlines()
    result["syntax"] = {"ok": code_ == 0,
                        "detail": "parses" if code_ == 0 else (_js_error(lines) if lines else "syntax error")}

    if code_ != 0 or not execute:
        return result

    if not _node_confines(node):
        result["executed"] = {"ok": None, "detail": "not run: Node 22 or newer is needed to run it confined"}
        return result

    # Node's permission model: read only its own folder, no writes, no
    # child processes, workers or native add-ons
    code_, out, err, seconds = _run([node, "--permission", f"--allow-fs-read={folder}", "--max-old-space-size=256", path],
                                    folder,
                                    RUN_TIMEOUT_SECONDS, confined=True)
    lines = [l for l in err.splitlines() if l.strip()]
    error = next((l for l in lines if re.match(r"\s*(\w*Error\b|FATAL ERROR)", l)), lines[0] if lines else "")
    result["executed"] = {
        "ok": code_ == 0, "exit_code": code_, "seconds": seconds,
        "output": _clip(out), "error": _clip(error),
    }
    return result


_node_versions = {}


def _node_confines(node):
    """True when this node has the permission model (--permission, Node 22+)."""

    if node not in _node_versions:
        code_, out, _, _ = _run([node, "--version"], tempfile.gettempdir(), COMPILE_TIMEOUT_SECONDS)
        match = re.match(r"v(\d+)", (out or "").strip())
        _node_versions[node] = code_ == 0 and bool(match) and int(match.group(1)) >= 22
    return _node_versions[node]


def _js_error(lines):
    location = next((l for l in lines if re.search(r"\.js:\d+", l)), "")
    error = next((l for l in lines if "Error" in l), lines[-1])
    number = re.search(r"\.js:(\d+)", location)
    return (f"line {number.group(1)}: " if number else "") + error.strip()[:200]


CHECKERS = {"python": _check_python, "java": _check_java, "javascript": _check_javascript}


# ------------------------------------------------------------
# PUBLIC API
# ------------------------------------------------------------

def check_code(markdown, execute=True):
    """
    Returns one result per code block in a supported language:

    {"index", "language", "lines", "syntax": {ok, detail},
     "compiled": {ok, detail} | None, "executed": {ok, exit_code, output,
     error, seconds} | None, "not_run_reason": str | None, "summary": str,
     "status": "ran" | "compiled" | "syntax_ok" | "failed" | "not_run"}
    """

    results = []
    java_programs = []          # earlier Java blocks that compiled as programs
    java_fragments = []         # earlier Java blocks that compiled as statements or a method: (kind, code)

    for index, (tag, code) in enumerate(CODE_FENCE.findall(markdown or "")):
        language = LANGUAGES.get(tag.lower())
        if not language or not code.strip():
            continue
        if len(results) == MAX_BLOCKS:
            break

        reason = _not_run_reason(language, code)
        folder = tempfile.mkdtemp(prefix="nexora-code-")

        try:
            if language == "java":
                checked = _check_java(code, folder, execute and reason is None, earlier=tuple(java_programs),
                                      fragments=tuple(java_fragments))
                program = checked.pop("program", None)
                fragment = checked.pop("fragment", None)
                if program:
                    java_programs.append(program)
                if fragment:
                    java_fragments.append(fragment)
            else:
                checked = CHECKERS[language](code, folder, execute and reason is None)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

        results.append(_summarise({
            "index": index, "language": language,
            "lines": len(code.strip().splitlines()),
            "not_run_reason": reason if execute else "execution is turned off",
            **checked,
        }))

    return results


MISSING_MODULE = re.compile(r"ModuleNotFoundError: No module named '([\w.]+)'")
MISSING_FILE = re.compile(r"(?:FileNotFoundError|NoSuchFileException|ENOENT)\b.*?['\"]([^'\"]+)['\"]")
GUARD_REFUSED = "not allowed in a checked example"            # code_guard.py's PermissionError


def _summarise(block):

    syntax, compiled, executed = block["syntax"], block["compiled"], block["executed"]
    label = block["language"].capitalize() if block["language"] != "javascript" else "JavaScript"

    if (syntax and syntax.get("ok") is False) or (compiled and compiled.get("ok") is False):
        detail = (compiled or syntax).get("detail")
        problem = "does not compile" if compiled else "has a syntax error"
        block.update(status="failed", summary=f"{label} code {problem}: {detail}")
    elif executed and executed.get("ok") is True:
        out = executed.get("output") or "(no output)"
        block.update(status="ran", summary=f"{label} code ran without errors in {executed['seconds']} s. Output: {out}")
    elif executed and executed.get("exit_code") is None and TIMED_OUT in (executed.get("error") or ""):
        block.update(status="not_run",
                     summary=f"{label} code {'compiles' if compiled else 'parses'}; it {executed['error']} "
                             "and was stopped, so whether it runs correctly is not judged.")
    elif executed and executed.get("ok") is False and MISSING_MODULE.search(executed.get("error") or ""):
        # A library missing on this machine says nothing about the code;
        # a missing name in an installed library (ImportError) does.
        module = MISSING_MODULE.search(executed["error"]).group(1)
        block.update(status="not_run",
                     summary=f"{label} code parses; it could not be run here because it needs "
                             f"'{module}', which is not installed.")
    elif executed and executed.get("ok") is False and MISSING_FILE.search(executed.get("error") or ""):
        # an example that loads its data ("customer_reviews.csv") is not wrong
        # because the file is not in the empty folder it runs in
        name = MISSING_FILE.search(executed["error"]).group(1)
        block.update(status="not_run",
                     summary=f"{label} code {'compiles' if compiled else 'parses'}; it could not be run here "
                             f"because it reads '{name}', a file the example does not include.")
    elif executed and executed.get("ok") is False and GUARD_REFUSED in (executed.get("error") or ""):
        block.update(status="not_run",
                     summary=f"{label} code parses; it was stopped because it uses something a checked "
                             f"example may not ({executed['error'].split(GUARD_REFUSED)[-1].strip(': ')}).")
    elif executed and executed.get("ok") is False:
        why = executed.get("error") or f"exit code {executed.get('exit_code')}"
        started = "compiled" if block["language"] == "java" else "parsed"
        block.update(status="failed", summary=f"{label} code {started} but failed when run: {why}")
    elif executed and executed.get("ok") is None:
        block.update(status="compiled", summary=f"{label} code {(compiled or syntax).get('detail')}; {executed.get('detail')}.")
    elif block.get("not_run_reason") and (compiled or syntax) and (compiled or syntax).get("ok"):
        block.update(status="not_run",
                     summary=f"{label} code {'compiles' if compiled else 'parses'}; not run because it "
                             f"{block['not_run_reason']}.")
    elif (compiled or syntax) and (compiled or syntax).get("ok") is None:
        block.update(status="not_run", summary=f"{label} code not checked: {(compiled or syntax).get('detail')}.")
    else:
        block.update(status="syntax_ok", summary=f"{label} code {'compiles' if compiled else 'parses'}.")

    return block
