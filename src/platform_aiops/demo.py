"""Three deliberately small HTTP services with W3C propagation and bounded faults."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping
from enum import StrEnum
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.logs import SeverityNumber
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import SpanKind, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, ValidationError


class Fault(StrEnum):
    NONE = "none"
    GATEWAY_ERROR = "gateway-error"
    ORDER_ERROR = "order-error"
    PAYMENT_ERROR = "payment-error"
    PAYMENT_DELAY = "payment-delay"


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service: Literal["gateway", "order", "payment"]
    port: int = Field(default=8080, ge=0, le=65535)
    downstream_url: AnyHttpUrl | None = None
    faults_enabled: bool = False


class Telemetry:
    def __init__(self, service: str, endpoint: str | None = None) -> None:
        resource = Resource.create({"service.name": service, "service.namespace": "platform-aiops"})
        self.traces = TracerProvider(resource=resource)
        self.logs = LoggerProvider(resource=resource)
        self.tracer = self.traces.get_tracer(__name__)
        self.logger = self.logs.get_logger(__name__)
        if endpoint:
            self.traces.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint + "/v1/traces", timeout=2))
            )
            self.logs.add_log_record_processor(
                BatchLogRecordProcessor(OTLPLogExporter(endpoint=endpoint + "/v1/logs", timeout=2))
            )

    def record(self, service: str, status: int, fault: Fault) -> None:
        context = trace.get_current_span().get_span_context()
        body = json.dumps(
            {
                "event": "request.completed",
                "service": service,
                "status": status,
                "fault": fault.value,
                "trace_id": f"{context.trace_id:032x}",
                "span_id": f"{context.span_id:016x}",
            },
            separators=(",", ":"),
        )
        print(body, flush=True)
        self.logger.emit(
            body=body,
            severity_number=SeverityNumber.ERROR if status >= 500 else SeverityNumber.INFO,
            attributes={"http.response.status_code": status},
        )

    def shutdown(self) -> None:
        self.traces.shutdown()
        self.logs.shutdown()


PROPAGATOR = TraceContextTextMapPropagator()
ROUTES = {"gateway": "/checkout", "order": "/order", "payment": "/pay"}


class Application:
    def __init__(self, settings: Settings, telemetry: Telemetry) -> None:
        self.settings = settings
        self.telemetry = telemetry

    def call_downstream(self, fault: Fault) -> int:
        settings = self.settings
        if settings.downstream_url is None:
            return 200
        route = "/order" if settings.service == "gateway" else "/pay"
        headers = {"X-Demo-Fault": fault.value}
        with self.telemetry.tracer.start_as_current_span("HTTP GET " + route, kind=SpanKind.CLIENT):
            PROPAGATOR.inject(headers)
            request = Request(  # noqa: S310 - Pydantic permits only HTTP(S) operator URLs.
                str(settings.downstream_url).rstrip("/") + route, headers=headers
            )
            try:
                # The URL is operator configuration, never derived from a request.
                with urlopen(request, timeout=2) as response:  # noqa: S310
                    return int(response.status)
            except HTTPError as error:
                trace.get_current_span().set_status(StatusCode.ERROR)
                error.close()
                return error.code
            except TimeoutError:
                trace.get_current_span().set_status(StatusCode.ERROR)
                return 504
            except URLError as error:
                trace.get_current_span().set_status(StatusCode.ERROR)
                return 504 if isinstance(error.reason, TimeoutError) else 502

    def handle(self, path: str, headers: Mapping[str, str]) -> tuple[int, dict[str, str], str]:
        if path == "/healthz":
            return 200, {"status": "ok"}, ""
        if path != ROUTES[self.settings.service]:
            return 404, {"status": "not-found"}, ""
        try:
            fault = Fault(headers.get("x-demo-fault", "none"))
        except ValueError:
            return 400, {"status": "invalid-fault"}, ""
        if fault != Fault.NONE and not self.settings.faults_enabled:
            return 400, {"status": "faults-disabled"}, ""
        with self.telemetry.tracer.start_as_current_span(
            "GET " + path,
            context=PROPAGATOR.extract(dict(headers)),
            kind=SpanKind.SERVER,
            attributes={
                "http.request.method": "GET",
                "http.route": path,
                "demo.fault": fault.value,
            },
        ) as span:
            status = 200
            if fault.value == self.settings.service + "-error":
                status = 503
            else:
                if self.settings.service == "payment" and fault == Fault.PAYMENT_DELAY:
                    time.sleep(0.75)
                status = self.call_downstream(fault)
            span.set_attribute("http.response.status_code", status)
            if status >= 500:
                span.set_status(StatusCode.ERROR)
            self.telemetry.record(self.settings.service, status, fault)
            return (
                status,
                {"service": self.settings.service, "status": "ok" if status == 200 else "error"},
                f"{span.get_span_context().trace_id:032x}",
            )


def create_server(application: Application, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            status, body, trace_id = application.handle(
                self.path, {key.lower(): value for key, value in self.headers.items()}
            )
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Trace-ID", trace_id)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: object) -> None:
            # Do not log raw URLs, headers, or caller-controlled personal data.
            return

    return ThreadingHTTPServer((host, application.settings.port), Handler)


def main() -> None:
    try:
        settings = Settings.model_validate(
            {
                "service": os.environ["SERVICE_NAME"],
                "port": os.environ.get("PORT", "8080"),
                "downstream_url": os.environ.get("DOWNSTREAM_URL"),
                "faults_enabled": os.environ.get("DEMO_FAULTS_ENABLED", "false"),
            }
        )
        if settings.service != "payment" and settings.downstream_url is None:
            raise SystemExit("DOWNSTREAM_URL is required for gateway and order")
    except (KeyError, ValidationError):
        raise SystemExit("Invalid service configuration") from None
    telemetry = Telemetry(settings.service, os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"))
    server = create_server(Application(settings, telemetry), host="0.0.0.0")  # noqa: S104
    try:
        server.serve_forever()
    finally:
        server.server_close()
        telemetry.shutdown()


if __name__ == "__main__":
    main()
