"""Own command process groups; trusted code only, not a sandbox."""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


class CleanupError(RuntimeError):
    pass


def linux_live(pgid):
    # Zombies cannot execute or hold application resources. Fail closed if
    # procfs cannot be enumerated; disappearing entries are normal.
    for entry in Path("/proc").iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            text = (entry / "stat").read_text()
        except (FileNotFoundError, ProcessLookupError):
            continue
        fields = text.rsplit(")", 1)[1].split()
        if int(fields[2]) == pgid and fields[0] not in ("Z", "X"):
            return True
    return False


def wait_empty(live):
    end = time.monotonic() + 5
    while live():
        if time.monotonic() >= end:
            raise CleanupError("process tree termination unconfirmed")
        time.sleep(.025)


def linux_run(argv, cwd, env, stream, deadline):
    p = subprocess.Popen(argv, cwd=cwd, env=env, stdout=stream,
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         start_new_session=True, shell=False)
    timed_out = False
    leftover = False
    try:
        try:
            p.wait(timeout=deadline.remaining())
        except subprocess.TimeoutExpired:
            timed_out = True
        leftover = linux_live(p.pid)
    finally:
        try:
            if linux_live(p.pid):
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            p.wait(timeout=5)
            wait_empty(lambda: linux_live(p.pid))
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            raise CleanupError("process tree termination unconfirmed") from exc
    if leftover and not timed_out:
        raise CleanupError("unexpected live descendants after command exit; terminated")
    return p.returncode, timed_out


def windows_run(argv, cwd, env, stream, deadline):
    # A gated Python launcher cannot spawn the actual command before it
    # belongs to our job. No breakaway permission is enabled.
    import ctypes as c
    from ctypes import wintypes as w
    k = c.WinDLL("kernel32", use_last_error=True)
    class Basic(c.Structure):
        _fields_ = [("PerProcessUserTimeLimit", c.c_longlong),
                    ("PerJobUserTimeLimit", c.c_longlong),
                    ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", c.c_size_t),
                    ("MaximumWorkingSetSize", c.c_size_t), ("ActiveProcessLimit", w.DWORD),
                    ("Affinity", c.c_size_t), ("PriorityClass", w.DWORD),
                    ("SchedulingClass", w.DWORD)]
    class IO(c.Structure):
        _fields_ = [(name, c.c_ulonglong) for name in
                    ("ReadOperationCount","WriteOperationCount","OtherOperationCount",
                     "ReadTransferCount","WriteTransferCount","OtherTransferCount")]
    class Extended(c.Structure):
        _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", IO),
                    ("ProcessMemoryLimit", c.c_size_t), ("JobMemoryLimit", c.c_size_t),
                    ("PeakProcessMemoryUsed", c.c_size_t), ("PeakJobMemoryUsed", c.c_size_t)]
    class Accounting(c.Structure):
        _fields_ = [(name,c.c_longlong) for name in
                    ("TotalUserTime","TotalKernelTime","ThisPeriodTotalUserTime","ThisPeriodTotalKernelTime")] + [
                    (name,w.DWORD) for name in ("TotalPageFaultCount","TotalProcesses","ActiveProcesses","TotalTerminatedProcesses")]
    def bind(name, args, rest=w.BOOL):
        fn = getattr(k,name)
        fn.argtypes, fn.restype = args, rest
        return fn
    create=bind("CreateJobObjectW",[c.c_void_p,w.LPCWSTR],w.HANDLE)
    setinfo=bind("SetInformationJobObject",[w.HANDLE,c.c_int,c.c_void_p,w.DWORD])
    query=bind("QueryInformationJobObject",[w.HANDLE,c.c_int,c.c_void_p,w.DWORD,c.c_void_p])
    assign=bind("AssignProcessToJobObject",[w.HANDLE,w.HANDLE])
    terminate=bind("TerminateJobObject",[w.HANDLE,w.UINT])
    close=bind("CloseHandle",[w.HANDLE])
    job=create(None,None)
    if not job:
        raise c.WinError(c.get_last_error())
    p=None
    assigned=False
    timed_out=False
    leftover=False
    def check(ok):
        if not ok:
            raise c.WinError(c.get_last_error())
    def live():
        info=Accounting()
        check(query(job,1,c.byref(info),c.sizeof(info),None))
        return info.ActiveProcesses != 0
    try:
        info=Extended()
        info.BasicLimitInformation.LimitFlags=0x2000  # KILL_ON_JOB_CLOSE
        check(setinfo(job,9,c.byref(info),c.sizeof(info)))
        gate = """import sys, subprocess
if sys.stdin.buffer.read(1) != b'G':
    sys.exit(125)
try:
    code = subprocess.call(sys.argv[1:], stdin=subprocess.DEVNULL)
except OSError as exc:
    print("MTR launcher error: " + type(exc).__name__, file=sys.stderr, flush=True)
    sys.exit(125)
sys.exit(code)
"""
        p=subprocess.Popen([sys.executable,"-I","-c",gate,*map(str,argv)],cwd=cwd,env=env,
                           stdout=stream,stderr=subprocess.STDOUT,stdin=subprocess.PIPE,shell=False)
        check(assign(job,int(p._handle)))
        assigned=True
        p.stdin.write(b"G")
        p.stdin.close()
        try:
            p.wait(timeout=deadline.remaining())
        except subprocess.TimeoutExpired:
            timed_out=True
        leftover=live()
    finally:
        try:
            if p is not None:
                if assigned:
                    if live():
                        check(terminate(job,1))
                    p.wait(timeout=5)
                    wait_empty(live)
                else:
                    if p.stdin and not p.stdin.closed:
                        p.stdin.close()
                    p.kill()
                    p.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise CleanupError("process tree termination unconfirmed") from exc
        finally:
            close(job)
    if leftover and not timed_out:
        raise CleanupError("unexpected live descendants after command exit; terminated")
    return p.returncode,timed_out


def run_managed(argv,cwd,env,stream,deadline):
    if sys.platform == "win32":
        return windows_run(argv,cwd,env,stream,deadline)
    if sys.platform == "linux":
        return linux_run(argv,cwd,env,stream,deadline)
    raise OSError("unsupported process tree platform")
