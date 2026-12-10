"""Policy, budget, redaction, cache and real loopback HTTP failure-path checks."""

from __future__ import annotations

import asyncio
import json
import secrets
import shutil
import socket
import ssl
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import SecretStr, ValidationError

from platform_aiops import llm
from platform_aiops.llm import Gateway, GatewayError, Policy, Prompt, Provider, TenantPolicy


def provider(name: str = "local", **changes: object) -> Provider:
    values = dict(name=name, kind="ollama", endpoint="http://127.0.0.1:11434", model="demo")
    values.update(changes)
    return Provider.model_validate(values)


def policy(**changes: object) -> Policy:
    values = dict(
        providers=(provider(),),
        tenants=(
            TenantPolicy(tenant="a", providers=("local",), max_calls=10, max_units=10_000),
            TenantPolicy(tenant="b", providers=("local",), max_calls=10, max_units=10_000),
        ),
        max_calls=20,
        max_units=20_000,
    )
    values.update(changes)
    return Policy.model_validate(values)


@contextmanager
def wire(
    response: bytes, delay: float = 0, tls: ssl.SSLContext | None = None
) -> Iterator[tuple[str, list[bytes]]]:
    """Single-request raw HTTP peer; validates our actual socket client, no paid API."""
    received: list[bytes] = []
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(3)

        def serve() -> None:
            connection, _ = listener.accept()
            if tls:
                try:
                    connection = tls.wrap_socket(connection, server_side=True)
                except ssl.SSLError:
                    connection.close()
                    return
            with connection:
                connection.settimeout(3)
                request = b""
                while b"\r\n\r\n" not in request:
                    request += connection.recv(8192)
                header, body = request.split(b"\r\n\r\n", 1)
                length = int(
                    next(
                        line.split(b":")[1]
                        for line in header.split(b"\r\n")
                        if line.lower().startswith(b"content-length:")
                    )
                )
                while len(body) < length:
                    body += connection.recv(8192)
                received.append(header + b"\r\n\r\n" + body)
                time.sleep(delay)
                try:
                    connection.sendall(response)
                except OSError:
                    pass

        thread = threading.Thread(target=serve)
        thread.start()
        try:
            yield f"http://127.0.0.1:{listener.getsockname()[1]}", received
        finally:
            thread.join(timeout=4)
            assert not thread.is_alive()


def response(body: bytes, extra: bytes = b"") -> bytes:
    return (
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
        + str(len(body)).encode()
        + b"\r\n"
        + extra
        + b"\r\n"
        + body
    )


def test_wire_redaction_and_cache() -> None:
    secret = secrets.token_hex(16)
    body = json.dumps(dict(model="demo", response="email user@example.test", done=True)).encode()
    with wire(response(body)) as (endpoint, received):
        gateway = Gateway(policy(providers=(provider(endpoint=endpoint),)))
        prompt = Prompt(text=f"Contact user@example.test password={secret}")
        result = gateway.complete("a", prompt)
        assert result.text == "email [REDACTED]"
        assert gateway.complete("a", prompt).cached
        assert len(received) == 1
        assert secret.encode() not in received[0]
        assert b"user@example.test" not in received[0]
        payload = json.loads(received[0].split(b"\r\n\r\n")[1])
        assert payload["options"]["num_predict"] == 128
        assert payload["stream"] is False
        assert secret not in repr(gateway._cache)


@pytest.mark.parametrize(
    "text",
    [
        "mail a@example.test",
        "phone +1 (202) 555-0123",
        "ssn 123-45-6789",
        "ip 10.20.30.40",
        'password="two words"',
        "Authorization: Bearer " + "x" * 24,
        "api_key='two words'",
        "AWS_SECRET_ACCESS_KEY=" + secrets.token_hex(16),
        "OPENAI_API_KEY=" + secrets.token_hex(16),
        "client_secret=" + secrets.token_hex(16),
        "https://name:password@example.test/path",
        "-----BEGIN PRIVATE KEY-----\nsynthetic\n-----END PRIVATE KEY-----",
        "AKIA" + "A" * 16,
        "github_pat_" + "x" * 24,
    ],
)
def test_redaction_patterns(text: str) -> None:
    assert "[REDACTED]" in llm.redact(text)
    assert llm.redact(text) != text


