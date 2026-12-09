"""DS-04 page assembly and session protection; not browser execution."""

import asyncio
from pathlib import Path

import pytest

from mta_project.auth import COOKIE_NAME, _sign_session
from mta_project.mta_server import app
from mta_project.web_templates import STATIC_DIR

SECRET = "s" * 48


@pytest.fixture
def session(monkeypatch):
    monkeypatch.setenv("MTA_ADMIN_PASSWORD_HASH", "pbkdf2_sha256$200000$00$00")
    monkeypatch.setenv("MTA_SESSION_SECRET", SECRET)
    return COOKIE_NAME + "=" + _sign_session(SECRET.encode())


def request(path, cookie=None, method="GET"):
    messages = []
    headers = [] if cookie is None else [(b"cookie", cookie.encode())]

    # ASGI clients send the request once, then wait for the response or disconnect.
    # Repeating an already completed request can spin a disconnect listener.
    request_sent = False
    response_finished = asyncio.Event()

    async def receive():
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await response_finished.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body", False):
            response_finished.set()

    async def exchange():
        await asyncio.wait_for(app(scope, receive, send), timeout=10)

    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
        "query_string": b"", "root_path": "", "headers": headers,
        "client": ("127.0.0.1", 12345), "server": ("127.0.0.1", 80),
    }
    asyncio.run(exchange())
    start = next(m for m in messages if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return start["status"], dict(start["headers"]), body.decode()


@pytest.mark.parametrize("cookie", [None, "mta_operator_session=invalid"])
def test_engineering_requires_session(session, cookie):
    status, headers, _ = request("/monitor/engineering", cookie)
    assert status == 303 and headers[b"location"] == b"/login"


def test_engineering_page_and_headers(session):
    status, headers, body = request("/monitor/engineering", session)
    assert status == 200 and headers[b"cache-control"] == b"no-store"
    assert b"script-src 'self'" in headers[b"content-security-policy"]
    assert b"frame-ancestors 'none'" in headers[b"content-security-policy"]
    assert "MTA Engineering Monitor" in body
    for field in ("device", "boot", "auto", "events", "source", "level", "export", "serial"):
        assert f'id="{field}"' in body
    assert "<option>PAYMENT</option>" in body
    assert "<option>WARN</option>" in body


def test_commercial_monitor_link(session):
    status, _, body = request("/monitor", session)
    assert status == 200
    assert 'href="/monitor/engineering"' in body


@pytest.mark.parametrize("name", ["engineering.js", "engineering.css"])
def test_static_assets(name):
    status, _, body = request("/static/" + name)
    assert status == 200
    assert body.encode("utf-8") == (Path(STATIC_DIR) / name).read_bytes()


def test_no_engineering_post(session):
    assert request("/monitor/engineering", session, "POST")[0] == 405


def test_static_script_contract():
    script = (Path(STATIC_DIR) / "engineering.js").read_text(encoding="utf-8")
    assert "innerHTML" not in script
    assert "textContent" in script
    assert "through_seq" in script and "after_seq" in script
    assert "BigInt" in script and "9223372036854775807n" in script
    assert "generation" in script and "resetView()" in script
    assert "credentials:'same-origin'" in script
    assert "method:" not in script
