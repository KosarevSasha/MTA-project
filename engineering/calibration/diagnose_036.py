"""Read-only diagnosis of INT-036 original artifacts."""
import hashlib
import io
import json
import zipfile

from engineering.test_runner.workflow_cli import api, verified_result
from engineering.test_runner.report_registry import build_entry, verify_archived

RUN = 48047683372
artifacts = api(f"/actions/runs/{RUN}/artifacts?per_page=100")["artifacts"]
assert len(artifacts) == 6
def get(ident):
    return next(x for x in artifacts if x["id"] == ident)
def raw(a):
    data = api(f'/actions/artifacts/{a["id"]}/zip', download=True)
    assert a["digest"] == "sha256:" + hashlib.sha256(data).hexdigest()
    return data

a = get(16161382298)
entry, data = build_entry(a, raw(a), "90c2ee5d4658f49eeafd9d93b8e28836e348708408166d589b3791c9679a8520", RUN, 1)
r = verify_archived(entry, data)
assert r["test_id"] == "MTR-INT-036" and r["status"] == "FAILED"
assert r["target_commit"] == "8a776ed0d0e48d5c99a1fc703f67d0a5fc26c3a7"
assert r["runner_commit"] == "0461df9a6b773df5000e78c381e95ceab4eef7cb"
print("REPORT_ISSUES", json.dumps(r["issues"]), flush=True)
print("REPORT_VIOLATIONS", json.dumps(r["violations"]), flush=True)
for job, row in zip(r["plan"]["jobs"], r["jobs"]):
    saved = row["records"][0]
    a = get(saved["artifact"]["id"])
    actual = verified_result(a, job, require_passport=True)
    assert actual["status"] == saved["status"]
    assert actual["validation"] == saved["validation"]
    print("DIAG_JOB", job["job_id"], json.dumps(row["check_results"]), flush=True)
    print("DIAG_VALIDATION", json.dumps(actual["validation"]), flush=True)
    with zipfile.ZipFile(io.BytesIO(raw(a))) as z:
        print("DIAG_MEMBERS", json.dumps(z.namelist()), flush=True)
        for name in z.namelist():
            if name.endswith((".log", ".txt", ".xml")) and any(k in name.lower() for k in ("ruff", "pytest", "ty", "wheel")):
                content = z.read(name).decode("utf-8", errors="replace")
                if name.endswith(".xml"):
                    import xml.etree.ElementTree as ET
                    root = ET.fromstring(content)
                    for case in root.iter("testcase"):
                        for child in case:
                            if child.tag in ("failure", "error"):
                                print("DIAG_TEST", case.get("name"), (child.text or "")[-3500:], flush=True)
                else:
                    print("DIAG_LOG", name, content[-14000:], flush=True)
print("INT036_DIAG_COMPLETE", flush=True)
