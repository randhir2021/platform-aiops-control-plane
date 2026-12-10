"""Exercise protocol framing, initialization, schemas and the session tool budget."""

import asyncio
import io
import json
from unittest.mock import AsyncMock

import pytest

from platform_aiops import mcp
from platform_aiops.triage import Cluster, Evidence, TriageError


def test_stdio_lifecycle_and_bounded_tool_session(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    call = AsyncMock(
        return_value=Evidence(
            source="k8s://local/api/v1/namespaces/platform-aiops/pods", records=[], truncated=False
        )
    )
    monkeypatch.setattr(mcp, "call_tool", call)
    messages = [
        dict(jsonrpc="2.0", id=1, method="tools/list"),
        dict(jsonrpc="2.0", id=2, method="initialize", params={"protocolVersion": mcp.VERSION}),
        dict(jsonrpc="2.0", method="notifications/initialized"),
        dict(jsonrpc="2.0", id=3, method="tools/list"),
    ]
    messages += [
        dict(
            jsonrpc="2.0",
            id=i,
            method="tools/call",
            params=dict(name="list_pods", arguments={"namespace": "platform-aiops"}),
        )
        for i in range(4, 11)
    ]
    outgoing = io.BytesIO()
    mcp.serve(
        cluster, io.BytesIO(b"\n".join(json.dumps(m).encode() for m in messages) + b"\n"), outgoing
    )
    replies = [json.loads(line) for line in outgoing.getvalue().splitlines()]
    assert replies[0]["error"]["code"] == -32000
    assert replies[1]["result"]["capabilities"] == {"tools": {}}
    assert len(replies[2]["result"]["tools"]) == 5
    assert all(
        t["inputSchema"]["additionalProperties"] is False for t in replies[2]["result"]["tools"]
    )
    assert replies[-1]["result"]["isError"] is True
    assert replies[-1]["result"]["content"][0]["text"] == "tool_limit"
    assert call.call_count == 6


@pytest.mark.parametrize("frame", [b"x" * 65_537, b"{}", b"[1]\n", b"{bad}\n"])
def test_bad_framing_never_calls_tool(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch, frame: bytes
) -> None:
    call = AsyncMock()
    monkeypatch.setattr(mcp, "call_tool", call)
    mcp.serve(cluster, io.BytesIO(frame), io.BytesIO())
    call.assert_not_called()


def test_unknown_method_and_tool_error_are_content_free(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = mcp.Server(cluster)
    server.initialized = True
    response = asyncio.run(server.handle(dict(jsonrpc="2.0", id=1, method="exec")))
    assert response is not None and response["error"]["code"] == -32601
    monkeypatch.setattr(mcp, "call_tool", AsyncMock(side_effect=TriageError("denied")))
    response = asyncio.run(
        server.handle(
            dict(
                jsonrpc="2.0",
                id=2,
                method="tools/call",
                params=dict(name="get_pod_logs", arguments={"follow": True}),
            )
        )
    )
    assert response is not None
    assert response["result"] == dict(content=[dict(type="text", text="denied")], isError=True)
