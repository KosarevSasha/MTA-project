"""Independent E9-F04/F05 INT-036/037 verification and exact-byte export."""
import base64
import hashlib
import json

from engineering.test_runner.workflow_cli import api, verified_result
from engineering.test_runner.report_registry import build_entry, verify_archived
from engineering.test_runner.artifact_passport import plan_passport
from engineering.test_runner.report_manager import canonical_bytes

CASES = (
    ("MTR-INT-036", 48047683372, 16161382298, 16161646216,
     "c884b72027ceceff5dc894d0390b474dff453a341554160dab8a6ad901454439",
     "90c2ee5d4658f49eeafd9d93b8e28836e348708408166d589b3791c9679a8520",
     "0461df9a6b773df5000e78c381e95ceab4eef7cb", "8a776ed0d0e48d5c99a1fc703f67d0a5fc26c3a7", "FAILED"),
    ("MTR-INT-037", 48049892128, 16162767369, 16161698648,
     "f40d17250aafa69d0dd0396154ca26043af4c372b41e62660b61e6e5a5582a80",
     "52c268c024ba5b74e2617df4dc8bad153b5cf694f80bb7f8c9df6cdeeb0eb0ed",
     "6da4be302bac3596935790fada0b0ad7f96ba003", "32a6b244a396b8e5a57a3c67bcab1a60d02562d7", "PASSED"),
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
    assert r["plan"]["parent_test_id"] == (None if status == "FAILED" else "MTR-INT-036")
    assert len(r["violations"]) == (4 if status == "FAILED" else 0)
    assert all(v["check"] == "ruff" and v["status"] == "FAILED" for v in r["violations"])
    pa = get(plan_id)
    assert plan_passport(pa, raw(pa), r["plan"], run, 1) == r["plan_artifact"]
    for job, row in zip(r["plan"]["jobs"], r["jobs"]):
        assert job["job_id"] == row["job_id"] and row["status"] == status
        assert job["acceptance"] == dict(expected_tests=812,max_failures=0,max_errors=0,max_skipped=0)
        assert len(row["records"]) == 1
        saved = row["records"][0]
        actual = verified_result(get(saved["artifact"]["id"]), job, require_passport=True)
        assert actual["status"] == status
        for key in ("artifact_passport", "artifact_members", "environment", "validation"):
            assert actual[key] == saved[key], key
        assert actual["validation"]["pytest"]["passed"] == 812
        assert actual["validation"]["pytest"]["tests"] == 812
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
    print("FINAL_INT036_INT037_VERIFIED", flush=True)
