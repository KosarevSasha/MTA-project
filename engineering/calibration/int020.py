"""INT-020 fixed fault injection, real process execution; never used by normal requests."""
import json
import os
import sys
import tempfile
from pathlib import Path
from engineering.test_runner.test_executor import execute, run_command, Deadline
from engineering.test_runner.result_collector import collect
from engineering.test_runner.result_validator import validate
from engineering.test_runner.report_manager import aggregate, plan_digest, canonical_bytes
from engineering.test_runner.job_reconciliation import reconcile

def main():
    job=dict(job_id="MTR-INT-020-"+os.environ["MTR_OS"],os=os.environ["MTR_OS"],http_schema=6,
             checks=["ruff","ty","pytest","wheel_smoke"],acceptance=dict(expected_tests=605,max_failures=0,max_errors=0,max_skipped=0))
    plan=dict(plan_version=1,test_id="MTR-INT-020",runner_commit=os.environ["GITHUB_SHA"],target_commit=None,jobs=[job])
    # Calibration is runner-only, not a server-target test request.
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        deadline=Deadline(12)
        def invoke(argv,cwd,env,log,limit):
            snippets={"ruff-1.log":"print('calibration success',flush=True)",
                      "ty-1.log":"import sys; print('calibration violation',flush=True); sys.exit(1)",
                      "pytest-1.log":"import time; print('calibration timeout',flush=True); time.sleep(120)"}
            if log.name not in snippets:
                raise RuntimeError("unexpected command in calibration: "+log.name)
            return run_command([sys.executable,"-c",snippets[log.name]],cwd,env,log,limit)
        raw=execute(job,sys.executable,root,root,os.environ.copy(),deadline,invoke=invoke)
        facts=collect(job,raw,root)
        validation=validate(job,facts,root)
        out=Path("int020-evidence")
        out.mkdir()
        for p in root.iterdir():
            if p.is_file():
                (out/p.name).write_bytes(p.read_bytes())
        identity=dict(result_version=1,test_id=plan["test_id"],job_id=job["job_id"],runner_commit=plan["runner_commit"],target_commit=None,plan_sha256=plan_digest(plan),run_id=int(os.environ["GITHUB_RUN_ID"]),run_attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]),os=job["os"],http_schema=6)
        result={**identity,"status":validation["status"],"reason":"controlled fault injection","execution_started":True,"facts":facts,"validation":validation}
        (out/"result.json").write_bytes(canonical_bytes(result))
        (out/"plan.json").write_bytes(canonical_bytes(plan))
        expected=dict(ruff="PASSED",ty="FAILED",pytest="ERROR",wheel_smoke="NOT_RUN")
        assert validation["checks"]==expected,validation
        assert validation["status"]=="ERROR",validation
        assert raw["pytest"]["steps"][0]["reason"]=="timeout",raw
        assert raw["pytest"]["steps"][0]["tree_cleanup"]=="confirmed",raw
        assert raw["wheel_smoke"]["steps"]==[],raw
        print("INT020 WORKER "+json.dumps(validation,sort_keys=True),flush=True)

if __name__=="__main__":
    main()
