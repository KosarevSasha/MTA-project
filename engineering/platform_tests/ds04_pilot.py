"""Targeted DS-04 pilot, not MTR L4 acceptance."""
import argparse
import json
import os
import platform
import sqlite3
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
os.environ["PYTHONUTF8"] = "1"
os.environ["PYTHONIOENCODING"] = "utf-8:backslashreplace"

p = argparse.ArgumentParser()
p.add_argument("--output", type=Path, required=True)
p.add_argument("--target", required=True)
p.add_argument("--runner", required=True)
a = p.parse_args()
out = a.output
report = {
    "target_sha": a.target, "runner_sha": a.runner,
    "platform": platform.platform(), "python": sys.version,
    "sqlite": sqlite3.sqlite_version, "scope": "DS-01 + DS-02 + DS-03 + DS-04 targeted pilot",
    "expected_tests": 66, "checks": {}, "outcome": "FAILED",
}
files = ["src/mta_project/storage/diagnostic.py", "tests/test_diagnostic_storage.py", "src/mta_project/api/diagnostic.py", "src/mta_project/services/diagnostic_protocol.py", "src/mta_project/mta_server.py", "tests/test_diagnostic_api.py", "src/mta_project/services/diagnostic_reader.py", "tests/test_diagnostic_reader.py", "src/mta_project/api/web.py", "tests/test_engineering_monitor.py"]
def run_command(name, command, timeout=180):
    # Direct file output survives timeout; do not rely on CompletedProcess.
    log = out / (name + ".log")
    result = {"exit_code": None, "timeout": False}
    started = time.monotonic()
    try:
        with log.open("wb") as stream:
            completed = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                       timeout=timeout)
        result["exit_code"] = completed.returncode
    except subprocess.TimeoutExpired:
        result["timeout"] = True
        with log.open("ab") as stream:
            stream.write(b"\nCOMMAND TIMEOUT\n")
    except OSError as exc:
        result["error"] = repr(exc)
        with log.open("ab") as stream:
            stream.write(str(exc).encode("utf-8", errors="replace"))
    result["elapsed_seconds"] = round(time.monotonic() - started, 3)
    report["checks"][name] = result
    return result["exit_code"] == 0


def run(name, args):
    return run_command(name, [sys.executable, "-u", "-m", *args])


try:
    xml = out / "pytest.xml"
    test = run("pytest", ["pytest", "-vv", "-o", "faulthandler_timeout=30", files[1], files[5], files[7], files[9], "--junitxml=" + str(xml)])
    if xml.exists() and not report["checks"]["pytest"]["timeout"]:
        root = ET.parse(xml).getroot()
        suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
        counts = {k: sum(int(s.get(k, "0")) for s in suites)
                  for k in ("tests", "failures", "errors", "skipped")}
        report["counts"] = counts
        test = test and counts == {"tests": 66, "failures": 0, "errors": 0, "skipped": 0}
    else:
        test = False
    ruff = run("ruff", ["ruff", "check", *files])
    ty = run("ty", ["ty", "check", *files])
    node_version = run_command("node_version", ["node", "--version"], timeout=30)
    report["node"] = (out / "node_version.log").read_text(encoding="utf-8", errors="replace").strip()
    js = run_command("javascript", ["node", "--check", "src/mta_project/static/engineering.js"], timeout=30)
    if test and ruff and ty and node_version and js:
        report["outcome"] = "PASSED"
except Exception as exc:
    report["error"] = repr(exc)
finally:
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))
    for name in ("pytest", "ruff", "ty", "node_version", "javascript"):
        if name in report["checks"] and report["checks"][name]["exit_code"] != 0:
            print((out / (name + ".log")).read_text(encoding="utf-8", errors="replace"))
sys.exit(0 if report["outcome"] == "PASSED" else 1)
