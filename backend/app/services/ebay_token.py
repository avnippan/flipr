import os
import time

import httpx
import structlog
from botocore.exceptions import ClientError

from app.services import ebay_token_store as store
from app.services.ebay_oauth import SCOPES, TOKEN_URL

logger = structlog.get_logger(__name__)

# Tokens are stored encrypted by ebay_token_store (TokensTable, PK=USER#{id}, SK=TOKEN#{marketplace}).
# The "refreshing" field is a lock so only one Lambda calls eBay to refresh at a time.

_REFRESH_MARGIN_SECONDS = 300


def get_valid_token(user_id: str, marketplace: str = "ebay") -> str:
    tokens = store.load_tokens(user_id, marketplace)
    if not tokens:
        raise RuntimeError(f"No {marketplace} token found for user {user_id!r}")

    if tokens["expires_at"] < time.time() + _REFRESH_MARGIN_SECONDS:
        _refresh_and_store(user_id, marketplace, tokens)
        tokens = store.load_tokens(user_id, marketplace)

    return tokens["access_token"]


def _refresh_and_store(user_id: str, marketplace: str, tokens: dict) -> None:
    table = store._table()
    key = store._key(user_id, marketplace)

    # Claim the refresh lock: only one Lambda should hit the marketplace API at a time
    try:
        table.update_item(
            Key=key,
            UpdateExpression="SET refreshing = :true",
            ConditionExpression="attribute_not_exists(refreshing) OR refreshing = :false",
            ExpressionAttributeValues={":true": True, ":false": False},
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            time.sleep(2)
            logger.info("token_refresh_yielded", marketplace=marketplace)
            return
        raise

    try:
        resp = httpx.post(
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": tokens["refresh_token"],
                "scope": SCOPES,
            },
            auth=(os.environ["EBAY_APP_ID"], os.environ["EBAY_CERT_ID"]),
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        # save_tokens rewrites the whole row, which also clears the lock.
        # eBay keeps the same refresh token (and expiry) on a refresh, so carry both over.
        store.save_tokens(
            user_id,
            access_token=data["access_token"],
            expires_in=data["expires_in"],
            refresh_token=data.get("refresh_token", tokens["refresh_token"]),
            refresh_token_expires_in=(
                data.get("refresh_token_expires_in")
                or (tokens["refresh_token_expires_at"] - int(time.time())
                    if tokens.get("refresh_token_expires_at") else None)
            ),
            marketplace=marketplace,
        )
        logger.info("token_refreshed", marketplace=marketplace)
    except Exception:
        # Release the lock so the next invocation can retry
        table.update_item(
            Key=key,
            UpdateExpression="SET refreshing = :false",
            ExpressionAttributeValues={":false": False},
        )
        raise
