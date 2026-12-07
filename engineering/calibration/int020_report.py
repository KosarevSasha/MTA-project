"""Independent artifact verification and aggregation for runner-only calibration."""
import hashlib
import json
import os
from pathlib import Path
from engineering.test_runner.workflow_cli import api
from engineering.test_runner.result_validator import validate
from engineering.test_runner.report_manager import aggregate, canonical_bytes, plan_digest
from engineering.test_runner.job_reconciliation import reconcile
import io
import zipfile
import tempfile

def main():
    run=int(os.environ["GITHUB_RUN_ID"])
    attempt=int(os.environ["GITHUB_RUN_ATTEMPT"])
    artifacts=api(f"/actions/runs/{run}/artifacts?per_page=100")["artifacts"]
    jobs=api(f"/actions/runs/{run}/attempts/{attempt}/jobs?per_page=100")["jobs"]
    out=Path("int020-report")
    out.mkdir()
    expected=dict(ruff="PASSED",ty="FAILED",pytest="ERROR",wheel_smoke="NOT_RUN")
    reports=[]
    for os_name in ("ubuntu-26.04","windows-2025"):
        matches=[a for a in artifacts if a["name"]==f"int020-{run}-{attempt}-{os_name}" and not a["expired"]]
        assert len(matches)==1,matches
        a=matches[0]
        raw=api(f'/actions/artifacts/{a["id"]}/zip',download=True)
        digest=hashlib.sha256(raw).hexdigest()
        assert a["digest"]=="sha256:"+digest
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                assert set(z.namelist())=={"plan.json","result.json","ruff-1.log","ty-1.log","pytest-1.log"}
                for e in z.infolist():
                    assert e.file_size<65536
                    (root/e.filename).write_bytes(z.read(e))
            plan=json.loads((root/"plan.json").read_bytes())
            r=json.loads((root/"result.json").read_bytes())
            job=plan["jobs"][0]
            assert plan["test_id"]=="MTR-INT-020" and plan["runner_commit"]==os.environ["GITHUB_SHA"]
            assert job["os"]==os_name and job["job_id"]=="MTR-INT-020-"+os_name
            assert job["checks"]==list(expected)
            assert validate(job,r["facts"],root)==r["validation"]
            assert r["validation"]["checks"]==expected and r["status"]=="ERROR"
            assert r["facts"]["checks"]["pytest"]["steps"][0]["reason"]=="timeout"
            assert r["facts"]["checks"]["pytest"]["steps"][0]["tree_cleanup"]=="confirmed"
            r["artifact"]=dict(id=a["id"],sha256=digest,verified=True)
            identity={k:r[k] for k in ("result_version","test_id","job_id","runner_commit","target_commit","plan_sha256","run_id","run_attempt","os","http_schema")}
            reconciled=reconcile(identity,job,[r],jobs)
            report=aggregate(plan,reconciled,run,attempt,finished=True)
            assert report["status"]=="ERROR"
            assert {k:v["status"] for k,v in report["jobs"][0]["check_results"].items()}==expected
            assert report["jobs"][0]["records"][0]["github_job"]["conclusion"]=="success"
            (out/f"{os_name}.json").write_bytes(canonical_bytes(report))
            reports.append(report)
            print("INT020 VERIFIED "+os_name+" "+json.dumps(expected,sort_keys=True),flush=True)
    (out/"calibration.json").write_bytes(canonical_bytes(dict(test_id="MTR-INT-020",status="PASSED",run_id=run,run_attempt=attempt,runner_commit=os.environ["GITHUB_SHA"],reports=[r["status"] for r in reports])))
    print("MTR-INT-020 CALIBRATION PASSED (both reports ERROR as expected)",flush=True)

if __name__=="__main__":
    main()
