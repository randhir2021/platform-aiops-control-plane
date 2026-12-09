"""Actual TLS wire checks for the Kubernetes read transport and its fail-closed framing."""

import asyncio
import socket
import ssl
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from test_llm import response

from platform_aiops import triage
from platform_aiops.triage import Cluster, TriageError, call_tool


@pytest.fixture
def certificate(tmp_path: Path) -> Path:
    cert = tmp_path / "ca.crt"
    executable = Path("C:/Program Files/Git/usr/bin/openssl.exe")
    subprocess.run(  # noqa: S603 - Temporary synthetic TLS credentials only.
        [
            str(executable) if executable.is_file() else "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            str(tmp_path / "key.pem"),
            "-out",
            str(cert),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return cert


@contextmanager
def peer(cert: Path, reply: bytes, delay: float = 0) -> Iterator[tuple[int, list[bytes]]]:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, cert.parent / "key.pem")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(4)
        received: list[bytes] = []

        def serve() -> None:
            try:
                connection, _ = listener.accept()
                with context.wrap_socket(connection, server_side=True) as stream:
                    stream.settimeout(4)
                    request = b""
                    while b"\r\n\r\n" not in request:
                        request += stream.recv(8192)
                    received.append(request)
                    time.sleep(delay)
                    stream.sendall(reply)
            except (OSError, ssl.SSLError):
                pass

        thread = threading.Thread(target=serve)
        thread.start()
        try:
            yield listener.getsockname()[1], received
        finally:
            thread.join(timeout=5)
            assert not thread.is_alive()


def test_actual_kubernetes_tls_get_and_chunked_body(
    cluster: Cluster, certificate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(triage, "authorize", AsyncMock())
    body = b'{"items":[],"metadata":{}}'
    chunked = (
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"
        + f"{len(body):x}\r\n".encode()
        + body
        + b"\r\n0\r\n\r\n"
    )
    for reply in (response(body), chunked):
        with peer(certificate, reply) as (port, requests):
            config = cluster.model_copy(update={"port": port, "ca_file": certificate})
            result = asyncio.run(call_tool(config, "list_pods", {"namespace": "platform-aiops"}))
            assert result.records == []
            assert requests[0].startswith(b"GET /api/v1/namespaces/platform-aiops/pods?limit=50 ")
            assert b"Authorization: Bearer synthetic-only\r\n" in requests[0]


@pytest.mark.parametrize(
    "reply",
    [
        b"HTTP/1.1 200 OK\r\nX-Large: " + b"x" * 9000 + b"\r\n\r\n",
        b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n",
        b"HTTP/1.1 302 Found\r\nLocation: https://example.test\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: 65537\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\n{}",
        response(b"{}", b"Content-Length: 2\r\n"),
        response(b"{}", b"Content-Encoding: gzip\r\n"),
        response(b"{}", b"Transfer-Encoding: chunked\r\n"),
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n10001\r\n",
        response(b'{"items":[],"items":[]}'),
        response(b'{"items":[],"extra":NaN}'),
    ],
)
def test_bad_wire_fails_closed(
    cluster: Cluster, certificate: Path, monkeypatch: pytest.MonkeyPatch, reply: bytes
) -> None:
    monkeypatch.setattr(triage, "authorize", AsyncMock())
    with peer(certificate, reply) as (port, _):
        config = cluster.model_copy(update={"port": port, "ca_file": certificate})
        with pytest.raises(TriageError):
            asyncio.run(call_tool(config, "list_pods", {"namespace": "platform-aiops"}))


def test_untrusted_ca_and_real_wall_clock_timeout(
    cluster: Cluster, certificate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(triage, "authorize", AsyncMock())
    with peer(certificate, response(b'{"items":[]}'), delay=3.2) as (port, _):
        config = cluster.model_copy(update={"port": port, "ca_file": certificate})
        start = time.monotonic()
        with pytest.raises(TriageError, match="^timeout$"):
            asyncio.run(call_tool(config, "list_pods", {"namespace": "platform-aiops"}))
        assert time.monotonic() - start < 3.15
    with peer(certificate, response(b"{}")) as (port, requests):
        untrusted = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        monkeypatch.setattr(triage.ssl, "create_default_context", lambda **_: untrusted)
        with pytest.raises(TriageError):
            asyncio.run(
                call_tool(
                    cluster.model_copy(update={"port": port, "ca_file": certificate}),
                    "list_pods",
                    {"namespace": "platform-aiops"},
                )
            )
        assert not requests
