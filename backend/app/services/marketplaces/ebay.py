"""eBay as a marketplace: sign-in and token exchange live in services/ebay_oauth.py."""
from app.services import ebay_oauth


def is_enabled() -> bool:
    return ebay_oauth.is_enabled()


def consent_url(state: str) -> str:
    return ebay_oauth.build_consent_url(state)


def exchange_code(code: str) -> dict:
    """Returns {access_token, expires_in, refresh_token, refresh_token_expires_in?}."""
    return ebay_oauth.exchange_code(code)
