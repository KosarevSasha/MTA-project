"""Device and operator authentication for the existing MTA server."""

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

logger = logging.getLogger("mta_project.mta_server")


def require_device_key(device_id: str, supplied_key: str | None) -> None:
    """Authenticate device requests against per-device keys in MTA_DEVICE_KEYS.

    Environment example: MTA_DEVICE_KEYS={"MTA-001":"long-random-secret"}
    Fail closed if configuration is missing or invalid. Never log keys.
    """
    raw = os.getenv("MTA_DEVICE_KEYS", "")
    try:
        keys = json.loads(raw)
    except ValueError, TypeError:
        keys = None
    if not isinstance(keys, dict) or not keys:
        logger.error("Device authentication is not configured")
        raise HTTPException(
            status_code=503, detail="Device authentication not configured"
        )
    expected = keys.get(device_id)
    if (
        not isinstance(expected, str)
        or len(expected) < 32
        or not isinstance(supplied_key, str)
        or not expected.isascii()
        or not supplied_key.isascii()
        or not hmac.compare_digest(expected, supplied_key)
    ):
        raise HTTPException(status_code=401, detail="Invalid device credentials")


# --- Operator login: local testing on 127.0.0.1 only. Use HTTPS + secure cookies on VPS. ---
COOKIE_NAME = "mta_operator_session"
SESSION_LIFETIME = 8 * 3600
LOGIN_ATTEMPTS = defaultdict(deque)  # Local MVP only; use shared storage on VPS.


def _b64(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(data):
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _operator_config():
    """Expected hash: pbkdf2_sha256$iterations$salt_hex$hash_hex."""
    digest = os.getenv("MTA_ADMIN_PASSWORD_HASH", "")
    signing_key = os.getenv("MTA_SESSION_SECRET", "")
    if not digest.startswith("pbkdf2_sha256$") or len(signing_key) < 40:
        raise HTTPException(503, "Operator authentication not configured")
    return digest, signing_key.encode("utf-8")


def _verify_password(password, stored):
    try:
        scheme, rounds, salt, expected = stored.split("$")
        if scheme != "pbkdf2_sha256" or int(rounds) < 200000:
            return False
        computed = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt), int(rounds)
        )
        return hmac.compare_digest(computed, bytes.fromhex(expected))
    except ValueError, TypeError:
        return False


def _sign_session(signing_key):
    payload = f"admin:{int(time.time()) + SESSION_LIFETIME}:{secrets.token_hex(16)}"
    body = _b64(payload.encode("utf-8"))
    signature = _b64(
        hmac.new(signing_key, body.encode("ascii"), hashlib.sha256).digest()
    )
    return body + "." + signature


def _has_session(request):
    try:
        _, signing_key = _operator_config()
        body, signature = request.cookies.get(COOKIE_NAME, "").split(".", 1)
        expected = _b64(
            hmac.new(signing_key, body.encode("ascii"), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(signature, expected):
            return False
        role, expiry, nonce = _unb64(body).decode("utf-8").split(":", 2)
        return role == "admin" and len(nonce) == 32 and time.time() < int(expiry)
    except ValueError, UnicodeError, TypeError:
        return False


def require_operator(request: Request):
    if not _has_session(request):
        raise HTTPException(status_code=401, detail="Operator login required")


def _same_origin(request):
    origin = request.headers.get("origin")
    if origin:
        return origin == str(request.base_url).rstrip("/")
    referer = request.headers.get("referer", "")
    return referer.startswith(str(request.base_url))
