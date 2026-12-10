"""DIAG-INT-02: isolated SQLite capacity and restart recovery."""
import hashlib
import http.cookiejar
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import closing
from pathlib import Path
from mta_project.storage.diagnostic import DiagnosticStore, DiagnosticStorageError
from mta_project.maintenance.migrations import apply_baseline, inspect
sys.path.insert(0,str(Path.cwd()/"tests"))
from schema_fixtures import migrate_to_six, migrate_to_eight

out=Path(os.environ["INT_EVIDENCE"]).resolve()
out.mkdir(parents=True,exist_ok=True)
schema=int(sys.argv[1])
key="i"*40
base="http://127.0.0.1:18763"
boot=str(uuid.uuid4())
passed=[]
failed=[]
def check(name,fn):
    try:
        fn()
        passed.append(name)
        print("PASS",name,flush=True)
    except Exception as e:
        failed.append({"name":name,"error":repr(e)})
        print("FAIL",name,repr(e),flush=True)
def require(value):
    assert value
def request(path,body=None,opener=None):
    data=None if body is None else json.dumps(body).encode()
    req=urllib.request.Request(base+path,data=data,headers={"Content-Type":"application/json","X-MTA-Key":key})
    try:
        with (opener.open(req,timeout=10) if opener else urllib.request.urlopen(req,timeout=10)) as res:
            return res.status,json.load(res)
    except urllib.error.HTTPError as e:
        with closing(e):
            return e.code,json.load(e)
def packet(seq, state="IDLE"):
    return dict(protocol_version=1,device_id="MTA-001",firmware_version="INT01",boot_id=boot,dropped_events=0,
        snapshot={"uptime_ms":seq,"state":state,"local_stock":7},
        events=[dict(diag_seq=seq,uptime_ms=seq,occurred_at=None,source="NETWORK",level="INFO",event_code="HTTP_RESULT",data={"http_code":200})])
def post(seq):
    return request("/api/v1/diagnostics",packet(seq))
def sale(kind,data):
    from datetime import UTC,datetime
    return request("/api/v1/device/events",dict(event_id=str(uuid.uuid4()),device_id="MTA-001",event_type=kind,
        session_id=str(uuid.uuid4()) if kind=="SALE" else None,created_at=datetime.now(UTC).isoformat(),data=data))
def load(n):
    return sale("LOAD",{"product_id":"COLA","quantity":n})
