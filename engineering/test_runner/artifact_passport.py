"""FINAL-05.6: independently verified artifact inventory."""
import hashlib
import re
from datetime import datetime
from pathlib import Path
from engineering.test_runner.result_collector import fingerprint
from engineering.test_runner.profile_catalog import xml_names

def category(name):
    if name=="mtr-plan.json": return "PLAN"
    if name=="environment.json": return "ENVIRONMENT"
    if name in ("result.json","setup.json","manifest.json"): return "EXECUTION"
    if name.endswith(".log"): return "LOG"
    if re.fullmatch(r"pytest(?:-\d+)?\.xml",name): return "JUNIT"
    if name.endswith(".whl"): return "BUILD"
    if name.endswith(".json"): return "REPORT"
    raise ValueError("unknown evidence category: "+name)

def utc_time(value):
    dt=datetime.fromisoformat(value.replace("Z","+00:00"))
    if dt.tzinfo is None or dt.utcoffset().total_seconds()!=0:
        raise ValueError("artifact time must be UTC")
    return dt

def passport(artifact,raw,identity,kind):
    aid=artifact["id"]
    digest=hashlib.sha256(raw).hexdigest()
    if type(aid) is not int or aid<=0 or artifact.get("digest")!="sha256:"+digest:
        raise ValueError("invalid artifact identity or digest")
    if artifact.get("expired") is not False or artifact["size_in_bytes"]!=len(raw):
        raise ValueError("expired artifact or size mismatch")
    created=utc_time(artifact["created_at"])
    expires=utc_time(artifact["expires_at"])
    if expires<=created: raise ValueError("invalid artifact retention")
    url=artifact["archive_download_url"]
    if not url.startswith("https://"): raise ValueError("invalid artifact URL")
    return dict(artifact_id=aid,artifact_type=kind,test_id=identity["test_id"],
        job_id=identity.get("job_id"),run_id=identity["run_id"],run_attempt=identity["run_attempt"],
        file_name=artifact["name"]+".zip",size_bytes=len(raw),sha256=digest,url=url,
        verified=True,created_at=artifact["created_at"],expires_at=artifact["expires_at"])

def inventory(root):
    root=Path(root)
    return {p.name:{**fingerprint(root,p.name),"artifact_type":category(p.name)}
            for p in sorted(root.iterdir()) if p.is_file() and p.name!="manifest.json"}

def verify_inventory(root,manifest,archive_id,job,result):
    actual=inventory(root)
    issues=[]
    if not isinstance(manifest,dict) or manifest.get("version")!=1 or not isinstance(manifest.get("files"),dict):
        raise ValueError("invalid evidence manifest")
    expected=manifest["files"]
    members=[]
    for name in sorted(set(expected)|set(actual)):
        ok=name in expected and name in actual and expected[name]==actual[name]
        if not ok: issues.append("manifest mismatch: "+name)
        if name in actual:
            members.append({**actual[name],"artifact_id":archive_id,"verified":ok})
    required={"result.json","setup.json","environment.json"}
    required.update(s.get("log") for s in result.get("setup",[]) if s.get("log"))
    required.update(s.get("log") for c in result.get("facts",{}).get("checks",{}).values()
                    for s in c.get("steps",[]) if s.get("log"))
    if result.get("status")=="PASSED":
        required.update("setup-"+n+".log" for n in ("runner-sha","runner-clean","target-sha","target-clean","uv","python","sync","versions"))
        if "pytest" in job["checks"]: required.update(xml_names(job))
        if "wheel_smoke" in job["checks"] and len([n for n in actual if n.endswith(".whl")])!=1:
            issues.append("required wheel missing or ambiguous")
        for name in sorted(required-set(actual)):
            issues.append("required evidence missing: "+name)
    members.append({**fingerprint(root,"manifest.json"),"artifact_type":"EXECUTION",
                    "artifact_id":archive_id,"verified":True})
    return members,issues

def plan_passport(artifact,raw,plan,run,attempt):
    import io
    import zipfile
    from engineering.test_runner.recovery import read_plan
    from engineering.test_runner.report_manager import plan_digest
    request=dict(run_id=run,run_attempt=attempt,runner_commit=plan["runner_commit"],
                 plan_sha256=plan_digest(plan),cancellation=None)
    if read_plan(request,artifact,raw)!=plan:
        raise ValueError("plan disagreement")
    p=passport(artifact,raw,dict(test_id=plan["test_id"],run_id=run,run_attempt=attempt),"PLAN")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        data=z.read("mtr-plan.json")
    return dict(passport=p,members=[dict(name="mtr-plan.json",artifact_type="PLAN",
        artifact_id=artifact["id"],size_bytes=len(data),sha256=hashlib.sha256(data).hexdigest(),verified=True)])
