"""Independent CS-01 E9-F06 INT-038/039 verification and exact-byte export."""
import base64
import hashlib
import json

from engineering.test_runner.workflow_cli import api, verified_result
from engineering.test_runner.report_registry import build_entry, verify_archived
from engineering.test_runner.artifact_passport import plan_passport
from engineering.test_runner.report_manager import canonical_bytes

CASES = (
    ("MTR-INT-038", 48052971350, 16164620751, 16164296232,
     "a4424c6d4c8028edae6c73456d5472607543b3c9ff92de0c4be7a3d0dfb6c204",
     "ada6e0873bd5f002f3b0d2d72251e3e0f215b18e9fe52b00d71de80ab9c9d0b7",
     "3b62ee472f742206abdc689445cfa94c7400ff0b", "d349f6a711e77b65b3e705280a76399810f4ed09", "FAILED"),
    ("MTR-INT-039", 48054370683, 16164424715, 16165481615,
     "6950307ba6f65cd19944d32bb2ab05bf23ec7efae549fb3ce1f88831807c0aa8",
     "16a38320e6e77e5d90255ebffdce161fcb9b776bd4ac031e8778c6d26a9bf94d",
     "290ce2549f14d638f403d69723f3ed9b79406647", "fc826d57a20c698a200d99df58c0a78828ec72d5", "PASSED"),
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
    assert r["plan"]["parent_test_id"] == (None if status == "FAILED" else "MTR-INT-038")
    assert len(r["violations"]) == (4 if status == "FAILED" else 0)
    assert all(v["check"] == "ty" and v["status"] == "FAILED" for v in r["violations"])
    pa = get(plan_id)
    assert plan_passport(pa, raw(pa), r["plan"], run, 1) == r["plan_artifact"]
    for job, row in zip(r["plan"]["jobs"], r["jobs"]):
        assert job["job_id"] == row["job_id"] and row["status"] == status
        assert job["acceptance"] == dict(expected_tests=867,max_failures=0,max_errors=0,max_skipped=0)
        assert len(row["records"]) == 1
        saved = row["records"][0]
        actual = verified_result(get(saved["artifact"]["id"]), job, require_passport=True)
        assert actual["status"] == status
        for key in ("artifact_passport", "artifact_members", "environment", "validation"):
            assert actual[key] == saved[key], key
        assert actual["validation"]["pytest"]["passed"] == 867
        assert actual["validation"]["pytest"]["tests"] == 867
        assert {k:v["status"] for k,v in row["check_results"].items()} == {
            "ruff": "PASSED", "ty": status, "pytest": "PASSED", "wheel_smoke": "PASSED"}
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
    print("FINAL_INT038_INT039_VERIFIED", flush=True)
