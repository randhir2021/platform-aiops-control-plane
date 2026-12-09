"""Generate real traffic, verify fault responses, and retrieve correlated backend data."""

from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import time
from contextlib import ExitStack
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from scripts.local import KUBECONFIG, NAME, STATE, kubectl


def get(url: str, fault: str = "none", *, authorization: str | None = None) -> tuple[int, Any, str]:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or parsed.port is None
        or parsed.username is not None
    ):
        raise ValueError("Smoke requests must use a loopback port-forward")
    headers = {"X-Demo-Fault": fault, "Accept": "application/json"}
    if authorization is not None:
        headers["Authorization"] = authorization
    request = Request(  # noqa: S310 - Loopback-only smoke requests.
        url, headers=headers
    )
    try:
        response = urlopen(request, timeout=5)  # noqa: S310
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response), response.headers.get("X-Trace-ID", "")


def grafana_checks() -> dict[str, str]:
    """Use the generated credential only in memory and query the provisioned settings."""
    secret = json.loads(
        kubectl("-n", "platform-aiops", "get", "secret", "grafana-admin", "-o", "json")
    )
    password = base64.b64decode(secret["data"]["password"]).decode()
    authorization = "Basic " + base64.b64encode(("demo-admin:" + password).encode()).decode()
    base = "http://127.0.0.1:13000/api/datasources/uid/"
    status, loki, _ = get(base + "loki", authorization=authorization)
    fields = loki.get("jsonData", {}).get("derivedFields", [])
    if status != 200 or not any(
        field.get("datasourceUid") == "tempo" and field.get("url") == "${__value.raw}"
        for field in fields
    ):
        raise RuntimeError("Grafana Loki trace link was not provisioned correctly")
    status, tempo, _ = get(base + "tempo", authorization=authorization)
    links = tempo.get("jsonData", {}).get("tracesToLogsV2", {})
    if status != 200 or links.get("datasourceUid") != "loki" or not links.get("filterByTraceID"):
        raise RuntimeError("Grafana Tempo log correlation was not provisioned correctly")
    for uid in ("tempo", "loki"):
        status, health, _ = get(base + uid + "/health", authorization=authorization)
        if status != 200 or health.get("status") != "OK":
            raise RuntimeError(f"Grafana {uid} data-source health failed")
    return {"tempo": "OK", "loki": "OK", "trace_log_links": "OK"}


def identifier(value: str, length: int) -> str:
    if re.fullmatch(r"[a-fA-F0-9]{" + str(length * 2) + r"}", value):
        return value.lower()
    decoded = base64.b64decode(value, validate=True)
    if len(decoded) != length:
        raise ValueError("Invalid telemetry identifier")
    return decoded.hex()


def trace_spans(body: dict[str, Any], trace_id: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for batch in body.get("batches", body.get("resourceSpans", [])):
        service = next(
            (
                attribute["value"]["stringValue"]
                for attribute in batch["resource"]["attributes"]
                if attribute["key"] == "service.name"
            ),
            "",
        )
        for scope in batch.get("scopeSpans", []):
            for span in scope.get("spans", []):
                if identifier(span["traceId"], 16) == trace_id:
                    found.setdefault(service, set()).add(identifier(span["spanId"], 8))
    return found


def log_services(body: dict[str, Any], trace_id: str, spans: dict[str, set[str]]) -> set[str]:
    found = set()
    for stream in body.get("data", {}).get("result", []):
        for _, line in stream["values"]:
            record = json.loads(line)
            if record.get("trace_id") == trace_id and record.get("span_id") in spans.get(
                record.get("service", ""), set()
            ):
                found.add(record["service"])
    return found


def wait_for_evidence(trace_id: str, timeout: float = 60) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    query = urlencode(
        {
            "query": '{service_namespace="platform-aiops"} |= "' + trace_id + '"',
            "limit": "1000",
            "since": "5m",
        }
    )
    expected = {"gateway", "order", "payment"}
    while time.monotonic() < deadline:
        try:
            trace_status, trace_body, _ = get(f"http://127.0.0.1:13200/api/traces/{trace_id}")
            log_status, log_body, _ = get("http://127.0.0.1:13100/loki/api/v1/query_range?" + query)
            spans = trace_spans(trace_body, trace_id) if trace_status == 200 else {}
            if (
                trace_status == 200
                and log_status == 200
                and set(spans) == expected
                and sum(len(ids) for ids in spans.values()) >= 5
                and log_services(log_body, trace_id, spans) == expected
            ):
                return {"trace_id": trace_id, "trace": trace_body, "logs": log_body}
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise RuntimeError(f"Trace and correlated logs were not retrieved for all services: {trace_id}")


def smoke() -> None:
    executable = shutil.which("kubectl")
    if executable is None:
        raise RuntimeError("kubectl is required")
    for file in ("telemetry.json", "grafana.json"):
        (STATE / file).unlink(missing_ok=True)
    with ExitStack() as stack:
        processes = []
        for service, mapping in [
            ("gateway", "18080:8080"),
            ("tempo", "13200:3200"),
            ("loki", "13100:3100"),
            ("grafana", "13000:3000"),
        ]:
            process = subprocess.Popen(  # noqa: S603
                [
                    executable,
                    "--kubeconfig",
                    str(KUBECONFIG),
                    "--context",
                    f"kind-{NAME}",
                    "-n",
                    "platform-aiops",
                    "port-forward",
                    "--address",
                    "127.0.0.1",
                    "service/" + service,
                    mapping,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            stack.callback(process.wait)
            stack.callback(process.terminate)
            processes.append(process)
        deadline = time.monotonic() + 20
        while True:
            if any(process.poll() is not None for process in processes):
                raise RuntimeError("A port-forward failed; ensure local smoke ports are free")
            try:
                if get("http://127.0.0.1:13000/api/health")[0] == 200:
                    get("http://127.0.0.1:18080/healthz")
                    break
            except (OSError, URLError):
                pass
            if time.monotonic() >= deadline:
                raise RuntimeError("Smoke port-forwards did not become ready")
            time.sleep(0.25)
        evidence = []
        for fault, expected in [
            ("none", 200),
            ("payment-error", 503),
            ("payment-delay", 200),
            ("order-error", 503),
            ("gateway-error", 503),
        ]:
            started = time.monotonic()
            status, _, trace_id = get("http://127.0.0.1:18080/checkout", fault)
            elapsed = time.monotonic() - started
            if status != expected:
                raise RuntimeError(f"{fault}: expected {expected}, received {status}")
            if fault == "payment-delay" and elapsed < 0.7:
                raise RuntimeError("Payment delay fault did not delay the request")
            case = {"fault": fault, "status": status, "seconds": elapsed, "trace_id": trace_id}
            if fault in {"payment-error", "payment-delay"}:
                case.update(wait_for_evidence(trace_id))
            evidence.append(case)
        grafana = grafana_checks()
        STATE.mkdir(parents=True, exist_ok=True)
        (STATE / "telemetry.json").write_text(json.dumps(evidence, indent=2) + "\n")
        (STATE / "grafana.json").write_text(json.dumps(grafana, indent=2) + "\n")
        print("Verified five fault cases, matching traces/logs, and Grafana data sources.")


if __name__ == "__main__":
    smoke()
