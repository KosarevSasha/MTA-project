"""Fixed FINAL-02 calibration control, outside regular request catalog."""
import json, os, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from engineering.test_runner.test_planner import build_plan
from engineering.test_runner.report_manager import canonical_bytes, plan_digest

control=json.loads(Path("engineering/calibration/final_02_control.json").read_text())
mode=control["mode"]
assert mode in ("start","supersede")
with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:
    f.write("mode="+mode+"\n")
    if mode=="start":
        req=json.loads(Path("engineering/requests/MTR-INT-012.json").read_text())
        req.update(test_id="MTR-FINAL-02",parent_test_id="MTR-INT-012",level="L3",profile="REGRESSION",environments=["ubuntu-26.04"],development_stage="FINAL-02",description="Controlled workflow supersession")
        plan=build_plan(req,os.environ["GITHUB_SHA"])
        envelope={"plan":plan,"run_id":int(os.environ["GITHUB_RUN_ID"]),"run_attempt":int(os.environ["GITHUB_RUN_ATTEMPT"]),"plan_sha256":plan_digest(plan)}
        Path("calibration-plan.json").write_bytes(canonical_bytes(envelope))
        for key,value in (("plan",plan),("matrix",{"include":plan["jobs"]})):
            f.write(key+"="+json.dumps(value,separators=(",",":"))+"\n")
        print("FINAL-02 plan",plan_digest(plan),flush=True)
    else:
        print("FINAL-02 authorized calibration supersession",control,flush=True)
