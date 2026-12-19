import json

import structlog

from app.core.observability import configure_logging, start_request
from app.services import ebay_oauth, ebay_token_store, session_token

configure_logging()
logger = structlog.get_logger(__name__)


def _user_id(event: dict) -> str:
    """Which Flipr user is asking. Single-user for now (session tokens carry no identity).

    This is the one place to change when per-user login lands.
    """
    return "default"


def handler(event, context):
    """POST /ebay/connect: return the eBay consent URL for the seller to open."""
    start_request(context)
    if not ebay_oauth.is_enabled():
        return _response(404, {"error": "eBay connection is not enabled."})
    try:
        scheme, _, token = (event.get("headers") or {}).get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not session_token.token_is_valid(token.strip()):
            return _response(401, {"error": "Missing or invalid session token."})
        state = ebay_token_store.create_state(_user_id(event))
        return _response(200, {"url": ebay_oauth.build_consent_url(state)})
    except Exception as e:
        logger.error("ebay_connect_error", error=str(e))
        return _response(500, {"error": "Internal server error"})


def _response(status_code: int, body: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
        "body": json.dumps(body),
    }