def test_unknown_tenant_and_remote_denied() -> None:
    remote = provider(
        "remote",
        kind="openai",
        endpoint="https://example.test",
        connect_ip="203.0.113.1",
        api_key=SecretStr(secrets.token_hex(16)),
    )
    tenant = TenantPolicy(tenant="a", providers=("remote",), max_calls=1, max_units=1000)
    gateway = Gateway(policy(providers=(remote,), tenants=(tenant,)))
    with patch.object(llm, "invoke") as call:
        for name in ("unknown", "a"):
            with pytest.raises(GatewayError, match="^denied$"):
                gateway.complete(name, Prompt(text="hello"))
        call.assert_not_called()
    assert gateway._total == [0, 0]


@pytest.mark.parametrize("limits", [dict(max_calls=1), dict(max_units=129)])
def test_global_budget_charges_before_attempt_and_never_refunds(limits: dict[str, int]) -> None:
    gateway = Gateway(policy(**limits))
    with patch.object(llm, "invoke", side_effect=TimeoutError("sensitive error")) as call:
        with pytest.raises(GatewayError, match="^unavailable$"):
            gateway.complete("a", Prompt(text="x"))
        with pytest.raises(GatewayError, match="^budget$"):
            gateway.complete("b", Prompt(text="y"))
        assert call.call_count == 1


def test_tenant_budget_isolation_and_exact_units() -> None:
    tenant = TenantPolicy(tenant="a", providers=("local",), max_calls=1, max_units=130)
    gateway = Gateway(policy(tenants=(tenant, policy().tenants[1])))
    with patch.object(
        llm, "invoke", return_value=llm.Completion(text="ok", provider="local")
    ) as call:
        gateway.complete("a", Prompt(text="é"))
        assert gateway._usage["a"] == [1, 130]
        assert gateway.complete("a", Prompt(text="é")).cached
        with pytest.raises(GatewayError, match="^budget$"):
            gateway.complete("a", Prompt(text="z"))
        gateway.complete("b", Prompt(text="é"))
        assert call.call_count == 2


def test_fallback_and_exhausted_fallback_budget() -> None:
    tenant = TenantPolicy(tenant="a", providers=("primary", "local"), max_calls=2, max_units=1000)
    config = policy(providers=(provider("primary"), provider()), tenants=(tenant,))
    for calls, expected in ((2, "ok"), (1, "budget")):
        gateway = Gateway(config.model_copy(update={"max_calls": calls}))
        with patch.object(
            llm,
            "invoke",
            side_effect=[OSError("unsafe"), llm.Completion(text="ok", provider="local")],
        ) as call:
            if expected == "ok":
                assert gateway.complete("a", Prompt(text="hi")).provider == "local"
                assert call.call_count == 2
            else:
                with pytest.raises(GatewayError, match="^budget$"):
                    gateway.complete("a", Prompt(text="hi"))
                assert call.call_count == 1


