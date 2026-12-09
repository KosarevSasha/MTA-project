"""Trusted workflow entry points. Run from the runner checkout."""
import hashlib
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import time
import urllib.request
import urllib.error
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from engineering.test_runner.request_manager import register_request, RequestRejected, RegistrationError
from engineering.test_runner.test_planner import build_plan
from engineering.test_runner.environment_manager import prepare
from engineering.test_runner.test_executor import Deadline, execute, execution_budget
from engineering.test_runner.result_collector import collect
from engineering.test_runner.result_validator import validate
from engineering.test_runner.report_manager import aggregate, save_report, plan_digest, canonical_bytes
from engineering.test_runner.job_reconciliation import reconcile

# Initial calibration allowlist: exact reviewed pilot target only. Expand by a reviewed
# runner commit, never by arbitrary request parameters.
TRUSTED_TARGETS = ("78e1cff49ebe36be0cf3fb45ef08d11cd5236fe9",
                   "86ad29a15727ea1645f2f82bde49749d930c7a4b",
                   "3ce98e6958581e548748ac10b30c61ae253cc418",
                   "178b76259c5f993678f06389aadf448a89ec41f4",
                   "5d5d96473c4971a432a4e3f6073fe5567d251ee7",
                   "21806d64479764d064bd1df49f5167d28282e8bc",
                   "c80b281c0a791ed8942aafcd9ee14e551fd4652d",
                   "fe8331bc2a451b91fddcc3c1ac3558ac01087ab8",
                   "0b3a02f58879523b192768304362d66ac25e7f27",
                   "40078e237bd1b54c07ef35da78a3da2cb6c06500",
                   "8a776ed0d0e48d5c99a1fc703f67d0a5fc26c3a7",
                   "32a6b244a396b8e5a57a3c67bcab1a60d02562d7",
                   "d349f6a711e77b65b3e705280a76399810f4ed09",
                   "fc826d57a20c698a200d99df58c0a78828ec72d5",
                   "f647cfaf6a8efd7546b98b1da6d06703262584b8",
                   "4664f8512d853e970362dfa155462648889009b2")


def utc():
    return datetime.now(timezone.utc).isoformat()


def run_identity():
    return int(os.environ["GITHUB_RUN_ID"]), int(os.environ["GITHUB_RUN_ATTEMPT"])


def load_plan():
    return json.loads(os.environ["MTR_PLAN"])


def write_json(path, obj):
    with path.open("xb") as f:
        f.write(canonical_bytes(obj))


def _planning():
    from engineering.test_runner.history_guard import audit
    audit(Path.cwd(), os.environ["GITHUB_SHA"])
    req = register_request(Path.cwd(), os.environ["MTR_BEFORE"],
                           os.environ["GITHUB_SHA"], TRUSTED_TARGETS)
    if req["target_commit"] not in TRUSTED_TARGETS:
        raise RequestRejected("target not explicitly approved for initial calibration")
    plan = build_plan(req, os.environ["GITHUB_SHA"])
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        for key, value in (("plan",plan), ("matrix",{"include":plan["jobs"]}),
                           ("parallel",plan["max_parallel_jobs"])):
            f.write(key+"="+json.dumps(value,separators=(",",":"),ensure_ascii=True)+"\n")
    from engineering.test_runner.recovery import plan_envelope
    run,attempt=run_identity()
    write_json(Path("mtr-plan.json"),plan_envelope(plan,run,attempt))
    print("MTR plan",plan["test_id"],plan_digest(plan),flush=True)


def planning():
    try:
        _planning()
    except (RequestRejected, RegistrationError) as exc:
        # The request may not even contain a valid ID. Identify the rejection by
        # the authoritative push SHA and run attempt, never by untrusted JSON.
        run, attempt = run_identity()
        status = "REJECTED" if isinstance(exc, RequestRejected) else "ERROR"
        report = {"report_version":1, "test_id":None, "runner_commit":os.environ["GITHUB_SHA"],
                  "before_commit":os.environ["MTR_BEFORE"], "run_id":run, "run_attempt":attempt,
                  "finished":True, "status":status, "phase":"VALIDATING",
                  "created_at":utc(), "reason":str(exc), "jobs":[]}
        directory=Path.cwd()/"mtr-preflight"
        directory.mkdir(exist_ok=False)
        path=directory/f"preflight-{run}-{attempt}.json"
        write_json(path,report)
        print("MTR PREFLIGHT",status,hashlib.sha256(path.read_bytes()).hexdigest(),flush=True)
        raise


