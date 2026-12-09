"""Operator web routes for the existing MTA Monitor."""

import hmac
import os
import time

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from mta_project.auth import (
    COOKIE_NAME,
    LOGIN_ATTEMPTS,
    SESSION_LIFETIME,
    _has_session,
    _operator_config,
    _same_origin,
    _sign_session,
    _verify_password,
)
from mta_project.services.diagnostic_protocol import LEVELS, SOURCES
from mta_project.web_templates import templates

router = APIRouter()


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if _has_session(request):
        return RedirectResponse("/monitor", status_code=303)
    return templates.TemplateResponse(request=request, name="login.html", context={
        "error_placeholder": "",
    })


@router.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)):
    if not _same_origin(request):
        raise HTTPException(403, "Origin check failed")
    digest, signing_key = _operator_config()
    client = request.client.host if request.client else "unknown"
    now = time.monotonic()
    attempts = LOGIN_ATTEMPTS[client]
    while attempts and now - attempts[0] > 300:
        attempts.popleft()
    if len(attempts) >= 5:
        raise HTTPException(429, "Too many login attempts. Try again later")
    valid = (
        username.isascii()
        and hmac.compare_digest(username, "admin")
        and _verify_password(password, digest)
    )
    if not valid:
        attempts.append(now)
        return templates.TemplateResponse(
            request=request, 
            name="login.html", 
            status_code=401, 
            headers={"Cache-Control": "no-store"}, 
            context={
                "error_placeholder": '<div class="err">Неверный логин или пароль</div>',
            }
        )
    attempts.clear()
    response = RedirectResponse("/monitor", status_code=303)
    response.set_cookie(
        COOKIE_NAME,
        _sign_session(signing_key),
        max_age=SESSION_LIFETIME,
        httponly=True,
        samesite="strict",
        secure=os.getenv("MTA_HTTPS", "0") == "1",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/logout")
def logout(request: Request):
    if not _same_origin(request):
        raise HTTPException(403, "Origin check failed")
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE_NAME, path="/")
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/monitor", response_class=HTMLResponse)
def monitor_page(request: Request):
    if not _has_session(request):
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(
        request=request, name="monitor.html", headers={"Cache-Control": "no-store"}
    )


@router.get("/monitor/engineering", response_class=HTMLResponse)
def engineering_page(request: Request):
    if not _has_session(request):
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="engineering.html",
        context={"sources": sorted(SOURCES), "levels": sorted(LEVELS)},
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; "
                                       "object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
        },
    )