def test_cache_lru_ttl_output_limit_and_no_failure_cache() -> None:
    gateway = Gateway(policy(cache_entries=1, cache_ttl_seconds=1.0))
    with patch.object(
        llm, "invoke", return_value=llm.Completion(text="ok", provider="local")
    ) as call:
        gateway.complete("a", Prompt(text="one"))
        gateway.complete("a", Prompt(text="two"))
        gateway.complete("a", Prompt(text="one"))
        assert call.call_count == 3
        assert len(gateway._cache) == 1
        with patch.object(llm.time, "monotonic", return_value=time.monotonic() + 2):
            gateway.complete("a", Prompt(text="one"))
        assert call.call_count == 4
    for config in (policy(cache_bytes=1), policy(cache_entries=0)):
        gateway = Gateway(config)
        with patch.object(llm, "invoke", return_value=llm.Completion(text="ok", provider="local")):
            gateway.complete("a", Prompt(text="hi"))
        assert not gateway._cache
    gateway = Gateway(policy())
    with patch.object(
        llm,
        "invoke",
        return_value=llm.Completion.model_construct(text="x" * 16_385, provider="local"),
    ):
        with pytest.raises(GatewayError, match="^unavailable$"):
            gateway.complete("a", Prompt(text="hi"))
    assert not gateway._cache


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b'{"model":"demo","response":"ok","done":false}',
        b'{"model":"demo","response":"ok","done":1}',
        b'{"model":"wrong","response":"ok","done":true}',
        b'{"model":"demo","response":42,"done":true}',
        b'{"model":"demo","response":"","done":true}',
    ],
)
def test_invalid_provider_outputs(body: bytes) -> None:
    with wire(response(body)) as (endpoint, _):
        gateway = Gateway(policy(providers=(provider(endpoint=endpoint),)))
        with pytest.raises(GatewayError, match="^unavailable$"):
            gateway.complete("a", Prompt(text="hi"))
        assert not gateway._cache


@pytest.mark.parametrize(
    "raw",
    [
        b"HTTP/1.1 302 Found\r\nLocation: http://example.test\r\n\r\n",
        b"HTTP/1.1 429 Busy\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 65537\r\n\r\n",
        response(b"{}", b"Content-Encoding: gzip\r\n"),
        response(b"{}", b"Content-Length: 2\r\n"),
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 8\r\n\r\n{}",
    ],
)
def test_wire_failures(raw: bytes) -> None:
    with wire(raw) as (endpoint, _):
        gateway = Gateway(policy(providers=(provider(endpoint=endpoint),)))
        with pytest.raises(GatewayError, match="^unavailable$"):
            gateway.complete("a", Prompt(text="hi"))


def test_chunked_and_deadline() -> None:
    body = b'{"model":"demo","response":"ok","done":true}'
    raw = (
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked"
        b"\r\n\r\n" + f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n\r\n"
    )
    with wire(raw) as (endpoint, _):
        assert llm.invoke(provider(endpoint=endpoint), Prompt(text="hi")).text == "ok"
    with wire(response(body), delay=0.5) as (endpoint, _):
        start = time.monotonic()
        with pytest.raises(TimeoutError):
            llm.invoke(provider(endpoint=endpoint, timeout_seconds=0.1), Prompt(text="hi"))
        assert time.monotonic() - start < 0.45


def test_openai_adapter_and_injected_key_redaction() -> None:
    key = secrets.token_hex(16)
    remote = provider(
        "remote",
        kind="openai",
        endpoint="https://example.test",
        connect_ip="203.0.113.1",
        api_key=SecretStr(key),
    )
    tenant = TenantPolicy(
        tenant="a", providers=("remote",), allow_remote=True, max_calls=3, max_units=10000
    )
    gateway = Gateway(policy(providers=(remote,), tenants=(tenant,)))
    captured: list[dict[str, object]] = []

    async def exchange(config: Provider, payload: bytes) -> bytes:
        assert config.api_key.get_secret_value() == key
        captured.append(json.loads(payload))
        return json.dumps(
            dict(
                model="demo",
                choices=[
                    dict(
                        message=dict(role="assistant", content=f"token {key}"), finish_reason="stop"
                    )
                ],
            )
        ).encode()

    with patch.object(llm, "_exchange", side_effect=exchange):
        result = gateway.complete("a", Prompt(text="sensitive " + key))
    assert result.text == "token [REDACTED]"
    assert key not in json.dumps(captured)
    assert captured[0]["max_tokens"] == 128


def test_safe_logs_and_errors(capsys: pytest.CaptureFixture[str]) -> None:
    secret = secrets.token_hex(16)
    gateway = Gateway(policy())
    with patch.object(llm, "invoke", side_effect=ValueError(secret)):
        with pytest.raises(GatewayError, match="^unavailable$") as error:
            gateway.complete("a", Prompt(text="password=" + secret))
    assert secret not in capsys.readouterr().out
    assert secret not in str(error.value)


