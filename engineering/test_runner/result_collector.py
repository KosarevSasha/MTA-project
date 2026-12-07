"""Collect bounded, named evidence from a single disposable job."""
import hashlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from engineering.test_runner.profile_catalog import xml_names


class EvidenceError(ValueError):
    pass


def evidence_path(root, name):
    root = Path(root).resolve()
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", name) or name in (".", ".."):
        raise EvidenceError("invalid evidence name")
    path = root / name
    if path.is_symlink() or not path.is_file() or path.resolve().parent != root:
        raise EvidenceError(f"missing or unsafe evidence: {name}")
    return path


def fingerprint(root, name):
    path = evidence_path(root, name)
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            size += len(chunk)
            digest.update(chunk)
    return {"name": name, "size_bytes": size, "sha256": digest.hexdigest()}


def junit(root, name="pytest.xml", *, details=False):
    path = evidence_path(root, name)
    with path.open("rb") as stream:
        raw = stream.read(16 * 1024 * 1024 + 1)
    if len(raw) > 16 * 1024 * 1024 or b"\x00" in raw or re.search(br"<!\s*(DOCTYPE|ENTITY)", raw, re.I):
        raise EvidenceError("unsafe or oversized JUnit")
    try:
        tree = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise EvidenceError("malformed JUnit") from exc
    suites = [tree] if tree.tag == "testsuite" else list(tree) if tree.tag == "testsuites" else []
    if not suites or any(s.tag != "testsuite" for s in suites):
        raise EvidenceError("unsupported JUnit structure")
    totals = dict(tests=0, failures=0, errors=0, skipped=0, cases=0, passed=0)
    violations=[]
    for suite_index,suite in enumerate(suites,1):
        counts = {}
        for key in ("tests", "failures", "errors", "skipped"):
            value = suite.get(key)
            if value is None or not re.fullmatch(r"[0-9]{1,9}", value):
                raise EvidenceError(f"invalid JUnit counter: {key}")
            counts[key] = int(value)
        cases = suite.findall("testcase")
        if len(cases) != len(list(suite.iter("testcase"))):
            raise EvidenceError("nested cases unsupported")
        actual = dict(failures=0, errors=0, skipped=0)
        for case_index,case in enumerate(cases,1):
            marks = [c.tag for c in case if c.tag in ("failure", "error", "skipped")]
            if len(marks) > 1:
                raise EvidenceError("ambiguous testcase outcome")
            if marks:
                actual[{"failure":"failures","error":"errors","skipped":"skipped"}[marks[0]]] += 1
                violations.append(dict(suite=suite_index,case=case_index,classname=case.get("classname",""),name=case.get("name",""),outcome=marks[0],file=name))
        if counts["tests"] != len(cases) or any(counts[k] != actual[k] for k in actual):
            raise EvidenceError("JUnit counters disagree with testcase outcomes")
        for key in counts:
            totals[key] += counts[key]
        totals["cases"] += len(cases)
        totals["passed"] += len(cases) - sum(actual.values())
    if tree.tag == "testsuites":
        for key in ("tests", "failures", "errors", "skipped"):
            value = tree.get(key)
            if value is not None and (not re.fullmatch(r"[0-9]{1,9}", value) or int(value) != totals[key]):
                raise EvidenceError("root counters disagree")
    return (totals,violations) if details else totals


def collect(job, execution, root):
    """Preserve raw execution plus evidence; never infer a successful check."""
    import copy
    facts = {"checks": copy.deepcopy(execution), "files": {}, "issues": [], "pytest": None}
    def add(name):
        try:
            facts["files"][name] = fingerprint(root, name)
        except (EvidenceError, OSError) as exc:
            facts["issues"].append(f"{name}: {exc}")
    for check in job["checks"]:
        record = execution.get(check, {})
        for step in record.get("steps", []):
            if step.get("log") is not None:
                add(step["log"])
    if "pytest" in job["checks"] and execution.get("pytest", {}).get("status") != "NOT_RUN":
        names = xml_names(job)
        iterations=[]
        for name in names:
            add(name)
            try:
                iterations.append(junit(root,name))
            except (EvidenceError, OSError) as exc:
                facts["issues"].append(f"{name}: {exc}")
                iterations.append(None)
        if all(r is not None for r in iterations):
            facts["pytest"]={k:sum(r[k] for r in iterations) for k in iterations[0]}
        if len(names)>1:
            facts["pytest_iterations"]=iterations
    return facts
