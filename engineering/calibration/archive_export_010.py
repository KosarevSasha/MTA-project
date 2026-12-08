"""Independent INT-032 verification and exact-byte export."""
import base64,hashlib,json
from engineering.test_runner.workflow_cli import api,verified_result
from engineering.test_runner.report_registry import build_entry,verify_archived
from engineering.test_runner.artifact_passport import plan_passport
from engineering.test_runner.report_manager import canonical_bytes
RUN=48019009279
a=api(f"/actions/runs/{RUN}/artifacts?per_page=100")["artifacts"]
assert len(a)==6
def get(id):
    return next(x for x in a if x["id"]==id)
def raw(x):
    return api(f'/actions/artifacts/{x["id"]}/zip',download=True)
report_artifact=get(16149296267)
assert report_artifact["digest"]=="sha256:dee27c136871b09e5b170824013226f301c12d72245764e2d3c161730f686a87"
entry,data=build_entry(report_artifact,raw(report_artifact),"2aa4059a279c2673700b3aff717cb5148cbdea796f8c2f889df15e0bafbf5550",RUN,1)
r=verify_archived(entry,data)
assert r["test_id"]=="MTR-INT-032" and r["status"]=="PASSED"
assert r["runner_commit"]=="5b4b1e2cb6f61e0e0d5e3ebc43b6f080e352d02d"
assert r["target_commit"]=="c80b281c0a791ed8942aafcd9ee14e551fd4652d"
assert r["issues"]==[] and r["violations"]==[] and len(r["jobs"])==4
pa=get(16149715150)
assert plan_passport(pa,raw(pa),r["plan"],RUN,1)==r["plan_artifact"]
for job,row in zip(r["plan"]["jobs"],r["jobs"]):
    assert job["job_id"]==row["job_id"] and row["status"]=="PASSED"
    saved=row["records"][0]
    actual=verified_result(get(saved["artifact"]["id"]),job,require_passport=True)
    assert actual["status"]=="PASSED"
    for k in ("artifact_passport","artifact_members","environment","validation"):
        assert actual[k]==saved[k],k
    assert actual["validation"]["pytest"]["passed"]==714
    assert actual["validation"]["pytest"]["tests"]==714
    assert all(v["status"]=="PASSED" for v in row["check_results"].values()) and len(row["check_results"])==4
    assert all(m["verified"] for m in actual["artifact_members"])
    print("FINAL_VERIFIED "+job["job_id"]+" "+str(len(actual["artifact_members"]))+" members",flush=True)
for name,content in ((entry["member"]["name"],data),(entry["member"]["name"].removesuffix(".json")+"-passport.json",canonical_bytes(entry))):
    blob=hashlib.sha1(b"blob "+str(len(content)).encode()+b"\0"+content).hexdigest()
    encoded=base64.b64encode(content).decode("ascii")
    print("EXPORT_META "+json.dumps(dict(name=name,blob=blob,sha256=hashlib.sha256(content).hexdigest(),length=len(encoded))),flush=True)
    for i in range(0,len(encoded),2048):
        print(f"EXPORT_DATA {name} {i//2048} {encoded[i:i+2048]}",flush=True)
print("FINAL_INT032_VERIFIED",flush=True)
