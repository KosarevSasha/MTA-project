"""Independent acceptance checks for DEV-04 command evidence."""
from engineering.test_runner.result_collector import fingerprint, junit, EvidenceError
from engineering.test_runner.profile_catalog import xml_names


def validate(job, facts, root):
    outcomes, issues = {}, list(facts["issues"])
    checks = facts["checks"]
    if set(checks) != set(job["checks"]):
        issues.append("execution checks differ from plan")
    damaged=set()
    for name, saved in facts["files"].items():
        try:
            if fingerprint(root, name) != saved:
                damaged.add(name)
                issues.append(f"evidence changed: {name}")
        except (EvidenceError, OSError) as exc:
            damaged.add(name)
            issues.append(str(exc))
    for check in job["checks"]:
        record = checks.get(check, {})
        steps = record.get("steps", [])
        status = "ERROR"
        if record.get("status") == "NOT_RUN":
            if steps or record.get("reason")!="deadline exhausted":
                outcomes[check]="ERROR"
                issues.append(f"{check}: unconfirmed non-execution")
            else:
                outcomes[check]="NOT_RUN"
            continue
        required = [f"{check}-1.log"]
        if check == "pytest":
            required = [f"pytest-{i+1}.log" for i in range(len(xml_names(job)))]
        if check == "wheel_smoke":
            required.append("wheel-smoke.log")
        if len(steps) != len(required):
            issues.append(f"{check}: incomplete command evidence")
        elif any(s.get("log") != name or (name not in facts["files"] or name in damaged)
                 for s, name in zip(steps, required)):
            issues.append(f"{check}: missing command log")
        elif any(s.get("status") != "COMPLETED" or type(s.get("exit_code")) is not int for s in steps):
            issues.append(f"{check}: command not completed")
        elif check == "wheel_smoke" and steps[0]["exit_code"] != 0:
            issues.append("wheel build did not complete successfully")
        else:
            code = steps[-1]["exit_code"]
            if check == "pytest":
                try:
                    names=xml_names(job)
                    iterations=[junit(root,name) for name in names]
                    totals={k:sum(r[k] for r in iterations) for k in iterations[0]}
                    if totals!=facts["pytest"] or any(name not in facts["files"] or name in damaged for name in names):
                        raise EvidenceError("missing or inconsistent collected JUnit")
                    if len(names)>1 and iterations!=facts.get("pytest_iterations"):
                        raise EvidenceError("iteration counters disagree")
                    acc=job["acceptance"]
                    iteration_outcomes=[]
                    for counts,step in zip(iterations,steps):
                        exit_code=step["exit_code"]
                        count_ok=(counts["tests"]==acc["expected_tests"] if "expected_tests" in acc
                                  else counts["tests"]>=acc["min_tests"])
                        limits_ok=all(counts[k]<=acc["max_"+k] for k in ("failures","errors","skipped"))
                        if exit_code not in (0,1) or (exit_code==0 and (counts["failures"] or counts["errors"])) or (exit_code==1 and not (counts["failures"] or counts["errors"])):
                            issues.append("pytest exit code inconsistent or infrastructure error")
                            iteration_outcomes.append("ERROR")
                        else:
                            iteration_outcomes.append("PASSED" if exit_code==0 and count_ok and limits_ok and counts["tests"]>0 else "FAILED")
                    status="ERROR" if "ERROR" in iteration_outcomes else "FAILED" if "FAILED" in iteration_outcomes else "PASSED"
                except (EvidenceError, OSError) as exc:
                    issues.append(str(exc))
            elif code in (0, 1):
                status = "PASSED" if code == 0 else "FAILED"
            else:
                issues.append(f"{check}: unexpected exit code {code}")
            if record.get("status") not in ("PASSED", "FAILED") or (status == "PASSED" and record.get("status") != "PASSED"):
                status = "ERROR"
                issues.append(f"{check}: inconsistent executor status")
        outcomes[check] = status
    values = set(outcomes.values())
    if issues or values & {"ERROR","NOT_RUN"} or not outcomes:
        final = "ERROR"
    elif "FAILED" in values:
        final = "FAILED"
    else:
        final = "PASSED"
    return {"status": final, "checks": outcomes, "issues": issues, "pytest": facts["pytest"]}
