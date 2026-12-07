"""Read-only, explicitly scoped recovery of the FINAL-02 calibration."""
import hashlib
import io
import json
import os
import zipfile
from pathlib import Path
from engineering.test_runner.workflow_cli import api, verified_result
from engineering.test_runner.report_manager import aggregate, plan_digest, save_report
from engineering.test_runner.job_reconciliation import reconcile

ORIGINAL=47785792156
ATTEMPT=1
ORIGINAL_SHA="0eb95876a427a621c6c232fc8415d7403df15993"
CONTROL_SHA="50699613826e31925c9c6b304ea892ba03b651ec"
CONTROL_RUN=47786518364
PLAN_ID=16044623006
WORKER_ID=16044737429

def require(condition, reason):
    if not condition:
        raise ValueError(reason)

def cancellation_proven(original, control, instruction):
    return (original.get("id")==ORIGINAL and original.get("run_attempt")==ATTEMPT
            and original.get("head_sha")==ORIGINAL_SHA and original.get("status")=="completed"
            and original.get("conclusion")=="cancelled"
            and control.get("id")==CONTROL_RUN and control.get("head_sha")==CONTROL_SHA
            and control.get("status")=="completed" and control.get("conclusion")=="success"
            and original.get("workflow_id")==control.get("workflow_id")==443906719
            and original.get("head_branch")==control.get("head_branch")=="engineering/test-runner"
            and instruction.get("mode")=="supersede" and instruction.get("original_run_id")==ORIGINAL
            and instruction.get("original_attempt")==ATTEMPT and instruction.get("original_sha")==ORIGINAL_SHA)

def read_plan(artifact, raw):
    require(artifact.get("id")==PLAN_ID and not artifact.get("expired"),"wrong plan artifact")
    require(len(raw)<=1024*1024 and artifact.get("digest")=="sha256:"+hashlib.sha256(raw).hexdigest(),"plan archive digest")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        require(z.namelist()==["calibration-plan.json"],"unexpected plan archive members")
        require(z.infolist()[0].file_size<=65536,"plan size")
        envelope=json.loads(z.read("calibration-plan.json"))
    plan=envelope["plan"]
    require(envelope["run_id"]==ORIGINAL and envelope["run_attempt"]==ATTEMPT,"plan run identity")
    require(envelope["plan_sha256"]==plan_digest(plan),"plan digest")
    require(plan["runner_commit"]==ORIGINAL_SHA and plan["test_id"]=="MTR-FINAL-02","plan identity")
    require([j["job_id"] for j in plan["jobs"]]==["MTR-FINAL-02-J01","MTR-FINAL-02-J02"],"plan jobs")
    return plan

def recovered_record(identity, job, records, jobs, proven):
    result=reconcile(identity,job,records,jobs)[0]
    # Only the explicitly identified held calibration job is eligible.
    if (proven and job["job_id"]=="MTR-FINAL-02-J02" and not records
        and result.get("github_job",{}).get("conclusion")=="cancelled"
        and result.get("github_job",{}).get("status")=="completed"):
        result.update(status="CANCELLED",reason="controlled supersession; original and control run identities verified")
    return result

def main():
    original=api(f"/actions/runs/{ORIGINAL}")
    control=api(f"/actions/runs/{CONTROL_RUN}")
    instruction=json.loads(Path("engineering/calibration/final_02_control.json").read_text())
    require(cancellation_proven(original,control,instruction),"cancellation not confirmed")
    listing=api(f"/actions/runs/{ORIGINAL}/artifacts?per_page=100")
    metadata=api(f"/actions/runs/{ORIGINAL}/attempts/{ATTEMPT}/jobs?per_page=100")
    require(listing["total_count"]<=100 and metadata["total_count"]<=100,"incomplete metadata")
    artifacts=listing["artifacts"]
    require(not any(a["name"]==f"mtr-report-{ORIGINAL}-{ATTEMPT}" for a in artifacts),"original report already exists")
    pa=[a for a in artifacts if a["name"]==f"mtr-plan-{ORIGINAL}-{ATTEMPT}"]
    require(len(pa)==1,"missing or duplicate plan")
    plan=read_plan(pa[0],api(f"/actions/artifacts/{PLAN_ID}/zip",download=True))
    results=[]
    for job in plan["jobs"]:
        identity=dict(result_version=1,test_id=plan["test_id"],job_id=job["job_id"],runner_commit=plan["runner_commit"],target_commit=plan["target_commit"],plan_sha256=plan_digest(plan),run_id=ORIGINAL,run_attempt=ATTEMPT,os=job["os"],http_schema=job["http_schema"])
        matching=[a for a in artifacts if a["name"]==f'mtr-{ORIGINAL}-{ATTEMPT}-{job["job_id"]}' and not a["expired"]]
        records=[]
        for a in matching:
            try:
                require(a["id"]==WORKER_ID,"unexpected worker artifact")
                records.append(verified_result(a,job))
            except Exception as exc:
                records.append({**identity,"status":"ERROR","reason":str(exc)})
        results.append(recovered_record(identity,job,records,metadata["jobs"],True))
    report=aggregate(plan,results,ORIGINAL,ATTEMPT,finished=True)
    report["recovery"]={"recovery_run_id":int(os.environ["GITHUB_RUN_ID"]),"recovery_run_attempt":int(os.environ["GITHUB_RUN_ATTEMPT"]),"recovery_runner_commit":os.environ["GITHUB_SHA"],"control_run_id":CONTROL_RUN,"control_commit":CONTROL_SHA,"plan_artifact_id":PLAN_ID,"plan_archive_digest":pa[0]["digest"],"method":"controlled calibration supersession"}
    path,digest=save_report(report,Path("recovered-report"))
    for row in report["jobs"]:
        print("RECOVERED JOB",row["job_id"],row["status"],flush=True)
    print("MTR RECOVERED REPORT",report["status"],path.name,digest,flush=True)
    require(report["status"]=="CANCELLED" and [r["status"] for r in report["jobs"]]==["PASSED","CANCELLED"],"calibration criteria not met")
    print("FINAL-02.1 CALIBRATION PASSED",flush=True)

if __name__=="__main__":
    main()
