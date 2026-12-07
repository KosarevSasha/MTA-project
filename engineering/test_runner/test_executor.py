"""Execute only the fixed MTR command catalog. No shell interpolation."""
import os
import subprocess
import time
from pathlib import Path
from engineering.test_runner.process_tree import run_managed, CleanupError
from engineering.test_runner.profile_catalog import selection, xml_names


def execution_budget(minutes):
    if type(minutes) is not int or not 1 <= minutes <= 20:
        raise ValueError("invalid job timeout")
    total = minutes * 60
    return total - min(120, total // 3)


class Deadline:
    def __init__(self, seconds):
        if not 0 < seconds <= 1200:
            raise ValueError("invalid job deadline")
        self.end = time.monotonic() + seconds

    def remaining(self):
        return max(0.0, self.end - time.monotonic())


def run_command(argv, cwd, env, log, deadline):
    started = time.monotonic()
    record = {"exit_code": None, "status": "ERROR", "reason": None,
              "log": log.name}
    try:
        remaining = deadline.remaining()
        if remaining <= 0:
            record["reason"] = "deadline exhausted"
            return record
        with log.open("xb") as stream:
            try:
                code, timed_out = run_managed(argv, cwd, env, stream, deadline)
                record["tree_cleanup"] = "confirmed"
                if timed_out:
                    record["reason"] = "timeout"
                else:
                    record["exit_code"] = code
                    record["status"] = "COMPLETED"
            except CleanupError as exc:
                record["tree_cleanup"] = "unconfirmed"
                record["reason"] = str(exc)
            except subprocess.TimeoutExpired:
                record["reason"] = "timeout"
            except OSError as exc:
                record["reason"] = f"launch error: {type(exc).__name__}"
    except OSError as exc:
        record["reason"] = f"log error: {type(exc).__name__}"
    finally:
        record["duration_seconds"] = round(time.monotonic() - started, 6)
    return record


def classify(check, result):
    if result["status"] != "COMPLETED":
        return "ERROR"
    code = result["exit_code"]
    if code == 0:
        return "PASSED"
    if check in ("ruff", "ty", "pytest", "wheel_smoke") and code == 1:
        return "FAILED"
    return "ERROR"


def commands(job, uv, results):
    """Fixed argv; request never supplies executable names or arguments."""
    checks = job["checks"]
    allowed = ("ruff", "ty", "pytest", "wheel_smoke")
    if not checks or any(c not in allowed for c in checks) or len(set(checks)) != len(checks):
        raise ValueError("unknown or duplicate check")
    if "pytest" in checks and (type(job["http_schema"]) is not int or job["http_schema"] not in (6, 8)):
        raise ValueError("invalid HTTP schema")
    targets, count = selection(job)
    uv = str(uv)
    base = [uv, "run", "--no-sync"]
    catalog = {
        "ruff": [base + ["ruff", "check", "."]],
        "ty": [base + ["ty", "check"]],
        "pytest": [base + ["pytest", f'--http-schema={job["http_schema"]}', "-q",
                           f"--junitxml={results / name}", *targets] for name in xml_names(job)],
        "wheel_smoke": [[uv, "build", "--wheel", "--out-dir", str(results / "wheel")]],
    }
    return [(c, catalog[c]) for c in allowed if c in checks]


def execute(job, uv, target, results, env, deadline, invoke=run_command):
    output = {}
    for check, steps in commands(job, uv, results):
        if deadline.remaining() <= 0:
            output[check] = {"status": "NOT_RUN", "reason": "deadline exhausted", "steps": []}
            continue
        records = []
        for i, argv in enumerate(steps):
            if deadline.remaining() <= 0:
                break
            records.append(invoke(argv, target, env, results / f"{check}-{i+1}.log", deadline))
        statuses = [classify(check,r) for r in records]
        status = ("ERROR" if len(records)!=len(steps) or "ERROR" in statuses
                  else "FAILED" if "FAILED" in statuses else "PASSED")
        if check == "wheel_smoke":
            if status != "PASSED":
                status = "ERROR"  # build failed; smoke not executed
            else:
                wheels = list((results / "wheel").glob("*.whl"))
                if len(wheels) != 1 or not wheels[0].is_file():
                    status = "ERROR"
                    records.append({"status": "ERROR", "reason": "expected exactly one wheel", "exit_code": None})
                else:
                    result = invoke([str(uv), "run", "--no-sync", "python",
                                     "tests/check_migration_wheel.py", str(wheels[0])],
                                    target, env, results / "wheel-smoke.log", deadline)
                    records.append(result)
                    status = classify(check, result)
        output[check] = {"status": status, "steps": records}
    return output
