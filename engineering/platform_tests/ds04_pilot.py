"""Targeted DS-04 pilot, not MTR L4 acceptance."""
import argparse
import json
import platform
import sqlite3
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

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
def run(name, args):
    r = subprocess.run([sys.executable, "-m", *args], capture_output=True, timeout=180)
    (out / (name + ".log")).write_bytes(r.stdout + b"\n" + r.stderr)
    report["checks"][name] = {"exit_code": r.returncode}
    return r.returncode == 0

try:
    xml = out / "pytest.xml"
    test = run("pytest", ["pytest", "-q", files[1], files[5], files[7], files[9], "--junitxml=" + str(xml)])
    if xml.exists():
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
    version = subprocess.run(["node", "--version"], capture_output=True, timeout=30)
    report["node"] = version.stdout.decode().strip()
    js = subprocess.run(["node", "--check", "src/mta_project/static/engineering.js"], capture_output=True, timeout=30)
    (out / "javascript.log").write_bytes(version.stdout + version.stderr + js.stdout + js.stderr)
    report["checks"]["javascript"] = {"exit_code": js.returncode if version.returncode == 0 else version.returncode}
    if test and ruff and ty and report["checks"]["javascript"]["exit_code"] == 0:
        report["outcome"] = "PASSED"
except Exception as exc:
    report["error"] = repr(exc)
finally:
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))
    for name in ("ruff", "ty", "javascript"):
        if report["checks"].get(name, {}).get("exit_code", 0) != 0:
            print((out / (name + ".log")).read_text(encoding="utf-8", errors="replace"))
sys.exit(0 if report["outcome"] == "PASSED" else 1)
