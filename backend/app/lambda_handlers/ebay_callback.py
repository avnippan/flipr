import os

import structlog

from app.core.observability import configure_logging, start_request
from app.services import ebay_oauth, ebay_token_store

configure_logging()
logger = structlog.get_logger(__name__)


def handler(event, context):
    """GET /ebay/callback: eBay sends the seller's browser here after they click Agree.

    The code and state arrive in the URL, so they are never logged. We answer with a
    redirect back to the Flipr page: ?ebay=connected or ?ebay=error.
    """
    start_request(context)
    if not ebay_oauth.is_enabled():
        return {"statusCode": 404, "body": "Not found"}
    try:
        params = event.get("queryStringParameters") or {}
        code, state = params.get("code"), params.get("state")
        if not code or not state:
            logger.warning("ebay_callback_missing_params")
            return _redirect("error")
        user_id = ebay_token_store.consume_state(state)
        if user_id is None:
            logger.warning("ebay_callback_bad_state")
            return _redirect("error")
        data = ebay_oauth.exchange_code(code)
        ebay_token_store.save_tokens(
            user_id,
            access_token=data["access_token"],
            expires_in=data["expires_in"],
            refresh_token=data["refresh_token"],
            refresh_token_expires_in=data.get("refresh_token_expires_in"),
        )
        logger.info("ebay_connected")
        return _redirect("connected")
    except Exception as e:
        logger.error("ebay_callback_error", error=type(e).__name__)
        return _redirect("error")


def _redirect(result: str) -> dict:
    base = os.environ.get("EBAY_CONNECT_RETURN_URL", "")
    if not base:
        return {"statusCode": 200, "headers": {"Content-Type": "text/plain"},
                "body": f"eBay connection: {result}. You can close this tab."}
    sep = "&" if "?" in base else "?"
    return {"statusCode": 302, "headers": {"Location": f"{base}{sep}ebay={result}"}, "body": ""}
