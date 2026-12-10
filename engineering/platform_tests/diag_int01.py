"""DIAG-INT-01: isolated real HTTP/SQLite coexistence and safe path probes."""
import concurrent.futures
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
base="http://127.0.0.1:18762"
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
    # Constructor-only probes: never open SQLite at a known overlapping path.
    def refused(path,operational):
        try:
            DiagnosticStore(path,operational)
        except DiagnosticStorageError:
            return
        raise AssertionError("Unsafe path accepted")
    check("INT01-01 same main refused",lambda:refused(op,op))
    check("INT01-02 diagnostic main vs operational sidecar",lambda:refused(Path(str(op)+"-wal"),op))
    check("INT01-03 diagnostic journal vs operational main",lambda:refused(root/"collision",root/"collision-journal"))
    def sidecar_probe():
        alias=root/"alias.db"
        Path(str(alias)+"-journal").hardlink_to(op)
        refused(alias,op)
    check("INT01-04 diagnostic sidecar hardlink vs operational main",sidecar_probe)
    salt=b"int01-test-salt"
    password="int01-test-only"
    digest=hashlib.pbkdf2_hmac("sha256",password.encode(),salt,200000).hex()
    env=dict(os.environ,MTA_DB_PATH=str(op),MTA_DIAG_DB_PATH=str(diag),MTA_DIAG_ENVIRONMENT="TEST",
             MTA_DEVICE_KEYS=json.dumps({"MTA-001":key}),MTA_ADMIN_PASSWORD_HASH=f"pbkdf2_sha256$200000${salt.hex()}${digest}",MTA_SESSION_SECRET="s"*48,MTA_HTTPS="0")
    with (out/"server.log").open("wb") as log:
        proc=subprocess.Popen([sys.executable,"-m","uvicorn","mta_project.mta_server:app","--host","127.0.0.1","--port","18762"],env=env,stdout=log,stderr=log)
        try:
            for _ in range(150):
                if proc.poll() is not None: raise RuntimeError("Server exited")
                try:
                    urllib.request.urlopen(base+"/login",timeout=1).close()
                    break
                except OSError: time.sleep(.1)
            else: raise RuntimeError("Startup timeout")
            opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            opener.open(urllib.request.Request(base+"/login",data=urllib.parse.urlencode({"username":"admin","password":password}).encode(),headers={"Content-Type":"application/x-www-form-urlencoded","Origin":base}),timeout=10).close()
            def stock():
                with closing(sqlite3.connect(op)) as c:
                    return c.execute("SELECT quantity FROM inventory WHERE device_id='MTA-001' AND product_id='COLA'").fetchone()[0]
            def events():
                with closing(sqlite3.connect(diag)) as c:
                    return c.execute("SELECT diag_seq FROM diag_events ORDER BY diag_seq").fetchall()
            def read():
                return request("/api/v1/diagnostics/MTA-001/boots/"+boot+"/events?limit=500",opener=opener)
            def coexist():
                assert load(20)[0]==200
                assert post(1)[0]==200
                assert stock()==20
                assert sell()[0]==200
                assert stock()==19 and events()==[(1,)]
            check("INT01-05 real commercial and diagnostic coexistence",coexist)
            def replay():
                status,ack=post(1)
                assert status==200 and ack["duplicates"]==1 and events()==[(1,)]
                changed=packet(1)
                changed["events"][0]["data"]["http_code"]=503
                assert request("/api/v1/diagnostics",changed)[0]==409
                assert events()==[(1,)] and stock()==19
            check("INT01-06 replay and conflict isolation",replay)
            def concurrent_case():
                def writer():
                    return [post(i)[0] for i in range(2,22)]
                def reader():
                    return [read()[0] for _ in range(20)]
                def commercial():
                    return [sell()[0] for _ in range(5)]
                with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                    futures=[pool.submit(f) for f in (writer,reader,commercial)]
                    for f in futures: assert all(s==200 for s in f.result(timeout=90))
                assert stock()==14 and events()==[(i,) for i in range(1,22)]
                status,payload=read()
                assert status==200 and [e["diag_seq"] for e in payload["events"]]==list(range(1,22))
            check("INT01-07 concurrent writer reader commercial sales",concurrent_case)
            def locked():
                with closing(sqlite3.connect(diag,timeout=1)) as c, c:
                    c.execute("BEGIN IMMEDIATE")
                    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                        d=pool.submit(post,22)
                        commercial=pool.submit(sell)
                        assert commercial.result(timeout=10)[0]==200
                        assert d.result(timeout=10)[0]==503
                    c.rollback()
                assert stock()==13 and events()==[(i,) for i in range(1,22)]
                assert post(22)[0]==200
            check("INT01-08 diagnostic lock failure and recovery",locked)
            def remote():
                status,payload=request("/api/v1/monitor/MTA-001",opener=opener)
                assert status==200 and any(x["product_id"]=="COLA" and x["quantity"]==13 for x in payload["inventory"])
                status,payload=request("/api/v1/diagnostics/MTA-001/snapshot",opener=opener)
                assert status==200 and payload["snapshot"]["data"]["local_stock"]==7
            check("INT01-09 independent remote and local stock",remote)
            def integrity():
                for path in (op,diag):
                    with closing(sqlite3.connect(path)) as c:
                        assert c.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
                        assert not c.execute("PRAGMA foreign_key_check").fetchall()
                assert inspect(op)==schema
            check("INT01-10 both DB integrity and schema",integrity)
        finally:
            proc.terminate()
            try: proc.wait(timeout=5)
            except subprocess.TimeoutExpired: proc.kill();proc.wait()
    report={"schema":schema,"passed":passed,"failed":failed,"expected":10,
            "cleanup":"PENDING","outcome":"FAILED"}
    (out/"integration.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report),flush=True)
# TemporaryDirectory has exited successfully. Never suppress cleanup errors.
assert not root.exists(), "Temporary directory still exists after cleanup"
report["cleanup"]="PASSED"
report["outcome"]="PASSED" if len(passed)==10 else "FAILED"
(out/"integration.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
print("PASS INT01-CLEANUP temporary directory removed",flush=True)
print(json.dumps(report),flush=True)
sys.exit(0 if report["outcome"]=="PASSED" else 1)
