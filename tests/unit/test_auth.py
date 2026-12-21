import json
import os
import time
from unittest.mock import MagicMock

import jwt
import pytest
from botocore.exceptions import ClientError
from cryptography.hazmat.primitives.asymmetric import rsa

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("TOKENS_TABLE_NAME", "tokens-test")

from app.lambda_handlers import auth as auth_handler  # noqa: E402
from app.services import auth, auth_state, session_token  # noqa: E402

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
POOL, CLIENT = "us-east-1_pool", "client-123"
ISS = f"https://cognito-idp.us-east-1.amazonaws.com/{POOL}"


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("COGNITO_USER_POOL_ID", POOL)
    monkeypatch.setenv("COGNITO_CLIENT_ID", CLIENT)
    monkeypatch.setenv("COGNITO_DOMAIN", "flipr-auth.auth.us-east-1.amazoncognito.com")
    monkeypatch.setenv("APP_BASE_URL", "https://app.example")
    # No network: pretend Cognito's published key is our test key's public half
    monkeypatch.setattr(auth, "_signing_key", lambda token: KEY.public_key())
    monkeypatch.setattr(session_token, "_invite_code", "let-me-in")
    monkeypatch.setattr(session_token, "_fetched_at", time.time())


def make_token(key=KEY, **overrides):
    claims = {"sub": "user-abc", "email": "a@example.com", "iss": ISS, "aud": CLIENT,
              "token_use": "id", "exp": int(time.time()) + 3600, **overrides}
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm="RS256")


def event(cookie=None, bearer=None, **extra):
    headers = {}
    if cookie:
        headers["Cookie"] = f"other=1; {auth.COOKIE_NAME}={cookie}"
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    return {"headers": headers, **extra}


# ── Who is calling ─────────────────────────────────────────────────────────────

def test_valid_cookie_identifies_the_cognito_user():
    who = auth.identify(event(cookie=make_token()))
    assert (who.user_id, who.kind, who.email) == ("user-abc", "cognito", "a@example.com")


def test_bad_cookies_are_rejected():
    bad = {
        "signed with a different key": make_token(key=OTHER_KEY),
        "expired": make_token(exp=int(time.time()) - 10),
        "wrong app (audience)": make_token(aud="someone-elses-client"),
        "wrong issuer": make_token(iss="https://evil.example"),
        "access token, not id token": make_token(token_use="access"),
        "no subject": make_token(sub=None),
        "garbage": "not.a.jwt",
    }
    for name, token in bad.items():
        assert auth.identify(event(cookie=token)) is None, name


def test_unsigned_token_is_rejected():
    forged = jwt.encode({"sub": "x", "iss": ISS, "aud": CLIENT, "token_use": "id",
                         "exp": int(time.time()) + 99}, key=None, algorithm="none")
    assert auth.identify(event(cookie=forged)) is None


def test_demo_session_token_maps_to_the_default_user():
    who = auth.identify(event(bearer=session_token.issue_token()))
    assert (who.user_id, who.kind) == ("default", "demo")


def test_no_credentials_or_bad_bearer_is_anonymous():
    assert auth.identify(event()) is None
    assert auth.identify(event(bearer="1.forged")) is None
    assert auth.identify({}) is None


def test_bad_cookie_does_not_block_a_valid_demo_token():
    assert auth.identify(event(cookie="junk", bearer=session_token.issue_token())).kind == "demo"


def test_session_cookie_is_httponly_secure_and_expires_with_the_token():
    claims = {"exp": 5000}
    c = auth.session_cookie("TOK", claims, now=1000)
    assert c.startswith(f"{auth.COOKIE_NAME}=TOK;") and "Max-Age=4000" in c
    assert "HttpOnly" in c and "Secure" in c and "SameSite=Lax" in c and "Path=/api" in c
    assert "Max-Age=0" in auth.clearing_cookie()


# ── State and PKCE ─────────────────────────────────────────────────────────────

class FakeTable:
    def __init__(self):
        self.items = {}

    def put_item(self, Item, **_):
        self.items[(Item["PK"], Item["SK"])] = dict(Item)

    def delete_item(self, Key, ConditionExpression=None, ReturnValues=None):
        k = (Key["PK"], Key["SK"])
        if k not in self.items:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "DeleteItem")
        return {"Attributes": self.items.pop(k)}


@pytest.fixture
def table(monkeypatch):
    t = FakeTable()
    monkeypatch.setattr(auth_state, "_table", lambda: t)
    return t


