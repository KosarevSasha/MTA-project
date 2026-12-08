"""Independent INT-027 verification and exact-byte export."""
import base64,hashlib,json
from engineering.test_runner.workflow_cli import api,verified_result
from engineering.test_runner.report_registry import build_entry,verify_archived
from engineering.test_runner.artifact_passport import plan_passport
from engineering.test_runner.report_manager import canonical_bytes
RUN=47991778843
a=api(f"/actions/runs/{RUN}/artifacts?per_page=100")["artifacts"]
assert len(a)==6
def get(id):
    return next(x for x in a if x["id"]==id)
def raw(x):
    return api(f'/actions/artifacts/{x["id"]}/zip',download=True)
report_artifact=get(16137586510)
assert report_artifact["digest"]=="sha256:02a51a51bd139a5f35b388391a6dc6d5864b41c2e9e6030ad21f65d9b877680f"
entry,data=build_entry(report_artifact,raw(report_artifact),"ddb5e6a0bff4e1820ee237334620c2586c5c316595135d1c660a17f0e9eddea4",RUN,1)
r=verify_archived(entry,data)
assert r["test_id"]=="MTR-INT-027" and r["status"]=="PASSED"
assert r["runner_commit"]=="84a554cb756841d3930438d0288d0d1ceede8199"
assert r["target_commit"]=="86ad29a15727ea1645f2f82bde49749d930c7a4b"
assert r["issues"]==[] and r["violations"]==[] and len(r["jobs"])==4
pa=get(16136961899)
assert plan_passport(pa,raw(pa),r["plan"],RUN,1)==r["plan_artifact"]
for job,row in zip(r["plan"]["jobs"],r["jobs"]):
    assert job["job_id"]==row["job_id"] and row["status"]=="PASSED"
    saved=row["records"][0]
    actual=verified_result(get(saved["artifact"]["id"]),job,require_passport=True)
    assert actual["status"]=="PASSED"
    for k in ("artifact_passport","artifact_members","environment","validation"):
        assert actual[k]==saved[k],k
    assert actual["validation"]["pytest"]["passed"]==605
    assert actual["validation"]["pytest"]["tests"]==605
    assert all(v["status"]=="PASSED" for v in row["check_results"].values()) and len(row["check_results"])==4
    assert all(m["verified"] for m in actual["artifact_members"])
    print("FINAL_VERIFIED "+job["job_id"]+" "+str(len(actual["artifact_members"]))+" members",flush=True)
for name,content in ((entry["member"]["name"],data),(entry["member"]["name"].removesuffix(".json")+"-passport.json",canonical_bytes(entry))):
    blob=hashlib.sha1(b"blob "+str(len(content)).encode()+b"\0"+content).hexdigest()
    encoded=base64.b64encode(content).decode("ascii")
    print("EXPORT_META "+json.dumps(dict(name=name,blob=blob,sha256=hashlib.sha256(content).hexdigest(),length=len(encoded))),flush=True)
    for i in range(0,len(encoded),2048):
        print(f"EXPORT_DATA {name} {i//2048} {encoded[i:i+2048]}",flush=True)
print("FINAL_INT027_VERIFIED",flush=True)
