"""Where a seller's eBay tokens live, and how they are protected.

Tokens go in the TokensTable (one row per user and marketplace). The access and
refresh tokens are encrypted with an AWS KMS key before they are written, so a
leaked table export is not enough to act on someone's eBay account. The
encryption context ties each blob to one user, so copying a blob into another
user's row makes it fail to decrypt.

Also holds the short-lived "state" values used by the OAuth sign-in flow.
All AWS clients are created lazily (inside functions), never at import time.
"""
import base64
import os
import secrets
import time

import boto3
from botocore.exceptions import ClientError

STATE_TTL_SECONDS = 600  # a seller has 10 minutes to finish the eBay consent screen


def _table():
    return boto3.resource("dynamodb").Table(os.environ["TOKENS_TABLE_NAME"])


def _kms():
    return boto3.client("kms")


def _context(user_id: str, marketplace: str) -> dict:
    return {"user_id": user_id, "marketplace": marketplace}


def encrypt(plaintext: str, user_id: str, marketplace: str = "ebay") -> str:
    resp = _kms().encrypt(
        KeyId=os.environ["EBAY_TOKEN_KMS_KEY_ID"],
        Plaintext=plaintext.encode(),
        EncryptionContext=_context(user_id, marketplace),
    )
    return base64.b64encode(resp["CiphertextBlob"]).decode()


def decrypt(blob: str, user_id: str, marketplace: str = "ebay") -> str:
    resp = _kms().decrypt(
        CiphertextBlob=base64.b64decode(blob),
        EncryptionContext=_context(user_id, marketplace),
    )
    return resp["Plaintext"].decode()


def _key(user_id: str, marketplace: str) -> dict:
    return {"PK": f"USER#{user_id}", "SK": f"TOKEN#{marketplace}"}


def save_tokens(
    user_id: str,
    *,
    access_token: str,
    expires_in: int,
    refresh_token: str,
    refresh_token_expires_in: int | None = None,
    marketplace: str = "ebay",
    now: float | None = None,
) -> None:
    now = int(now if now is not None else time.time())
    item = {
        **_key(user_id, marketplace),
        "access_token_enc": encrypt(access_token, user_id, marketplace),
        "refresh_token_enc": encrypt(refresh_token, user_id, marketplace),
        "expires_at": now + int(expires_in),
        "connected_at": now,
        "refreshing": False,
    }
    if refresh_token_expires_in:
        item["refresh_token_expires_at"] = now + int(refresh_token_expires_in)
    _table().put_item(Item=item)


def load_tokens(user_id: str, marketplace: str = "ebay") -> dict | None:
    """Return decrypted tokens plus expiry times, or None if never connected."""
    item = _table().get_item(Key=_key(user_id, marketplace)).get("Item")
    if not item:
        return None
    return {
        "access_token": decrypt(item["access_token_enc"], user_id, marketplace),
        "refresh_token": decrypt(item["refresh_token_enc"], user_id, marketplace),
        "expires_at": int(item["expires_at"]),
        "refresh_token_expires_at": int(item["refresh_token_expires_at"])
        if "refresh_token_expires_at" in item
        else None,
    }


# ── OAuth "state": proves the callback belongs to a sign-in we started ─────────


def create_state(user_id: str, marketplace: str = "ebay", now: float | None = None) -> str:
    now = int(now if now is not None else time.time())
    state = secrets.token_urlsafe(32)
    _table().put_item(
        Item={
            "PK": f"OAUTHSTATE#{state}",
            "SK": "META",
            "user_id": user_id,
            "marketplace": marketplace,
            "ttl": now + STATE_TTL_SECONDS,
        }
    )
    return state


def consume_state(state: str, now: float | None = None) -> dict | None:
    """Use up a state value. Returns {"user_id", "marketplace"}, or None if unknown, used or expired.

    The delete is conditional, so two requests with the same state cannot both win.
    """
    now = int(now if now is not None else time.time())
    try:
        resp = _table().delete_item(
            Key={"PK": f"OAUTHSTATE#{state}", "SK": "META"},
            ConditionExpression="attribute_exists(PK)",
            ReturnValues="ALL_OLD",
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return None
        raise
    old = resp.get("Attributes", {})
    # DynamoDB removes expired rows lazily (can take hours), so check the time ourselves.
    if int(old.get("ttl", 0)) < now:
        return None
    return {"user_id": str(old["user_id"]), "marketplace": str(old.get("marketplace", "ebay"))}


def has_tokens(user_id: str, marketplace: str = "ebay") -> bool:
    """Is this marketplace connected? Reads the row only; nothing is decrypted."""
    return "Item" in _table().get_item(Key=_key(user_id, marketplace), ProjectionExpression="PK")


def delete_tokens(user_id: str, marketplace: str = "ebay") -> None:
    _table().delete_item(Key=_key(user_id, marketplace))
