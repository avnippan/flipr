import json
import os
import time
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("TOKENS_TABLE_NAME", "tokens-test")

from app.lambda_handlers import marketplaces as handler_mod  # noqa: E402
from app.services import auth, ebay_token_store, marketplaces, session_token  # noqa: E402
from app.services.marketplaces import ebay as ebay_adapter  # noqa: E402


class FakeTable:
    def __init__(self):
        self.items = {}

    def put_item(self, Item, **_):
        self.items[(Item["PK"], Item["SK"])] = dict(Item)

    def get_item(self, Key, **_):
        item = self.items.get((Key["PK"], Key["SK"]))
        return {"Item": dict(item)} if item else {}

    def delete_item(self, Key, ConditionExpression=None, ReturnValues=None):
        k = (Key["PK"], Key["SK"])
        if ConditionExpression and k not in self.items:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "DeleteItem")
        old = self.items.pop(k, None)
        return {"Attributes": old} if ReturnValues else {}


class FakeKms:
    def encrypt(self, KeyId, Plaintext, EncryptionContext):
        return {"CiphertextBlob": b"enc:" + Plaintext}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("APP_BASE_URL", "https://app.example")
    monkeypatch.setenv("EBAY_OAUTH_ENABLED", "true")
    monkeypatch.setenv("EBAY_APP_ID", "app-id-test")
    monkeypatch.setenv("EBAY_CERT_ID", "cert-id-test")
    monkeypatch.setenv("EBAY_RU_NAME", "ru-name-test")
    monkeypatch.setenv("EBAY_TOKEN_KMS_KEY_ID", "key-test")
    monkeypatch.setattr(session_token, "_invite_code", "let-me-in")
    monkeypatch.setattr(session_token, "_fetched_at", time.time())


@pytest.fixture
def table(monkeypatch):
    t = FakeTable()
    monkeypatch.setattr(ebay_token_store, "_table", lambda: t)
    monkeypatch.setattr(ebay_token_store, "_kms", lambda: FakeKms())
    return t


def call(resource, method="GET", marketplace_id=None, signed_in=True, query=None):
    headers = {"Authorization": f"Bearer {session_token.issue_token()}"} if signed_in else {}
    return handler_mod.handler({
        "resource": resource, "httpMethod": method, "headers": headers,
        "pathParameters": {"marketplace_id": marketplace_id} if marketplace_id else None,
        "queryStringParameters": query,
    }, None)


def body(resp):
    return json.loads(resp["body"])


# ── Registry ───────────────────────────────────────────────────────────────────

def test_registry_lists_ebay_as_oauth_and_poshmark_as_copy_only():
    kinds = {m.id: m.kind for m in marketplaces.REGISTRY.values()}
    assert kinds == {"ebay": "oauth", "poshmark": "copy_only"}


def test_describe_marks_connected_only_for_enabled_oauth_marketplaces():
    out = {m["id"]: m for m in marketplaces.describe("u1", lambda user, mid: True)}
    assert out["ebay"]["connected"] and out["ebay"]["can_post"]
    assert out["poshmark"]["connected"] is False and out["poshmark"]["can_post"] is False
    assert out["poshmark"]["enabled"] is True


def test_describe_when_flag_off_shows_ebay_disabled_and_never_connected(monkeypatch):
    monkeypatch.setenv("EBAY_OAUTH_ENABLED", "false")
    out = {m["id"]: m for m in marketplaces.describe("u1", lambda user, mid: True)}
    assert out["ebay"]["enabled"] is False and out["ebay"]["connected"] is False


# ── Routes ─────────────────────────────────────────────────────────────────────

def test_every_route_but_the_callback_needs_sign_in(table):
    assert call("/marketplaces", signed_in=False)["statusCode"] == 401
    assert call("/marketplaces/{marketplace_id}/connect", "POST", "ebay", signed_in=False)["statusCode"] == 401
    assert call("/marketplaces/{marketplace_id}/connection", "DELETE", "ebay", signed_in=False)["statusCode"] == 401
    assert table.items == {}


def test_list_reports_connection_per_user(table):
    ebay_token_store.save_tokens("default", access_token="a", expires_in=60, refresh_token="r")
    ebay_token_store.save_tokens("someone-else", access_token="a", expires_in=60, refresh_token="r", marketplace="poshmark")
    out = {m["id"]: m for m in body(call("/marketplaces"))["marketplaces"]}  # demo session = user "default"
    assert out["ebay"]["connected"] is True
    assert out["poshmark"]["connected"] is False


