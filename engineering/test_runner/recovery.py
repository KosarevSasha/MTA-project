"""Read-only recovery of a terminal MTR attempt. No test execution or Git writes."""
import hashlib
import io
import json
import re
import stat
import zipfile
from pathlib import Path
from engineering.test_runner.request_manager import unique_pairs, reject_constant
from engineering.test_runner.report_manager import aggregate, plan_digest, positive_int, sha256
from engineering.test_runner.job_reconciliation import reconcile

def require(ok, message):
    if not ok:
        raise ValueError(message)

def strict_json(data):
    return json.loads(data,object_pairs_hook=unique_pairs,parse_constant=reject_constant)

def plan_envelope(plan,run,attempt):
    return {"plan":plan,"run_id":run,"run_attempt":attempt,"plan_sha256":plan_digest(plan)}

def parse_recovery(raw):
    require(len(raw)<=16384,"recovery request too large")
    r=strict_json(raw)
    require(type(r) is dict and set(r)=={"version","run_id","run_attempt","runner_commit","plan_sha256","cancellation"},"invalid recovery fields")
    require(type(r["version"]) is int and r["version"]==1 and positive_int(r["run_id"]) and positive_int(r["run_attempt"]),"invalid recovery identity")
    require(isinstance(r["runner_commit"],str) and re.fullmatch(r"[0-9a-f]{40}",r["runner_commit"]),"invalid runner SHA")
    require(sha256(r["plan_sha256"]),"invalid plan digest")
    c=r["cancellation"]
    if c is not None:
        require(type(c) is dict and set(c)=={"reason","job_ids"} and isinstance(c["reason"],str) and 1<=len(c["reason"].strip())<=1000,"invalid cancellation attestation")
        require(type(c["job_ids"]) is list and 1<=len(c["job_ids"])<=4 and all(isinstance(j,str) and re.fullmatch(r"[A-Z0-9._-]{1,90}",j) for j in c["job_ids"]) and len(set(c["job_ids"]))==len(c["job_ids"]),"invalid cancellation jobs")
    return r

def read_plan(request,artifact,raw):
    require(not artifact.get("expired") and positive_int(artifact.get("id")),"invalid plan artifact")
    require(len(raw)<=1024*1024 and artifact.get("digest")=="sha256:"+hashlib.sha256(raw).hexdigest(),"plan archive digest mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries=z.infolist()
        require(len(entries)==1,"expected one plan member")
        e=entries[0]
        require(e.filename=="mtr-plan.json" and not e.is_dir() and not stat.S_ISLNK(e.external_attr>>16) and e.file_size<=65536,"invalid plan member")
        envelope=strict_json(z.read(e))
    plan=envelope["plan"]
    require(envelope==plan_envelope(plan,request["run_id"],request["run_attempt"]),"plan envelope mismatch")
    require(plan_digest(plan)==request["plan_sha256"] and plan["runner_commit"]==request["runner_commit"] and plan["plan_version"]==1,"plan identity mismatch")
    ids=[j["job_id"] for j in plan["jobs"]]
    require(1<=len(ids)<=4 and len(set(ids))==len(ids),"invalid plan jobs")
    if request["cancellation"]:
        require(set(request["cancellation"]["job_ids"])<=set(ids),"unknown cancellation job")
    return plan

def original_valid(run,r,workflow_id):
    return (run.get("id")==r["run_id"] and run.get("run_attempt")==r["run_attempt"]
            and run.get("head_sha")==r["runner_commit"] and run.get("head_branch")=="engineering/test-runner"
            and run.get("workflow_id")==workflow_id and run.get("event")=="push"
            and run.get("status")=="completed" and run.get("conclusion") in ("cancelled","failure","timed_out","success"))

def recover_records(plan,r,original,jobs,artifacts,verify):
    results=[]
    for job in plan["jobs"]:
        identity=dict(result_version=1,test_id=plan["test_id"],job_id=job["job_id"],runner_commit=plan["runner_commit"],target_commit=plan["target_commit"],plan_sha256=plan_digest(plan),run_id=r["run_id"],run_attempt=r["run_attempt"],os=job["os"],http_schema=job["http_schema"])
        matching=[a for a in artifacts if a["name"]==f'mtr-{r["run_id"]}-{r["run_attempt"]}-{job["job_id"]}']
        records=[]
        for a in matching:
            try:
                require(not a.get("expired"),"expired evidence")
                records.append(verify(a,job))
            except Exception as exc:
                records.append({**identity,"status":"ERROR","reason":f"artifact verification: {exc}"})
        result=reconcile(identity,job,records,jobs)[0]
        c=r["cancellation"]
        meta=result.get("github_job") or {}
        # Attestation is an engineering declaration, not a GitHub cause field.
        if (c and original["conclusion"]=="cancelled" and job["job_id"] in c["job_ids"]
            and not records and meta.get("status")=="completed" and meta.get("conclusion")=="cancelled"):
            result.update(status="CANCELLED",reason="authorized engineering cancellation attestation: "+c["reason"])
        results.append(result)
    report=aggregate(plan,results,r["run_id"],r["run_attempt"],finished=True)
    if report["status"]=="PASSED" and original["conclusion"]!="success":
        report["status"]="ERROR"
        report["issues"].append("original workflow did not succeed")
    return report

# All descendants of the first passport implementation use the strict
# contract. Require a known commit; do not infer legacy from a failed lookup.
PASSPORT_BASELINE="469cf2162cfeb6b3d95cf3b0fb67a341bf6f49b4"

def passport_contract(original_sha,git):
    require(isinstance(original_sha,str) and re.fullmatch(r"[0-9a-f]{40}",original_sha),"invalid original runner SHA")
    require(git("cat-file","-t",original_sha)=="commit","original runner commit missing")
    ancestor=git("merge-base",PASSPORT_BASELINE,original_sha)
    return ancestor==PASSPORT_BASELINE
