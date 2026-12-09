"""Exercise real loopback requests, SDK propagation, faults, and OTLP wire exports."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from unittest.mock import Mock
from urllib.error import URLError
from urllib.request import Request, urlopen

import pytest
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode
from pydantic import ValidationError

from platform_aiops import demo
from scripts.smoke import get


@pytest.fixture(scope="module")
def chain() -> Iterator[tuple[str, InMemorySpanExporter, InMemoryLogRecordExporter]]:
    spans = InMemorySpanExporter()
    logs = InMemoryLogRecordExporter()
    downstream = None
    with ExitStack() as stack:
        for service in ("payment", "order", "gateway"):
            telemetry = demo.Telemetry(service)
            telemetry.traces.add_span_processor(SimpleSpanProcessor(spans))
            telemetry.logs.add_log_record_processor(SimpleLogRecordProcessor(logs))
            stack.callback(telemetry.shutdown)
            settings = demo.Settings.model_validate(
                {
                    "service": service,
                    "port": 0,
                    "downstream_url": downstream,
                    "faults_enabled": True,
                }
            )
            server = demo.create_server(demo.Application(settings, telemetry))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            stack.callback(server.server_close)
            stack.callback(server.shutdown)
            downstream = f"http://127.0.0.1:{server.server_port}"
        yield downstream, spans, logs


def test_w3c_chain_and_correlated_logs(
    chain: tuple[str, InMemorySpanExporter, InMemoryLogRecordExporter],
) -> None:
    base, exporter, log_exporter = chain
    exporter.clear()
    log_exporter.clear()
    trace_id = "a" * 32
    parent_id = "b" * 16
    request = Request(  # noqa: S310 - Test-owned loopback server.
        base + "/checkout",
        headers={
            "traceparent": f"00-{trace_id}-{parent_id}-01",
            "Authorization": "private-value-must-not-be-logged",
        },
    )
    with urlopen(request, timeout=5) as response:  # noqa: S310
        assert response.status == 200
        assert response.headers["X-Trace-ID"] == trace_id
    spans = exporter.get_finished_spans()
    assert len(spans) == 5
    assert {span.context.trace_id for span in spans} == {int(trace_id, 16)}
    servers = [span for span in spans if span.kind == SpanKind.SERVER]
    assert {span.resource.attributes["service.name"] for span in servers} == {
        "gateway",
        "order",
        "payment",
    }
    gateway = next(
        span for span in servers if span.resource.attributes["service.name"] == "gateway"
    )
    assert gateway.parent.span_id == int(parent_id, 16)
    span_ids = {span.context.span_id for span in spans}
    assert all(span.parent.span_id in span_ids for span in spans if span is not gateway)
    logs = log_exporter.get_finished_logs()
    assert len(logs) == 3
    for record in logs:
        log = record.log_record
        body = json.loads(log.body)
        assert log.trace_id == int(trace_id, 16)
        assert body["trace_id"] == trace_id
        assert body["span_id"] == f"{log.span_id:016x}"
        assert log.span_id in span_ids
        assert "private-value" not in log.body


@pytest.mark.parametrize(
    "fault,status,count",
    [
        ("none", 200, 5),
        ("gateway-error", 503, 1),
        ("order-error", 503, 3),
        ("payment-error", 503, 5),
        ("payment-delay", 200, 5),
    ],
)
def test_faults_over_real_http(
    chain: tuple[str, InMemorySpanExporter, InMemoryLogRecordExporter],
    fault: str,
    status: int,
    count: int,
) -> None:
    base, exporter, _ = chain
    exporter.clear()
    started = time.monotonic()
    actual, body, trace_id = get(base + "/checkout", fault)
    elapsed = time.monotonic() - started
    assert actual == status
    assert body["service"] == "gateway"
    assert len(trace_id) == 32
    spans = exporter.get_finished_spans()
    assert len(spans) == count
    if status == 503:
        assert all(span.status.status_code == StatusCode.ERROR for span in spans)
    if fault == "payment-delay":
        assert elapsed >= 0.7


def test_invalid_fault_and_health_do_not_create_telemetry(
    chain: tuple[str, InMemorySpanExporter, InMemoryLogRecordExporter],
) -> None:
    base, exporter, _ = chain
    exporter.clear()
    assert get(base + "/checkout", "unknown")[0] == 400
    assert get(base + "/healthz")[0] == 200
    assert get(base + "/private?token=hidden")[0] == 404
    assert not exporter.get_finished_spans()


def test_faults_disabled_by_default() -> None:
    telemetry = demo.Telemetry("payment")
    try:
        app = demo.Application(demo.Settings(service="payment"), telemetry)
        assert app.handle("/pay", {"x-demo-fault": "payment-error"})[0] == 400
    finally:
        telemetry.shutdown()


@pytest.mark.parametrize(
    "values",
    [
        {"service": "unknown"},
        {"service": "payment", "port": -1},
        {"service": "gateway", "downstream_url": "file:///etc/passwd"},
        {"service": "payment", "faults_enabled": "sometimes"},
    ],
)
def test_configuration_is_validated(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        demo.Settings.model_validate(values)


@pytest.mark.parametrize(
    "error,status",
    [
        (URLError("offline"), 502),
        (TimeoutError(), 504),
        (URLError(TimeoutError()), 504),
    ],
)
def test_upstream_failures_are_bounded(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    status: int,
) -> None:
    monkeypatch.setattr(demo, "urlopen", Mock(side_effect=error))
    telemetry = demo.Telemetry("order")
    try:
        settings = demo.Settings.model_validate(
            {
                "service": "order",
                "downstream_url": "http://payment:8080",
            }
        )
        assert demo.Application(settings, telemetry).handle("/order", {})[0] == status
    finally:
        telemetry.shutdown()


def test_otlp_http_protobuf_exports() -> None:
    payloads: dict[str, bytes] = {}

    class Sink(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            assert self.headers["Content-Type"] == "application/x-protobuf"
            payloads[self.path] = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Sink)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    telemetry = demo.Telemetry("payment", f"http://127.0.0.1:{server.server_port}")
    try:
        _, _, trace_id = demo.Application(demo.Settings(service="payment"), telemetry).handle(
            "/pay", {}
        )
        assert telemetry.traces.force_flush()
        assert telemetry.logs.force_flush()
        traces = ExportTraceServiceRequest.FromString(payloads["/v1/traces"])
        logs = ExportLogsServiceRequest.FromString(payloads["/v1/logs"])
        span = traces.resource_spans[0].scope_spans[0].spans[0]
        log = logs.resource_logs[0].scope_logs[0].log_records[0]
        assert span.trace_id.hex() == log.trace_id.hex() == trace_id
        assert span.span_id == log.span_id
        assert json.loads(log.body.string_value)["trace_id"] == trace_id
    finally:
        telemetry.shutdown()
        server.shutdown()
        server.server_close()
