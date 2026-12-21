import json

import structlog

from app.core.observability import configure_logging, start_request
from app.services import auth, ebay_oauth, ebay_token_store

configure_logging()
logger = structlog.get_logger(__name__)


def handler(event, context):
    """POST /ebay/connect: return the eBay consent URL for the seller to open."""
    start_request(context)
    if not ebay_oauth.is_enabled():
        return _response(404, {"error": "eBay connection is not enabled."})
    try:
        identity = auth.identify(event)
        if identity is None:
            return _response(401, {"error": "Not signed in."})
        state = ebay_token_store.create_state(identity.user_id)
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
