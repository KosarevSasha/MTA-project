"""Separate authorized recovery workflow; only a new committed recovery request triggers it."""
import os
import subprocess
from pathlib import Path
from engineering.test_runner.recovery import require,parse_recovery,read_plan,original_valid,recover_records
from engineering.test_runner.workflow_cli import api,verified_result
from engineering.test_runner.report_manager import save_report

def git(*args):
    return subprocess.check_output(["git",*args],text=True).strip()

def main():
    before,head=os.environ["MTR_BEFORE"],os.environ["GITHUB_SHA"]
    from engineering.test_runner.history_guard import audit
    audit(Path.cwd(), head)
    require(git("rev-parse","HEAD")==head and git("rev-list","--parents","-n","1",head).split()==[head,before],"not a single direct commit")
    changes=git("diff","--name-status","--no-renames",before,head).splitlines()
    require(len(changes)==1 and changes[0].startswith("A\tengineering/recovery_requests/"),"only one new recovery request allowed")
    path=changes[0].split("\t",1)[1]
    require(not git("log","--format=%H",before,"--",path),"recovery request previously registered")
    require(git("ls-tree",head,path).startswith("100644 blob "),"not a regular request")
    r=parse_recovery(Path(path).read_bytes())
    run,attempt=r["run_id"],r["run_attempt"]
    require(path==f"engineering/recovery_requests/{run}-{attempt}.json","request filename mismatch")
    workflow=api("/actions/workflows/mta-test-runner.yml")
    original=api(f"/actions/runs/{run}/attempts/{attempt}")
    require(original_valid(original,r,workflow["id"]),"wrong or nonterminal original attempt")
    listing=api(f"/actions/runs/{run}/artifacts?per_page=100")
    metadata=api(f"/actions/runs/{run}/attempts/{attempt}/jobs?per_page=100")
    require(listing["total_count"]<=100 and metadata["total_count"]<=100,"incomplete metadata")
    artifacts=listing["artifacts"]
    require(not any(a["name"] in (f"mtr-report-{run}-{attempt}",f"mtr-preflight-{run}-{attempt}") for a in artifacts),"original report already exists")
    require(not any(Path("engineering/reports").glob(f"*-run-{run}-attempt-{attempt}.json")),"archived report already exists")
    pa=[a for a in artifacts if a["name"]==f"mtr-plan-{run}-{attempt}"]
    require(len(pa)==1,"missing or duplicate original plan")
    raw=api(f'/actions/artifacts/{pa[0]["id"]}/zip',download=True)
    plan=read_plan(r,pa[0],raw)
    # Determine the contract from immutable original runner source, not
    # from a worker's optional manifest or a caller-provided switch.
    from engineering.test_runner.artifact_passport import plan_passport
    from engineering.test_runner.recovery import passport_contract
    strict=passport_contract(r["runner_commit"],git)
    def verify(a,j):
        return verified_result(a,j,require_passport=strict)
    report=recover_records(plan,r,original,metadata["jobs"],artifacts,verify)
    report["artifact_passport_contract"]="required" if strict else "legacy"
    try:
        report["plan_artifact"]=plan_passport(pa[0],raw,plan,run,attempt)
    except (ValueError,OSError,KeyError,TypeError) as exc:
        report["issues"].append("plan artifact passport: "+str(exc))
        if strict:
            report["status"]="ERROR"
    report["recovery"]={"recovery_run_id":int(os.environ["GITHUB_RUN_ID"]),"recovery_run_attempt":int(os.environ["GITHUB_RUN_ATTEMPT"]),"recovery_runner_commit":head,"plan_artifact_id":pa[0]["id"],"plan_archive_digest":pa[0]["digest"],"cancellation_attestation":r["cancellation"]}
    path,digest=save_report(report,Path("recovered-report"))
    for row in report["jobs"]:
        print("RECOVERED JOB",row["job_id"],row["status"],flush=True)
    print("MTR RECOVERED REPORT",report["status"],path.name,digest,flush=True)
    return 0 if report["status"] in ("PASSED","CANCELLED") else 1

if __name__=="__main__":
    raise SystemExit(main())
