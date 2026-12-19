"""eBay OAuth "authorization code" flow: build the consent link, trade the code for tokens.

eBay quirk: the `redirect_uri` parameter is not a URL. It is the RuName, a name
eBay gives you in the developer portal that maps to your accept/decline URLs.
Never log the authorization code, the state, or any token.
"""
import os
from urllib.parse import urlencode

import httpx

AUTHORIZE_URL = "https://auth.ebay.com/oauth2/authorize"
TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
SCOPES = (
    "https://api.ebay.com/oauth/api_scope/sell.inventory "
    "https://api.ebay.com/oauth/api_scope/sell.account "
    "https://api.ebay.com/oauth/api_scope/sell.fulfillment"
)


def is_enabled() -> bool:
    """Feature flag. Off unless EBAY_OAUTH_ENABLED is exactly "true"."""
    return os.environ.get("EBAY_OAUTH_ENABLED", "false").strip().lower() == "true"


def build_consent_url(state: str) -> str:
    params = {
        "client_id": os.environ["EBAY_APP_ID"],
        "response_type": "code",
        "redirect_uri": os.environ["EBAY_RU_NAME"],
        "scope": SCOPES,
        "state": state,
    }
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


def exchange_code(code: str) -> dict:
    """Trade the one-time code for tokens. Raises httpx.HTTPStatusError if eBay refuses."""
    resp = httpx.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": os.environ["EBAY_RU_NAME"],
        },
        auth=(os.environ["EBAY_APP_ID"], os.environ["EBAY_CERT_ID"]),
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()
