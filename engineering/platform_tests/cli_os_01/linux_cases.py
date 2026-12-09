"""CLI-OS-01 Linux stand. Run only on a fresh disposable hosted VM as root."""
import hashlib
import json
import os
import pty
import pwd
import select
import signal
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

CONFIG = Path("/etc/mta")
ROOT = Path("/opt/mta-cli-os-01")
REGISTRY = CONFIG / "mta_authorization.json"
CID = "550e8400-e29b-41d4-a716-446655440000"
ITEM = ["--device-id", "MTA-001", "--product-id", "COLA"]
ENV = ["--environment", "TEST", "--format", "json"]
PREVIEW = ["preview", *ENV, *ITEM]
APPLY = ["apply", *ENV, *ITEM, "--expected-quantity", "7",
         "--expected-revision", "0", "--new-quantity", "4", "--reason-code",
         "OTHER", "--reason", "CLI OS fixture", "--correction-id", CID]
HISTORY = ["history", *ENV, "--correction-id", CID]
USERS = {"mtaoseng": "ENGINEER", "mtaosdev": "DEVELOPER",
         "mtaosop": "OPERATOR", "mtaosoff": "ENGINEER", "mtaosnone": None}
ROWS = []
ACTORS = {}
MEASUREMENTS = {}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def write_json(path, data):
    temporary = path.with_suffix(".new")
    with temporary.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, sort_keys=True)
    temporary.chmod(0o644)
    temporary.replace(path)


def registry(disabled=False):
    users = []
    for name, role in USERS.items():
        if role is None:
            continue
        users.append(dict(operator_id=name, display_name=name,
                          enabled=name != "mtaosoff" and not (disabled and name == "mtaoseng"),
                          role=role, os_identities=[dict(platform="linux", uid=pwd.getpwnam(name).pw_uid)],
                          allowed_environments=["TEST", "DEV"]))
    write_json(REGISTRY, dict(schema_version=1, users=users))


def snapshot(path):
    with closing(sqlite3.connect(path)) as conn:
        tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
        data = {}
        for (name,) in tables:
            quoted = '"' + name.replace('"', '""') + '"'
            rows = conn.execute("SELECT * FROM " + quoted).fetchall()
            data[name] = sorted(rows, key=repr)
        data["__schema__"] = conn.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name").fetchall()
        return data


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=repr).encode()).hexdigest()


def seed(path):
    from mta_project.maintenance import migrations
    with closing(sqlite3.connect(path)) as conn, conn:
        for name in migrations.BASELINE_FILES:
            conn.executescript((migrations.RESOURCE_ROOT / name).read_text(encoding="utf-8"))
        conn.execute("INSERT INTO devices(device_id) VALUES ('MTA-001')")
        conn.execute("INSERT INTO products(product_id) VALUES ('COLA')")
        conn.execute("INSERT INTO inventory VALUES ('MTA-001','COLA',7)")
    migrations.apply_baseline(path, path.with_suffix(".baseline"))
    migrations.apply_pending(path, path.with_suffix(".before"))
    require(migrations.inspect(path) == 10, "Wrong fixture schema")
    path.chmod(0o660)
    os.chown(path, 0, pwd.getpwnam("mtaoseng").pw_gid)
    lock = path.with_name(path.name + ".maintenance.lock")
    lock.touch(exist_ok=True)
    os.chown(lock, 0, pwd.getpwnam("mtaoseng").pw_gid)
    lock.chmod(0o660)


def command(user, args, spoof=False):
    # env -i prevents inherited CI credentials and Python path overrides.
    env = ["PATH=/usr/bin:/bin", "PYTHONUTF8=1", "PYTHONDONTWRITEBYTECODE=1"]
    if spoof:
        env += ["USER=mtaoseng", "LOGNAME=mtaoseng", "SUDO_UID=" + str(pwd.getpwnam("mtaoseng").pw_uid)]
    return ["/usr/sbin/runuser", "-u", user, "--", "/usr/bin/env", "-i", *env,
            str(ROOT / "venv/bin/python"), "-m", "mta_project.cli", "stock-correction", *args]


