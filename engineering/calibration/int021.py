"""Read-only recovery calibration using real INT-019 artifacts; no deletions."""
import hashlib
import json
import os
from pathlib import Path
from engineering.test_runner.workflow_cli import api, verified_result
from engineering.test_runner.recovery import read_plan, original_valid, recover_records
from engineering.test_runner.archive_report import verify_archive
from engineering.test_runner.report_manager import canonical_bytes

RUN=47804764136
ATTEMPT=1
SHA="64ddd472a04aad0deff12b7e1a744e27005aa65f"
REPORT_ID=16052138540

def main():
    original=api(f"/actions/runs/{RUN}")
    artifacts=api(f"/actions/runs/{RUN}/artifacts?per_page=100")
    metadata=api(f"/actions/runs/{RUN}/attempts/{ATTEMPT}/jobs?per_page=100")
    assert artifacts["total_count"]<=100 and metadata["total_count"]<=100
    artifacts=artifacts["artifacts"]
    jobs=metadata["jobs"]
    a=next(a for a in artifacts if a["id"]==REPORT_ID)
    name,data=verify_archive(api(f"/actions/artifacts/{REPORT_ID}/zip",download=True),
        "8154fa119e27c4a202e43fc56b7281fdb6ed91615b2f7d5d3daed4d93b7a398b",
        "663824f1d8fd14a540d93e7fdb13c380df4bb41b1e035b5fe701d39b24366ad4",RUN,ATTEMPT)
    report=json.loads(data)
    assert report["status"]=="PASSED" and report["runner_commit"]==SHA
    request=dict(version=1,run_id=RUN,run_attempt=ATTEMPT,runner_commit=SHA,
                 plan_sha256=report["plan_sha256"],cancellation=None)
    assert original_valid(original,request,443811713)
    pa=next(a for a in artifacts if a["name"]==f"mtr-plan-{RUN}-{ATTEMPT}")
    plan=read_plan(request,pa,api(f'/actions/artifacts/{pa["id"]}/zip',download=True))
    assert plan==report["plan"] and len(plan["jobs"])==4
    expected={j["job_id"]:dict.fromkeys(j["checks"],"PASSED") for j in plan["jobs"]}
    def statuses(r):
        return {j["job_id"]:{k:v["status"] for k,v in j["check_results"].items()} for j in r["jobs"]}
    assert statuses(report)==expected
    out=Path("int021-report")
    out.mkdir()
    (out/"original-int019.json").write_bytes(data)
    for row in report["jobs"]:
        print("INT019 VERIFIED "+row["job_id"]+" "+json.dumps(row["check_results"],sort_keys=True),flush=True)
        print("INT019 ENV "+row["job_id"]+" "+json.dumps(row["records"][0]["environment"],sort_keys=True),flush=True)
    full=recover_records(plan,request,original,jobs,artifacts,verified_result)
    assert full["status"]=="PASSED" and statuses(full)==expected
    lost=plan["jobs"][-1]["job_id"]
    lost_name=f"mtr-{RUN}-{ATTEMPT}-{lost}"
    assert sum(a["name"]==lost_name for a in artifacts)==1
    # Deliberately omit one entry from a local copy. No artifact mutation.
    subset=[a for a in artifacts if a["name"]!=lost_name]
    recovered=recover_records(plan,request,original,jobs,subset,verified_result)
    expected_lost={**expected,lost:dict.fromkeys(plan["jobs"][-1]["checks"],"ERROR")}
    assert recovered["status"]=="ERROR" and statuses(recovered)==expected_lost
    assert all(row["status"]==("ERROR" if row["job_id"]==lost else "PASSED") for row in recovered["jobs"])
    # Simulate unavailable artifact download via verified reader boundary.
    def unavailable(a,j):
        if j["job_id"]==lost:
            raise OSError("INT-021 controlled unavailable artifact")
        return verified_result(a,j)
    unavailable_report=recover_records(plan,request,original,jobs,artifacts,unavailable)
    assert unavailable_report["status"]=="ERROR" and statuses(unavailable_report)==expected_lost
    for label,r in (("full",full),("missing",recovered),("unavailable",unavailable_report)):
        (out/f"{label}.json").write_bytes(canonical_bytes(r))
        print("INT021 "+label+" "+r["status"]+" "+json.dumps(statuses(r),sort_keys=True),flush=True)
    (out/"calibration.json").write_bytes(canonical_bytes(dict(test_id="MTR-INT-021",status="PASSED",original_run=RUN,original_attempt=ATTEMPT,calibration_run=int(os.environ["GITHUB_RUN_ID"]),runner_commit=os.environ["GITHUB_SHA"],lost_job=lost)))
    print("MTR-INT-021 CALIBRATION PASSED",flush=True)

if __name__=="__main__":
    main()
