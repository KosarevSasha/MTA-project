"""Independent IS-01 INT-033/034 verification and exact-byte export."""
import base64
import hashlib
import json

from engineering.test_runner.workflow_cli import api, verified_result
from engineering.test_runner.report_registry import build_entry, verify_archived
from engineering.test_runner.artifact_passport import plan_passport
from engineering.test_runner.report_manager import canonical_bytes

CASES = (
    ("MTR-INT-033", 48034651184, 16156800074, 16156451837,
     "f2c04fbcf1cd7fbc927cbd714c932fe3465623a47ce104c70963b3a6232fcf05",
     "a0c6cbecb4106e093943c75ee0c1f43191457a47e29faeb2ef5ebffbc6d2e843",
     "be23c9f7c78c487d047fd9c2516e5d80049bb0c2", "fe8331bc2a451b91fddcc3c1ac3558ac01087ab8", "FAILED"),
    ("MTR-INT-034", 48035638844, 16156697419, 16156059184,
     "184a15b520a1631bd2ea828eb450f288f334139dbf2a8022a2a4cd32bb08a57b",
     "339ae0c3164731d4970817993f4596dc887112c6120ab7659f57dbf775f4e638",
     "4252b04efb6c40f2b2bc1133a1d5cc24337cac27", "0b3a02f58879523b192768304362d66ac25e7f27", "PASSED"),
)

def verify(case):
    ident, run, report_id, plan_id, zip_sha, json_sha, runner, target, status = case
    artifacts = api(f"/actions/runs/{run}/artifacts?per_page=100")["artifacts"]
    assert len(artifacts) == 6
    def get(id):
        return next(x for x in artifacts if x["id"] == id)
    def raw(x):
        return api(f'/actions/artifacts/{x["id"]}/zip', download=True)
    artifact = get(report_id)
    assert artifact["digest"] == "sha256:" + zip_sha
    entry, data = build_entry(artifact, raw(artifact), json_sha, run, 1)
    r = verify_archived(entry, data)
    assert r["test_id"] == ident and r["status"] == status
    assert r["runner_commit"] == runner and r["target_commit"] == target
    assert r["issues"] == [] and len(r["jobs"]) == len(r["plan"]["jobs"]) == 4
    assert r["plan"]["parent_test_id"] == (None if status == "FAILED" else "MTR-INT-033")
    assert len(r["violations"]) == (4 if status == "FAILED" else 0)
    assert all(v["check"] == "ruff" and v["status"] == "FAILED" for v in r["violations"])
    pa = get(plan_id)
    assert plan_passport(pa, raw(pa), r["plan"], run, 1) == r["plan_artifact"]
    for job, row in zip(r["plan"]["jobs"], r["jobs"]):
        assert job["job_id"] == row["job_id"] and row["status"] == status
        assert job["acceptance"] == dict(expected_tests=758,max_failures=0,max_errors=0,max_skipped=0)
        assert len(row["records"]) == 1
        saved = row["records"][0]
        actual = verified_result(get(saved["artifact"]["id"]), job, require_passport=True)
        assert actual["status"] == status
        for key in ("artifact_passport", "artifact_members", "environment", "validation"):
            assert actual[key] == saved[key], key
        assert actual["validation"]["pytest"]["passed"] == 758
        assert actual["validation"]["pytest"]["tests"] == 758
        assert {k:v["status"] for k,v in row["check_results"].items()} == {
            "ruff": status, "ty": "PASSED", "pytest": "PASSED", "wheel_smoke": "PASSED"}
        assert all(m["verified"] for m in actual["artifact_members"])
        print("FINAL_VERIFIED", job["job_id"], len(actual["artifact_members"]), "members", flush=True)
    for name, content in ((entry["member"]["name"], data),
                          (entry["member"]["name"].removesuffix(".json")+"-passport.json",canonical_bytes(entry))):
        blob = hashlib.sha1(b"blob "+str(len(content)).encode()+b"\0"+content).hexdigest()
        encoded = base64.b64encode(content).decode("ascii")
        print("EXPORT_META "+json.dumps(dict(name=name,blob=blob,sha256=hashlib.sha256(content).hexdigest(),length=len(encoded))),flush=True)
        for i in range(0,len(encoded),2048):
            print(f"EXPORT_DATA {name} {i//2048} {encoded[i:i+2048]}",flush=True)
    print("FINAL_VERIFIED_REPORT", ident, status, flush=True)

if __name__ == "__main__":
    for case in CASES:
        verify(case)
    print("FINAL_INT033_INT034_VERIFIED", flush=True)
