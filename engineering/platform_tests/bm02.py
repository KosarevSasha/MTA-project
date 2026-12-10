"""BM-02: actual Chromium against actual diagnostic HTTP and SQLite."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

OUT = Path(os.environ["BM_EVIDENCE"]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
password = "bm02-test-only"
salt = b"bm02-test-salt"
digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200000).hex()
key = "b" * 40
boot1, boot2 = str(uuid.uuid4()), str(uuid.uuid4())
results = []
errors = []
base = "http://127.0.0.1:18761"

def check(name, fn):
    fn()
    results.append(name)
    print("PASS", name, flush=True)

def post(boot, uptime, state, events, **fields):
    packet = dict(protocol_version=1, device_id="MTA-001", firmware_version="BM02",
                  boot_id=boot, dropped_events=0, reset_reason="POWERON",
                  snapshot=dict(uptime_ms=uptime, state=state, **fields), events=events)
    req = urllib.request.Request(base + "/api/v1/diagnostics",
                                 data=json.dumps(packet).encode(),
                                 headers={"Content-Type": "application/json", "X-MTA-Key": key})
    with urllib.request.urlopen(req, timeout=5) as response:
        assert json.load(response)["status"] == "accepted"

def event(seq, source, code, data, level="INFO"):
    return dict(diag_seq=seq, uptime_ms=seq, occurred_at=None, source=source,
                level=level, event_code=code, data=data)

with tempfile.TemporaryDirectory() as tmp, (OUT / "server.log").open("wb") as log:
    env = dict(os.environ, MTA_DB_PATH=str(Path(tmp)/"absent-operational.db"),
               MTA_DIAG_DB_PATH=str(Path(tmp)/"diag.db"), MTA_DIAG_ENVIRONMENT="TEST",
               MTA_DEVICE_KEYS=json.dumps({"MTA-001": key}), MTA_HTTPS="0",
               MTA_ADMIN_PASSWORD_HASH=f"pbkdf2_sha256$200000${salt.hex()}${digest}",
               MTA_SESSION_SECRET="s"*48)
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "mta_project.mta_server:app",
                               "--host","127.0.0.1","--port","18761"], env=env, stdout=log, stderr=log)
    try:
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError("Server exited")
            try:
                urllib.request.urlopen(base+"/login",timeout=1).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError("Server startup timeout")
        # A dense journal and a separate boot with integers beyond JS safe range.
        for start in range(1, 132, 16):
            events = [event(i, "NETWORK", "HTTP_RESULT", {"http_code":503 if i%2 else 200},
                            "WARN" if i%2 else "INFO") for i in range(start,min(start+16,132))]
            post(boot1,200,"IDLE",events,local_stock=8)
        big = 9007199254740993
        post(boot2,big,"WAIT_PAYMENT",[event(big,"SYSTEM","BOOT",{"reset_reason":"POWERON"})],
             local_stock=0,uart_good_frames=big,motor_command=False)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            ctx = browser.new_context(accept_downloads=True, permissions=["clipboard-read","clipboard-write"])
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.set_default_timeout(12000)
            expect.set_options(timeout=12000)
            responses=[]
            def record_response(response):
                if "/api/v1/diagnostics/" in response.url:
                    responses.append(response)
            page.on("response",record_response)
            def seqs():
                return page.locator("#events tr td:first-child").all_text_contents()
            def journal(expected, boot, after, through, level=None):
                # Await matching response AND exact rendered rows; no navigation-idle
                # assumption. The old status text can survive a view change.
                from urllib.parse import urlparse, parse_qs
                def matching(response):
                    parsed=urlparse(response.url)
                    q=parse_qs(parsed.query)
                    return (response.status==200 and
                            parsed.path.endswith("/boots/"+boot+"/events") and
                            q.get("after_seq")==[str(after)] and
                            (level is None or q.get("level")==[level]))
                page.wait_for_function(
                    "(expected) => JSON.stringify(Array.from(document.querySelectorAll('#events tr td:first-child'), x=>x.textContent)) === JSON.stringify(expected)",
                    arg=[str(i) for i in expected], timeout=12000)
                candidates=[x for x in responses if matching(x)]
                assert candidates, "No matching successful journal response"
                payload=candidates[-1].json()
                assert [e["diag_seq"] for e in payload["events"]]==expected
                assert payload["through_seq"]==through
                assert seqs()==[str(i) for i in expected]
                expect(page.locator("#metadata")).to_contain_text(boot)
                expect(page.locator("#page-info")).to_contain_text(str(through))
                expect(page.locator("#status")).to_contain_text("Данные прочитаны")
                print(f"Journal verified: boot={boot} after={after} through={through} count={len(expected)}",flush=True)
            def select_boot(boot):
                page.locator("#boot").select_option(boot)
            def refresh():
                page.locator("#refresh").click()
            try:
                page.goto(base+"/monitor/engineering")
                page.locator('input[name="username"]').fill("admin")
                page.locator('input[name="password"]').fill(password)
                page.locator('button[type="submit"]').click()
                expect(page).to_have_url(base+"/monitor")
                page.locator('a[href="/monitor/engineering"]').click()
                expect(page.locator("#machine")).to_have_text("WAIT_PAYMENT")
                page.locator("#auto").uncheck()
                journal([big],boot2,big-100,big)
                def exact():
                    assert seqs()==[str(big)],seqs()
                    expect(page.locator("#metadata")).to_contain_text(str(big))
                    expect(page.locator("#groups")).to_contain_text(str(big))
                    assert str(big) in page.locator("#serial").input_value()
                    with page.expect_download() as download:
                        page.locator("#export").click()
                    payload=json.loads(download.value.path().read_text(encoding="utf-8"))
                    assert payload["events"][0]["diag_seq"]==big
                    assert payload["snapshot"]["uptime_ms"]==big
                check("BM02-01 exact 64-bit DOM and export",exact)
                select_boot(boot1)
                def tail():
                    journal(list(range(32,132)),boot1,31,131)
                check("BM02-02 latest 100 sequence numbers",tail)
                page.locator("#after").fill("0")
                page.locator("#after").press("Tab")
                def first():
                    journal(list(range(1,101)),boot1,0,131)
                    expect(page.locator("#next")).to_be_enabled()
                check("BM02-03 first page and cursor",first)
                # Insert after capturing high-water mark; next page must not include it.
                post(boot1,201,"IDLE",[event(132,"NETWORK","HTTP_RESULT",{"http_code":200})],local_stock=8)
                page.locator("#next").click()
                def second():
                    journal(list(range(101,132)),boot1,100,131)
                    expect(page.locator("#next")).to_be_disabled()
                    expect(page.locator("#page-info")).to_contain_text("131")
                check("BM02-04 bounded next page despite new arrival",second)
                page.locator("#after").fill("0")
                page.locator("#after").press("Tab")
                page.locator("#level").select_option("WARN")
                def severity():
                    journal(list(range(1,132,2)),boot1,0,132,"WARN")
                    assert all(v=="WARN" for v in page.locator("#events tr td:nth-child(6)").all_text_contents())
                check("BM02-05 severity filter",severity)
                def copy():
                    value=page.locator("#serial").input_value()
                    assert value and "[WARN]" in value
                    page.locator("#copy").click()
                    expect(page.locator("#status")).to_have_text("Текст страницы скопирован")
                    assert page.evaluate("navigator.clipboard.readText()")==value
                check("BM02-06 actual clipboard",copy)
                # With auto disabled, no diagnostic snapshot requests for a full interval.
                settled_after_copy = page.locator("#machine").inner_text()
                requests=[]
                def record(req):
                    if "/api/v1/diagnostics/MTA-001/snapshot" in req.url:
                        requests.append(req.url)
                page.on("request",record)
                post(boot1,202,"DISPENSING",[],local_stock=7,motor_command=True)
                page.wait_for_timeout(6000)
                def paused():
                    assert not requests,requests
                    assert page.locator("#machine").inner_text()==settled_after_copy
                check("BM02-07 pause stops polling",paused)
                # Let the real server receipt timestamp age, not a mocked timestamp.
                page.wait_for_timeout(5200)
                refresh()
                def stale():
                    journal(list(range(1,132,2)),boot1,0,132,"WARN")
                    expect(page.locator("#freshness")).to_contain_text("stale")
                    expect(page.locator("#machine")).to_have_text("DISPENSING")
                check("BM02-08 stale receipt explicitly marked",stale)
                page.locator("#level").select_option("")
                journal(list(range(1,101)),boot1,0,132)
                def rapid():
                    page.locator("#boot").select_option(boot2)
                    page.locator("#boot").select_option(boot1)
                    page.locator("#boot").select_option(boot2)
                    journal([big],boot2,big-100,big)
                    expect(page.locator("#machine")).to_have_text("WAIT_PAYMENT")
                    expect(page.locator("#local-stock")).to_have_text("0")
                    assert seqs()==[str(big)],seqs()
                check("BM02-09 rapid boot selection final view",rapid)
                # Switch to an unknown device, then recover.
                page.locator("#device").fill("MTA-UNKNOWN")
                page.locator("#apply-device").click()
                def empty():
                    expect(page.locator("#status")).to_contain_text("Диагностических загрузок пока нет")
                    expect(page.locator("#machine")).to_have_text("— (нет данных)")
                    expect(page.locator("#events tr")).to_have_count(0)
                check("BM02-10 unknown device clears previous data",empty)
                page.locator("#device").fill("MTA-001")
                page.locator("#apply-device").click()
                journal([big],boot2,big-100,big)
                expect(page.locator("#machine")).to_have_text("WAIT_PAYMENT")
                page.screenshot(path=str(OUT/"monitor.png"),full_page=True)
                # Remove the actual operator cookie; server must deny the next request.
                ctx.clear_cookies()
                page.locator("#auto").check()
                def expired():
                    expect(page.locator("#status")).to_contain_text("Сессия истекла",timeout=12000)
                    expect(page.locator("#machine")).to_have_text("— (нет данных)")
                    expect(page.locator("#auto")).not_to_be_checked()
                    expect(page.locator("#events tr")).to_have_count(0)
                check("BM02-11 actual session loss",expired)
                assert not errors,errors
                results.append("BM02-12 no uncaught JavaScript errors")
                print("PASS BM02-12 no uncaught JavaScript errors",flush=True)
            finally:
                page.screenshot(path=str(OUT/"final.png"),full_page=True)
                browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
        report={"passed":results,"js_errors":errors,"expected":12,
                "outcome":"PASSED" if len(results)==12 and not errors else "FAILED"}
        (OUT/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
        print(json.dumps(report),flush=True)
