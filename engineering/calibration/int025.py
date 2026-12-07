"""Read-only live passport calibration. Mutations are local ZIP copies only."""
import hashlib
import io
import json
import os
import zipfile
from pathlib import Path
from unittest.mock import patch
from engineering.test_runner import workflow_cli as cli
from engineering.test_runner.recovery import read_plan,original_valid,recover_records,passport_contract
from engineering.test_runner.recovery_cli import git
from engineering.test_runner.artifact_passport import plan_passport
from engineering.test_runner.report_registry import build_entry,verify_archived
from engineering.test_runner.report_manager import canonical_bytes

RUN=47864884021
SHA="55ea2783c1253c4c2b8756202d32dd1a4370b19e"
REPORT=16080695903
DIGEST="1437aa8489a353e052a91bf4865a2021e4e4ed16b24ab9432898ee879c213008"

def download(a):
    return cli.api(f'/actions/artifacts/{a["id"]}/zip',download=True)

def main():
    original=cli.api(f"/actions/runs/{RUN}/attempts/1")
    listing=cli.api(f"/actions/runs/{RUN}/artifacts?per_page=100")
    metadata=cli.api(f"/actions/runs/{RUN}/attempts/1/jobs?per_page=100")
    assert listing["total_count"]==6 and metadata["total_count"]<=100
    artifacts=listing["artifacts"]
    jobs=metadata["jobs"]
    a=next(a for a in artifacts if a["id"]==REPORT)
    entry,data=build_entry(a,download(a),DIGEST,RUN,1)
    report=verify_archived(entry,data)
    assert report["status"]=="PASSED" and report["runner_commit"]==SHA
    assert report["violations"]==[] and report["issues"]==[]
    request=dict(run_id=RUN,run_attempt=1,runner_commit=SHA,plan_sha256=report["plan_sha256"],cancellation=None)
    assert original_valid(original,request,443811713)
    assert passport_contract(SHA,git)
    pa=next(a for a in artifacts if a["name"]==f"mtr-plan-{RUN}-1")
    raw=download(pa)
    plan=read_plan(request,pa,raw)
    assert plan==report["plan"]
    assert plan_passport(pa,raw,plan,RUN,1)==report["plan_artifact"]
    out=Path("int025-report")
    out.mkdir()
    (out/"original-int024.json").write_bytes(data)
    (out/"passport-int024.json").write_bytes(canonical_bytes(entry))
    expected={j["job_id"]:dict.fromkeys(j["checks"],"PASSED") for j in plan["jobs"]}
    def statuses(r):
        return {j["job_id"]:{k:v["status"] for k,v in j["check_results"].items()} for j in r["jobs"]}
    assert statuses(report)==expected and len(expected)==4
    cached={}
    for job,row in zip(plan["jobs"],report["jobs"]):
        assert row["job_id"]==job["job_id"]
        a=next(a for a in artifacts if a["name"]==f'mtr-{RUN}-1-{job["job_id"]}')
        raw=download(a)
        cached[a["id"]]=raw
        with patch.object(cli,"api",return_value=raw):
            r=cli.verified_result(a,job,require_passport=True)
        assert r["status"]=="PASSED"
        saved=row["records"][0]
        assert saved["artifact_passport"]==r["artifact_passport"]
        assert saved["artifact_members"]==r["artifact_members"]
        assert r["validation"]["pytest"]["passed"]==605
        assert r["validation"]["pytest"]["tests"]==605
        members=r["artifact_members"]
        assert all(m["verified"] for m in members)
        assert set(m["artifact_type"] for m in members)=={"ENVIRONMENT","EXECUTION","LOG","JUNIT","BUILD"}
        wheel=[m for m in members if m["artifact_type"]=="BUILD"]
        assert len(wheel)==1
        print("INT025 WHEEL "+job["job_id"]+" "+json.dumps(wheel[0],sort_keys=True),flush=True)
    def verify(a,j):
        with patch.object(cli,"api",return_value=cached[a["id"]]):
            return cli.verified_result(a,j,require_passport=True)
    full=recover_records(plan,request,original,jobs,artifacts,verify)
    assert full["status"]=="PASSED" and statuses(full)==expected
    lost=plan["jobs"][-1]["job_id"]
    target=next(a for a in artifacts if a["name"]==f"mtr-{RUN}-1-{lost}")
    def check_negative(label,listing,reader):
        r=recover_records(plan,request,original,jobs,listing,reader)
        assert r["status"]=="ERROR",label
        assert all(j["status"]==("ERROR" if j["job_id"]==lost else "PASSED") for j in r["jobs"]),label
        (out/f"{label}.json").write_bytes(canonical_bytes(r))
        print("INT025 NEGATIVE "+label+" ERROR; unaffected jobs PASSED",flush=True)
        return r
    check_negative("missing",[a for a in artifacts if a["id"]!=target["id"]],verify)
    check_negative("expired",[{**a,"expired":True} if a["id"]==target["id"] else a for a in artifacts],verify)
    def corrupted(a,j):
        if j["job_id"]!=lost: return verify(a,j)
        with patch.object(cli,"api",return_value=cached[a["id"]]+b"corrupt"):
            return cli.verified_result(a,j,require_passport=True)
    check_negative("corrupt-zip",artifacts,corrupted)
    # Repack a local copy with a valid synthetic outer digest to exercise
    # inner verification independently of transport hash rejection.
    for mode in ("missing-wheel","missing-manifest","changed-wheel","missing-setup-log"):
        def modified(a,j):
            if j["job_id"]!=lost: return verify(a,j)
            buf=io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(cached[a["id"]])) as src,zipfile.ZipFile(buf,"w") as dst:
                for name in src.namelist():
                    if (mode=="missing-wheel" and name.endswith(".whl")) or (mode=="missing-manifest" and name=="manifest.json") or (mode=="missing-setup-log" and name=="setup-sync.log"):
                        continue
                    data=src.read(name)
                    if mode=="changed-wheel" and name.endswith(".whl"): data+=b"corrupt"
                    dst.writestr(name,data)
            raw=buf.getvalue()
            fake={**a,"digest":"sha256:"+hashlib.sha256(raw).hexdigest(),"size_in_bytes":len(raw)}
            with patch.object(cli,"api",return_value=raw):
                return cli.verified_result(fake,j,require_passport=True)
        r=check_negative(mode,artifacts,modified)
        assert r["jobs"][-1]["records"][0].get("verification_issues"),mode
    # Expired retention is not a request to download expired raw evidence.
    assert verify_archived(entry,data)["status"]=="PASSED"
    try:
        verify_archived(entry,data+b"corrupt")
    except ValueError:
        pass
    else:
        raise AssertionError("altered report accepted")
    (out/"full.json").write_bytes(canonical_bytes(full))
    (out/"calibration.json").write_bytes(canonical_bytes(dict(test_id="MTR-INT-025",status="PASSED",original_run=RUN,calibration_run=int(os.environ["GITHUB_RUN_ID"]),runner_commit=os.environ["GITHUB_SHA"])))
    print("MTR-INT-025 CALIBRATION PASSED",flush=True)

if __name__=="__main__":
    main()
