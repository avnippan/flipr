import json
import os
import time
from unittest.mock import MagicMock

import pytest

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("DYNAMODB_TABLE_NAME", "jobs-test")

from app.lambda_handlers import get_job  # noqa: E402
from app.services import auth, session_token  # noqa: E402


def job(owner):
    item = {"PK": "JOB#j1", "SK": "META", "status": "complete", "created_at": 1}
    if owner is not None:
        item["user_id"] = owner
    return item


@pytest.fixture
def table(monkeypatch):
    t = MagicMock()
    monkeypatch.setattr(get_job, "dynamodb", MagicMock(Table=lambda name: t))
    monkeypatch.setattr(session_token, "_invite_code", "let-me-in")
    monkeypatch.setattr(session_token, "_fetched_at", time.time())
    return t


@pytest.fixture
def read_as(table, monkeypatch):
    """read_as(item, who): call GET /jobs/j1 as `who` (None = signed out)."""
    def _read(item, who):
        table.get_item.return_value = {"Item": item}
        monkeypatch.setattr(auth, "identify", lambda event: who)
        return get_job.handler({"pathParameters": {"job_id": "j1"}, "headers": {}}, None)
    return _read


def test_owner_can_read_their_job(read_as):
    resp = read_as(job("user-a"), auth.Identity("user-a", "cognito"))
    assert resp["statusCode"] == 200 and json.loads(resp["body"])["status"] == "complete"


def test_other_user_or_signed_out_visitor_gets_404_not_403(read_as):
    assert read_as(job("user-a"), auth.Identity("user-b", "cognito"))["statusCode"] == 404
    assert read_as(job("user-a"), None)["statusCode"] == 404
    assert read_as(job("user-a"), auth.Identity("default", "demo"))["statusCode"] == 404


def test_demo_and_older_jobs_stay_readable_without_sign_in(read_as):
    assert read_as(job("default"), None)["statusCode"] == 200
    assert read_as(job(None), None)["statusCode"] == 200
