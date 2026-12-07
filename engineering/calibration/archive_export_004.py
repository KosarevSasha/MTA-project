"""Preserve original calibration JSON members and verified bundle manifests."""
import base64,hashlib,io,json,re,stat,zipfile
from pathlib import Path
from engineering.test_runner.workflow_cli import api
from engineering.test_runner.artifact_passport import passport
from engineering.test_runner.report_manager import canonical_bytes
from engineering.test_runner.recovery import strict_json

def export(name,data):
    encoded=base64.b64encode(data).decode("ascii")
    blob=hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
    print("CAL_EXPORT_META "+json.dumps(dict(name=name,blob=blob,sha256=hashlib.sha256(data).hexdigest(),length=len(encoded))),flush=True)
    for i in range(0,len(encoded),2048):
        print(f"CAL_EXPORT_DATA {name} {i//2048} {encoded[i:i+2048]}",flush=True)

for item in json.loads(Path("engineering/calibration/archive_export_004.json").read_text()):
    n,run,aid=item["number"],item["run"],item["artifact_id"]
    ident=f"MTR-INT-{n:03}"
    a=next(a for a in api(f"/actions/runs/{run}/artifacts?per_page=100")["artifacts"] if a["id"]==aid)
    raw=api(f"/actions/artifacts/{aid}/zip",download=True)
    assert a["digest"]=="sha256:"+item["sha256"]
    p=passport(a,raw,dict(test_id=ident,run_id=run,run_attempt=1),"REPORT")
    expected={20:{"calibration.json","ubuntu-26.04.json","windows-2025.json"},21:{"calibration.json","original-int019.json","full.json","missing.json","unavailable.json"},22:{"calibration.json","ubuntu-26.04.json","windows-2025.json"},25:{"calibration.json","original-int024.json","passport-int024.json","full.json","missing.json","expired.json","corrupt-zip.json","missing-wheel.json","missing-manifest.json","changed-wheel.json","missing-setup-log.json"}}[n]
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries=z.infolist()
        assert len(entries)==len(expected) and set(z.namelist())==expected
        assert sum(e.file_size for e in entries)<16*1024*1024
        for e in entries:
            assert re.fullmatch(r"[a-z0-9._-]+\.json",e.filename) and not e.is_dir() and not stat.S_ISLNK(e.external_attr>>16)
        payload={e.filename:z.read(e) for e in entries}
    obj={k:strict_json(v) for k,v in payload.items()}
    cal=obj["calibration.json"]
    assert cal["test_id"]==ident and cal["status"]=="PASSED"
    assert cal.get("run_id",cal.get("calibration_run"))==run
    for name,r in obj.items():
        if name=="calibration.json" or name.startswith("passport-"): continue
        if n in (20,22): assert r["status"]=="ERROR" and r["test_id"]==ident
        else: assert r["status"]==("PASSED" if name.startswith("original-") or name=="full.json" else "ERROR")
    members=[]
    for name,data in sorted(payload.items()):
        dest=f"{ident}-calibration-{run}-{name}"
        members.append(dict(name=name,archive_path="engineering/reports/"+dest,size_bytes=len(data),sha256=hashlib.sha256(data).hexdigest(),artifact_id=aid,verified=True))
        export(dest,data)
    export(f"{ident}-calibration-{run}-bundle-passport.json",canonical_bytes(dict(registry_version=1,passport=p,members=members,calibration_status="PASSED",source="verified calibration bundle; member hashes computed on export")))
    print("CAL_ARCHIVE_VERIFIED "+ident,flush=True)