def job_identity(plan, job):
    run, attempt = run_identity()
    return dict(result_version=1,test_id=plan["test_id"],job_id=job["job_id"],
                runner_commit=plan["runner_commit"],target_commit=plan["target_commit"],
                plan_sha256=plan_digest(plan),run_id=run,run_attempt=attempt,
                os=job["os"],http_schema=job["http_schema"])


def worker():
    plan=load_plan()
    job=json.loads(os.environ["MTR_JOB"])
    if job not in plan["jobs"]:
        raise ValueError("job outside plan")
    runner=Path.cwd().resolve()
    target=runner.parent/"target"
    results=runner.parent/"results"
    evidence=runner.parent/"evidence"
    evidence.mkdir()
    r=job_identity(plan,job)
    r["execution_started"]=False
    r["started_at"]=utc()
    started=time.monotonic()
    try:
        deadline=Deadline(execution_budget(job["timeout_minutes"]))
        uv=shutil.which("uv")
        if not uv:
            raise RuntimeError("uv missing")
        env, actual, stages=prepare(job,plan["target_commit"],plan["runner_commit"],
                                    runner,target,results,uv,deadline)
        r["environment"]=actual
        r["setup"]=stages
        r["execution_started"]=True
        raw=execute(job,Path(uv).resolve(),target,results,env,deadline)
        facts=collect(job,raw,results)
        r["facts"]=facts
        r["validation"]=validate(job,facts,results)
        r["status"]=r["validation"]["status"]
        if r["status"]=="ERROR":
            r["reason"]="validation or execution incomplete"
            if any(s.get("reason") in ("timeout","deadline exhausted") for c in raw.values() for s in c.get("steps",[])) or deadline.remaining()<=0:
                r["reason"]="TIMEOUT: internal execution deadline"
    except Exception as exc:
        r.update(status="ERROR",reason=f"{type(exc).__name__}: {exc}")
    if r["status"]=="ERROR" and results.is_dir() and (results/"setup.json").is_file():
        stages=json.loads((results/"setup.json").read_text(encoding="utf-8"))
        r["setup"]=stages
        if any(s.get("reason") in ("timeout","deadline exhausted") for s in stages):
            r["reason"]="TIMEOUT: internal setup deadline"
    r["finished_at"]=utc()
    r["duration_seconds"]=round(time.monotonic()-started,6)
    if results.is_dir():
        for p in results.iterdir():
            if p.is_file() and not p.is_symlink() and (p.suffix==".log" or p.name in ("setup.json","environment.json") or (p.name.startswith("pytest") and p.suffix==".xml")):
                shutil.copyfile(p,evidence/p.name)
    if results.is_dir():
        wheels=results/"wheel"
        if wheels.is_dir() and not wheels.is_symlink():
            for p in wheels.glob("*.whl"):
                if p.is_file() and not p.is_symlink():
                    shutil.copyfile(p,evidence/p.name)
    write_json(evidence/"result.json",r)
    from engineering.test_runner.artifact_passport import inventory
    write_json(evidence/"manifest.json",{"version":1,"files":inventory(evidence)})
    print("MTR job",job["job_id"],r["status"],flush=True)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def api(path, *, download=False):
    url=os.environ["GITHUB_API_URL"]+"/repos/"+os.environ["GITHUB_REPOSITORY"]+path
    req=urllib.request.Request(url,headers={"Authorization":"Bearer "+os.environ["MTR_READ_TOKEN"],
            "Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"})
    opener=urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(req,timeout=60) as response:
            if download:
                return response.read(64*1024*1024+1)
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if not download or exc.code not in (301,302,303,307,308):
            raise
        location=exc.headers["Location"]
        if not location or not location.startswith("https://"):
            raise ValueError("invalid artifact redirect")
        # No authorization header on signed storage URL.
        with urllib.request.urlopen(location,timeout=60) as response:
            return response.read(64*1024*1024+1)


