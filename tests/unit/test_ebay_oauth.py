import json
import os
from urllib.parse import parse_qs, urlparse

import pytest

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("TOKENS_TABLE_NAME", "tokens-test")
os.environ.setdefault("EBAY_TOKEN_KMS_KEY_ID", "key-test")

from botocore.exceptions import ClientError  # noqa: E402

from app.services import ebay_oauth, ebay_token_store  # noqa: E402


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


def test_flag_defaults_to_off(monkeypatch):
    monkeypatch.delenv("EBAY_OAUTH_ENABLED", raising=False)
    assert ebay_oauth.is_enabled() is False
    monkeypatch.setenv("EBAY_OAUTH_ENABLED", "false")
    assert ebay_oauth.is_enabled() is False
    monkeypatch.setenv("EBAY_OAUTH_ENABLED", "true")
    assert ebay_oauth.is_enabled() is True


def test_consent_url_has_ebay_login_params():
    q = parse_qs(urlparse(ebay_oauth.build_consent_url("STATE1")).query)
    url = urlparse(ebay_oauth.build_consent_url("STATE1"))
    assert url.netloc == "auth.ebay.com"
    assert q["client_id"] == ["app-id-test"]
    assert q["redirect_uri"] == ["ru-name-test"]
    assert q["response_type"] == ["code"]
    assert q["state"] == ["STATE1"]
    assert "sell.inventory" in q["scope"][0]


def test_state_works_once_then_is_gone(table):
    state = ebay_token_store.create_state("default", "ebay")
    assert ebay_token_store.consume_state(state) == {"user_id": "default", "marketplace": "ebay"}
    assert ebay_token_store.consume_state(state) is None
    assert ebay_token_store.consume_state("never-issued") is None


def test_expired_state_is_refused(table):
    state = ebay_token_store.create_state("default", "ebay", now=1000)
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


def test_has_tokens_and_delete_tokens(table):
    table.get_item = lambda Key, **_: {"Item": {"PK": Key["PK"]}} if (Key["PK"], Key["SK"]) in table.items else {}
    table.delete_item = lambda Key, **_: table.items.pop((Key["PK"], Key["SK"]), None)
    assert ebay_token_store.has_tokens("u1") is False
    ebay_token_store.save_tokens("u1", access_token="a", expires_in=1, refresh_token="r")
    assert ebay_token_store.has_tokens("u1") is True
    assert ebay_token_store.has_tokens("u1", "other") is False
    ebay_token_store.delete_tokens("u1")
    assert ebay_token_store.has_tokens("u1") is False
