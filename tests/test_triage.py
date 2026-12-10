"""Authorization precedes I/O; the API client never projects pod specifications."""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import yaml

from platform_aiops import triage
from platform_aiops.triage import Cluster, TriageError, authorize, call_tool
from scripts.manifests import ROOT


@pytest.mark.parametrize(
    "tool,args",
    [
        ("secrets", {"namespace": "platform-aiops"}),
        ("exec", {"namespace": "platform-aiops"}),
        ("list_pods", {"namespace": "kube-system"}),
        ("list_pods", {"namespace": "*"}),
        ("list_pods", {"namespace": "platform-aiops", "verb": "watch"}),
        ("list_pods", {"namespace": "platform-aiops", "url": "https://example.test"}),
        ("get_pod", {"namespace": "platform-aiops", "name": "../secrets"}),
        ("get_pod", {"namespace": "platform-aiops", "name": "x?watch=true"}),
        ("get_pod", {"namespace": "platform-aiops", "name": "*"}),
        (
            "get_pod_logs",
            {"namespace": "platform-aiops", "name": "x", "container": "gateway", "follow": True},
        ),
        ("get_pod_logs", {"namespace": "platform-aiops", "name": "x", "container": "grafana"}),
        (
            "get_pod_logs",
            {"namespace": "platform-aiops", "name": "x", "container": "gateway", "tail_lines": 101},
        ),
        (
            "get_pod_logs",
            {
                "namespace": "platform-aiops",
                "name": "x",
                "container": "gateway",
                "since_seconds": 301,
            },
        ),
        (
            "get_pod_logs",
            {
                "namespace": "platform-aiops",
                "name": "x",
                "container": "gateway",
                "tail_lines": True,
            },
        ),
    ],
)
def test_bad_requests_never_reach_policy_or_api(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch, tool: str, args: dict[str, object]
) -> None:
    policy, api = AsyncMock(), AsyncMock()
    monkeypatch.setattr(triage, "authorize", policy)
    monkeypatch.setattr(triage, "read_api", api)
    with pytest.raises(TriageError):
        asyncio.run(call_tool(cluster, tool, args))
    policy.assert_not_called()
    api.assert_not_called()


def test_projection_redaction_and_pagination(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = dict(
        metadata=dict(
            name="payment-5559665865-abc",
            namespace="platform-aiops",
            annotations={"token": "never_project"},
        ),
        spec={"env": [{"value": "never_project"}]},
        status={
            "phase": "Running",
            "containerStatuses": [{"name": "payment", "ready": True, "restartCount": 2}],
        },
    )
    api = AsyncMock(
        return_value=json.dumps({"items": [item], "metadata": {"continue": "opaque"}}).encode()
    )
    monkeypatch.setattr(triage, "authorize", AsyncMock())
    monkeypatch.setattr(triage, "read_api", api)
    result = asyncio.run(call_tool(cluster, "list_pods", {"namespace": "platform-aiops"}))
    assert "never_project" not in result.model_dump_json()
    assert result.truncated
    assert result.records[0]["name"] == "payment-5559665865-abc"
    assert result.records[0]["containers"][0]["restarts"] == 2
    assert api.call_args.args[1].endswith("pods?limit=50")
    api.return_value = b"email a@example.test password=synthetic-only"
    result = asyncio.run(
        call_tool(
            cluster,
            "get_pod_logs",
            dict(namespace="platform-aiops", name="payment-abc", container="payment"),
        )
    )
    assert "synthetic-only" not in result.model_dump_json()
    assert "a@example.test" not in result.model_dump_json()
    assert "follow=false" in api.call_args.args[1]
    assert "limitBytes=8192" in api.call_args.args[1]


@pytest.mark.parametrize(
    "body",
    [
        b"[]",
        b"not-json",
        b'{"items":{}}',
        json.dumps({"items": [{}] * 51}).encode(),
        b'{"items":[{"metadata":{"namespace":"kube-system"}}]}',
    ],
)
def test_bad_backend_response_fails(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch, body: bytes
) -> None:
    monkeypatch.setattr(triage, "authorize", AsyncMock())
    monkeypatch.setattr(triage, "read_api", AsyncMock(return_value=body))
    with pytest.raises(TriageError):
        asyncio.run(call_tool(cluster, "list_pods", {"namespace": "platform-aiops"}))


def test_policy_failure_never_reaches_api(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = AsyncMock()
    monkeypatch.setattr(triage, "authorize", AsyncMock(side_effect=TriageError("denied")))
    monkeypatch.setattr(triage, "read_api", api)
    with pytest.raises(TriageError, match="^denied$"):
        asyncio.run(call_tool(cluster, "list_pods", {"namespace": "platform-aiops"}))
    api.assert_not_called()


def test_opa_and_kubernetes_role_have_identical_capabilities(cluster: Cluster) -> None:
    documents = list(yaml.safe_load_all((ROOT / "deploy/triage/rbac.yaml").read_text()))
    role = next(doc for doc in documents if doc["kind"] == "Role")
    allowed = {
        (verb, resource)
        for rule in role["rules"]
        for verb in rule["verbs"]
        for resource in rule["resources"]
    }
    assert allowed == {
        ("get", "pods"),
        ("list", "pods"),
        ("get", "events"),
        ("list", "events"),
        ("get", "pods/log"),
    }
    for verb, resource in sorted(allowed):
        asyncio.run(authorize(cluster, verb, resource, "platform-aiops"))
    for verb, resource, namespace in [
        ("watch", "pods", "platform-aiops"),
        ("list", "pods/log", "platform-aiops"),
        ("get", "secrets", "platform-aiops"),
        ("get", "pods/exec", "platform-aiops"),
        ("get", "pods/attach", "platform-aiops"),
        ("get", "pods/proxy", "platform-aiops"),
        ("patch", "pods", "platform-aiops"),
        ("*", "*", "platform-aiops"),
        ("get", "pods", "kube-system"),
        ("get", "pods", "*"),
    ]:
        with pytest.raises(TriageError, match="^denied$"):
            asyncio.run(authorize(cluster, verb, resource, namespace))


def test_missing_opa_fails_closed(cluster: Cluster) -> None:
    with pytest.raises(TriageError, match="^policy_unavailable$"):
        asyncio.run(
            authorize(
                cluster.model_copy(update={"opa": Path("absent.exe")}),
                "get",
                "pods",
                "platform-aiops",
            )
        )


@pytest.mark.parametrize("body", [b"x" * 8193, b"line\n" * 101])
def test_log_response_limits_are_checked_even_if_backend_ignores_query(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch, body: bytes
) -> None:
    monkeypatch.setattr(triage, "authorize", AsyncMock())
    monkeypatch.setattr(triage, "read_api", AsyncMock(return_value=body))
    with pytest.raises(TriageError, match="^response_limit$"):
        asyncio.run(
            call_tool(
                cluster,
                "get_pod_logs",
                dict(
                    namespace="platform-aiops",
                    name="payment-a",
                    container="payment",
                    tail_lines=100,
                ),
            )
        )
