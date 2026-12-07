"""External immutable REPORT passport, independent of temporary ZIP retention."""
import hashlib
import json
from datetime import datetime,timezone
from engineering.test_runner.archive_report import verify_archive
from engineering.test_runner.artifact_passport import passport,utc_time
from engineering.test_runner.report_manager import canonical_bytes

def build_entry(artifact,raw,report_sha256,run,attempt,*,verified_at=None):
    name,data=verify_archive(raw,artifact["digest"].removeprefix("sha256:"),report_sha256,run,attempt)
    r=json.loads(data)
    p=passport(artifact,raw,dict(test_id=r["test_id"],run_id=run,run_attempt=attempt),"REPORT")
    verified_at=verified_at or datetime.now(timezone.utc).isoformat()
    instant=utc_time(verified_at)
    if not utc_time(p["created_at"])<=instant<utc_time(p["expires_at"]):
        raise ValueError("verification outside artifact lifetime")
    entry=dict(registry_version=1,passport=p,member=dict(name=name,artifact_type="REPORT",
        artifact_id=p["artifact_id"],size_bytes=len(data),sha256=report_sha256,verified=True),
        archive_path="engineering/reports/"+name,verified_at=verified_at,
        status=r["status"],runner_commit=r["runner_commit"])
    return entry,data

def verify_archived(entry,data):
    if entry.get("registry_version")!=1:
        raise ValueError("invalid registry version")
    p=entry["passport"]
    m=entry["member"]
    if p["artifact_type"]!="REPORT" or p["verified"] is not True or m["verified"] is not True or m["artifact_id"]!=p["artifact_id"]:
        raise ValueError("unverified report passport")
    if not utc_time(p["created_at"])<=utc_time(entry["verified_at"])<utc_time(p["expires_at"]):
        raise ValueError("invalid historical verification time")
    if len(data)!=m["size_bytes"] or hashlib.sha256(data).hexdigest()!=m["sha256"]:
        raise ValueError("archived report digest mismatch")
    r=json.loads(data)
    for k in ("test_id","run_id","run_attempt"):
        if r[k]!=p[k]: raise ValueError("archived report identity mismatch")
    if r["status"]!=entry["status"] or r["runner_commit"]!=entry["runner_commit"] or r["finished"] is not True:
        raise ValueError("archived report state mismatch")
    if entry["archive_path"]!="engineering/reports/"+m["name"]:
        raise ValueError("archive path mismatch")
    return r