def verified_result(artifact, job, *, require_passport=False):
    raw=api(f'/actions/artifacts/{artifact["id"]}/zip',download=True)
    digest=hashlib.sha256(raw).hexdigest()
    if len(raw)>64*1024*1024 or artifact.get("digest")!="sha256:"+digest:
        raise ValueError("artifact archive digest mismatch or size limit")
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            seen=set()
            total=0
            for entry in z.infolist():
                name=entry.filename
                total+=entry.file_size
                if (not name or "/" in name or "\\" in name or name in (".","..") or name in seen
                    or entry.is_dir() or stat.S_ISLNK(entry.external_attr>>16) or total>64*1024*1024):
                    raise ValueError("unsafe artifact member")
                seen.add(name)
                with (root/name).open("xb") as f:
                    f.write(z.read(entry))
        r=json.loads((root/"result.json").read_text(encoding="utf-8"))
        original_status=r.get("status")
        if r.get("status") in ("PASSED","FAILED") or "validation" in r:
            facts=r["facts"]
            check=validate(job,facts,root)
            original=r.get("validation")
            if check!=original or check["status"]!=r["status"]:
                # Preserve raw claims separately; only independently verified
                # outcomes may populate the terminal summary.
                if not isinstance(original,dict) or not job.get("checks"):
                    raise ValueError("independent validation disagrees")
                r["worker_validation"]=original
                r["worker_status"]=r["status"]
                r["validation"]=check
                r["status"]="ERROR"
                r["reason"]="independent validation disagrees"
                r["verification_issues"]=["independent validation disagrees"]
            from engineering.test_runner.environment_passport import read_passport
            try:
                read_passport(root,r,job)
            except (ValueError,OSError,KeyError,IndexError) as exc:
                r["status"]="ERROR"
                r.setdefault("reason","environment passport verification failed")
                r.setdefault("verification_issues",[]).append(f"environment passport: {exc}")
                # A missing passport prevents job acceptance but does not erase
                # verified individual command outcomes.
        r["artifact"]={"id":artifact["id"],"sha256":digest,"verified":True}
        if require_passport or (root/"manifest.json").is_file():
            from engineering.test_runner.artifact_passport import passport,verify_inventory
            try:
                p=passport(artifact,raw,r,"EXECUTION")
                r["artifact_passport"]=p
                manifest=json.loads((root/"manifest.json").read_text(encoding="utf-8"))
                members,issues=verify_inventory(root,manifest,artifact["id"],job,{**r,"status":original_status})
                r["artifact_members"]=members
            except (ValueError,OSError,KeyError,TypeError) as exc:
                issues=["artifact passport: "+str(exc)]
            if issues:
                r["status"]="ERROR"
                r.setdefault("reason","artifact passport verification failed")
                r.setdefault("verification_issues",[]).extend(issues)
        return r


def reporting():
    plan=load_plan()
    run,attempt=run_identity()
    try:
        artifacts=api(f"/actions/runs/{run}/artifacts?per_page=100")
        metadata=api(f"/actions/runs/{run}/attempts/{attempt}/jobs?per_page=100")
        if artifacts["total_count"]>100 or metadata["total_count"]>100:
            raise ValueError("unexpected artifact or job count")
        github_jobs=metadata["jobs"]
        collection_error=None
    except Exception as exc:
        artifacts={"artifacts":[]}
        github_jobs=[]
        collection_error=f"GitHub metadata unavailable: {type(exc).__name__}: {exc}"
    results=[]
    for job in plan["jobs"]:
        name=f'mtr-{run}-{attempt}-{job["job_id"]}'
        matching=[a for a in artifacts["artifacts"] if a["name"]==name and not a["expired"]]
        records=[]
        for a in matching:
            try:
                records.append(verified_result(a,job,require_passport=True))
            except Exception as exc:
                r=job_identity(plan,job)
                r.update(status="ERROR",reason=f"artifact verification: {type(exc).__name__}: {exc}")
                records.append(r)
        results.extend(reconcile(job_identity(plan,job),job,records,github_jobs))
    report=aggregate(plan,results,run,attempt,finished=True)
    if collection_error:
        report["issues"].append(collection_error)
    try:
        from engineering.test_runner.artifact_passport import plan_passport
        candidates=[a for a in artifacts["artifacts"] if a["name"]==f"mtr-plan-{run}-{attempt}"]
        if len(candidates)!=1: raise ValueError("missing or duplicate plan artifact")
        a=candidates[0]
        raw=api(f'/actions/artifacts/{a["id"]}/zip',download=True)
        report["plan_artifact"]=plan_passport(a,raw,plan,run,attempt)
    except (ValueError,OSError,KeyError,TypeError) as exc:
        report["status"]="ERROR"
        report["issues"].append("plan artifact: "+str(exc))
    if os.environ.get("MTR_MATRIX_OUTCOME")!="success" and report["status"]=="PASSED":
        report["status"]="ERROR"
        report["issues"].append("matrix infrastructure did not succeed")
    path,digest=save_report(report,Path.cwd().parent/"report")
    print("MTR REPORT",report["status"],path.name,digest,flush=True)
    return 0 if report["status"]=="PASSED" else 1


if __name__=="__main__":
    action=sys.argv[1]
    if action=="plan":
        planning()
    elif action=="worker":
        worker()
    elif action=="report":
        sys.exit(reporting())
    else:
        raise SystemExit("unknown action")
