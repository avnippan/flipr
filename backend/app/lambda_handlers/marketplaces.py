"""Marketplace connections, one set of routes for every marketplace in the registry.

  GET    /marketplaces                      list them, and which ones this user has connected
  POST   /marketplaces/{id}/connect         start sign-in: returns the marketplace's consent URL
  GET    /marketplaces/{id}/callback        the marketplace sends the browser back here
  DELETE /marketplaces/{id}/connection      forget this user's tokens

The browser reaches these as /api/marketplaces/...
"""
import json
import os

import structlog

from app.core.observability import configure_logging, start_request
from app.services import auth, ebay_token_store, marketplaces

configure_logging()
logger = structlog.get_logger(__name__)


def handler(event, context):
    start_request(context)
    resource = event.get("resource", "")
    try:
        if resource.endswith("/callback"):
            return _callback(event)
        who = auth.identify(event)
        if who is None:
            return _json(401, {"error": "Not signed in."})
        if resource == "/marketplaces":
            return _json(200, {"marketplaces": marketplaces.describe(who.user_id, ebay_token_store.has_tokens)})
        m = _oauth_marketplace(event)
        if isinstance(m, dict):
            return m  # an error response
        if resource.endswith("/connect"):
            state = ebay_token_store.create_state(who.user_id, m.id)
            return _json(200, {"url": m.adapter.consent_url(state)})
        if resource.endswith("/connection"):
            ebay_token_store.delete_tokens(who.user_id, m.id)
            return _json(200, {"ok": True})
        return _json(404, {"error": "Not found"})
    except Exception as e:
        logger.error("marketplaces_error", error=type(e).__name__)
        return _json(500, {"error": "Internal server error"})


def _oauth_marketplace(event):
    """The marketplace named in the URL, or an error response if it can't be connected."""
    m = marketplaces.get((event.get("pathParameters") or {}).get("marketplace_id", ""))
    if m is None:
        return _json(404, {"error": "Unknown marketplace."})
    if m.kind != "oauth":
        return _json(400, {"error": f"{m.name} has no account to connect; Flipr gives you copy-ready fields."})
    if not marketplaces.is_enabled(m):
        return _json(404, {"error": f"{m.name} connection is not enabled."})
    return m


def _callback(event):
    """The marketplace redirects the seller's browser here. Code and state are in the URL, so never logged."""
    m = _oauth_marketplace(event)
    if isinstance(m, dict):
        return {"statusCode": 404, "body": "Not found"}
    try:
        params = event.get("queryStringParameters") or {}
        code, state = params.get("code"), params.get("state")
        if not code or not state:
            logger.warning("marketplace_callback_missing_params", marketplace=m.id)
            return _redirect(m.id, "error")
        claimed = ebay_token_store.consume_state(state)
        if claimed is None or claimed["marketplace"] != m.id:
            logger.warning("marketplace_callback_bad_state", marketplace=m.id)
            return _redirect(m.id, "error")
        data = m.adapter.exchange_code(code)
        ebay_token_store.save_tokens(
            claimed["user_id"],
            access_token=data["access_token"],
            expires_in=data["expires_in"],
            refresh_token=data["refresh_token"],
            refresh_token_expires_in=data.get("refresh_token_expires_in"),
            marketplace=m.id,
        )
        logger.info("marketplace_connected", marketplace=m.id)
        return _redirect(m.id, "connected")
    except Exception as e:
        logger.error("marketplace_callback_error", marketplace=m.id, error=type(e).__name__)
        return _redirect(m.id, "error")


def _redirect(marketplace_id: str, result: str) -> dict:
    base = os.environ.get("APP_BASE_URL", "").rstrip("/")
    base = base + "/" if base else ""
    if not base:
        return {"statusCode": 200, "headers": {"Content-Type": "text/plain"},
                "body": f"{marketplace_id} connection: {result}. You can close this tab."}
    sep = "&" if "?" in base else "?"
    return {"statusCode": 302, "headers": {"Location": f"{base}{sep}{marketplace_id}={result}"}, "body": ""}


def _json(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(body),
    }
