"""Read-only export of exact report bytes and external passports."""
import base64,hashlib,json
from pathlib import Path
from engineering.test_runner.workflow_cli import api
from engineering.test_runner.report_registry import build_entry,verify_archived
from engineering.test_runner.report_manager import canonical_bytes
for item in json.loads(Path("engineering/calibration/archive_export_003.json").read_text()):
    run=item["run_id"]
    a=next(a for a in api(f"/actions/runs/{run}/artifacts?per_page=100")["artifacts"] if a["id"]==item["artifact_id"])
    raw=api(f'/actions/artifacts/{a["id"]}/zip',download=True)
    entry,data=build_entry(a,raw,item["sha256"],run,item["attempt"])
    report=verify_archived(entry,data)
    assert report["status"]=="PASSED"
    assert len(report["jobs"])==4
    for row in report["jobs"]:
        assert row["status"]=="PASSED"
        record=row["records"][0]
        assert record["validation"]["pytest"]["passed"]==605
        assert set(record["validation"]["checks"].values())=={"PASSED"}
    if report["test_id"] in ("MTR-INT-023","MTR-INT-024"):
        assert report["violations"]==[] and report["issues"]==[]
        assert all(len(row["check_results"])==4 and all(v["status"]=="PASSED" for v in row["check_results"].values()) for row in report["jobs"])
        assert all(row["records"][0]["environment"] for row in report["jobs"])
    for kind,name,content in (("REPORT",entry["member"]["name"],data),("PASSPORT",entry["member"]["name"].removesuffix(".json")+"-passport.json",canonical_bytes(entry))):
        blob=hashlib.sha1(b"blob "+str(len(content)).encode()+b"\0"+content).hexdigest()
        encoded=base64.b64encode(content).decode("ascii")
        print("EXPORT_META "+json.dumps(dict(id=a["id"],kind=kind,name=name,blob=blob,sha256=hashlib.sha256(content).hexdigest(),length=len(encoded))),flush=True)
        for i in range(0,len(encoded),2048):
            print(f'EXPORT_DATA {a["id"]} {kind} {i//2048} {encoded[i:i+2048]}',flush=True)
    print("ARCHIVE_VERIFIED "+report["test_id"],flush=True)
