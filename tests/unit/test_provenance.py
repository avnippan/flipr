import json
import os
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

for _key, _value in {
    "AWS_DEFAULT_REGION": "us-east-1", "DYNAMODB_TABLE_NAME": "jobs-test",
    "S3_BUCKET_NAME": "bucket-test", "EBAY_APP_ID": "x", "EBAY_CERT_ID": "x",
    "TOKENS_TABLE_NAME": "t", "RATE_LIMITS_TABLE_NAME": "r", "BEDROCK_MODEL_ID": "m",
}.items():
    os.environ.setdefault(_key, _value)

from app.lambda_handlers import get_job, process_job  # noqa: E402
from app.services import provenance  # noqa: E402
from app.services.bedrock_vision import BedrockVisionService  # noqa: E402

RESPONSE = {
    "output": {"message": {"content": [{"text": '{"item_type": "tee"}'}]}},
    "usage": {"inputTokens": 120, "outputTokens": 30},
    "stopReason": "end_turn",
}


def test_record_call_is_a_noop_without_start():
    provenance._records.set(None)
    provenance.record_call("vision", "vision-v1", "m", RESPONSE, "x", time.perf_counter())


def test_vision_call_records_prompt_version_model_tokens_and_raw_text():
    records = provenance.start()
    service = BedrockVisionService()
    service._client = MagicMock(converse=MagicMock(return_value=RESPONSE))

    text = service._call_converse(b"img", "jpeg", "prompt")

    assert text == '{"item_type": "tee"}'
    assert len(records) == 1
    rec = records[0]
    assert rec["task"] == "vision"
    assert rec["prompt_version"].startswith("vision-v")
    assert rec["input_tokens"] == 120 and rec["output_tokens"] == 30
    assert rec["raw_output"] == '{"item_type": "tee"}'


def test_failed_job_still_saves_records_made_before_the_failure(monkeypatch):
    table = MagicMock()
    monkeypatch.setattr(process_job, "dynamodb", MagicMock(Table=MagicMock(return_value=table)))
    monkeypatch.setattr(process_job, "_get_image_bytes", MagicMock(return_value=b"x"))

    async def fake_analyze(*_):
        provenance.record_call("vision", "vision-v1", "m", RESPONSE, "raw", time.perf_counter())
        raise RuntimeError("boom")

    monkeypatch.setattr(process_job, "analyze_image", fake_analyze)
    event = {"Records": [{"body": json.dumps({"job_id": "j", "s3_key": "k"})}]}
    process_job.handler(event, SimpleNamespace(aws_request_id="r"))

    last_update = table.update_item.call_args_list[-1].kwargs["ExpressionAttributeValues"]
    assert json.loads(last_update[":generation"])[0]["raw_output"] == "raw"


def test_get_job_does_not_return_generation(monkeypatch):
    item = {"status": "complete", "created_at": "t", "generation": "[{}]"}
    monkeypatch.setattr(get_job, "dynamodb", MagicMock(Table=MagicMock(return_value=MagicMock(
        get_item=MagicMock(return_value={"Item": item})
    ))))
    resp = get_job.handler({"pathParameters": {"job_id": "j"}}, SimpleNamespace(aws_request_id="r"))
    assert "generation" not in json.loads(resp["body"])
