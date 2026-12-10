"""Nonpublishing GitHub contract fixtures and denial/retry/concurrency checks."""

from __future__ import annotations

import base64
import copy
import http.client
import json
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from unittest.mock import Mock

import pytest
from pydantic import SecretStr, ValidationError

from platform_aiops.deployment import (
    PATH,
    REPOSITORY,
    Authority,
    DeploymentError,
    GitHubTransport,
    GitOpsAgent,
    Intent,
    Response,
)
from scripts.manifests import ROOT

BASE = "a" * 40
TIP = "b" * 40
OLD = "docker.io/library/platform-aiops-demo@sha256:" + "1" * 64
NEW = "docker.io/library/platform-aiops-demo@sha256:" + "2" * 64
AUTHORITY = Authority(subject="operator", actions=("release", "rollback"), images=(OLD, NEW))


class GitHubFixture:
    """Deterministic local transport; never contacts GitHub or authenticates a real account."""

    def __init__(self) -> None:
        self.document = json.loads((ROOT / PATH).read_text())
        self.document["spec"]["template"]["spec"]["containers"][0]["image"] = OLD
        self.main = BASE
        self.branch: str | None = None
        self.tip = BASE
        self.content = b""
        self.prs: list[dict[str, Any]] = []
        self.calls: list[tuple[str, str]] = []
        self.extra_file = False
        self.paginated = False
        self.fail = ""

    def __call__(self, method: str, path: str, data: dict[str, Any] | None) -> Response:
        path = path.removeprefix(f"/repos/{REPOSITORY}/")
        self.calls.append((method, path))
        if path == self.fail:
            return Response(503, {})
        if path == "git/ref/heads/main":
            return Response(200, {"object": {"sha": self.main}})
        if path == f"contents/{PATH}?ref={BASE}":
            return Response(
                200,
                {
                    "sha": "c" * 40,
                    "content": base64.b64encode(json.dumps(self.document).encode()).decode(),
                },
            )
        if path == "pulls?state=open&per_page=100":
            return Response(200, self.prs, self.paginated)
        if method == "GET" and path.startswith("git/ref/heads/"):
            return (
                Response(200, {"object": {"sha": self.tip}}) if self.branch else Response(404, {})
            )
        if path == "git/refs" and method == "POST" and data:
            assert data["sha"] == BASE
            self.branch = data["ref"].removeprefix("refs/heads/")
            return Response(201, {})
        if path == "contents/" + PATH and method == "PUT" and data:
            assert data["branch"] == self.branch
            self.content = base64.b64decode(data["content"])
            self.tip = TIP
            return Response(200, {"commit": {"sha": TIP}})
        if path == f"compare/{BASE}...{TIP}":
            files = [{"filename": PATH, "status": "modified"}]
            return Response(
                200, {"ahead_by": 1, "behind_by": 0, "files": files * (2 if self.extra_file else 1)}
            )
        if path == f"contents/{PATH}?ref={TIP}":
            return Response(200, {"content": base64.b64encode(self.content).decode()})
        if path == "pulls" and method == "POST" and data:
            assert data["draft"] is True and data["base"] == "main"
            pr = {
                "number": 7,
                "head": {"ref": self.branch, "sha": TIP, "repo": {"full_name": REPOSITORY}},
                "base": {"ref": "main", "sha": BASE},
            }
            self.prs.append(pr)
            return Response(201, pr)
        raise AssertionError((method, path))


def intent(action: str = "release") -> Intent:
    return Intent.model_validate(dict(action=action, image=NEW, current_image=OLD, base_sha=BASE))


@pytest.mark.parametrize("action", ["release", "rollback"])
def test_pr_changes_only_digest_and_is_idempotent(action: str) -> None:
    fixture = GitHubFixture()
    verifier = Mock()
    agent = GitOpsAgent(fixture)
    first = agent.propose(AUTHORITY, intent(action), verifier)
    second = agent.propose(AUTHORITY, intent(action), verifier)
    assert first == second
    assert verifier.call_args_list == [((NEW,),), ((NEW,),)]
    expected = copy.deepcopy(fixture.document)
    expected["spec"]["template"]["spec"]["containers"][0]["image"] = NEW
    assert json.loads(fixture.content) == expected
    assert len(fixture.prs) == 1
    assert sum(method == "PUT" for method, _ in fixture.calls) == 1
    assert all("merge" not in path and "main" != path for _, path in fixture.calls)


