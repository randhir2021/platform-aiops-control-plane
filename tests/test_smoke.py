"""Backend evidence must contain actual matching spans and logs, not only service labels."""

import base64
import json
from typing import Any
from unittest.mock import Mock

import pytest

from scripts import smoke


def test_trace_evidence_checks_trace_ids_and_actual_spans() -> None:
    trace_id = "ab" * 16
    encoded_trace = base64.b64encode(bytes.fromhex(trace_id)).decode()
    encoded_span = base64.b64encode(bytes.fromhex("cd" * 8)).decode()
    batch: dict[str, Any] = {
        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "payment"}}]},
        "scopeSpans": [{"spans": [{"traceId": encoded_trace, "spanId": encoded_span}]}],
    }
    assert smoke.trace_spans({"batches": [batch]}, trace_id) == {"payment": {"cd" * 8}}
    assert smoke.trace_spans({"resourceSpans": [batch]}, "00" * 16) == {}
    del batch["scopeSpans"]
    assert smoke.trace_spans({"batches": [batch]}, trace_id) == {}


def test_log_evidence_requires_a_span_in_the_same_service() -> None:
    trace_id = "ab" * 16
    record = {"service": "payment", "trace_id": trace_id, "span_id": "cd" * 8}
    body = {"data": {"result": [{"values": [["timestamp", json.dumps(record)]]}]}}
    assert smoke.log_services(body, trace_id, {"payment": {"cd" * 8}}) == {"payment"}
    assert smoke.log_services(body, trace_id, {"gateway": {"cd" * 8}}) == set()
    assert smoke.log_services(body, "00" * 16, {"payment": {"cd" * 8}}) == set()


def test_missing_backend_evidence_fails_without_claiming_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(smoke, "get", Mock(return_value=(200, {}, "")))
    monkeypatch.setattr(smoke.time, "monotonic", Mock(side_effect=[0, 0, 2]))
    monkeypatch.setattr(smoke.time, "sleep", Mock())
    with pytest.raises(RuntimeError, match="not retrieved"):
        smoke.wait_for_evidence("ab" * 16, timeout=1)


def test_smoke_rejects_external_urls() -> None:
    with pytest.raises(ValueError, match="loopback"):
        smoke.get("https://example.com")
