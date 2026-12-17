# ============================================================
# NEXORA - GUARD FOR GENERATED PYTHON
# ============================================================
#
#   python -I code_guard.py <folder> <script> [library folder ...]
#
# Runs a generated script after installing an audit hook (PEP 578) that
# the script cannot remove. The pattern screen in code_check.py decides
# what is worth running; this hook is what stops a script that slips past
# it:
#
#   files      written or changed only inside <folder>; read only there,
#              in the Python installation and in the system fonts (never
#              the app's data, keys or databases)
#   blocked    other processes, sockets, the Windows API, opening a
#              browser, and ctypes or the registry called by the script
#              itself (installed libraries such as numpy and matplotlib
#              still load their DLLs and look up fonts)
#
# A blocked action raises PermissionError inside the script.

import os
import runpy
import sys


def _norm(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def _inside(path, roots):
    return any(path == root or path.startswith(root + os.sep) for root in roots)


BLOCKED_PREFIXES = ("subprocess.", "socket.", "_winapi.","webbrowser.", "os.exec",
                    "os.spawn", "os.posix_spawn", "os.fork", "urllib.", "http.", "smtplib.", "ftplib.", "msvcrt.")
BLOCKED_EVENTS = {"os.system", "os.kill", "os.startfile", "signal.pthread_kill",
                  "sys._current_frames", "sys.settrace", "sys.setprofile", "pty.spawn"}
CHANGES = {"os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.symlink", "os.link",
           "os.truncate", "os.utime", "os.chflags", "os.lchflags", "os.removexattr", "os.setxattr",
           "shutil.copyfile", "shutil.copymode", "shutil.copystat", "shutil.copytree", "shutil.move",
           "shutil.rmtree", "shutil.make_archive", "shutil.unpack_archive", "tempfile.mkstemp", "tempfile.mkdtemp"}
LISTINGS = {"os.listdir", "os.scandir", "glob.glob", "os.walk"}
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC


def install(folder):
    work = [_norm(folder)]
    cache = os.environ.get("MPLCONFIGDIR")              # matplotlib's font cache, shared between runs
    if cache and _norm(cache) != work[0]:
        os.makedirs(cache, exist_ok=True)
        work.append(_norm(cache))
    readable = set(work)
    for root in [sys.prefix, sys.base_prefix, sys.exec_prefix, *sys.path]:
        if root and os.path.isdir(root):
            readable.add(_norm(root))
    fonts = os.path.join(os.environ.get("SYSTEMROOT", "C:\\Windows"), "Fonts")
    for root in (fonts, "/usr/share/fonts", "/usr/local/share/fonts", "/System/Library/Fonts", "/Library/Fonts"):
        if os.path.isdir(root):
            readable.add(_norm(root))
    readable = sorted(readable)

    def refuse(event):
        raise PermissionError(f"not allowed in a checked example: {event}")

    def paths(args):
        for arg in args:
            if isinstance(arg, (str, bytes, os.PathLike)):
                yield _norm(os.fsdecode(arg))

    ctypes_dir = _norm(os.path.join(os.path.dirname(os.__file__), "ctypes"))

    def called_by_script():
        """True when the nearest caller outside ctypes is the generated script, not a library."""
        frame = sys._getframe(2)
        while frame is not None:
            name = frame.f_code.co_filename
            path = _norm(name)
            # ctypes itself and Python's import machinery are passed over; code
            # without a file (exec of a string) counts as the script
            if not (_inside(path, [ctypes_dir]) or name.startswith("<frozen ")):
                return _inside(path, work) or not os.path.isabs(name)
            frame = frame.f_back
        return True

    def hook(event, args):
        if event.startswith(("ctypes.", "winreg.")):
            # installed libraries may (numpy loads its DLLs, matplotlib looks
            # up the fonts); the script itself may not
            if called_by_script():
                refuse(event)
            return
        if event in BLOCKED_EVENTS or event.startswith(BLOCKED_PREFIXES):
            refuse(event)
        if event == "open":
            path, mode, flags = (list(args) + [None, None, None])[:3]
            if not isinstance(path, (str, bytes, os.PathLike)):
                return                                  # an open file descriptor
            path = _norm(os.fsdecode(path))
            writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or \
                (isinstance(flags, int) and flags & WRITE_FLAGS)
            if not _inside(path, work if writing else readable):
                refuse(f"open {'for writing ' if writing else ''}outside the example's folder")
        elif event in CHANGES:
            if any(not _inside(p, work) for p in paths(args)):
                refuse(event)
        elif event in LISTINGS:
            target = args[0] if args else None
            target = _norm(os.fsdecode(target)) if isinstance(target, (str, bytes, os.PathLike)) else work[0]
            if not _inside(target, readable):
                refuse(event)

    sys.addaudithook(hook)


if __name__ == "__main__":
    folder, script, libraries = sys.argv[1], sys.argv[2], sys.argv[3:]
    # the script's own folder takes the place of this one (the app's code);
    # the app's installed libraries (its venv) can be imported, and read
    sys.path[0] = os.path.abspath(folder)
    sys.path.extend(p for p in libraries if p not in sys.path)
    install(folder)
    sys.argv = [script]
    runpy.run_path(script, run_name="__main__")
