"""A photo the model or a guardrail refuses must fail the job with a clear,
non-retryable error instead of the generic "something went wrong"."""
import asyncio
import json
import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

for key, value in {
    "AWS_DEFAULT_REGION": "us-east-1", "DYNAMODB_TABLE_NAME": "jobs-test",
    "S3_BUCKET_NAME": "bucket-test", "EBAY_APP_ID": "x", "EBAY_CERT_ID": "x",
    "TOKENS_TABLE_NAME": "t", "RATE_LIMITS_TABLE_NAME": "r", "BEDROCK_MODEL_ID": "m",
}.items():
    os.environ.setdefault(key, value)

from app.lambda_handlers import process_job  # noqa: E402
from app.services import listing  # noqa: E402
from app.services.bedrock_vision import BedrockVisionService  # noqa: E402
from app.services.errors import (  # noqa: E402
    GUARDRAIL_OTHER,
    GuardrailBlocked,
    PhotoRefused,
    is_refusal_text,
)

EVENT = {"Records": [{"body": json.dumps({"job_id": "job-1", "s3_key": "uploads/job-1.jpg"})}]}
CONTEXT = SimpleNamespace(aws_request_id="req-1")


def test_plain_prose_reply_is_a_refusal():
    assert is_refusal_text("I can't help with identifying or describing this image.")


def test_json_reply_is_not_a_refusal():
    assert not is_refusal_text('{"item_type": "tee"}')
    # Broken JSON is still a parse error, not a refusal.
    assert not is_refusal_text('{"item_type": "tee"')


def test_vision_prose_reply_raises_photo_refused(monkeypatch):
    service = BedrockVisionService()
    monkeypatch.setattr(service, "_call_converse", lambda *a: "I'm not able to help with this image.")
    with pytest.raises(PhotoRefused):
        asyncio.run(service.analyze_image(b"jpeg", "image/jpeg"))


@pytest.mark.parametrize("stop_reason", ["content_filtered", "refusal"])
def test_vision_refusal_stop_reason_raises_photo_refused(monkeypatch, stop_reason):
    service = BedrockVisionService()
    service._client = MagicMock()
    service._client.converse.return_value = {"stopReason": stop_reason}
    with pytest.raises(PhotoRefused):
        service._call_converse(b"jpeg", "jpeg", "prompt")


@pytest.fixture
def table(monkeypatch):
    table = MagicMock()
    monkeypatch.setattr(process_job, "dynamodb", MagicMock(Table=MagicMock(return_value=table)))
    return table


def _failed_update(table):
    """The values written by the last update_item call."""
    return table.update_item.call_args.kwargs["ExpressionAttributeValues"]


def _run_with_vision_error(monkeypatch, exc):
    async def boom(*_):
        raise exc

    monkeypatch.setattr(process_job, "_get_image_bytes", MagicMock(return_value=b"jpeg"))
    monkeypatch.setattr(process_job, "analyze_image", boom)
    process_job.handler(EVENT, CONTEXT)


def test_refused_photo_job_has_error_code_and_clear_message(monkeypatch, table):
    _run_with_vision_error(monkeypatch, PhotoRefused())
    values = _failed_update(table)
    assert values[":status"] == "failed"
    assert values[":error_code"] == "photo_refused"
    assert values[":error"] == process_job.PHOTO_REFUSED_MSG


def test_guardrail_block_job_has_error_code(monkeypatch, table):
    _run_with_vision_error(monkeypatch, GuardrailBlocked(GUARDRAIL_OTHER))
    assert _failed_update(table)[":error_code"] == "photo_refused"


def test_other_failures_keep_generic_message_and_no_error_code(monkeypatch, table):
    _run_with_vision_error(monkeypatch, RuntimeError("boom"))
    values = _failed_update(table)
    assert values[":error"] == process_job.GENERIC_ERROR_MSG
    assert ":error_code" not in values


def test_all_listing_drafts_refused_raises_photo_refused(monkeypatch):
    async def refused(*_):
        raise GuardrailBlocked(GUARDRAIL_OTHER)

    monkeypatch.setattr(listing, "_draft_for_platform", refused)
    with pytest.raises(PhotoRefused):
        asyncio.run(listing.draft_listings(MagicMock(), MagicMock()))
