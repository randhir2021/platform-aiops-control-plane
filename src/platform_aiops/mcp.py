"""Small MCP 2025-11-25 stdio tools server. No sampling, roots, prompts or HTTP listener."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, BinaryIO

from pydantic import SecretStr

from platform_aiops.triage import TOOLS, Cluster, Evidence, TriageError, call_tool, decode_json

VERSION = "2025-11-25"
MAX_FRAME = 65_536


def configuration() -> Cluster:
    return Cluster(
        port=int(os.environ["TRIAGE_PORT"]),
        ca_file=Path(os.environ["TRIAGE_CA"]),
        token=SecretStr(os.environ.pop("TRIAGE_TOKEN")),
        opa=Path(os.environ["TRIAGE_OPA"]),
        policy=Path(os.environ["TRIAGE_POLICY"]),
    )


class Server:
    def __init__(self, config: Cluster) -> None:
        self.config = config
        self.initialized = False
        self.negotiated = False
        self.calls = 0

    async def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        identifier = message.get("id")
        method = message.get("method")
        if message.get("jsonrpc") != "2.0" or not isinstance(method, str):
            return self.error(identifier, -32600)
        if set(message) - {"jsonrpc", "id", "method", "params"}:
            return self.error(identifier, -32600)
        if identifier is not None and (
            isinstance(identifier, bool) or not isinstance(identifier, (str, int))
        ):
            return self.error(None, -32600)
        params = message.get("params", {})
        if not isinstance(params, dict):
            return self.error(identifier, -32602)
        if method == "notifications/initialized" and identifier is None:
            self.initialized = self.negotiated
            return None
        if identifier is None:
            return None
        result: dict[str, Any]
        if method == "initialize" and not self.negotiated:
            if params.get("protocolVersion") != VERSION:
                return self.error(identifier, -32602)
            self.negotiated = True
            result = dict(
                protocolVersion=VERSION,
                capabilities={"tools": {}},
                serverInfo={"name": "platform-triage", "version": "0.1.0"},
            )
        elif method == "ping":
            result = {}
        elif not self.initialized:
            return self.error(identifier, -32000)
        elif method == "tools/list":
            if params:
                return self.error(identifier, -32602)
            result = {
                "tools": [
                    dict(
                        name=name,
                        description="Scoped synthetic Kubernetes read: " + name,
                        inputSchema=model.model_json_schema(),
                        outputSchema=Evidence.model_json_schema(),
                        annotations={"readOnlyHint": True, "destructiveHint": False},
                    )
                    for name, (model, _, _) in TOOLS.items()
                ]
            }
        elif method == "tools/call":
            if (
                set(params) != {"name", "arguments"}
                or not isinstance(params["name"], str)
                or not isinstance(params["arguments"], dict)
            ):
                return self.error(identifier, -32602)
            self.calls += 1
            try:
                if self.calls > 6:
                    raise TriageError("tool_limit")
                evidence = await call_tool(self.config, params["name"], params["arguments"])
                result = dict(
                    structuredContent=evidence.model_dump(),
                    content=[{"type": "text", "text": evidence.model_dump_json()}],
                    isError=False,
                )
            except TriageError as error:
                result = dict(content=[{"type": "text", "text": error.code}], isError=True)
        else:
            return self.error(identifier, -32601)
        return dict(jsonrpc="2.0", id=identifier, result=result)

    @staticmethod
    def error(identifier: Any, code: int) -> dict[str, Any]:
        return dict(jsonrpc="2.0", id=identifier, error=dict(code=code, message="Request rejected"))


def serve(config: Cluster, incoming: BinaryIO, outgoing: BinaryIO) -> None:
    server = Server(config)
    # A session is finite even if a client sends only discovery/invalid messages.
    for _ in range(32):
        frame = incoming.readline(MAX_FRAME + 1)
        if not frame:
            return
        if len(frame) > MAX_FRAME or not frame.endswith(b"\n"):
            return
        try:
            message = decode_json(frame)
            if not isinstance(message, dict):
                raise ValueError("object required")
            response = asyncio.run(server.handle(message))
        except (ValueError, RecursionError):
            response = server.error(None, -32700)
        if response is not None:
            outgoing.write(json.dumps(response).encode() + b"\n")
            outgoing.flush()


def main() -> int:
    try:
        serve(configuration(), sys.stdin.buffer, sys.stdout.buffer)
    except (ValueError, KeyError, OSError):
        print("triage configuration unavailable", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
