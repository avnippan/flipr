"""Who is calling? Two ways in, one answer.

1. A Flipr login (Amazon Cognito, email or Google). After sign-in the browser holds an
   HttpOnly cookie containing Cognito's ID token, which we verify on every request:
   signature (against Cognito's published public keys), issuer, audience, expiry.
   The user id is the token's `sub`, a stable id Cognito gives each person.
2. The demo invite code (POST /session), which maps to the fixed user "default",
   the owner's own demo seller account. Real users never use it.

Nothing here trusts the browser: the cookie is only believed if its signature checks out.
"""
import os
import time
from dataclasses import dataclass

from app.services import session_token

COOKIE_NAME = "flipr_session"
DEMO_USER_ID = "default"

_jwks_client = None  # created on first use (lazy: no network work at import time)


@dataclass(frozen=True)
class Identity:
    user_id: str
    kind: str  # "cognito" or "demo"
    email: str | None = None


def issuer() -> str:
    return f"https://cognito-idp.{os.environ['AWS_REGION']}.amazonaws.com/{os.environ['COGNITO_USER_POOL_ID']}"


def _signing_key(token: str):
    global _jwks_client
    import jwt

    if _jwks_client is None:
        _jwks_client = jwt.PyJWKClient(f"{issuer()}/.well-known/jwks.json", cache_keys=True)
    return _jwks_client.get_signing_key_from_jwt(token).key


def verify_id_token(token: str) -> dict | None:
    """Return the token's claims if it is a valid, unexpired Cognito ID token for our app, else None."""
    import jwt

    try:
        claims = jwt.decode(
            token,
            _signing_key(token),
            algorithms=["RS256"],
            audience=os.environ["COGNITO_CLIENT_ID"],
            issuer=issuer(),
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
    except Exception:  # bad signature, expired, wrong audience, malformed, keys unreachable...
        return None
    if claims.get("token_use") != "id":  # an access token must not be accepted as a login
        return None
    return claims


def _headers(event: dict) -> dict:
    return {k.lower(): v for k, v in (event.get("headers") or {}).items()}


def _cookie(event: dict, name: str) -> str | None:
    for part in _headers(event).get("cookie", "").split(";"):
        key, _, value = part.strip().partition("=")
        if key == name and value:
            return value
    return None


def identify(event: dict) -> Identity | None:
    """The caller's identity, or None if they are not signed in."""
    cookie = _cookie(event, COOKIE_NAME)
    if cookie:
        claims = verify_id_token(cookie)
        if claims:
            return Identity(user_id=claims["sub"], kind="cognito", email=claims.get("email"))
    scheme, _, token = _headers(event).get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and session_token.token_is_valid(token.strip()):
        return Identity(user_id=DEMO_USER_ID, kind="demo")
    return None


def session_cookie(id_token: str, claims: dict, now: float | None = None) -> str:
    """Set-Cookie value. HttpOnly keeps page scripts from reading it; Secure and Lax limit where it travels."""
    max_age = max(0, int(claims["exp"] - (now if now is not None else time.time())))
    return f"{COOKIE_NAME}={id_token}; Max-Age={max_age}; Path=/api; HttpOnly; Secure; SameSite=Lax"


def clearing_cookie() -> str:
    return f"{COOKIE_NAME}=; Max-Age=0; Path=/api; HttpOnly; Secure; SameSite=Lax"
