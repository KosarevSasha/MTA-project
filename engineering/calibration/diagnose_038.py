"""Read-only diagnosis of INT-038 original artifacts."""
import hashlib
import io
import json
import zipfile

from engineering.test_runner.workflow_cli import api, verified_result
from engineering.test_runner.report_registry import build_entry, verify_archived

RUN = 48052971350
artifacts = api(f"/actions/runs/{RUN}/artifacts?per_page=100")["artifacts"]
assert len(artifacts) == 6
def get(ident):
    return next(x for x in artifacts if x["id"] == ident)
def raw(a):
    data = api(f'/actions/artifacts/{a["id"]}/zip', download=True)
    assert a["digest"] == "sha256:" + hashlib.sha256(data).hexdigest()
    return data

a = get(16164620751)
entry, data = build_entry(a, raw(a), "ada6e0873bd5f002f3b0d2d72251e3e0f215b18e9fe52b00d71de80ab9c9d0b7", RUN, 1)
r = verify_archived(entry, data)
assert r["test_id"] == "MTR-INT-038" and r["status"] == "FAILED"
assert r["target_commit"] == "d349f6a711e77b65b3e705280a76399810f4ed09"
assert r["runner_commit"] == "3b62ee472f742206abdc689445cfa94c7400ff0b"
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
print("INT038_DIAG_COMPLETE", flush=True)