def test_pkce_challenge_matches_the_rfc_example():
    # RFC 7636 appendix B
    assert auth_state.challenge_for("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk") == \
        "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_auth_state_is_single_use_and_expires(table):
    state, verifier = auth_state.create(now=1000)
    assert auth_state.consume(state, now=1001) == verifier
    assert auth_state.consume(state, now=1001) is None
    s2, _ = auth_state.create(now=1000)
    assert auth_state.consume(s2, now=1000 + auth_state.STATE_TTL_SECONDS + 1) is None
    assert auth_state.consume("never-issued") is None


# ── Handler ────────────────────────────────────────────────────────────────────

def test_login_redirects_to_cognito_with_pkce(table):
    resp = auth_handler.handler({"path": "/auth/login", "httpMethod": "GET"}, None)
    loc = resp["headers"]["Location"]
    assert resp["statusCode"] == 302
    assert loc.startswith("https://flipr-auth.auth.us-east-1.amazoncognito.com/oauth2/authorize?")
    for part in (f"client_id={CLIENT}", "response_type=code", "code_challenge_method=S256",
                 "redirect_uri=https%3A%2F%2Fapp.example%2Fapi%2Fauth%2Fcallback"):
        assert part in loc
    assert "identity_provider" not in loc
    assert len(table.items) == 1


def test_login_can_skip_straight_to_google(table):
    resp = auth_handler.handler({"path": "/auth/login", "httpMethod": "GET",
                                 "queryStringParameters": {"provider": "Google"}}, None)
    assert "identity_provider=Google" in resp["headers"]["Location"]
    resp = auth_handler.handler({"path": "/auth/login", "httpMethod": "GET",
                                 "queryStringParameters": {"provider": "Evil"}}, None)
    assert "identity_provider" not in resp["headers"]["Location"]


def _callback(params):
    return auth_handler.handler({"path": "/auth/callback", "httpMethod": "GET", "queryStringParameters": params}, None)


def test_callback_sets_cookie_and_redirects_home(table, monkeypatch):
    state, verifier = auth_state.create()
    token = make_token()
    post = MagicMock(return_value=MagicMock(json=lambda: {"id_token": token}, raise_for_status=lambda: None))
    monkeypatch.setattr(auth_handler.httpx, "post", post)
    resp = _callback({"code": "abc", "state": state})
    assert resp["statusCode"] == 302 and resp["headers"]["Location"] == "https://app.example/"
    assert resp["headers"]["Set-Cookie"].startswith(f"{auth.COOKIE_NAME}={token};")
    sent = post.call_args.kwargs["data"]
    assert sent["code_verifier"] == verifier and sent["code"] == "abc"
    assert "client_secret" not in sent


def test_callback_with_bad_state_never_calls_cognito(table, monkeypatch):
    monkeypatch.setattr(auth_handler.httpx, "post", MagicMock(side_effect=AssertionError("must not be called")))
    for params in ({"code": "c", "state": "forged"}, {"code": "c"}, {"state": "s"}, None):
        resp = _callback(params)
        assert resp["headers"]["Location"] == "https://app.example/?auth=error"
        assert "Set-Cookie" not in resp["headers"]


def test_callback_refuses_a_token_that_fails_verification(table, monkeypatch):
    state, _ = auth_state.create()
    bad = make_token(key=OTHER_KEY)
    monkeypatch.setattr(auth_handler.httpx, "post",
                        MagicMock(return_value=MagicMock(json=lambda: {"id_token": bad}, raise_for_status=lambda: None)))
    resp = _callback({"code": "c", "state": state})
    assert resp["headers"]["Location"].endswith("?auth=error") and "Set-Cookie" not in resp["headers"]


def test_me_returns_user_or_401():
    ok = auth_handler.handler({"path": "/auth/me", "httpMethod": "GET", **event(cookie=make_token())}, None)
    assert ok["statusCode"] == 200 and json.loads(ok["body"])["user_id"] == "user-abc"
    assert "no-store" in ok["headers"]["Cache-Control"]
    assert auth_handler.handler({"path": "/auth/me", "httpMethod": "GET"}, None)["statusCode"] == 401


def test_logout_clears_the_cookie_and_unknown_paths_404():
    resp = auth_handler.handler({"path": "/auth/logout", "httpMethod": "POST"}, None)
    assert resp["statusCode"] == 200 and "Max-Age=0" in resp["headers"]["Set-Cookie"]
    assert auth_handler.handler({"path": "/auth/nope", "httpMethod": "GET"}, None)["statusCode"] == 404
