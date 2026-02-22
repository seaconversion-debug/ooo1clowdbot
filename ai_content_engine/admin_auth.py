from __future__ import annotations

import base64
import os
from secrets import compare_digest
from typing import Any

from fastapi import HTTPException, Request
from starlette.status import HTTP_401_UNAUTHORIZED


VALID_MODES = {"off", "token", "basic", "either"}


def _unauthorized(detail: str, *, with_basic_challenge: bool = False) -> None:
    headers = {"WWW-Authenticate": "Basic"} if with_basic_challenge else None
    raise HTTPException(status_code=HTTP_401_UNAUTHORIZED, detail=detail, headers=headers)


def _parse_authorization_header(request: Request) -> tuple[str, str] | None:
    raw = request.headers.get("Authorization", "").strip()
    if not raw:
        return None
    try:
        scheme, value = raw.split(" ", 1)
    except ValueError:
        return None
    return scheme.lower().strip(), value.strip()


def _parse_basic_credentials(auth_value: str) -> tuple[str, str] | None:
    try:
        decoded = base64.b64decode(auth_value.encode("utf-8")).decode("utf-8")
    except Exception:  # noqa: BLE001
        return None
    if ":" not in decoded:
        return None
    username, password = decoded.split(":", 1)
    return username, password


async def require_admin_auth(request: Request) -> dict[str, Any]:
    mode = os.getenv("ADMIN_AUTH_MODE", "token").strip().lower()
    if mode not in VALID_MODES:
        mode = "token"
    if mode == "off":
        return {"method": "off", "subject": "anonymous", "token": ""}

    auth_header = _parse_authorization_header(request)
    bearer_token = ""
    basic_credentials: tuple[str, str] | None = None
    if auth_header is not None:
        scheme, value = auth_header
        if scheme == "bearer":
            bearer_token = value
        elif scheme == "basic":
            basic_credentials = _parse_basic_credentials(value)

    query_token = request.query_params.get("admin_token", "").strip()
    header_token = request.headers.get("X-Admin-Token", "").strip()
    form_token = ""
    content_type = request.headers.get("content-type", "").lower()
    if request.method in {"POST", "PUT", "PATCH"} and (
        "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type
    ):
        form = await request.form()
        form_token = str(form.get("admin_token", "")).strip()

    token_candidate = bearer_token or header_token or query_token or form_token

    expected_token = os.getenv("ADMIN_AUTH_TOKEN", "").strip()
    expected_username = os.getenv("ADMIN_BASIC_USERNAME", "").strip()
    expected_password = os.getenv("ADMIN_BASIC_PASSWORD", "").strip()

    token_ok = bool(expected_token) and bool(token_candidate) and compare_digest(token_candidate, expected_token)
    basic_ok = False
    basic_subject = ""
    if basic_credentials is not None and expected_username and expected_password:
        username, password = basic_credentials
        basic_ok = compare_digest(username, expected_username) and compare_digest(password, expected_password)
        basic_subject = username

    if mode == "token":
        if not expected_token:
            _unauthorized("Admin auth mode=token but ADMIN_AUTH_TOKEN is not configured.")
        if not token_ok:
            _unauthorized("Invalid admin token.")
        return {"method": "token", "subject": "token-user", "token": token_candidate}

    if mode == "basic":
        if not (expected_username and expected_password):
            _unauthorized(
                "Admin auth mode=basic but ADMIN_BASIC_USERNAME or ADMIN_BASIC_PASSWORD is not configured.",
                with_basic_challenge=True,
            )
        if not basic_ok:
            _unauthorized("Invalid basic auth credentials.", with_basic_challenge=True)
        return {"method": "basic", "subject": basic_subject or "basic-user", "token": ""}

    # mode == "either"
    if not expected_token and not (expected_username and expected_password):
        _unauthorized(
            "Admin auth mode=either but no token/basic credentials are configured.",
            with_basic_challenge=True,
        )
    if token_ok:
        return {"method": "token", "subject": "token-user", "token": token_candidate}
    if basic_ok:
        return {"method": "basic", "subject": basic_subject or "basic-user", "token": ""}
    _unauthorized("Unauthorized admin access.", with_basic_challenge=True)
