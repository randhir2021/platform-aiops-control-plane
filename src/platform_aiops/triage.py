"""Restricted Kubernetes reads. Credentials and policy paths are trusted host configuration."""

from __future__ import annotations

import asyncio
import json
import ssl
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlencode

from pydantic import Field, SecretStr

from platform_aiops.llm import FrozenModel, redact

MAX_BODY = 65_536
NAMESPACE: Literal["platform-aiops"] = "platform-aiops"
NAME = r"^[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?$"


class TriageError(Exception):
    """Content-free errors only; never return Kubernetes bodies or validation details."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class Cluster(FrozenModel):
    port: int = Field(ge=1, le=65535)
    ca_file: Path
    token: SecretStr
    opa: Path
    policy: Path


class Scope(FrozenModel):
    namespace: Literal["platform-aiops"]


class Named(Scope):
    name: str = Field(pattern=NAME, max_length=253)


class Logs(Named):
    container: Literal["gateway", "order", "payment"]
    tail_lines: int = Field(default=50, ge=1, le=100)
    since_seconds: int = Field(default=300, ge=1, le=300)


TOOLS: dict[str, tuple[type[Scope], str, str]] = {
    "list_pods": (Scope, "list", "pods"),
    "get_pod": (Named, "get", "pods"),
    "list_events": (Scope, "list", "events"),
    "get_event": (Named, "get", "events"),
    "get_pod_logs": (Logs, "get", "pods/log"),
}


class Evidence(FrozenModel):
    source: str = Field(
        max_length=512,
        pattern=r"^k8s://local/api/v1/namespaces/platform-aiops/"
        r"(?:pods(?:/[a-z0-9][a-z0-9.-]{0,252}(?:/log)?)?"
        r"|events(?:/[a-z0-9][a-z0-9.-]{0,252})?)$",
    )
    records: list[dict[str, Any]] = Field(max_length=50)
    truncated: bool


def sanitize(value: Any, token: str = "") -> Any:
    """Redact string values before JSON encoding so replacements cannot break framing."""
    if isinstance(value, str):
        return redact(value.replace(token, "[REDACTED]") if token else value)
    if isinstance(value, list):
        return [sanitize(item, token) for item in value]
    if isinstance(value, dict):
        return {key: sanitize(item, token) for key, item in value.items()}
    return value


def decode_json(value: bytes | str) -> Any:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, item in items:
            if key in result:
                raise ValueError("duplicate field")
            result[key] = item
        return result

    def constant(_: str) -> None:
        raise ValueError("non-finite value")

    return json.loads(value, object_pairs_hook=pairs, parse_constant=constant)


async def authorize(config: Cluster, verb: str, resource: str, namespace: str) -> None:
    process = None
    try:
        async with asyncio.timeout(1):
            process = await asyncio.create_subprocess_exec(
                str(config.opa),
                "eval",
                "--format=raw",
                "--stdin-input",
                "--data",
                str(config.policy),
                "data.platform.triage.allow",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                # Do not pass the triage credential to the policy evaluator.
                env={},
            )
            if process.stdin is None or process.stdout is None:
                raise TriageError("policy_unavailable")
            process.stdin.write(
                json.dumps(dict(verb=verb, resource=resource, namespace=namespace)).encode()
            )
            await process.stdin.drain()
            process.stdin.close()
            decision = await process.stdout.read(16)
            await process.wait()
            if process.returncode != 0 or decision.strip() != b"true":
                raise TriageError("denied")
    except (OSError, TimeoutError):
        raise TriageError("policy_unavailable") from None
    finally:
        if process is not None and process.returncode is None:
            process.kill()
            await process.wait()


async def read_api(config: Cluster, path: str) -> bytes:
    """Numeric loopback TLS only; no redirects, proxies, discovery or credential plugins."""
    writer = None
    try:
        tls = ssl.create_default_context(cafile=str(config.ca_file))
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", config.port, ssl=tls, server_hostname="127.0.0.1", limit=8192
        )
        token = config.token.get_secret_value()
        if not 1 <= len(token) <= 8192 or any(ord(c) < 33 or ord(c) > 126 for c in token):
            raise TriageError("invalid_config")
        writer.write(
            (
                f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{config.port}\r\n"
                f"Authorization: Bearer {token}\r\nAccept: application/json\r\n"
                "Connection: close\r\n\r\n"
            ).encode("ascii")
        )
        await writer.drain()
        header = (await reader.readuntil(b"\r\n\r\n")).decode("ascii")
        lines = header.split("\r\n")
        status = lines[0].split(" ")[1]
        if status != "200":
            raise TriageError("denied" if status in {"401", "403"} else "unavailable")
        headers: dict[str, str] = {}
        for line in lines[1:-2]:
            key, value = line.split(":", 1)
            key = key.lower()
            if key in headers:
                raise TriageError("invalid_response")
            headers[key] = value.strip().lower()
        if headers.get("content-encoding", "identity") != "identity":
            raise TriageError("invalid_response")
        if "transfer-encoding" in headers:
            if headers["transfer-encoding"] != "chunked" or "content-length" in headers:
                raise TriageError("invalid_response")
            body = bytearray()
            for _ in range(1024):
                size = int((await reader.readuntil(b"\r\n")).strip(), 16)
                if not 0 <= size <= MAX_BODY - len(body):
                    raise TriageError("response_limit")
                if size == 0:
                    if await reader.readexactly(2) != b"\r\n":
                        raise TriageError("invalid_response")
                    return bytes(body)
                body.extend(await reader.readexactly(size))
                if await reader.readexactly(2) != b"\r\n":
                    raise TriageError("invalid_response")
            raise TriageError("response_limit")
        size = int(headers["content-length"])
        if not 0 <= size <= MAX_BODY:
            raise TriageError("response_limit")
        return await reader.readexactly(size)
    finally:
        if writer is not None:
            writer.close()


def project(resource: str, item: dict[str, Any]) -> dict[str, Any]:
    """Never expose raw pod specs, annotations, labels or environment values."""
    metadata = item.get("metadata", {})
    identity = Named(namespace=NAMESPACE, name=metadata.get("name", ""))
    result: dict[str, Any] = {"name": identity.name}
    if metadata.get("namespace") != NAMESPACE:
        raise TriageError("invalid_response")
    if resource == "pods":
        status = item.get("status", {})
        result["phase"] = status.get("phase", "Unknown")
        result["containers"] = [
            {
                "name": c.get("name", ""),
                "ready": c.get("ready", False),
                "restarts": c.get("restartCount", 0),
                "waiting_reason": c.get("state", {}).get("waiting", {}).get("reason", ""),
                "terminated_reason": c.get("lastState", {})
                .get("terminated", {})
                .get("reason", c.get("state", {}).get("terminated", {}).get("reason", "")),
            }
            for c in status.get("containerStatuses", [])[:10]
        ]
    else:
        result.update({key: item.get(key, "") for key in ("type", "reason", "message")})
        result["object"] = item.get("involvedObject", {}).get("name", "")
    return result


async def call_tool(config: Cluster, tool: str, arguments: dict[str, Any]) -> Evidence:
    try:
        async with asyncio.timeout(3):
            if tool not in TOOLS:
                raise TriageError("denied")
            schema, verb, resource = TOOLS[tool]
            request = schema.model_validate(arguments)
            await authorize(config, verb, resource, request.namespace)
            path = f"/api/v1/namespaces/{request.namespace}/{resource.split('/')[0]}"
            if isinstance(request, Named):
                path += "/" + request.name
            query: dict[str, str | int] = {}
            if isinstance(request, Logs):
                path += "/log"
                query = dict(
                    container=request.container,
                    tailLines=request.tail_lines,
                    sinceSeconds=request.since_seconds,
                    limitBytes=8192,
                    follow="false",
                )
            elif verb == "list":
                query = {"limit": 50}
            raw = await read_api(config, path + ("?" + urlencode(query) if query else ""))
            truncated = False
            if isinstance(request, Logs):
                # Only the three synthetic service containers are exposed as log sources.
                if len(raw) > 8192 or len(raw.splitlines()) > request.tail_lines:
                    raise TriageError("response_limit")
                records = [{"text": raw.decode("utf-8")}]
                truncated = len(raw) >= 8192
            else:
                body = decode_json(raw)
                if (
                    isinstance(request, Named)
                    and body.get("metadata", {}).get("name") != request.name
                ):
                    raise TriageError("invalid_response")
                items = body["items"] if verb == "list" else [body]
                if not isinstance(items, list) or len(items) > 50:
                    raise TriageError("response_limit")
                records = [project(resource, item) for item in items]
                truncated = bool(body.get("metadata", {}).get("continue"))
            safe = sanitize(records, config.token.get_secret_value())
            if not isinstance(request, Logs):
                # Validated Kubernetes names are routing identifiers, not free-text log content.
                for original, sanitized in zip(records, safe, strict=True):
                    sanitized["name"] = original["name"]
            evidence = Evidence(source="k8s://local" + path, records=safe, truncated=truncated)
            if len(evidence.model_dump_json().encode()) > 24_000:
                raise TriageError("response_limit")
            return evidence
    except TriageError:
        raise
    except TimeoutError:
        raise TriageError("timeout") from None
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        EOFError,
        RecursionError,
        asyncio.LimitOverrunError,
    ):
        raise TriageError("invalid_or_unavailable") from None
