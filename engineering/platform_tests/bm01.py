"""BM-01: actual Chromium against actual diagnostic HTTP and SQLite."""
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
password = "bm01-test-only"
salt = b"bm01-test-salt"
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
    packet = dict(protocol_version=1, device_id="MTA-001", firmware_version="BM01",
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
        post(boot1, 100, "IDLE", [event(1,"SYSTEM","BOOT",{"reset_reason":"POWERON"})], local_stock=8)
        post(boot2, 200, "WAIT_PAYMENT", [
            event(1,"SYSTEM","BOOT",{"reset_reason":"POWERON"}),
            event(2,"PAYMENT","ACK_OK",{"command":"START_PICTURE"}),
            event(3,"NETWORK","HTTP_RESULT",{"http_code":503},"WARN")],
            local_stock=0, motor_command=False, inputs={"TRAY":False},
            gpio_levels={"TRAY":True}, uart_good_frames=0, payment_state="STARTING")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            ctx = browser.new_context(accept_downloads=True)
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.set_default_timeout(12000)
            try:
                page.goto(base+"/monitor/engineering")
                check("BM01-01 unauthenticated redirect", lambda: expect(page).to_have_url(base+"/login"))
                page.locator('input[name="username"]').fill("admin")
                page.locator('input[name="password"]').fill(password)
                page.locator('button[type="submit"]').click()
                expect(page).to_have_url(base+"/monitor")
                page.locator('a[href="/monitor/engineering"]').click()
                check("BM01-02 actual login and page", lambda: expect(page.locator("#machine")).to_have_text("WAIT_PAYMENT"))
                page.locator("#auto").uncheck()
                expect(page.locator("#status")).to_contain_text("Данные прочитаны")
                def snapshot():
                    expect(page.locator("#local-stock")).to_have_text("0")
                    expect(page.locator("#groups")).to_contain_text("false")
                    expect(page.locator("#groups")).to_contain_text("нет данных")
                    expect(page.locator("#remote-stock")).to_contain_text("недоступен")
                    expect(page.locator("#freshness")).to_contain_text("Получено UTC")
                check("BM01-03 missing vs zero, raw state and remote unavailable", snapshot)
                check("BM01-04 journal", lambda: expect(page.locator("#events tr")).to_have_count(3))
                page.locator("#source").select_option("PAYMENT")
                check("BM01-05 source filter", lambda: expect(page.locator("#events tr")).to_have_count(1))
                expect(page.locator("#serial")).to_have_value(__import__("re").compile(r"ACK_OK"))
                def export():
                    with page.expect_download() as download:
                        page.locator("#export").click()
                    path = download.value.path()
                    data = json.loads(path.read_text(encoding="utf-8"))
                    assert data["boot"]["boot_id"] == boot2
                    assert len(data["events"]) == 1 and data["events"][0]["source"] == "PAYMENT"
                    (OUT/"export.json").write_text(json.dumps(data,indent=2),encoding="utf-8")
                check("BM01-06 actual JSON download", export)
                page.locator("#source").select_option("")
                page.locator("#boot").select_option(boot1)
                check("BM01-07 historical boot", lambda: expect(page.locator("#machine")).to_have_text("IDLE"))
                expect(page.locator("#local-stock")).to_have_text("8")
                page.locator("#boot").select_option(boot2)
                expect(page.locator("#machine")).to_have_text("WAIT_PAYMENT")
                post(boot2,300,"DISPENSING",[event(4,"STATE","CHANGED",{"from":"WAIT_PAYMENT","to":"DISPENSING"})],local_stock=0,motor_command=True)
                with page.expect_response(lambda response: "/api/v1/monitor/MTA-001" in response.url, timeout=12000):
                    page.locator("#refresh").click()
                check("BM01-08 manual refresh", lambda: expect(page.locator("#machine")).to_have_text("DISPENSING"))
                def automatic():
                    # Complete the preceding request chain before starting the timer.
                    page.wait_for_function("() => !document.hidden")
                    expect(page.locator("#events tr")).to_have_count(4)
                    # Observe completion of the manual refresh, including remote stock.
                    page.wait_for_function("() => document.querySelector('#status').textContent.includes('Данные прочитаны')")
                    post(boot2,400,"SUCCESS",[event(5,"STATE","CHANGED",{"from":"DISPENSING","to":"SUCCESS"})],local_stock=0,motor_command=False)
                    started = time.monotonic()
                    with page.expect_response(
                        lambda response: "/api/v1/diagnostics/MTA-001/snapshot" in response.url
                        and response.request.method == "GET" and response.status == 200,
                        timeout=12000,
                    ) as observed:
                        page.locator("#auto").check()
                    response = observed.value
                    elapsed = time.monotonic() - started
                    payload = response.json()
                    assert payload["boot"]["boot_id"] == boot2
                    assert payload["snapshot"]["data"]["state"] == "SUCCESS"
                    expect(page.locator("#machine")).to_have_text("SUCCESS", timeout=12000)
                    print(f"BM01-09 automatic snapshot response: {elapsed:.3f}s", flush=True)
                check("BM01-09 auto refresh", automatic)
                page.locator("#auto").uncheck()
                expect(page.locator("#events tr")).to_have_count(5)
                page.wait_for_function("() => document.querySelector('#status').textContent.includes('Данные прочитаны')")
                page.screenshot(path=str(OUT/"monitor.png"),full_page=True)
                page.route("**/api/v1/diagnostics/**",lambda route: route.abort())
                page.locator("#refresh").click()
                def unavailable():
                    expect(page.locator("#status")).to_contain_text("Данные недоступны")
                    expect(page.locator("#machine")).to_have_text("— (нет данных)")
                    expect(page.locator("#events tr")).to_have_count(0)
                check("BM01-10 failed transport clears stale display", unavailable)
                page.unroute("**/api/v1/diagnostics/**")
                page.locator("#refresh").click()
                check("BM01-11 recovery", lambda: expect(page.locator("#machine")).to_have_text("SUCCESS"))
                assert not errors, errors
                results.append("BM01-12 no uncaught JavaScript errors")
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
        (OUT/"report.json").write_text(json.dumps({"passed":results,"js_errors":errors,"expected":12,"outcome":"PASSED" if len(results)==12 and not errors else "FAILED"},indent=2),encoding="utf-8")