def test_busy_releases_lock_and_invalid_prompt() -> None:
    gateway = Gateway(policy())
    gateway._lock.acquire()
    try:
        with pytest.raises(GatewayError, match="^busy$"):
            gateway.complete("a", Prompt(text="hello"))
    finally:
        gateway._lock.release()
    for prompt in (
        Prompt.model_construct(text="", max_output_tokens=128),
        Prompt.model_construct(text="\ud800", max_output_tokens=128),
    ):
        with pytest.raises(GatewayError, match="^invalid$"):
            gateway.complete("a", prompt)
    assert gateway._total == [0, 0]


@pytest.mark.parametrize(
    "changes",
    [
        dict(endpoint="http://example.test"),
        dict(endpoint="http://localhost"),
        dict(endpoint="http://127.0.0.1/a"),
        dict(endpoint="http://user:pass@127.0.0.1"),
        dict(endpoint="http://127.0.0.1?x=1"),
        dict(endpoint="file:///tmp/model"),
        dict(kind="openai", endpoint="https://example.test"),
        dict(timeout_seconds=0),
    ],
)
def test_invalid_config(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        provider(**changes)


def test_config_references_and_immutability() -> None:
    with pytest.raises(ValidationError):
        policy(providers=(provider(), provider()))
    with pytest.raises(ValidationError):
        policy(
            tenants=(TenantPolicy(tenant="a", providers=("missing",), max_calls=1, max_units=1),)
        )
    gateway = Gateway(policy())
    with pytest.raises(ValidationError):
        gateway.policy.max_calls = 100
    with pytest.raises(AttributeError):
        gateway.policy = policy()
    assert not asyncio.iscoroutinefunction(gateway.complete)


def test_real_tls_auth_and_hostname_validation(tmp_path: Path) -> None:
    openssl = shutil.which("openssl")
    windows_openssl = Path("C:/Program Files/Git/usr/bin/openssl.exe")
    if not openssl and windows_openssl.is_file():
        openssl = str(windows_openssl)
    if not openssl:
        pytest.skip("openssl required to generate ephemeral TLS test credentials")
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(  # noqa: S603 - resolved executable and generated temporary credentials only.
        [
            openssl,
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert, key)
    trusted = ssl.create_default_context(cafile=str(cert))
    secret = secrets.token_hex(16)
    body = json.dumps(
        dict(
            model="demo",
            choices=[
                dict(message=dict(role="assistant", content="safe response"), finish_reason="stop")
            ],
        )
    ).encode()
    for hostname in ("localhost", "wrong.test"):
        with wire(response(body), tls=server) as (endpoint, received):
            remote = provider(
                "remote",
                kind="openai",
                endpoint=endpoint.replace("http://127.0.0.1", "https://" + hostname),
                connect_ip="127.0.0.1",
                api_key=SecretStr(secret),
            )
            tenant = TenantPolicy(
                tenant="a", providers=("remote",), allow_remote=True, max_calls=1, max_units=1000
            )
            gateway = Gateway(policy(providers=(remote,), tenants=(tenant,)))
            with patch.object(llm.ssl, "create_default_context", return_value=trusted):
                if hostname == "localhost":
                    assert gateway.complete("a", Prompt(text="hello")).text == "safe response"
                    assert ("Authorization: Bearer " + secret).encode() in received[0]
                    assert received[0].startswith(b"POST /v1/chat/completions HTTP/1.1")
                else:
                    with pytest.raises(GatewayError, match="^unavailable$"):
                        gateway.complete("a", Prompt(text="hello"))
                    assert not received


def test_concurrent_request_is_busy_without_spending() -> None:
    entered, release = threading.Event(), threading.Event()
    gateway = Gateway(policy())

    def blocked(config: Provider, prompt: Prompt) -> llm.Completion:
        entered.set()
        assert release.wait(timeout=3)
        return llm.Completion(text="ok", provider=config.name)

    with patch.object(llm, "invoke", side_effect=blocked):
        thread = threading.Thread(target=gateway.complete, args=("a", Prompt(text="hello")))
        thread.start()
        try:
            assert entered.wait(timeout=3)
            with pytest.raises(GatewayError, match="^busy$"):
                gateway.complete("b", Prompt(text="hello"))
        finally:
            release.set()
            thread.join(timeout=3)
    assert gateway._total[0] == 1
    assert gateway._usage["b"] == [0, 0]


def test_remote_failure_falls_back_over_real_loopback_wire() -> None:
    secret = secrets.token_hex(16)
    raw = b'{"model":"demo","response":"fallback","done":true}'
    with wire(response(raw)) as (endpoint, received):
        remote = provider(
            "remote",
            kind="openai",
            endpoint="https://example.test",
            connect_ip="203.0.113.1",
            api_key=SecretStr(secret),
        )
        tenant = TenantPolicy(
            tenant="a",
            providers=("remote", "local"),
            allow_remote=True,
            max_calls=2,
            max_units=1000,
        )
        gateway = Gateway(
            policy(providers=(remote, provider(endpoint=endpoint)), tenants=(tenant,))
        )
        original = llm._exchange
        attempts: list[str] = []

        async def exchange(config: Provider, payload: bytes) -> bytes:
            attempts.append(config.name)
            assert secret.encode() not in payload
            if config.kind == "openai":
                return b'{"model":"demo","choices":[]}'
            return await original(config, payload)

        with patch.object(llm, "_exchange", side_effect=exchange):
            assert gateway.complete("a", Prompt(text="password=" + secret)).text == "fallback"
        assert attempts == ["remote", "local"]
        assert secret.encode() not in received[0]
        assert gateway._total[0] == 2


def test_tenant_provider_and_cache_isolation() -> None:
    tenants = tuple(
        TenantPolicy(tenant=name, providers=(name,), max_calls=3, max_units=1000)
        for name in ("a", "b")
    )
    gateway = Gateway(policy(providers=(provider("a"), provider("b")), tenants=tenants))
    with patch.object(
        llm, "invoke", side_effect=lambda p, _: llm.Completion(text=p.name, provider=p.name)
    ) as call:
        for name in ("a", "b"):
            assert gateway.complete(name, Prompt(text="same")).text == name
            assert gateway.complete(name, Prompt(text="same")).cached
        assert call.call_count == 2
    tenant = TenantPolicy(tenant="a", providers=("local",), max_calls=1, max_units=128)
    gateway = Gateway(policy(tenants=(tenant,)))
    with patch.object(llm, "invoke") as call:
        with pytest.raises(GatewayError, match="^budget$"):
            gateway.complete("a", Prompt(text="a"))
        call.assert_not_called()
        assert gateway._total == [0, 0]


def test_actual_ollama_tokens_are_separate_from_budget_and_cache_hits() -> None:
    body = json.dumps(
        dict(model="demo", response="ok", done=True, prompt_eval_count=27, eval_count=3)
    ).encode()
    with wire(response(body)) as (endpoint, _):
        gateway = Gateway(policy(providers=(provider(endpoint=endpoint),)))
        first = gateway.complete("a", Prompt(text="hi"))
        assert (first.prompt_tokens, first.output_tokens) == (27, 3)
        assert gateway._usage["a"] == [1, 130]
        second = gateway.complete("a", Prompt(text="hi"))
        assert second.cached and second.prompt_tokens is None and second.output_tokens is None
    with wire(response(b'{"model":"demo","response":"ok","done":true}')) as (endpoint, _):
        result = llm.invoke(provider(endpoint=endpoint), Prompt(text="hi"))
        assert result.prompt_tokens is None and result.output_tokens is None


@pytest.mark.parametrize("count", [-1, True, 1.5, 1_000_001, "27"])
def test_malformed_provider_token_counts_fail_closed(count: object) -> None:
    body = json.dumps(
        dict(model="demo", response="ok", done=True, prompt_eval_count=count)
    ).encode()
    with wire(response(body)) as (endpoint, _):
        gateway = Gateway(policy(providers=(provider(endpoint=endpoint),)))
        with pytest.raises(GatewayError, match="^unavailable$"):
            gateway.complete("a", Prompt(text="hi"))
