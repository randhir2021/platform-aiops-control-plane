"""Real local MCP, restricted Kubernetes credential and Ollama acceptance; no mocks."""

from __future__ import annotations

import asyncio
import json
import shutil
import ssl
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

from platform_aiops.llm import Gateway, Policy, Provider, TenantPolicy
from platform_aiops.rca import Incident, analyze, collect, run
from platform_aiops.triage import Cluster, TriageError, call_tool
from scripts.local import KUBECONFIG, NAME, STATE
from scripts.smoke import get
from scripts.triage_local import provision


@contextmanager
def synthetic_fault() -> Iterator[str]:
    executable = shutil.which("kubectl")
    if executable is None:
        raise RuntimeError("kubectl required")
    process = subprocess.Popen(  # noqa: S603 - Fixed operator-only fixture, never a model action.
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
            "service/gateway",
            "18084:8080",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 10
        while True:
            if process.poll() is not None:
                raise RuntimeError("Owned fault fixture port-forward failed")
            try:
                status, _, trace_id = get("http://127.0.0.1:18084/checkout", "payment-error")
                if status != 503 or not trace_id:
                    raise RuntimeError("Synthetic payment fault failed")
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Owned fault fixture timed out") from None
                time.sleep(0.2)
        yield trace_id
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=5)


def kubernetes_denials(config: Cluster) -> list[str]:
    """Bypass the app intentionally to verify actual API authorization with the triage token."""
    opener = build_opener(
        ProxyHandler({}),
        HTTPSHandler(context=ssl.create_default_context(cafile=str(config.ca_file))),
    )
    paths = [
        ("GET", "/api/v1/namespaces/platform-aiops/secrets"),
        ("GET", "/api/v1/namespaces/kube-system/pods"),
        ("GET", "/api/v1/pods"),
        ("GET", "/api/v1/nodes"),
        ("GET", "/api/v1/namespaces/platform-aiops/configmaps"),
        ("GET", "/api/v1/namespaces/platform-aiops/pods?watch=true&timeoutSeconds=1"),
        ("PATCH", "/api/v1/namespaces/platform-aiops/pods/absent?dryRun=All"),
        ("GET", "/api/v1/namespaces/platform-aiops/pods/absent/exec"),
        ("GET", "/api/v1/namespaces/platform-aiops/pods/absent/attach"),
        ("GET", "/api/v1/namespaces/platform-aiops/pods/absent/proxy"),
        ("POST", "/api/v1/namespaces/platform-aiops/pods/absent/portforward"),
        ("POST", "/api/v1/namespaces/platform-aiops/serviceaccounts/triage/token"),
    ]
    passed = []
    for method, path in paths:
        request = Request(  # noqa: S310 - Fixed loopback API and paths; acceptance only.
            f"https://127.0.0.1:{config.port}" + path,
            method=method,
            data=b"{}" if method in {"PATCH", "POST"} else None,
            headers={
                "Authorization": "Bearer " + config.token.get_secret_value(),
                "Content-Type": "application/merge-patch+json"
                if method == "PATCH"
                else "application/json",
            },
        )
        try:
            with opener.open(request, timeout=3):
                raise RuntimeError("Kubernetes unexpectedly authorized a forbidden request")
        except HTTPError as error:
            status = error.code
            error.close()
            if status != 403:
                raise RuntimeError("Expected an actual Kubernetes 403") from None
        passed.append(method + " " + path)
    return passed


async def application_denials(config: Cluster) -> None:
    cases: list[tuple[str, dict[str, Any]]] = [
        ("exec", {"namespace": "platform-aiops"}),
        ("list_pods", {"namespace": "kube-system"}),
        (
            "get_pod_logs",
            {
                "namespace": "platform-aiops",
                "name": "gateway",
                "container": "gateway",
                "follow": True,
            },
        ),
    ]
    for tool, arguments in cases:
        try:
            await call_tool(config, tool, arguments)
        except TriageError:
            continue
        raise RuntimeError("Application unexpectedly authorized a forbidden request")


def smoke() -> dict[str, object]:
    started = time.monotonic()
    config = provision()
    denials = kubernetes_denials(config)
    asyncio.run(application_denials(config))
    gateway = Gateway(
        Policy(
            providers=(
                Provider(
                    name="local",
                    kind="ollama",
                    endpoint="http://127.0.0.1:11434",
                    model="qwen2.5:0.5b",
                    timeout_seconds=15.0,
                ),
            ),
            tenants=(
                TenantPolicy(tenant="demo", providers=("local",), max_calls=2, max_units=20_000),
            ),
            max_calls=2,
            max_units=20_000,
        )
    )
    with synthetic_fault() as trace_id:
        incident = Incident(service="payment", trace_id=trace_id)
        evidence = asyncio.run(collect(config, incident))
    if len(evidence) != 5 or not all(evidence[f"e{i}"].records for i in (1, 3, 4, 5)):
        raise RuntimeError("Actual MCP pod/log reads were not retrieved")
    report = analyze(gateway, "demo", incident, evidence)
    # A schema failure is a failed acceptance, never a substituted canned success.
    if report.outcome == "failed":
        raise RuntimeError("Real RCA failed: " + report.reason)
    cached = analyze(gateway, "demo", incident, evidence)
    if not cached.cached:
        raise RuntimeError("RCA gateway cache was not reused")
    end_to_end = run(config, gateway, "demo", incident)
    if end_to_end.outcome == "failed":
        raise RuntimeError("End-to-end RCA failed: " + end_to_end.reason)
    result: dict[str, object] = dict(
        restricted_kubernetes_denials=denials,
        application_denials=True,
        real_mcp_evidence=len(evidence),
        real_ollama=True,
        cache_hit=cached.cached,
        report=report.model_dump(),
        end_to_end=end_to_end.outcome,
        elapsed_seconds=round(time.monotonic() - started, 3),
    )
    (STATE / "task04" / "acceptance.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> int:
    try:
        result = smoke()
        print(json.dumps({key: value for key, value in result.items() if key != "report"}))
    except (RuntimeError, TriageError, OSError, ValueError):
        print('{"acceptance": "failed"}')
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
