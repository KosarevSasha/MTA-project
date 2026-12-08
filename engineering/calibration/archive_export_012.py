"""Independent INT-035 verification and exact-byte export."""
import base64,hashlib,json
from engineering.test_runner.workflow_cli import api,verified_result
from engineering.test_runner.report_registry import build_entry,verify_archived
from engineering.test_runner.artifact_passport import plan_passport
from engineering.test_runner.report_manager import canonical_bytes
RUN=48043254461
a=api(f"/actions/runs/{RUN}/artifacts?per_page=100")["artifacts"]
assert len(a)==6
def get(id):
    return next(x for x in a if x["id"]==id)
def raw(x):
    return api(f'/actions/artifacts/{x["id"]}/zip',download=True)
report_artifact=get(16159886529)
assert report_artifact["digest"]=="sha256:778e5407699d6c095efc54d5e160eb2f8cd62154884d662c109172638ea5e84e"
entry,data=build_entry(report_artifact,raw(report_artifact),"4de65265790013db405e2f502e866ffefdd722f857ad93ba838a2ed7d784e662",RUN,1)
r=verify_archived(entry,data)
assert r["test_id"]=="MTR-INT-035" and r["status"]=="PASSED"
assert r["runner_commit"]=="8d5e466f9f1db553295a2b392dfbb9d5d8ece20c"
assert r["target_commit"]=="40078e237bd1b54c07ef35da78a3da2cb6c06500"
assert r["issues"]==[] and r["violations"]==[] and len(r["jobs"])==4
pa=get(16160265755)
assert plan_passport(pa,raw(pa),r["plan"],RUN,1)==r["plan_artifact"]
for job,row in zip(r["plan"]["jobs"],r["jobs"]):
    assert job["job_id"]==row["job_id"] and row["status"]=="PASSED"
    saved=row["records"][0]
    actual=verified_result(get(saved["artifact"]["id"]),job,require_passport=True)
    assert actual["status"]=="PASSED"
    for k in ("artifact_passport","artifact_members","environment","validation"):
        assert actual[k]==saved[k],k
    assert actual["validation"]["pytest"]["passed"]==778
    assert actual["validation"]["pytest"]["tests"]==778
    assert all(v["status"]=="PASSED" for v in row["check_results"].values()) and len(row["check_results"])==4
    assert all(m["verified"] for m in actual["artifact_members"])
    print("FINAL_VERIFIED "+job["job_id"]+" "+str(len(actual["artifact_members"]))+" members",flush=True)
for name,content in ((entry["member"]["name"],data),(entry["member"]["name"].removesuffix(".json")+"-passport.json",canonical_bytes(entry))):
    blob=hashlib.sha1(b"blob "+str(len(content)).encode()+b"\0"+content).hexdigest()
    encoded=base64.b64encode(content).decode("ascii")
    print("EXPORT_META "+json.dumps(dict(name=name,blob=blob,sha256=hashlib.sha256(content).hexdigest(),length=len(encoded))),flush=True)
    for i in range(0,len(encoded),2048):
        print(f"EXPORT_DATA {name} {i//2048} {encoded[i:i+2048]}",flush=True)
print("FINAL_INT035_VERIFIED",flush=True)
