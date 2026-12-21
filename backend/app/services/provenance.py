"""Record how each model output was produced.

Every Bedrock call adds one record: which prompt version and model made it,
how many tokens it used, how long it took, and the raw text the model returned.
process_job saves the records on the job row so a bad listing can be traced
back later. Records are internal only; get_job does not return them.

The records live in a ContextVar so the Bedrock services can add to them
without every function in between having to pass them along.
"""

import contextvars
import time

_records: contextvars.ContextVar[list | None] = contextvars.ContextVar("generation_records", default=None)


def start() -> list:
    """Begin collecting records for one job. Returns the (empty) list."""
    records: list = []
    _records.set(records)
    return records


def record_call(task: str, prompt_version: str, model_id: str, response: dict, raw_text: str, started: float) -> None:
    """Add one record from a Bedrock Converse response. Does nothing if
    start() was not called, so scripts and tests can use the services freely."""
    records = _records.get()
    if records is None:
        return
    usage = response.get("usage", {})
    records.append({
        "task": task,
        "prompt_version": prompt_version,
        "model_id": model_id,
        "input_tokens": usage.get("inputTokens"),
        "output_tokens": usage.get("outputTokens"),
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "stop_reason": response.get("stopReason"),
        "raw_output": raw_text,
    })