def execute(user, args, spoof=False):
    result = subprocess.run(command(user, args, spoof), cwd=ROOT, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=30)
    return result.returncode, result.stdout, result.stderr


def revoke_interactive():
    master, slave = pty.openpty()
    process = subprocess.Popen(command("mtaoseng", APPLY), cwd=ROOT, stdin=slave,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    os.close(slave)
    stderr = bytearray()
    try:
        deadline = time.monotonic() + 15
        while b"Confirm correction [y/N]: " not in stderr:
            remaining = deadline - time.monotonic()
            require(remaining > 0, "Confirmation prompt timeout")
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            require(bool(ready), "Confirmation prompt absent")
            chunk = os.read(process.stderr.fileno(), 4096)
            require(bool(chunk), "CLI exited before prompt")
            stderr.extend(chunk)
        registry(disabled=True)
        os.write(master, b"y\n")
        stdout, tail = process.communicate(timeout=20)
        return process.returncode, stdout.decode(), (stderr + tail).decode()
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate(timeout=5)
        os.close(master)
        registry()


def case(ident, user, args, expected, code, *, action=None, spoof=False, mutate=False):
    started = time.monotonic()
    before = snapshot(ROOT / "data/test.db")
    dev_before = snapshot(ROOT / "data/dev.db")
    row = dict(id=ident, actor=user, uid=pwd.getpwnam(user).pw_uid,
               expected=expected, expected_exit=code, before=digest(before))
    try:
        rc, stdout, stderr = action() if action else execute(user, args, spoof)
        row.update(exit_code=rc, stdout=stdout, stderr=stderr)
        result = json.loads(stdout)
        after = snapshot(ROOT / "data/test.db")
        row.update(actual=result["status"], after=digest(after), dev_before=digest(dev_before),
                   dev_after=digest(snapshot(ROOT / "data/dev.db")))
        require(rc == code and result["status"] == expected, "Unexpected CLI result")
        require(snapshot(ROOT / "data/dev.db") == dev_before, "DEV changed")
        if mutate:
            require({k for k in before if before[k] != after[k]} ==
                    {"inventory", "stock_corrections"}, "Unexpected changed tables")
            require(result["operator_id"] == user and result["new_quantity"] == 4
                    and result["new_revision"] == 1, "Incorrect correction result")
            with closing(sqlite3.connect(ROOT / "data/test.db")) as conn:
                require(conn.execute("SELECT quantity,revision FROM inventory").fetchone() ==
                        (4, 1), "Incorrect persisted inventory")
        else:
            require(after == before, "Read or denied operation changed DB")
        if ident in {"OS-11-history", "OS-12"}:
            original = next(r for r in ROWS if r["id"] == "OS-11-apply")
            record = json.loads(original["stdout"])
            require({k: v for k, v in record.items() if k not in {"status", "message"}} ==
                    {k: v for k, v in result.items() if k not in {"status", "message"}},
                    "Original record mismatch")
        row["status"] = "PASSED"
    except Exception as error:
        row.update(status="FAILED", issue=str(error))
    finally:
        row["duration_seconds"] = round(time.monotonic() - started, 6)
        ROWS.append(row)
    return row


def main():
    report = Path(sys.argv[1]).resolve()
    require(sys.platform == "linux" and os.geteuid() == 0, "Linux root provisioning required")
    require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_ENVIRONMENT") ==
            "github-hosted", "Hosted disposable runner required")
    require(not CONFIG.exists() and not CONFIG.is_symlink() and not ROOT.exists()
            and not ROOT.is_symlink(), "Existing installation; stop")
    # Workflow provisions the fixed venv by copying a verified wheel into a
    # root-owned installation after this preflight; see bootstrap contract.
    raise RuntimeError("Bootstrap must call run_cases after creating the fresh stand")