def sell():
    return sale("SALE",{"product_id":"COLA","price":150,"payment":"SUCCESS","dispense":"SUCCESS"})
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    op=root/"commercial.db"
    diag=root/"diagnostic.db"
    with closing(sqlite3.connect(op)) as conn, conn:
        for name in ("mta_schema.sql","mta_errors.sql"):
            conn.executescript(Path(name).read_text(encoding="utf-8"))
        conn.execute("INSERT INTO products(product_id,name) VALUES ('COLA','Cola')")
        conn.execute("INSERT INTO devices(device_id,name) VALUES ('MTA-001','Test')")
        conn.execute("INSERT INTO inventory(device_id,product_id,quantity) VALUES ('MTA-001','COLA',0)")
    apply_baseline(op,root/"backup1.db")
    (migrate_to_six if schema==6 else migrate_to_eight)(op,root/"backup2.db")
    assert inspect(op)==schema
    # Test-only entrypoint injects a smaller real SQLite main-file ceiling.
    # No changes to production code, protocol, SQLite or error handling.
    entry=root/"bench_entry.py"
    entry.write_text(
        "from mta_project.api import diagnostic\n"
        "from mta_project.storage.diagnostic import DiagnosticStore\n"
        "import os\n"
        "diagnostic.DiagnosticStore = lambda path, operational_path: DiagnosticStore(path, operational_path, limit=int(os.environ['BENCH_DIAG_LIMIT']))\n"
        "from mta_project.mta_server import app\n",encoding="utf-8")
    compile(entry.read_text(encoding="utf-8"), str(entry), "exec")
    salt=b"int02-test-salt"
    password="int02-test-only"
    digest=hashlib.pbkdf2_hmac("sha256",password.encode(),salt,200000).hex()
    env=dict(os.environ,MTA_DB_PATH=str(op),MTA_DIAG_DB_PATH=str(diag),MTA_DIAG_ENVIRONMENT="TEST",
             MTA_DEVICE_KEYS=json.dumps({"MTA-001":key}),MTA_ADMIN_PASSWORD_HASH=f"pbkdf2_sha256$200000${salt.hex()}${digest}",MTA_SESSION_SECRET="s"*48,MTA_HTTPS="0")
    def start(limit,label):
        log=(out/f"server-{label}.log").open("wb")
        try:
            proc=subprocess.Popen([sys.executable,"-m","uvicorn","bench_entry:app","--app-dir",str(root),"--host","127.0.0.1","--port","18763"],env=dict(env,BENCH_DIAG_LIMIT=str(limit)),stdout=log,stderr=log)
        finally:
            log.close()
        try:
            for _ in range(150):
                if proc.poll() is not None: raise RuntimeError("Server exited")
                try:
                    urllib.request.urlopen(base+"/login",timeout=1).close()
                    return proc
                except OSError: time.sleep(.1)
            raise RuntimeError("Startup timeout")
        except BaseException:
            stop(proc)
            raise
    def stop(proc):
        proc.terminate()
        try: proc.wait(timeout=5)
        except subprocess.TimeoutExpired: proc.kill();proc.wait()
    def login():
        opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        opener.open(urllib.request.Request(base+"/login",data=urllib.parse.urlencode({"username":"admin","password":password}).encode(),headers={"Content-Type":"application/x-www-form-urlencoded","Origin":base}),timeout=10).close()
        return opener
    def dump():
        with closing(sqlite3.connect(diag)) as c:
            return {t:c.execute(f"SELECT * FROM {t} ORDER BY 1,2"+(",3" if t=="diag_events" else "")).fetchall() for t in ("diag_boots","diag_snapshots","diag_events")}
    def stock():
        with closing(sqlite3.connect(op)) as c:
            return c.execute("SELECT quantity FROM inventory WHERE device_id='MTA-001' AND product_id='COLA'").fetchone()[0]
    def batch(first):
        p=packet(first+15)
        p["events"]=[packet(i)["events"][0] for i in range(first,first+16)]
        return p
    def put(p):
        return request("/api/v1/diagnostics",p)
    def run_checks():
        limit=65536
        proc=start(limit,"small")
        rejected=None
        last=None
        preserved=None
        try:
            opener=login()
            assert load(10)[0]==200
            assert put(packet(1))[0]==200
            check("INT02-01 initial valid write",lambda:require(len(dump()["diag_events"])==1 and stock()==10))
            for first in range(2,8194,16):
                before=dump()
                p=batch(first)
                status,ack=put(p)
                if status==503:
                    rejected=p
                    preserved=before
                    break
                assert status==200 and ack["inserted"]==16 and ack["accepted_sequences"]==list(range(first,first+16))
                last=p
            assert rejected is not None and last is not None and preserved is not None,"Capacity not reached within bounded workload"
            check("INT02-02 actual ceiling and no successful ACK",lambda:require(diag.stat().st_size<=limit and put(rejected)[0]==503))
            check("INT02-03 failed batch atomic and old data preserved",lambda:require(dump()==preserved))
            print("CAPACITY",json.dumps({"limit":limit,"file_bytes":diag.stat().st_size,"stored_events":len(preserved["diag_events"]),"first_rejected":rejected["events"][0]["diag_seq"]}),flush=True)
            def readable():
                status,data=request("/api/v1/diagnostics/MTA-001/boots/"+boot+"/events?limit=100",opener=opener)
                assert status==200 and data["events"][0]["diag_seq"]==1
                status,data=request("/api/v1/diagnostics/MTA-001/snapshot",opener=opener)
                assert status==200 and data["snapshot"]["uptime_ms"]==last["snapshot"]["uptime_ms"]
            check("INT02-04 full store remains readable",readable)
            check("INT02-05 commercial sale while full",lambda:require(sell()[0]==200 and stock()==9 and dump()==preserved))
        finally:
            stop(proc)
        proc=start(limit,"restart-full")
        try:
            check("INT02-06 restart full store preserves data",lambda:require(dump()==preserved and put(rejected)[0]==503 and dump()==preserved))
            check("INT02-07 commercial operation after restart",lambda:require(sell()[0]==200 and stock()==8))
        finally:
            stop(proc)
        # Explicit test-only ceiling increase; no deletion or mutation of old rows.
        proc=start(262144,"restart-expanded")
        try:
            def recover():
                assert dump()==preserved
                status,ack=put(rejected)
                assert status==200 and ack["inserted"]==16
                current=dump()
                assert current["diag_events"][:len(preserved["diag_events"])]==preserved["diag_events"]
                assert len(current["diag_events"])==len(preserved["diag_events"])+16
            check("INT02-08 expanded bench capacity accepts exact rejected packet",recover)
            def replay():
                before=dump()
                status,ack=put(rejected)
                assert status==200 and ack["duplicates"]==16 and ack["inserted"]==0
                after=dump()
                assert before["diag_events"]==after["diag_events"] and before["diag_snapshots"]==after["diag_snapshots"]
            check("INT02-09 accepted replay no duplicates",replay)
            def integrity():
                for path in (op,diag):
                    with closing(sqlite3.connect(path)) as c:
                        assert c.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
                        assert not c.execute("PRAGMA foreign_key_check").fetchall()
                assert inspect(op)==schema and stock()==8
            check("INT02-10 both databases integrity and stock",integrity)
        finally:
            stop(proc)
    try:
        run_checks()
    finally:
        report={"schema":schema,"passed":passed,"failed":failed,"expected":10,"cleanup":"PENDING","outcome":"FAILED"}
        (out/"capacity.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
assert not root.exists()
report["cleanup"]="PASSED"
report["outcome"]="PASSED" if len(passed)==10 else "FAILED"
(out/"capacity.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
print("PASS INT02-CLEANUP",flush=True)
print(json.dumps(report),flush=True)
sys.exit(0 if report["outcome"]=="PASSED" else 1)
