import json
import os
import time
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlparse

import pytest

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("TOKENS_TABLE_NAME", "tokens-test")
os.environ.setdefault("EBAY_TOKEN_KMS_KEY_ID", "key-test")

from botocore.exceptions import ClientError  # noqa: E402

from app.lambda_handlers import ebay_callback, ebay_connect  # noqa: E402
from app.services import ebay_oauth, ebay_token_store, session_token  # noqa: E402


class FakeTable:
    """Just enough of a DynamoDB table: put, get, conditional delete."""

    def __init__(self):
        self.items = {}

    def put_item(self, Item, **_):
        self.items[(Item["PK"], Item["SK"])] = dict(Item)

    def get_item(self, Key):
        item = self.items.get((Key["PK"], Key["SK"]))
        return {"Item": dict(item)} if item else {}

    def delete_item(self, Key, ConditionExpression=None, ReturnValues=None):
        k = (Key["PK"], Key["SK"])
        if k not in self.items:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "DeleteItem")
        return {"Attributes": self.items.pop(k)}


class FakeKms:
    """Reversible fake encryption that honours the encryption context."""

    def encrypt(self, KeyId, Plaintext, EncryptionContext):
        blob = json.dumps([Plaintext.decode(), EncryptionContext]).encode()
        return {"CiphertextBlob": b"enc:" + blob}

    def decrypt(self, CiphertextBlob, EncryptionContext):
        plain, ctx = json.loads(CiphertextBlob[len(b"enc:"):])
        if ctx != EncryptionContext:
            raise ClientError({"Error": {"Code": "InvalidCiphertextException"}}, "Decrypt")
        return {"Plaintext": plain.encode()}


@pytest.fixture(autouse=True)
def ebay_env(monkeypatch):
    # monkeypatch (not setdefault) because other test files set these too
    monkeypatch.setenv("EBAY_APP_ID", "app-id-test")
    monkeypatch.setenv("EBAY_CERT_ID", "cert-id-test")
    monkeypatch.setenv("EBAY_RU_NAME", "ru-name-test")


@pytest.fixture
def table(monkeypatch):
    t = FakeTable()
    monkeypatch.setattr(ebay_token_store, "_table", lambda: t)
    monkeypatch.setattr(ebay_token_store, "_kms", lambda: FakeKms())
    return t


@pytest.fixture
def invite(monkeypatch):
    monkeypatch.setattr(session_token, "_invite_code", "let-me-in")
    monkeypatch.setattr(session_token, "_fetched_at", time.time())


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("EBAY_OAUTH_ENABLED", "true")


def _connect_event(token="valid"):
    if token == "valid":
        token = session_token.issue_token()
    return {"headers": {} if token is None else {"Authorization": f"Bearer {token}"}}


def test_flag_defaults_to_off(monkeypatch):
    monkeypatch.delenv("EBAY_OAUTH_ENABLED", raising=False)
    assert ebay_oauth.is_enabled() is False
    monkeypatch.setenv("EBAY_OAUTH_ENABLED", "false")
    assert ebay_oauth.is_enabled() is False
    monkeypatch.setenv("EBAY_OAUTH_ENABLED", "true")
    assert ebay_oauth.is_enabled() is True


def test_both_endpoints_answer_404_when_flag_off(monkeypatch, table, invite):
    monkeypatch.setenv("EBAY_OAUTH_ENABLED", "false")
    assert ebay_connect.handler(_connect_event(), None)["statusCode"] == 404
    assert ebay_callback.handler({"queryStringParameters": {"code": "c", "state": "s"}}, None)["statusCode"] == 404
    assert table.items == {}


def test_connect_requires_a_valid_session_token(enabled, table, invite):
    assert ebay_connect.handler(_connect_event(None), None)["statusCode"] == 401
    assert ebay_connect.handler(_connect_event("1.bad"), None)["statusCode"] == 401
    assert table.items == {}  # no state written for rejected callers


def test_connect_returns_ebay_consent_url_and_saves_state(enabled, table, invite):
    resp = ebay_connect.handler(_connect_event(), None)
    assert resp["statusCode"] == 200
    url = urlparse(json.loads(resp["body"])["url"])
    q = parse_qs(url.query)
    assert url.netloc == "auth.ebay.com"
    assert q["client_id"] == ["app-id-test"]
    assert q["redirect_uri"] == ["ru-name-test"]
    assert q["response_type"] == ["code"]
    assert "sell.inventory" in q["scope"][0]
    assert ("OAUTHSTATE#" + q["state"][0], "META") in table.items


