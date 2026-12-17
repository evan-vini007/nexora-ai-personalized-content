# ============================================================
# NEXORA - LIMITS FOR A GENERATED-CODE RUN
# ============================================================
#
# Every run of generated code (code_check.py) is one process with a
# memory limit, and may not start other processes:
#
#   Windows  a job object: committed memory per process, one active
#            process, killed when the job's handle is closed
#   Linux    the address space, set in the child before it starts (not
#            for Java: the JVM's -Xmx limits it); other processes are not
#            limited there (only on Windows is this tested)
#
# The job is attached right after the process starts, long before the
# interpreter or the JVM reaches the generated code.

import os
import subprocess
import sys

MEMORY_LIMIT_MB = int(os.environ.get("NEXORA_CODE_MEMORY_MB", "512"))


class _Job:
    """A Windows job object holding one process."""

    def __init__(self, memory_bytes):
        import ctypes
        from ctypes import wintypes

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in
                        ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                         "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class EXTENDED(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO_COUNTERS),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        LIMIT_ACTIVE_PROCESS, LIMIT_PROCESS_MEMORY, LIMIT_KILL_ON_JOB_CLOSE = 0x8, 0x100, 0x2000
        EXTENDED_LIMIT_INFORMATION = 9

        self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k32.CreateJobObjectW.restype = wintypes.HANDLE
        self._k32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
        self._k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
        self._k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        self._k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        self.handle = self._k32.CreateJobObjectW(None, None)
        if not self.handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObject failed")
        info = EXTENDED()
        info.BasicLimitInformation.LimitFlags = LIMIT_ACTIVE_PROCESS | LIMIT_PROCESS_MEMORY | LIMIT_KILL_ON_JOB_CLOSE
        info.BasicLimitInformation.ActiveProcessLimit = 1
        info.ProcessMemoryLimit = memory_bytes
        if not self._k32.SetInformationJobObject(self.handle, EXTENDED_LIMIT_INFORMATION,
                                                 ctypes.byref(info), ctypes.sizeof(info)):
            self.close()
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")

    def add(self, process):
        if not self._k32.AssignProcessToJobObject(self.handle, int(process._handle)):
            import ctypes
            raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject failed")

    def close(self):
        if self.handle:
            self._k32.CloseHandle(self.handle)      # kills anything still in the job
            self.handle = None


def _posix_limits(memory_bytes):
    def apply():
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    return apply


def run(command, cwd, env, timeout, memory_mb=None, address_limit=True):
    """
    subprocess.run(command) with the limits above; returns
    (returncode, stdout, stderr). Raises subprocess.TimeoutExpired.
    address_limit: on Linux, limit the address space (not for the JVM,
    which reserves far more than it uses: its -Xmx limits it there).
    """

    memory_bytes = (memory_mb or MEMORY_LIMIT_MB) * 1024 * 1024
    options = dict(cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                   text=True, encoding="utf-8", errors="replace")
    job = None
    if sys.platform == "win32":
        job = _Job(memory_bytes)
    elif address_limit:
        options["preexec_fn"] = _posix_limits(memory_bytes)
    try:
        process = subprocess.Popen(command, **options)
        try:
            if job:
                job.add(process)
        except OSError:
            process.kill()
            raise
        try:
            out, err = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            out, err = process.communicate()
            raise subprocess.TimeoutExpired(command, timeout, output=out, stderr=err) from None
        return process.returncode, out, err
    finally:
        if job:
            job.close()
