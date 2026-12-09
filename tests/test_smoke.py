"""Backend evidence must contain actual matching spans and logs, not only service labels."""

import base64
import json
import secrets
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


@pytest.mark.parametrize("url", ["https://example.com", "http://127.0.0.1:80@example.com/"])
def test_smoke_rejects_external_urls(url: str) -> None:
    with pytest.raises(ValueError, match="loopback"):
        smoke.get(url)


@pytest.mark.parametrize("trace_link", ["${__value.raw}", ""])
def test_grafana_verifies_the_provisioned_link_without_exposing_credentials(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    trace_link: str,
) -> None:
    credential = secrets.token_urlsafe(32)
    monkeypatch.setattr(
        smoke,
        "kubectl",
        Mock(
            return_value=json.dumps(
                {
                    "data": {"password": base64.b64encode(credential.encode()).decode()},
                }
            )
        ),
    )

    def response(url: str, *, authorization: str) -> tuple[int, Any, str]:
        assert base64.b64decode(authorization.removeprefix("Basic ")).decode() == (
            "demo-admin:" + credential
        )
        if url.endswith("/health"):
            return 200, {"status": "OK"}, ""
        if url.endswith("/loki"):
            return (
                200,
                {
                    "jsonData": {
                        "derivedFields": [
                            {"datasourceUid": "tempo", "url": trace_link},
                        ]
                    }
                },
                "",
            )
        return (
            200,
            {
                "jsonData": {
                    "tracesToLogsV2": {
                        "datasourceUid": "loki",
                        "filterByTraceID": True,
                    }
                }
            },
            "",
        )

    monkeypatch.setattr(smoke, "get", response)
    if trace_link:
        assert smoke.grafana_checks() == {"tempo": "OK", "loki": "OK", "trace_log_links": "OK"}
    else:
        with pytest.raises(RuntimeError, match="trace link"):
            smoke.grafana_checks()
    captured = capsys.readouterr()
    assert credential not in captured.out + captured.err


@pytest.mark.parametrize("failure", ["correlation", "health"])
def test_grafana_rejects_broken_correlation_or_backend_health(
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    encoded = base64.b64encode(secrets.token_urlsafe(32).encode()).decode()
    monkeypatch.setattr(
        smoke,
        "kubectl",
        Mock(
            return_value=json.dumps(
                {
                    "data": {"password": encoded},
                }
            )
        ),
    )
    monkeypatch.setattr(
        smoke,
        "get",
        Mock(
            side_effect=[
                (
                    200,
                    {
                        "jsonData": {
                            "derivedFields": [
                                {"datasourceUid": "tempo", "url": "${__value.raw}"},
                            ]
                        }
                    },
                    "",
                ),
                (
                    200,
                    {
                        "jsonData": {
                            "tracesToLogsV2": {
                                "datasourceUid": "loki",
                                "filterByTraceID": failure != "correlation",
                            }
                        }
                    },
                    "",
                ),
                (503, {"status": "ERROR"}, ""),
            ]
        ),
    )
    with pytest.raises(RuntimeError, match="log correlation|health"):
        smoke.grafana_checks()
