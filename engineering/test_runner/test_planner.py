"""MTR v1 deterministic execution planning for the supported request subset."""
import copy
import re
import json
from engineering.test_runner.request_manager import parse_request, require


PYTHON_VERSION = "3.14.10"
UV_VERSION = "0.13.13"
OS_ORDER = ("ubuntu-26.04", "windows-2025")
CHECK_ORDER = ("ruff", "ty", "pytest", "wheel_smoke")


def build_plan(request, runner_commit):
    """Build a pure plan. Caller must have completed Git registration validation."""
    req = parse_request(json.dumps(request))
    require(isinstance(runner_commit, str) and
            re.fullmatch(r"[0-9a-f]{40}", runner_commit) is not None, "invalid runner SHA")
    checks = [check for check in CHECK_ORDER if check in req["checks"]]
    jobs = []
    for os_name in OS_ORDER:
        if os_name not in req["environments"]:
            continue
        for schema in sorted(req.get("schemas") or []) or [None]:
            jobs.append({
                "job_id": f'{req["test_id"]}-J{len(jobs)+1:02d}',
                "os": os_name,
                "http_schema": schema,
                "python_version": PYTHON_VERSION,
                "uv_version": UV_VERSION,
                "checks": list(checks),
                "acceptance": copy.deepcopy(req["acceptance"]),
                "timeout_minutes": req["limits"]["timeout_minutes"],
            })
            if "test_set" in req:
                jobs[-1]["test_set"] = req["test_set"]
                jobs[-1]["repetitions"] = req.get("repetitions",1)
    require(1 <= len(jobs) <= 4, "invalid matrix")
    return {
        "plan_version": 1,
        "request_version": req["request_version"],
        "test_id": req["test_id"],
        "parent_test_id": req.get("parent_test_id"),
        "development_stage": req["development_stage"],
        "level": req["level"],
        "profile": req["profile"],
        "runner_commit": runner_commit,
        "target_commit": req["target_commit"],
        "max_parallel_jobs": min(len(jobs), req["limits"]["max_parallel_jobs"]),
        "jobs": jobs,
    }