def test_real_loopback_http_transport_contract() -> None:
    fixture = GitHubFixture()

    class Handler(BaseHTTPRequestHandler):
        def respond(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            data = json.loads(self.rfile.read(length)) if length else None
            result = fixture(self.command, self.path, data)
            raw = json.dumps(result.body).encode()
            self.send_response(result.status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = respond
        do_PUT = respond
        do_POST = respond

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever)
    worker.start()

    def local_transport(method: str, path: str, data: dict[str, Any] | None) -> Response:
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
        try:
            connection.request(method, path, json.dumps(data) if data else None)
            response = connection.getresponse()
            return Response(response.status, json.loads(response.read()))
        finally:
            connection.close()

    try:
        assert GitOpsAgent(local_transport).propose(AUTHORITY, intent(), Mock()).number == 7
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


@pytest.mark.parametrize("actions,images", [((), (NEW,)), (("release",), (OLD,))])
def test_unauthorized_call_never_reads_or_verifies(actions: Any, images: Any) -> None:
    transport, verifier = Mock(), Mock()
    with pytest.raises(DeploymentError, match="^denied$"):
        GitOpsAgent(transport).propose(
            Authority(subject="operator", actions=actions, images=images), intent(), verifier
        )
    transport.assert_not_called()
    verifier.assert_not_called()


@pytest.mark.parametrize(
    "change,code",
    [
        ("stale", "stale_base"),
        ("extra", "branch_conflict"),
        ("tamper", "branch_conflict"),
        ("pagination", "github_rejected"),
        ("another", "proposal_in_progress"),
        ("error", "github_rejected"),
    ],
)
def test_conflicting_and_unavailable_state_fails_closed(change: str, code: str) -> None:
    fixture = GitHubFixture()
    agent = GitOpsAgent(fixture)
    if change in {"extra", "tamper"}:
        agent.propose(AUTHORITY, intent(), Mock())
        fixture.extra_file = change == "extra"
        if change == "tamper":
            fixture.content = b"{}"
    elif change == "stale":
        fixture.main = TIP
    elif change == "pagination":
        fixture.paginated = True
    elif change == "another":
        fixture.prs = [{"head": {"ref": "aiops/task05-other"}}]
    else:
        fixture.fail = "pulls?state=open&per_page=100"
    with pytest.raises(DeploymentError, match="^" + code + "$"):
        agent.propose(AUTHORITY, intent(), Mock())


def test_failed_preflight_never_writes_and_retry_after_partial_failure() -> None:
    fixture = GitHubFixture()
    agent = GitOpsAgent(fixture)
    with pytest.raises(DeploymentError, match="scan_failed"):
        agent.propose(AUTHORITY, intent(), Mock(side_effect=DeploymentError("scan_failed")))
    assert not any(m in {"POST", "PUT"} for m, _ in fixture.calls)
    fixture.fail = "pulls"
    with pytest.raises(DeploymentError):
        agent.propose(AUTHORITY, intent(), Mock())
    fixture.fail = ""
    assert agent.propose(AUTHORITY, intent(), Mock()).number == 7
    assert sum(m == "PUT" for m, _ in fixture.calls) == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("image", "http://evil.test/a"),
        ("image", "repo:latest"),
        ("base_sha", "../main"),
        ("action", "kubectl apply"),
        ("command", "true"),
    ],
)
def test_untrusted_intent_cannot_add_commands_urls_or_other_images(field: str, value: str) -> None:
    data = intent().model_dump()
    data[field] = value
    with pytest.raises(ValidationError):
        Intent.model_validate(data)


@pytest.mark.parametrize("value", ["", "bad\r\nInjected: yes", "a b", "a" * 513])
def test_credentials_are_validated_without_echo(value: str) -> None:
    with pytest.raises(DeploymentError, match="^invalid_credential$"):
        GitHubTransport(SecretStr(value))


@pytest.mark.parametrize(
    "payload,encoding,code",
    [
        (b'{"safe":true}', "identity", "ok"),
        (b'{"safe":true,"safe":false}', "identity", "github_unavailable"),
        (b"not-json", "identity", "github_unavailable"),
        (b"{}", "gzip", "response_limit"),
        (b"x" * 262_145, "identity", "response_limit"),
    ],
)
def test_production_http_adapter_on_local_wire(
    monkeypatch: pytest.MonkeyPatch,
    payload: bytes,
    encoding: str,
    code: str,
) -> None:
    credential = "synthetic-" + "fixture-credential"
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            received.append((self.path, self.headers.get("Authorization")))
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Content-Encoding", encoding)
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever)
    worker.start()

    def fixture_connection(
        host: str, *, timeout: int, context: ssl.SSLContext
    ) -> http.client.HTTPConnection:
        assert host == "api.github.com"
        assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
        assert timeout == 5
        return http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)

    monkeypatch.setattr(http.client, "HTTPSConnection", fixture_connection)
    monkeypatch.setenv("HTTPS_PROXY", "http://must-not-be-used.invalid")
    try:
        transport = GitHubTransport(SecretStr(credential))
        if code == "ok":
            assert transport("GET", "/fixed", None) == Response(200, {"safe": True})
        else:
            with pytest.raises(DeploymentError, match="^" + code + "$") as error:
                transport("GET", "/fixed", None)
            assert credential not in str(error.value)
        assert received == [("/fixed", "Bearer " + credential)]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