def test_connect_returns_consent_url_and_remembers_marketplace_in_state(table):
    resp = call("/marketplaces/{marketplace_id}/connect", "POST", "ebay")
    assert resp["statusCode"] == 200 and body(resp)["url"].startswith("https://auth.ebay.com/")
    (key, row), = [(k, v) for k, v in table.items.items() if k[0].startswith("OAUTHSTATE#")]
    assert row["marketplace"] == "ebay" and row["user_id"] == "default"


def test_connect_refuses_copy_only_unknown_and_disabled_marketplaces(table, monkeypatch):
    assert call("/marketplaces/{marketplace_id}/connect", "POST", "poshmark")["statusCode"] == 400
    assert call("/marketplaces/{marketplace_id}/connect", "POST", "etsy")["statusCode"] == 404
    monkeypatch.setenv("EBAY_OAUTH_ENABLED", "false")
    assert call("/marketplaces/{marketplace_id}/connect", "POST", "ebay")["statusCode"] == 404
    assert table.items == {}


def test_callback_stores_tokens_for_the_user_who_started_sign_in(table, monkeypatch):
    state = ebay_token_store.create_state("user-7", "ebay")
    seen = {}
    monkeypatch.setattr(ebay_adapter, "exchange_code",
                        lambda code: seen.setdefault("code", code) and
                        {"access_token": "A", "expires_in": 7200, "refresh_token": "R", "refresh_token_expires_in": 100})
    resp = call("/marketplaces/{marketplace_id}/callback", marketplace_id="ebay", signed_in=False,
                query={"code": "the-code", "state": state})
    assert resp["statusCode"] == 302 and resp["headers"]["Location"] == "https://app.example/?ebay=connected"
    assert seen["code"] == "the-code"
    assert ebay_token_store.has_tokens("user-7") is True
    assert ebay_token_store.has_tokens("default") is False


def test_callback_with_bad_or_mismatched_state_stores_nothing_and_never_calls_the_marketplace(table, monkeypatch):
    monkeypatch.setattr(ebay_adapter, "exchange_code", MagicMock(side_effect=AssertionError("must not be called")))
    other = ebay_token_store.create_state("user-7", "poshmark")  # state issued for a different marketplace
    for query in ({"code": "c", "state": "forged"}, {"code": "c"}, {"state": "s"}, None, {"code": "c", "state": other}):
        resp = call("/marketplaces/{marketplace_id}/callback", marketplace_id="ebay", signed_in=False, query=query)
        assert resp["headers"]["Location"].endswith("?ebay=error")
    assert ebay_token_store.has_tokens("user-7") is False


def test_callback_reports_error_when_the_marketplace_refuses_the_code(table, monkeypatch):
    state = ebay_token_store.create_state("user-7", "ebay")
    monkeypatch.setattr(ebay_adapter, "exchange_code", MagicMock(side_effect=RuntimeError("boom")))
    resp = call("/marketplaces/{marketplace_id}/callback", marketplace_id="ebay", signed_in=False,
                query={"code": "c", "state": state})
    assert resp["headers"]["Location"].endswith("?ebay=error")
    assert ebay_token_store.has_tokens("user-7") is False


def test_callback_is_404_when_the_flag_is_off(table, monkeypatch):
    monkeypatch.setenv("EBAY_OAUTH_ENABLED", "false")
    resp = call("/marketplaces/{marketplace_id}/callback", marketplace_id="ebay", signed_in=False,
                query={"code": "c", "state": "s"})
    assert resp["statusCode"] == 404


def test_disconnect_removes_only_the_callers_tokens(table):
    ebay_token_store.save_tokens("default", access_token="a", expires_in=60, refresh_token="r")
    ebay_token_store.save_tokens("user-7", access_token="a", expires_in=60, refresh_token="r")
    assert call("/marketplaces/{marketplace_id}/connection", "DELETE", "ebay")["statusCode"] == 200
    assert ebay_token_store.has_tokens("default") is False
    assert ebay_token_store.has_tokens("user-7") is True


def test_signed_in_cognito_user_is_the_one_connected(table, monkeypatch):
    monkeypatch.setattr(auth, "identify", lambda event: auth.Identity("cog-1", "cognito"))
    call("/marketplaces/{marketplace_id}/connect", "POST", "ebay")
    row = next(v for k, v in table.items.items() if k[0].startswith("OAUTHSTATE#"))
    assert row["user_id"] == "cog-1"
