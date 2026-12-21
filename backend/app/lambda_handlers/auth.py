"""Flipr sign-in (Cognito hosted login) and the cookie session.

Routes (the browser reaches them as /api/auth/..., CloudFront strips the /api):
  GET  /auth/login     send the browser to Cognito's login page (email or Google)
  GET  /auth/callback  Cognito sends the browser back here with a one-time code
  GET  /auth/me        who am I? 200 with the user, or 401
  POST /auth/logout    clear the cookie
"""
import json
import os
from urllib.parse import urlencode

import httpx
import structlog

from app.core.observability import configure_logging, start_request
from app.services import auth, auth_state

configure_logging()
logger = structlog.get_logger(__name__)


def handler(event, context):
    start_request(context)
    path = (event.get("path") or "").rstrip("/")
    method = event.get("httpMethod", "GET")
    try:
        if path.endswith("/auth/login") and method == "GET":
            return _login(event)
        if path.endswith("/auth/callback") and method == "GET":
            return _callback(event)
        if path.endswith("/auth/me") and method == "GET":
            return _me(event)
        if path.endswith("/auth/logout") and method == "POST":
            return _json(200, {"ok": True}, {"Set-Cookie": auth.clearing_cookie()})
        return _json(404, {"error": "Not found"})
    except Exception as e:
        logger.error("auth_error", error=type(e).__name__)
        return _redirect("/?auth=error") if path.endswith("/auth/callback") else _json(500, {"error": "Internal server error"})


def _base() -> str:
    return os.environ["APP_BASE_URL"].rstrip("/")


def _cognito(path: str) -> str:
    return f"https://{os.environ['COGNITO_DOMAIN']}{path}"


def _redirect_uri() -> str:
    return f"{_base()}/api/auth/callback"


def _login(event):
    state, verifier = auth_state.create()
    params = {
        "client_id": os.environ["COGNITO_CLIENT_ID"],
        "response_type": "code",
        "scope": "openid email profile",
        "redirect_uri": _redirect_uri(),
        "state": state,
        "code_challenge": auth_state.challenge_for(verifier),
        "code_challenge_method": "S256",
    }
    # ?provider=Google skips Cognito's chooser page and goes straight to Google
    provider = (event.get("queryStringParameters") or {}).get("provider")
    if provider == "Google":
        params["identity_provider"] = "Google"
    return {"statusCode": 302, "headers": {"Location": _cognito("/oauth2/authorize?" + urlencode(params))}, "body": ""}


def _callback(event):
    params = event.get("queryStringParameters") or {}
    code, state = params.get("code"), params.get("state")
    verifier = auth_state.consume(state) if code and state else None
    if not verifier:
        logger.warning("auth_callback_bad_state")
        return _redirect("/?auth=error")
    resp = httpx.post(
        _cognito("/oauth2/token"),
        data={
            "grant_type": "authorization_code",
            "client_id": os.environ["COGNITO_CLIENT_ID"],
            "code": code,
            "redirect_uri": _redirect_uri(),
            "code_verifier": verifier,
        },
        timeout=10,
    )
    resp.raise_for_status()
    id_token = resp.json()["id_token"]
    claims = auth.verify_id_token(id_token)
    if not claims:
        logger.warning("auth_callback_bad_token")
        return _redirect("/?auth=error")
    logger.info("auth_signed_in")
    return _redirect("/", {"Set-Cookie": auth.session_cookie(id_token, claims)})


def _me(event):
    who = auth.identify(event)
    if not who:
        return _json(401, {"error": "Not signed in."})
    return _json(200, {"user_id": who.user_id, "kind": who.kind, "email": who.email})


def _redirect(path: str, extra_headers: dict | None = None):
    return {"statusCode": 302, "headers": {"Location": _base() + path, **(extra_headers or {})}, "body": ""}


def _json(status: int, body: dict, extra_headers: dict | None = None):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store", **(extra_headers or {})},
        "body": json.dumps(body),
    }