def test_state_works_once_then_is_gone(table):
    state = ebay_token_store.create_state("default")
    assert ebay_token_store.consume_state(state) == "default"
    assert ebay_token_store.consume_state(state) is None
    assert ebay_token_store.consume_state("never-issued") is None


def test_expired_state_is_refused(table):
    state = ebay_token_store.create_state("default", now=1000)
    assert ebay_token_store.consume_state(state, now=1000 + ebay_token_store.STATE_TTL_SECONDS + 1) is None


def test_tokens_are_encrypted_at_rest_and_round_trip(table):
    ebay_token_store.save_tokens(
        "default", access_token="ACCESS-SECRET", expires_in=7200,
        refresh_token="REFRESH-SECRET", refresh_token_expires_in=47304000, now=1000,
    )
    raw = json.dumps(table.items[("USER#default", "TOKEN#ebay")], default=str)
    assert "ACCESS-SECRET" not in raw and "REFRESH-SECRET" not in raw
    tokens = ebay_token_store.load_tokens("default")
    assert tokens["access_token"] == "ACCESS-SECRET"
    assert tokens["refresh_token"] == "REFRESH-SECRET"
    assert tokens["expires_at"] == 8200
    assert tokens["refresh_token_expires_at"] == 1000 + 47304000


def test_blob_copied_to_another_user_will_not_decrypt(table):
    ebay_token_store.save_tokens("alice", access_token="a", expires_in=1, refresh_token="r")
    table.items[("USER#bob", "TOKEN#ebay")] = dict(table.items[("USER#alice", "TOKEN#ebay")], PK="USER#bob")
    with pytest.raises(ClientError):
        ebay_token_store.load_tokens("bob")


def test_load_tokens_returns_none_when_never_connected(table):
    assert ebay_token_store.load_tokens("default") is None


def test_callback_stores_tokens_and_redirects(enabled, table, monkeypatch):
    monkeypatch.setenv("EBAY_CONNECT_RETURN_URL", "https://demo.example/")
    state = ebay_token_store.create_state("default")
    seen = {}

    def fake_exchange(code):
        seen["code"] = code
        return {"access_token": "A", "expires_in": 7200, "refresh_token": "R", "refresh_token_expires_in": 100}

    monkeypatch.setattr(ebay_oauth, "exchange_code", fake_exchange)
    resp = ebay_callback.handler({"queryStringParameters": {"code": "the-code", "state": state}}, None)
    assert resp["statusCode"] == 302
    assert resp["headers"]["Location"] == "https://demo.example/?ebay=connected"
    assert seen["code"] == "the-code"
    assert ebay_token_store.load_tokens("default")["refresh_token"] == "R"


def test_callback_with_unknown_state_stores_nothing_and_never_calls_ebay(enabled, table, monkeypatch):
    monkeypatch.setenv("EBAY_CONNECT_RETURN_URL", "https://demo.example/")
    monkeypatch.setattr(ebay_oauth, "exchange_code", MagicMock(side_effect=AssertionError("must not be called")))
    for params in ({"code": "c", "state": "forged"}, {"code": "c"}, {"state": "s"}, None):
        resp = ebay_callback.handler({"queryStringParameters": params}, None)
        assert resp["headers"]["Location"].endswith("?ebay=error")
    assert ("USER#default", "TOKEN#ebay") not in table.items


def test_callback_redirects_with_error_when_ebay_refuses_the_code(enabled, table, monkeypatch):
    monkeypatch.setenv("EBAY_CONNECT_RETURN_URL", "https://demo.example/")
    state = ebay_token_store.create_state("default")
    monkeypatch.setattr(ebay_oauth, "exchange_code", MagicMock(side_effect=RuntimeError("boom")))
    resp = ebay_callback.handler({"queryStringParameters": {"code": "c", "state": state}}, None)
    assert resp["headers"]["Location"].endswith("?ebay=error")
    assert ("USER#default", "TOKEN#ebay") not in table.items
