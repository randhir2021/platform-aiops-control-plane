"""Bounded, host-side LLM gateway. Tenant identity is supplied by a trusted caller."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import re
import ssl
import threading
import time
from collections import OrderedDict
from typing import Literal
from urllib.parse import urlsplit

import structlog
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, model_validator

LOG = structlog.get_logger(__name__)
MAX_BODY = 65_536


class FrozenModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
        revalidate_instances="always",
    )


class Provider(FrozenModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9-]{0,31}$")
    kind: Literal["ollama", "openai"]
    endpoint: str = Field(max_length=256)
    connect_ip: str | None = None
    model: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,95}$")
    api_key: SecretStr | None = None
    timeout_seconds: float = Field(default=10.0, ge=0.1, le=120.0)

    @model_validator(mode="after")
    def check_endpoint(self) -> Provider:
        url = urlsplit(self.endpoint)
        if (
            url.username
            or url.password
            or url.query
            or url.fragment
            or url.path not in ("", "/")
            or not url.hostname
        ):
            raise ValueError("endpoint must be an origin without credentials")
        try:
            port = url.port
        except ValueError:
            raise ValueError("invalid endpoint port") from None
        if port == 0:
            raise ValueError("invalid endpoint port")
        if self.connect_ip is not None:
            ipaddress.ip_address(self.connect_ip)
        if self.kind == "ollama":
            if (
                url.scheme != "http"
                or url.hostname not in ("127.0.0.1", "::1")
                or self.api_key
                or self.connect_ip is not None
            ):
                raise ValueError("Ollama requires numeric loopback HTTP without credentials")
        elif url.scheme != "https" or not self.api_key:
            raise ValueError("external provider requires HTTPS and an injected key")
        elif self.connect_ip is None:
            # Operator-pinned IP avoids an unbounded OS resolver thread during a request.
            ipaddress.ip_address(url.hostname)
        if self.api_key and (
            not 1 <= len(self.api_key.get_secret_value()) <= 512
            or not self.api_key.get_secret_value().isascii()
            or any(ord(c) < 33 or ord(c) > 126 for c in self.api_key.get_secret_value())
        ):
            raise ValueError("invalid provider key")
        return self


class TenantPolicy(FrozenModel):
    tenant: str = Field(pattern=r"^[a-z][a-z0-9-]{0,31}$")
    providers: tuple[str, ...] = Field(min_length=1, max_length=2)
    allow_remote: bool = False
    max_calls: int = Field(ge=1, le=10_000)
    max_units: int = Field(ge=1, le=100_000_000)


class Policy(FrozenModel):
    providers: tuple[Provider, ...] = Field(min_length=1, max_length=2)
    tenants: tuple[TenantPolicy, ...] = Field(min_length=1, max_length=100)
    max_calls: int = Field(ge=1, le=100_000)
    max_units: int = Field(ge=1, le=100_000_000)
    cache_entries: int = Field(default=32, ge=0, le=1024)
    cache_bytes: int = Field(default=262_144, ge=0, le=4_194_304)
    cache_ttl_seconds: float = Field(default=60.0, ge=0.0, le=3600.0)

    @model_validator(mode="after")
    def check_references(self) -> Policy:
        names = {provider.name for provider in self.providers}
        if len(names) != len(self.providers) or len({t.tenant for t in self.tenants}) != len(
            self.tenants
        ):
            raise ValueError("duplicate provider or tenant")
        for tenant in self.tenants:
            if (
                len(set(tenant.providers)) != len(tenant.providers)
                or not set(tenant.providers) <= names
            ):
                raise ValueError("unknown or repeated provider")
            if len(tenant.providers) == 2:
                fallback = next(p for p in self.providers if p.name == tenant.providers[1])
                if fallback.kind != "ollama":
                    raise ValueError("fallback must be local Ollama")
        return self


class Prompt(FrozenModel):
    text: str = Field(min_length=1, max_length=8192)
    response_format: Literal["text", "json"] = "text"
    response_schema: str | None = Field(default=None, max_length=4096)
    max_output_tokens: int = Field(default=128, ge=1, le=1024)
    purpose: Literal["synthetic-demo"] = "synthetic-demo"

    @model_validator(mode="after")
    def check_schema(self) -> Prompt:
        if self.response_schema is not None:
            if self.response_format != "json":
                raise ValueError("schema requires JSON mode")
            try:
                schema = json.loads(self.response_schema)
            except RecursionError:
                raise ValueError("schema too deep") from None
            if not isinstance(schema, dict) or schema.get("type") != "object":
                raise ValueError("object schema required")

            def check(value: object, depth: int) -> None:
                if depth > 12:
                    raise ValueError("schema too deep")
                if isinstance(value, dict):
                    if any(str(key).startswith("$") for key in value):
                        raise ValueError("schema references are not supported")
                    for item in value.values():
                        check(item, depth + 1)
                elif isinstance(value, list):
                    for item in value:
                        check(item, depth + 1)

            check(schema, 0)
        return self


class Completion(FrozenModel):
    text: str = Field(min_length=1, max_length=16_384)
    provider: str
    cached: bool = False
    prompt_tokens: int | None = Field(default=None, ge=0, le=1_000_000)
    output_tokens: int | None = Field(default=None, ge=0, le=1_000_000)


class GatewayError(Exception):
    """Only a closed, content-free error code crosses the gateway boundary."""

    def __init__(self, code: Literal["denied", "budget", "busy", "unavailable", "invalid"]) -> None:
        self.code = code
        super().__init__(code)


# Pattern redaction is deliberately scoped to synthetic demos, not general anonymization.
REDACTIONS = (
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S
    ),
    re.compile(r"\b(?:authorization\s*[:=]\s*)?(?:bearer|basic)\s+[^\s,;]+", re.I),
    re.compile(
        r"\b[\w-]{0,64}(?:password|passwd|secret|token|api[_-]?key|access[_-]?key|credential)"
        r"[\w-]*[\"']?\s*[:=]\s*(?:\"[^\"]*\"|'[^']*'|[^\s,;}]+)",
        re.I,
    ),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\b(?:gh[pousr]_|github_pat_|sk-)[\w-]{8,}"),
    re.compile(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}"),
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    re.compile(r"(?<!\w)\+?\d[\d ()-]{7,}\d(?!\w)"),
    re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
    re.compile(r"https?://[^\s/@]+:[^\s/@]+@[^\s]+", re.I),
)


def redact(text: str) -> str:
    for pattern in REDACTIONS:
        text = pattern.sub("[REDACTED]", text)
    return text


async def _exchange(provider: Provider, payload: bytes) -> bytes:
    """Minimal bounded HTTP/1.1 client: no redirects, proxies, retries, or decompression."""
    url = urlsplit(provider.endpoint)
    tls = ssl.create_default_context() if url.scheme == "https" else None
    reader, writer = await asyncio.open_connection(
        provider.connect_ip or url.hostname,
        url.port or (443 if tls else 80),
        ssl=tls,
        server_hostname=url.hostname if tls else None,
        limit=8192,
    )
    try:
        host = url.netloc
        path = "/api/generate" if provider.kind == "ollama" else "/v1/chat/completions"
        auth = ""
        if provider.api_key:
            auth = f"Authorization: Bearer {provider.api_key.get_secret_value()}\r\n"
        writer.write(
            (
                f"POST {path} HTTP/1.1\r\nHost: {host}\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(payload)}\r\nConnection: close\r\n{auth}\r\n"
            ).encode("ascii")
            + payload
        )
        await writer.drain()
        header = await reader.readuntil(b"\r\n\r\n")
        lines = header.decode("ascii").split("\r\n")
        if lines[0].split(" ", 2)[:2] != ["HTTP/1.1", "200"]:
            raise ValueError("provider status")
        headers: dict[str, str] = {}
        for line in lines[1:-2]:
            key, value = line.split(":", 1)
            key = key.lower()
            if key in headers:
                raise ValueError("duplicate header")
            headers[key] = value.strip().lower()
        if headers.get("content-encoding", "identity") != "identity":
            raise ValueError("compressed response")
        if headers.get("content-type", "").split(";")[0] != "application/json":
            raise ValueError("response type")
        if "transfer-encoding" in headers:
            if headers["transfer-encoding"] != "chunked" or "content-length" in headers:
                raise ValueError("response framing")
            body = bytearray()
            for _ in range(1024):
                size = int((await reader.readuntil(b"\r\n")).strip(), 16)
                if size < 0 or size > MAX_BODY - len(body):
                    raise ValueError("response size")
                if size == 0:
                    if await reader.readexactly(2) != b"\r\n":
                        raise ValueError("trailers unsupported")
                    return bytes(body)
                body.extend(await reader.readexactly(size))
                if await reader.readexactly(2) != b"\r\n":
                    raise ValueError("chunk framing")
            raise ValueError("too many chunks")
        size = int(headers["content-length"])
        if not 0 < size <= MAX_BODY:
            raise ValueError("response size")
        return await reader.readexactly(size)
    finally:
        writer.close()
        # Do not await peer TLS shutdown outside the request deadline.


class OllamaResponse(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)
    model: str
    response: str = Field(min_length=1, max_length=16_384)
    done: bool
    prompt_eval_count: int | None = Field(default=None, ge=0, le=1_000_000)
    eval_count: int | None = Field(default=None, ge=0, le=1_000_000)

    @model_validator(mode="after")
    def check_done(self) -> OllamaResponse:
        if not self.done:
            raise ValueError("incomplete generation")
        return self


class Message(FrozenModel):
    model_config = ConfigDict(extra="ignore")
    role: Literal["assistant"]
    content: str = Field(min_length=1, max_length=16_384)
    tool_calls: None = None
    function_call: None = None
    refusal: None = None


class Choice(BaseModel):
    model_config = ConfigDict(strict=True)
    message: Message
    finish_reason: Literal["stop", "length"]


class OpenAIResponse(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)
    model: str
    choices: list[Choice] = Field(min_length=1, max_length=1)


def invoke(provider: Provider, prompt: Prompt) -> Completion:
    if provider.kind == "ollama":
        body = {
            "model": provider.model,
            "prompt": prompt.text,
            "stream": False,
            "keep_alive": 0,
            "options": {
                "num_predict": prompt.max_output_tokens,
                "num_ctx": 16384,
                "temperature": 0,
            },
        }
    else:
        body = {
            "model": provider.model,
            "messages": [{"role": "user", "content": prompt.text}],
            "max_tokens": prompt.max_output_tokens,
            "stream": False,
            "temperature": 0,
        }
    if prompt.response_format == "json":
        if provider.kind == "ollama":
            body["format"] = (
                json.loads(prompt.response_schema) if prompt.response_schema else "json"
            )
        else:
            body["response_format"] = (
                {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "response",
                        "strict": True,
                        "schema": json.loads(prompt.response_schema),
                    },
                }
                if prompt.response_schema
                else {"type": "json_object"}
            )

    async def bounded() -> bytes:
        async with asyncio.timeout(provider.timeout_seconds):
            return await _exchange(provider, json.dumps(body).encode())

    raw = asyncio.run(bounded())
    if provider.kind == "ollama":
        result = OllamaResponse.model_validate_json(raw)
        if result.model != provider.model:
            raise ValueError("model mismatch")
        return Completion(
            text=result.response,
            provider=provider.name,
            prompt_tokens=result.prompt_eval_count,
            output_tokens=result.eval_count,
        )
    remote = OpenAIResponse.model_validate_json(raw)
    if remote.model != provider.model:
        raise ValueError("model mismatch")
    return Completion(text=remote.choices[0].message.content, provider=provider.name)


class Gateway:
    """One immutable policy and lifetime ledger; nonblocking single-flight admission."""

    def __init__(self, policy: Policy) -> None:
        self._policy = Policy.model_validate(policy.model_dump())
        self._lock = threading.Lock()
        self._usage = {t.tenant: [0, 0] for t in self.policy.tenants}
        self._total = [0, 0]
        self._cache: OrderedDict[str, tuple[float, Completion, int]] = OrderedDict()
        self._cache_size = 0

    @property
    def policy(self) -> Policy:
        return self._policy

    def _redact(self, text: str) -> str:
        for provider in self.policy.providers:
            if provider.api_key:
                text = text.replace(provider.api_key.get_secret_value(), "[REDACTED]")
        return redact(text)

    def complete(self, tenant: str, prompt: Prompt) -> Completion:
        if not self._lock.acquire(blocking=False):
            raise GatewayError("busy")
        try:
            # Revalidate even model_construct inputs at the public boundary.
            try:
                prompt = Prompt.model_validate(prompt.model_dump())
            except (ValidationError, AttributeError):
                raise GatewayError("invalid") from None
            policy = next((t for t in self.policy.tenants if t.tenant == tenant), None)
            if policy is None:
                raise GatewayError("denied")
            providers = [
                next(p for p in self.policy.providers if p.name == n) for n in policy.providers
            ]
            if any(p.kind == "openai" for p in providers) and not policy.allow_remote:
                raise GatewayError("denied")
            try:
                safe = Prompt(
                    text=self._redact(prompt.text),
                    max_output_tokens=prompt.max_output_tokens,
                    response_format=prompt.response_format,
                    response_schema=self._redact(prompt.response_schema)
                    if prompt.response_schema
                    else None,
                )
                safe.text.encode("utf-8")
                if safe.response_schema is not None:
                    safe.response_schema.encode("utf-8")
            except (ValidationError, UnicodeError):
                raise GatewayError("invalid") from None
            key = hashlib.sha256(json.dumps([tenant, safe.model_dump()]).encode()).hexdigest()
            now = time.monotonic()
            for expired in [k for k, (until, _, _) in self._cache.items() if until <= now]:
                self._cache_size -= self._cache.pop(expired)[2]
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key][1].model_copy(
                    update={"cached": True, "prompt_tokens": None, "output_tokens": None}
                )
            units = (
                len(safe.text.encode("utf-8"))
                + len((safe.response_schema or "").encode("utf-8"))
                + safe.max_output_tokens
            )
            for provider in providers:
                usage = self._usage[tenant]
                if (
                    usage[0] + 1 > policy.max_calls
                    or usage[1] + units > policy.max_units
                    or self._total[0] + 1 > self.policy.max_calls
                    or self._total[1] + units > self.policy.max_units
                ):
                    raise GatewayError("budget")
                usage[0] += 1
                usage[1] += units
                self._total[0] += 1
                self._total[1] += units
                try:
                    generated = invoke(provider, safe)
                    output = self._redact(generated.text)
                    output.encode("utf-8")
                    result = Completion(
                        text=output,
                        provider=provider.name,
                        prompt_tokens=generated.prompt_tokens,
                        output_tokens=generated.output_tokens,
                    )
                except (OSError, ValueError, KeyError, RuntimeError, EOFError):
                    LOG.info("llm.attempt", provider=provider.name, outcome="failed")
                    continue
                LOG.info("llm.attempt", provider=provider.name, outcome="completed")
                size = len(result.text.encode("utf-8")) + len(key) + len(result.provider)
                if self.policy.cache_entries and size <= self.policy.cache_bytes:
                    while self._cache and (
                        len(self._cache) >= self.policy.cache_entries
                        or self._cache_size + size > self.policy.cache_bytes
                    ):
                        self._cache_size -= self._cache.popitem(last=False)[1][2]
                    self._cache[key] = (
                        time.monotonic() + self.policy.cache_ttl_seconds,
                        result,
                        size,
                    )
                    self._cache_size += size
                return result
            raise GatewayError("unavailable")
        finally:
            self._lock.release()
