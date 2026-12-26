"""Run a command and own its whole process tree, so that all of it can be killed (TA-224).

On Windows the tree belongs to a Job Object; elsewhere it is a process group.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import time
from typing import IO

# Seconds given to the tree to disappear after it is killed.
CLEANUP_TIMEOUT = 10

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _CREATE_SUSPENDED = 0x00000004
    _KILL_ON_JOB_CLOSE = 0x00002000
    _BASIC_ACCOUNTING = 1
    _EXTENDED_LIMITS = 9

    class _BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimits),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _Accounting(ctypes.Structure):
        _fields_ = [
            ("Times", ctypes.c_int64 * 4),
            ("TotalPageFaultCount", wintypes.DWORD),
            ("TotalProcesses", wintypes.DWORD),
            ("ActiveProcesses", wintypes.DWORD),
            ("TotalTerminatedProcesses", wintypes.DWORD),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _kernel32.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _ntdll = ctypes.WinDLL("ntdll")
    _ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]

    def _check(succeeded: object) -> None:
        if not succeeded:
            raise ctypes.WinError(ctypes.get_last_error())


class ProcessTree:
    """A command and every process it starts. Use as a context manager."""

    # What a successful kill() has checked.
    KILLED = (
        "Its process tree was killed."
        if os.name == "nt"
        else "Its process group was sent SIGKILL and the main process exited."
    )

    def __init__(self, command: list[str], output: IO[str]) -> None:
        self._job = None
        options = {"stdout": output, "stderr": subprocess.STDOUT}
        if os.name != "nt":
            self.process = subprocess.Popen(command, start_new_session=True, **options)
            return
        self._job = _kernel32.CreateJobObjectW(None, None)
        _check(self._job)
        try:
            limits = _ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
            _check(
                _kernel32.SetInformationJobObject(
                    self._job, _EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)
                )
            )
            # Suspended until it is in the job: a child started before that would escape.
            self.process = subprocess.Popen(command, creationflags=_CREATE_SUSPENDED, **options)
            try:
                handle = int(self.process._handle)
                _check(_kernel32.AssignProcessToJobObject(self._job, handle))
                if _ntdll.NtResumeProcess(handle) != 0:
                    raise OSError("could not resume the new process")
            except BaseException:
                self.process.kill()
                raise
        except BaseException:
            _kernel32.CloseHandle(self._job)
            raise

    def __enter__(self) -> ProcessTree:
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._job:
            # Also kills whatever is still running in the job.
            _kernel32.CloseHandle(self._job)
            self._job = None

    def _terminate(self) -> None:
        if os.name == "nt":
            _check(_kernel32.TerminateJobObject(self._job, 1))
        else:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self.process.pid, signal.SIGKILL)

    def _alive(self) -> int:
        """Processes left in the job. Not known for a POSIX group."""
        if os.name != "nt":
            return 0
        accounting = _Accounting()
        _check(
            _kernel32.QueryInformationJobObject(
                self._job,
                _BASIC_ACCOUNTING,
                ctypes.byref(accounting),
                ctypes.sizeof(accounting),
                None,
            )
        )
        return accounting.ActiveProcesses

    def kill(self) -> str | None:
        """Kill the tree within CLEANUP_TIMEOUT. Return what went wrong, or None."""
        deadline = time.monotonic() + CLEANUP_TIMEOUT
        try:
            self._terminate()
            self.process.wait(timeout=CLEANUP_TIMEOUT)
            while self._alive():
                if time.monotonic() > deadline:
                    return f"processes were still running after {CLEANUP_TIMEOUT} s"
                time.sleep(0.05)
        except subprocess.TimeoutExpired:
            return f"process {self.process.pid} was still running after {CLEANUP_TIMEOUT} s"
        except OSError as error:
            return f"could not kill process {self.process.pid}: {error}"
        return None