def run_cases(report):
    """Called by the privileged bootstrap only after fresh-VM checks."""
    for name in USERS:
        account = pwd.getpwnam(name)
        require(account.pw_uid != 0, "Privileged actor")
        probe = subprocess.check_output(["/usr/sbin/runuser", "-u", name, "--",
                                        "/usr/bin/env", "-i", str(ROOT / "venv/bin/python"), "-I", "-c",
                                        "import os,json; print(json.dumps([os.getuid(),os.geteuid(),os.getgroups()]))"],
                                        text=True).strip()
        uid, euid, groups = json.loads(probe)
        require(uid == euid == account.pw_uid and 0 not in groups, "Actor UID mismatch")
        ACTORS[name] = dict(uid=uid, euid=euid, groups=groups)
    registry()
    case("OS-01", "mtaoseng", PREVIEW, "preview", 0)
    case("OS-02", "mtaosdev", PREVIEW, "preview", 0)
    case("OS-03", "mtaosop", PREVIEW, "access_denied", 3)
    case("OS-04", "mtaosnone", PREVIEW, "access_denied", 3)
    case("OS-05", "mtaosoff", PREVIEW, "access_denied", 3)
    try:
        REGISTRY.chmod(0o666)
        case("OS-06", "mtaoseng", PREVIEW, "access_denied", 3)
    finally:
        REGISTRY.chmod(0o644)
    try:
        CONFIG.chmod(0o777)
        case("OS-07", "mtaoseng", PREVIEW, "access_denied", 3)
    finally:
        CONFIG.chmod(0o755)
    case("OS-08", "mtaosnone", PREVIEW, "access_denied", 3, spoof=True)
    case("OS-09", "mtaoseng", APPLY, "access_denied", 3, action=revoke_interactive)
    case("OS-10", "mtaoseng", ["preview", "--environment", "PROD", "--format", "json", *ITEM],
         "access_denied", 3)
    case("OS-11-preview", "mtaoseng", PREVIEW, "preview", 0)
    case("OS-11-apply", "mtaoseng", [*APPLY, "--yes"], "applied", 0, mutate=True)
    case("OS-11-history", "mtaoseng", HISTORY, "found", 0)
    case("OS-12", "mtaoseng", [*APPLY, "--yes"], "already_applied", 0)
    # Additional real filesystem checks; no changes to shared system ACLs.
    saved = REGISTRY.with_suffix(".saved")
    REGISTRY.rename(saved)
    try:
        REGISTRY.symlink_to(saved)
        case("FS-01-symlink", "mtaoseng", PREVIEW, "access_denied", 3)
    finally:
        REGISTRY.unlink(missing_ok=True)
        saved.rename(REGISTRY)
    try:
        os.chown(REGISTRY, pwd.getpwnam("mtaoseng").pw_uid, 0)
        case("FS-02-owner", "mtaoseng", PREVIEW, "access_denied", 3)
    finally:
        os.chown(REGISTRY, 0, 0)
    REGISTRY.rename(saved)
    try:
        case("FS-03-missing", "mtaoseng", PREVIEW, "access_denied", 3)
    finally:
        saved.rename(REGISTRY)
    # Cooperative maintenance lock: no waiting expected.
    from mta_project.maintenance.locking import maintenance_lock
    with maintenance_lock(ROOT / "data/test.db"):
        row = case("LOCK-01-maintenance", "mtaoseng", PREVIEW, "storage_error", 4)
    MEASUREMENTS["maintenance_busy_command_seconds"] = row["duration_seconds"]
    # Hold a real SQLite writer transaction, independent of maintenance lock.
    # No mutation: rollback after CLI returns. Replayed APPLY must first obtain
    # BEGIN IMMEDIATE; it cannot report success without acquiring the lock.
    with closing(sqlite3.connect(ROOT / "data/test.db")) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = case("LOCK-02-sqlite-busy", "mtaoseng", [*APPLY, "--yes"],
                       "storage_error", 4)
        finally:
            conn.rollback()
    MEASUREMENTS["sqlite_busy_command_seconds"] = row["duration_seconds"]
    # Measure the target connection only. Schema validation opens its own
    # in-memory reference database; its transactions must not enter this trace.
    # This isolated measurement uses a trusted callback, not OS auth evidence.
    from mta_project.services import stock_correction as sc
    import unittest.mock
    db = ROOT / "data/timing.db"
    seed(db)
    original_connect = sqlite3.connect
    trace = []
    calls = []
    bounds = {}
    target_uri = db.as_uri() + "?mode=rw"

    class TimedCursor(sqlite3.Cursor):
        def execute(self, sql, parameters=()):
            if sql.strip().upper() == "BEGIN IMMEDIATE":
                bounds["begin_started"] = time.monotonic_ns()
                result = super().execute(sql, parameters)
                bounds["begin_returned"] = time.monotonic_ns()
                return result
            return super().execute(sql, parameters)

    class TimedConnection(sqlite3.Connection):
        def cursor(self, *args, **kwargs):
            if args or kwargs:
                raise RuntimeError("Unexpected cursor factory")
            return super().cursor(factory=TimedCursor)

        def __exit__(self, exc_type, exc_value, traceback):
            bounds["exit_started"] = time.monotonic_ns()
            result = super().__exit__(exc_type, exc_value, traceback)
            bounds["exit_returned"] = time.monotonic_ns()
            return result

    def connect(*args, **kwargs):
        name = str(args[0] if args else kwargs.get("database", ""))
        is_target = name == target_uri
        calls.append({"database": name, "target": is_target})
        if not is_target:
            return original_connect(*args, **kwargs)
        connection = original_connect(*args, **kwargs, factory=TimedConnection)
        connection.set_trace_callback(lambda sql: trace.append(
            (time.monotonic_ns(), sql.strip().upper().split(maxsplit=1)[0])))
        return connection

    request = sc.CorrectionRequest(CID, "MTA-001", "COLA", 7, 0, 4,
                                   "OTHER", "Timing fixture")
    with unittest.mock.patch.object(sc.sqlite3, "connect", connect):
        result = sc.apply_correction(lambda action: sc.AuthorizedTarget(
            "timing-fixture", "TEST", db), request)
    starts = [t for t, verb in trace if verb == "BEGIN"]
    commits = [t for t, verb in trace if verb == "COMMIT"]
    rollbacks = [t for t, verb in trace if verb == "ROLLBACK"]
    required = {"begin_started", "begin_returned", "exit_started", "exit_returned"}
    timing_ok = (
        result.status == "applied" and sum(c["target"] for c in calls) == 1
        and len(starts) == len(commits) == 1 and not rollbacks
        and required <= bounds.keys()
    )
    if timing_ok:
        timing_ok = (bounds["begin_started"] <= starts[0] <= bounds["begin_returned"]
                     <= bounds["exit_started"] <= commits[0] <= bounds["exit_returned"])
    with closing(original_connect(db)) as conn:
        persisted = conn.execute("SELECT quantity,revision FROM inventory").fetchone()
        history_count = conn.execute("SELECT COUNT(*) FROM stock_corrections").fetchone()[0]
    timing_ok = timing_ok and persisted == (4, 1) and history_count == 1
    MEASUREMENTS.update({
        "timing_status": result.status,
        "timing_valid": timing_ok,
        "timing_connections": calls,
        "timing_trace": [{"ns": t, "verb": verb} for t, verb in trace],
        "timing_bounds_ns": bounds,
        "timing_persisted_inventory": persisted,
        "timing_history_count": history_count,
        "service_begin_to_commit_trace_seconds": (
            (commits[0] - starts[0]) / 1e9 if timing_ok else None),
        "service_begin_wait_seconds": (
            (bounds["begin_returned"] - bounds["begin_started"]) / 1e9 if timing_ok else None),
        "service_lock_hold_lower_seconds": (
            (bounds["exit_started"] - bounds["begin_returned"]) / 1e9 if timing_ok else None),
        "service_lock_hold_upper_seconds": (
            (bounds["exit_returned"] - bounds["begin_started"]) / 1e9 if timing_ok else None),
        "trace_note": "Target connection only. BEGIN call duration includes acquisition and overhead. Lower/upper bounds bracket acquisition-to-release for this uncontended transaction; not exact SQLite internal lock timestamps.",
    })
    passed = len(ROWS) == 19 and all(row["status"] == "PASSED" for row in ROWS) and timing_ok
    write_json(report, dict(version=1, platform="linux", cases=ROWS,
                            actors=ACTORS, measurements=MEASUREMENTS,
                            status="PASSED" if passed else "FAILED"))
    return 0 if passed else 1


if __name__ == "__main__":
    main()
