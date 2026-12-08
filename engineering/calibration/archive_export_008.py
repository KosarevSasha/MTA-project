"""Independent E9.2 INT-029/030 verification and exact-byte export."""
import base64
import hashlib
import json

from engineering.test_runner.workflow_cli import api, verified_result
from engineering.test_runner.report_registry import build_entry, verify_archived
from engineering.test_runner.artifact_passport import plan_passport
from engineering.test_runner.report_manager import canonical_bytes

CASES = (
    ("MTR-INT-029", 48001753182, 16142200958, 16142165270,
     "6118dc8486337b4c1afd7b0a9b1f83dd0bc476441dc9b1ca47a6d00e881a5e11",
     "c1d28cfa448113f513ff8aa803be6825ae782ceeb6b1588a737d6bb60c7e19ab",
     "74639bafb3955c293f7ccb13703fbe4b7424941d", "178b76259c5f993678f06389aadf448a89ec41f4", "FAILED"),
    ("MTR-INT-030", 48002555111, 16142046781, 16142680015,
     "275f7715c772b7e337654552c7b9b07bb60dd46550e7150f2ca42a17e146aac9",
     "2825e596d74c86d55f1abf948394cf80102652464cf9df8e4a1a979252a98271",
     "5d640465a70d1ebca8a26995778d07eb2dae0c67", "5d5d96473c4971a432a4e3f6073fe5567d251ee7", "PASSED"),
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
    assert r["plan"]["parent_test_id"] == (None if status == "FAILED" else "MTR-INT-029")
    assert len(r["violations"]) == (4 if status == "FAILED" else 0)
    assert all(v["check"] == "ruff" and v["status"] == "FAILED" for v in r["violations"])
    pa = get(plan_id)
    assert plan_passport(pa, raw(pa), r["plan"], run, 1) == r["plan_artifact"]
    for job, row in zip(r["plan"]["jobs"], r["jobs"]):
        assert job["job_id"] == row["job_id"] and row["status"] == status
        assert job["acceptance"] == dict(expected_tests=633,max_failures=0,max_errors=0,max_skipped=0)
        assert len(row["records"]) == 1
        saved = row["records"][0]
        actual = verified_result(get(saved["artifact"]["id"]), job, require_passport=True)
        assert actual["status"] == status
        for key in ("artifact_passport", "artifact_members", "environment", "validation"):
            assert actual[key] == saved[key], key
        assert actual["validation"]["pytest"]["passed"] == 633
        assert actual["validation"]["pytest"]["tests"] == 633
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
    print("FINAL_INT029_INT030_VERIFIED", flush=True)
