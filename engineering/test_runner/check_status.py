"""Explicit per-check outcomes for terminal jobs, without guessing execution."""
STATES=("PASSED","FAILED","ERROR","NOT_RUN")

def check_summary(job, records, *, skipped=False):
    """Only independently verified records establish individual outcomes.
    A skipped GitHub job establishes non-execution, provided evidence agrees.
    """
    result={}
    verified=[r for r in records if isinstance(r,dict) and
              isinstance(r.get("artifact"),dict) and r["artifact"].get("verified") is True]
    for name in job["checks"]:
        if len(verified)==1 and len(records)==1:
            r=verified[0]
            validation=r.get("validation")
            status=validation.get("checks",{}).get(name) if isinstance(validation,dict) else None
            if status in STATES and not skipped:
                result[name]={"status":status,"reason":"verified worker validation"}
                continue
            if r.get("execution_started") is False and not skipped:
                result[name]={"status":"NOT_RUN","reason":"verified worker did not enter executor"}
                continue
        if skipped and not records:
            result[name]={"status":"NOT_RUN","reason":"GitHub confirms job skipped"}
        else:
            result[name]={"status":"ERROR","reason":"execution outcome unconfirmed"}
    return result
