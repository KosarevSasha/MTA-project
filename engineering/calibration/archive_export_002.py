import base64, hashlib, json
from pathlib import Path
from engineering.test_runner.archive_report import verify_archive
from engineering.test_runner.workflow_cli import api
for r in json.loads(Path("engineering/calibration/archive_export_002.json").read_text()):
    raw=api(f'/actions/artifacts/{r["artifact_id"]}/zip',download=True)
    name,data=verify_archive(raw,r["zip_sha256"],r["sha256"],r["run_id"],r["attempt"])
    blob=hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
    if blob!=r["git_blob"]:
        raise ValueError("Git blob mismatch")
    report=json.loads(data)
    meta={**r,"name":name,"bytes":len(data),"status":report["status"]}
    print("MTR_ARCHIVE_META "+json.dumps(meta,separators=(",",":")),flush=True)
    encoded=base64.b64encode(data).decode("ascii")
    for i in range(0,len(encoded),1024):
        print(f'MTR_ARCHIVE_DATA {r["artifact_id"]} {i//1024} {encoded[i:i+1024]}',flush=True)
    print(f'MTR_ARCHIVE_END {r["artifact_id"]} {len(encoded)}',flush=True)
