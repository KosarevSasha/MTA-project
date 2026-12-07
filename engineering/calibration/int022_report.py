"""Verify real transferred calibration ZIPs via production reader and recovery."""
import hashlib
import io
import json
import os
import zipfile
from pathlib import Path
from engineering.test_runner.workflow_cli import api,verified_result
from engineering.test_runner.recovery import recover_records
from engineering.test_runner.report_manager import canonical_bytes,plan_digest

def main():
    run=int(os.environ["GITHUB_RUN_ID"])
    attempt=int(os.environ["GITHUB_RUN_ATTEMPT"])
    artifacts=api(f"/actions/runs/{run}/artifacts?per_page=100")["artifacts"]
    jobs=api(f"/actions/runs/{run}/attempts/{attempt}/jobs?per_page=100")["jobs"]
    out=Path("int022-report")
    out.mkdir()
    for os_name in ("ubuntu-26.04","windows-2025"):
        ident="MTR-INT-022-"+os_name
        name=f"mtr-{run}-{attempt}-{ident}"
        matches=[a for a in artifacts if a["name"]==name and not a["expired"]]
        assert len(matches)==1
        a=matches[0]
        raw=api(f'/actions/artifacts/{a["id"]}/zip',download=True)
        assert a["digest"]=="sha256:"+hashlib.sha256(raw).hexdigest()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            assert len(z.namelist())==len(set(z.namelist()))
            plan=json.loads(z.read("plan.json"))
        assert plan["runner_commit"]==os.environ["GITHUB_SHA"] and plan["test_id"]=="MTR-INT-022"
        job=plan["jobs"][0]
        assert job["job_id"]==ident and job["os"]==os_name
        r=verified_result(a,job)
        assert r["status"]=="ERROR" and r["artifact"]["verified"]
        assert r["worker_validation"]["checks"]["ty"]=="FAILED"
        assert r["validation"]["checks"]==dict(ruff="FAILED",ty="ERROR",pytest="ERROR",wheel_smoke="NOT_RUN"),r
        assert [i["status"] for i in r["validation"]["pytest_details"]]==["FAILED","ERROR","ERROR"]
        assert [c["name"] for c in r["validation"]["pytest_details"][0]["cases"]]==["a","b"]
        request=dict(run_id=run,run_attempt=attempt,cancellation=None,plan_sha256=plan_digest(plan))
        report=recover_records(plan,request,{"conclusion":"success"},jobs,artifacts,verified_result)
        assert report["status"]=="ERROR"
        row=report["jobs"][0]
        assert {k:v["status"] for k,v in row["check_results"].items()}==r["validation"]["checks"]
        cases=[v["testcase"]["name"] for v in report["violations"] if "testcase" in v]
        assert cases==["a","b"],report["violations"]
        assert any(v["check"]=="ruff" and v["status"]=="FAILED" for v in report["violations"])
        assert any(v["check"]=="wheel_smoke" and v["status"]=="NOT_RUN" for v in report["violations"])
        assert any("evidence changed: ty-1.log" in v["reason"] for v in report["violations"])
        (out/f"{os_name}.json").write_bytes(canonical_bytes(report))
        print("INT022 VERIFIED "+os_name+" "+json.dumps(dict(checks=r["validation"]["checks"],cases=cases,iterations=[i["status"] for i in r["validation"]["pytest_details"]]),sort_keys=True),flush=True)
    (out/"calibration.json").write_bytes(canonical_bytes(dict(test_id="MTR-INT-022",status="PASSED",run_id=run,run_attempt=attempt,runner_commit=os.environ["GITHUB_SHA"])))
    print("MTR-INT-022 CALIBRATION PASSED",flush=True)

if __name__=="__main__":
    main()
