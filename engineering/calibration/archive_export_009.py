"""Independent INT-031 verification and exact-byte export."""
import base64,hashlib,json
from engineering.test_runner.workflow_cli import api,verified_result
from engineering.test_runner.report_registry import build_entry,verify_archived
from engineering.test_runner.artifact_passport import plan_passport
from engineering.test_runner.report_manager import canonical_bytes
RUN=48003998947
a=api(f"/actions/runs/{RUN}/artifacts?per_page=100")["artifacts"]
assert len(a)==6
def get(id):
    return next(x for x in a if x["id"]==id)
def raw(x):
    return api(f'/actions/artifacts/{x["id"]}/zip',download=True)
report_artifact=get(16141059986)
assert report_artifact["digest"]=="sha256:de6c1a60ab90437855a6ab4106ac0a4a9f59dfb668f4a8ae79ab41f8b165fbad"
entry,data=build_entry(report_artifact,raw(report_artifact),"5046dbf277d0c423fb4d23e50aa5bfe6a86c4934b0b5f63ef43157cedce2bdbb",RUN,1)
r=verify_archived(entry,data)
assert r["test_id"]=="MTR-INT-031" and r["status"]=="PASSED"
assert r["runner_commit"]=="bd47e54aa7e2433b02d8d10867b70d6850582583"
assert r["target_commit"]=="21806d64479764d064bd1df49f5167d28282e8bc"
assert r["issues"]==[] and r["violations"]==[] and len(r["jobs"])==4
pa=get(16142855490)
assert plan_passport(pa,raw(pa),r["plan"],RUN,1)==r["plan_artifact"]
for job,row in zip(r["plan"]["jobs"],r["jobs"]):
    assert job["job_id"]==row["job_id"] and row["status"]=="PASSED"
    saved=row["records"][0]
    actual=verified_result(get(saved["artifact"]["id"]),job,require_passport=True)
    assert actual["status"]=="PASSED"
    for k in ("artifact_passport","artifact_members","environment","validation"):
        assert actual[k]==saved[k],k
    assert actual["validation"]["pytest"]["passed"]==655
    assert actual["validation"]["pytest"]["tests"]==655
    assert all(v["status"]=="PASSED" for v in row["check_results"].values()) and len(row["check_results"])==4
    assert all(m["verified"] for m in actual["artifact_members"])
    print("FINAL_VERIFIED "+job["job_id"]+" "+str(len(actual["artifact_members"]))+" members",flush=True)
for name,content in ((entry["member"]["name"],data),(entry["member"]["name"].removesuffix(".json")+"-passport.json",canonical_bytes(entry))):
    blob=hashlib.sha1(b"blob "+str(len(content)).encode()+b"\0"+content).hexdigest()
    encoded=base64.b64encode(content).decode("ascii")
    print("EXPORT_META "+json.dumps(dict(name=name,blob=blob,sha256=hashlib.sha256(content).hexdigest(),length=len(encoded))),flush=True)
    for i in range(0,len(encoded),2048):
        print(f"EXPORT_DATA {name} {i//2048} {encoded[i:i+2048]}",flush=True)
print("FINAL_INT031_VERIFIED",flush=True)
