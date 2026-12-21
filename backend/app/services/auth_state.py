"""One-time sign-in "state" plus the PKCE secret, kept for a few minutes in the TokensTable.

PKCE (RFC 7636): before sending the user to Cognito we make a random secret (the verifier)
and send only its SHA-256 hash (the challenge). Trading the code for tokens needs the
verifier, so a stolen code is useless. That is also why the app needs no client secret.
"""
import base64
import hashlib
import os
import secrets
import time

import boto3
from botocore.exceptions import ClientError

STATE_TTL_SECONDS = 600


def _table():
    return boto3.resource("dynamodb").Table(os.environ["TOKENS_TABLE_NAME"])


def challenge_for(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def create(now: float | None = None) -> tuple[str, str]:
    """Return (state, code_verifier) and remember them."""
    now = int(now if now is not None else time.time())
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    _table().put_item(
        Item={"PK": f"AUTHSTATE#{state}", "SK": "META", "code_verifier": verifier, "ttl": now + STATE_TTL_SECONDS}
    )
    return state, verifier


def consume(state: str, now: float | None = None) -> str | None:
    """Use up a state. Returns its code_verifier, or None if unknown, already used or expired."""
    now = int(now if now is not None else time.time())
    try:
        resp = _table().delete_item(
            Key={"PK": f"AUTHSTATE#{state}", "SK": "META"},
            ConditionExpression="attribute_exists(PK)",
            ReturnValues="ALL_OLD",
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return None
        raise
    old = resp.get("Attributes", {})
    if int(old.get("ttl", 0)) < now:
        return None
    return str(old["code_verifier"])
