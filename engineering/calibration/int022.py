"""Runner-only calibration: real subprocesses, controlled JUnit and evidence loss."""
import os
import sys
import tempfile
from pathlib import Path
from engineering.test_runner.test_executor import execute,run_command,Deadline
from engineering.test_runner.result_collector import collect
from engineering.test_runner.result_validator import validate
from engineering.test_runner.report_manager import canonical_bytes,plan_digest

def main():
    job=dict(job_id="MTR-INT-022-"+os.environ["MTR_OS"],os=os.environ["MTR_OS"],http_schema=6,
        checks=["ruff","ty","pytest","wheel_smoke"],test_set="CONCURRENT_CONFLICTS",repetitions=3,
        acceptance=dict(expected_tests=2,max_failures=0,max_errors=0,max_skipped=0))
    plan=dict(plan_version=1,test_id="MTR-INT-022",runner_commit=os.environ["GITHUB_SHA"],target_commit=None,jobs=[job])
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        def invoke(argv,cwd,env,log,deadline):
            if log.name=="ruff-1.log":
                code="raise SystemExit(1)"
            elif log.name=="ty-1.log":
                code="raise SystemExit(1)"
            elif log.name in ("pytest-1.log","pytest-2.log"):
                i=int(log.name[7])
                cases='<testcase classname="calibration" name="a"><failure/></testcase><testcase classname="calibration" name="b"><failure/></testcase>' if i==1 else '<testcase name="a"/><testcase name="b"/>'
                xml=f'<testsuite tests="2" failures="{2 if i==1 else 0}" errors="0" skipped="0">{cases}</testsuite>'
                code=f"from pathlib import Path; Path('pytest-{i:03d}.xml').write_text({xml!r},encoding='utf-8'); raise SystemExit({1 if i==1 else 0})"
            elif log.name=="pytest-3.log":
                code="import time; time.sleep(120)"
            else:
                raise RuntimeError("unexpected command "+log.name)
            return run_command([sys.executable,"-c",code],cwd,env,log,deadline)
        raw=execute(job,sys.executable,root,root,os.environ.copy(),Deadline(15),invoke=invoke)
        facts=collect(job,raw,root)
        validation=validate(job,facts,root)
        assert [x["status"] for x in validation["pytest_details"]]==["FAILED","PASSED","ERROR"],validation
        assert raw["pytest"]["steps"][2]["reason"]=="timeout",raw
        assert raw["pytest"]["steps"][2]["tree_cleanup"]=="confirmed",raw
        assert validation["checks"]==dict(ruff="FAILED",ty="FAILED",pytest="ERROR",wheel_smoke="NOT_RUN"),validation
        out=Path("int022-evidence")
        out.mkdir()
        # Simulated loss and corruption AFTER collection, before transfer.
        (root/"pytest-002.xml").unlink()
        (root/"ty-1.log").write_text("controlled corruption")
        for p in root.iterdir():
            if p.is_file():
                (out/p.name).write_bytes(p.read_bytes())
        identity=dict(result_version=1,test_id=plan["test_id"],job_id=job["job_id"],runner_commit=plan["runner_commit"],target_commit=None,plan_sha256=plan_digest(plan),run_id=int(os.environ["GITHUB_RUN_ID"]),run_attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]),os=job["os"],http_schema=6)
        result={**identity,"status":"ERROR","reason":"controlled timeout","execution_started":True,"facts":facts,"validation":validation}
        (out/"result.json").write_bytes(canonical_bytes(result))
        (out/"plan.json").write_bytes(canonical_bytes(plan))
        print("INT022 WORKER "+str(validation["checks"]),flush=True)

if __name__=="__main__":
    main()
