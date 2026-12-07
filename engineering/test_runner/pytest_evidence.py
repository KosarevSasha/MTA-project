"""Independently verify every available pytest iteration; never compact indices."""
from engineering.test_runner.result_collector import junit, EvidenceError
from engineering.test_runner.profile_catalog import xml_names

def verify_iterations(job,record,facts,root,damaged):
    names=xml_names(job)
    steps=record.get("steps",[])
    results=[]
    issues=[]
    acc=job["acceptance"]
    for i,name in enumerate(names):
        log=f"pytest-{i+1}.log"
        row=dict(iteration=i+1,file=name,status="ERROR",counts=None,cases=[],reasons=[])
        results.append(row)
        def problem(reason):
            row["reasons"].append(reason)
            issues.append(f"pytest iteration {i+1}: {reason}")
        if i>=len(steps):
            problem("missing command record")
        else:
            step=steps[i]
            if step.get("log")!=log or log not in facts["files"] or log in damaged:
                problem("missing or damaged command log")
            if step.get("status")!="COMPLETED" or type(step.get("exit_code")) is not int:
                problem("command not completed")
        if name not in facts["files"] or name in damaged:
            problem("missing or damaged JUnit")
            continue
        try:
            counts,cases=junit(root,name,details=True)
        except (EvidenceError,OSError) as exc:
            problem(str(exc))
            continue
        row["counts"]=counts
        # A verified XML is evidence of recorded case outcomes even if the
        # command log is lost. Distinguish that from a confirmed command result.
        row["cases"]=cases
        if row["reasons"]:
            continue
        code=steps[i]["exit_code"]
        if code not in (0,1) or (code==0 and (counts["failures"] or counts["errors"])) or (code==1 and not (counts["failures"] or counts["errors"])):
            problem("pytest exit code inconsistent or infrastructure error")
            continue
        count_ok=counts["tests"]==acc["expected_tests"] if "expected_tests" in acc else counts["tests"]>=acc["min_tests"]
        limits_ok=True
        for key in ("failures","errors","skipped"):
            if counts[key]>acc["max_"+key]:
                row["reasons"].append(f"{key} exceeds limit: {counts[key]} > {acc['max_'+key]}")
                limits_ok=False
        if not count_ok or not counts["tests"]:
            row["reasons"].append("test count violates acceptance")
        row["status"]="PASSED" if code==0 and count_ok and limits_ok and counts["tests"]>0 else "FAILED"
    if len(steps)>len(names):
        issues.append("pytest: unexpected command records")
    if all(r["counts"] is not None for r in results):
        totals={k:sum(r["counts"][k] for r in results) for k in results[0]["counts"]}
        if totals!=facts["pytest"]:
            issues.append("pytest: collected totals disagree")
        if len(names)>1 and [r["counts"] for r in results]!=facts.get("pytest_iterations"):
            issues.append("pytest: iteration counters disagree")
    values={r["status"] for r in results}
    status="ERROR" if issues or "ERROR" in values else "FAILED" if "FAILED" in values else "PASSED"
    return status,results,issues
