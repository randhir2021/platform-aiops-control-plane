"""Behavioral contract tests; external GitHub/Actions operations remain unpublished."""

from __future__ import annotations

import base64
import copy
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.error import HTTPError

import pytest
import yaml

from scripts import preview_action
from scripts.idp import KEY, REPOSITORY, composite, expiry, load_spec, namespace, owned
from scripts.idp_images import database_fresh
from scripts.local import run
from scripts.manifests import ROOT
from scripts.preview import delete, ensure, reap
from scripts.preview_action import GitHub, platform_from_pr

NOW = datetime(2026, 12, 10, tzinfo=UTC)
SOURCE = (ROOT / "platform.yaml").read_bytes()


def test_native_utf8_output_is_decoded_explicitly() -> None:
    assert (
        run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(bytes.fromhex('e29490'))"])
        == "┐"
    )


def test_native_tools_resolve_without_wrapper_path(monkeypatch: Any) -> None:
    monkeypatch.setenv("PATH", "")
    assert run(["kubeconform", "-v"]).startswith("v")


class FixtureAPI:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self.docs = copy.deepcopy(docs)
        self.calls: list[tuple[str, str, Any]] = []
        self.conflict = False
        self.continuation = ""
        self.create_status = 201

    def request(self, method: str, path: str, body: Any = None) -> tuple[int, dict[str, Any]]:
        self.calls.append((method, path, copy.deepcopy(body)))
        if method == "GET" and "?" in path:
            return 200, {"items": self.docs, "metadata": {"continue": self.continuation}}
        name = path.rsplit("/", 1)[-1]
        doc = next((d for d in self.docs if d["metadata"]["name"] == name), None)
        if method == "GET":
            return (200, copy.deepcopy(doc)) if doc else (404, {})
        if method == "POST":
            if self.create_status != 201:
                return self.create_status, {}
            doc = copy.deepcopy(body)
            doc["metadata"].update(uid="uid-1", resourceVersion="5")
            self.docs.append(doc)
            return 201, copy.deepcopy(doc)
        if self.conflict:
            return 409, {}
        return 202, {}


def record(pr: int = 31, ttl: int = 60) -> dict[str, Any]:
    doc = namespace(load_spec(SOURCE).model_copy(update={"ttlSeconds": ttl}), pr, NOW)
    doc["metadata"].update(uid="uid-31", resourceVersion="7")
    return doc


@pytest.mark.parametrize(
    "updates",
    [
        {"ttlSeconds": 0},
        {"ttlSeconds": 86401},
        {"ttlSeconds": True},
        {"owner": "attacker"},
        {"name": "../../bad"},
        {"command": "kubectl"},
        {"providerConfig": "admin"},
        {"image": "example.org/x:latest"},
        {"image": "docker.io/library/platform-aiops-demo@sha256:" + "0" * 64},
    ],
)
def test_reject_untrusted_platform_fields(updates: dict[str, Any]) -> None:
    data = yaml.safe_load(SOURCE)
    data.update(updates)
    with pytest.raises(ValueError):
        load_spec(yaml.safe_dump(data).encode())


@pytest.mark.parametrize(
    "data",
    [
        SOURCE + b"owner: platform-team\n",
        b"name: &x demo\nowner: *x",
        b"[]",
        SOURCE * 500,
        SOURCE + b"---\nname: another",
    ],
)
def test_reject_ambiguous_or_unbounded_yaml(data: bytes) -> None:
    with pytest.raises((ValueError, yaml.YAMLError)):
        load_spec(data)


def test_create_idempotent_without_extending_ttl() -> None:
    api = FixtureAPI([])
    first = ensure(api, load_spec(SOURCE), 31, NOW)
    second = ensure(api, load_spec(SOURCE), 31, NOW + timedelta(seconds=3))
    assert first == second
    assert len([c for c in api.calls if c[0] == "POST"]) == 1


@pytest.mark.parametrize("mutation", ["foreign", "terminating", "expired", "bad-date"])
def test_existing_namespace_conflicts_fail_closed(mutation: str) -> None:
    doc = record()
    if mutation == "foreign":
        doc["metadata"]["labels"][KEY + "owner"] = "foreign"
    if mutation == "terminating":
        doc["metadata"]["deletionTimestamp"] = NOW.isoformat()
    if mutation == "expired":
        doc = record(ttl=5)
    if mutation == "bad-date":
        doc["metadata"]["annotations"][KEY + "expires"] = "bad"
    api = FixtureAPI([doc])
    with pytest.raises((RuntimeError, ValueError)):
        ensure(api, load_spec(SOURCE), 31, NOW + timedelta(seconds=10))
    assert all(c[0] == "GET" for c in api.calls)


def test_reaper_expired_only_and_exact_preconditions() -> None:
    api = FixtureAPI([record(31, 5), record(32, 60)])
    result = reap(api, NOW + timedelta(seconds=6))
    assert result == {"task07-pr-31": "requested"}
    assert api.calls[-1][2]["preconditions"] == {"uid": "uid-31", "resourceVersion": "7"}


def test_delete_conflict_never_retries_or_claims_success() -> None:
    api = FixtureAPI([record()])
    api.conflict = True
    with pytest.raises(RuntimeError, match="conflicted"):
        delete(api, record())
    assert len(api.calls) == 1


def test_terminating_namespace_is_pending_and_not_forced() -> None:
    doc = record()
    doc["metadata"]["deletionTimestamp"] = NOW.isoformat()
    api = FixtureAPI([doc])
    assert delete(api, doc) == "pending"
    assert api.calls == []


@pytest.mark.parametrize("issue", ["pagination", "malformed", "missing-uid", "foreign"])
def test_incomplete_or_invalid_inventory_does_not_delete(issue: str) -> None:
    docs = [record(31, 5), record(32, 5)]
    api = FixtureAPI(docs)
    if issue == "pagination":
        api.continuation = "next"
    if issue == "malformed":
        api.docs[1]["metadata"]["annotations"][KEY + "expires"] = "invalid"
    if issue == "foreign":
        api.docs[1]["metadata"]["labels"][KEY + "owner"] = "foreign"
    if issue == "missing-uid":
        del api.docs[0]["metadata"]["uid"]
    with pytest.raises((ValueError, RuntimeError)):
        reap(api, NOW + timedelta(seconds=10))
    assert all(c[0] == "GET" for c in api.calls)


class FixtureGitHub(GitHub):
    def __init__(self) -> None:
        self.pr: dict[str, Any] = {
            "number": 31,
            "state": "open",
            "base": {"repo": {"full_name": REPOSITORY}},
            "head": {"repo": {"full_name": REPOSITORY}, "sha": "a" * 40},
            "author_association": "OWNER",
            "labels": [{"name": "task07-preview"}],
        }
        self.content = {
            "type": "file",
            "path": "platform.yaml",
            "encoding": "base64",
            "size": len(SOURCE),
            "content": base64.b64encode(SOURCE).decode(),
            "download_url": "https://attacker.invalid/ignored",
        }
        self.paths: list[str] = []

    def read(self, path: str) -> dict[str, Any]:
        self.paths.append(path)
        return copy.deepcopy(self.pr if path.startswith("pulls/") else self.content)


def test_pr_data_is_read_by_exact_immutable_head_without_remote_urls() -> None:
    github = FixtureGitHub()
    assert platform_from_pr(github, 31) == ("open", SOURCE)
    assert github.paths == ["pulls/31", "contents/platform.yaml?ref=" + "a" * 40]
    github.pr["state"] = "closed"
    github.paths = []
    assert platform_from_pr(github, 31) == ("closed", None)
    assert github.paths == ["pulls/31"]


@pytest.mark.parametrize(
    "issue", ["fork", "author", "label", "sha", "path", "size", "encoding", "number"]
)
def test_reject_unauthorized_or_changed_pr_data(issue: str) -> None:
    github = FixtureGitHub()
    if issue == "fork":
        github.pr["head"]["repo"]["full_name"] = "attacker/fork"
    if issue == "author":
        github.pr["author_association"] = "CONTRIBUTOR"
    if issue == "label":
        github.pr["labels"] = []
    if issue == "sha":
        github.pr["head"]["sha"] = "main?x=bad"
    if issue == "path":
        github.content["path"] = "scripts/attacker.py"
    if issue == "size":
        github.content["size"] = 65536
    if issue == "encoding":
        github.content["encoding"] = "url"
    if issue == "number":
        github.pr["number"] = 32
    with pytest.raises(ValueError):
        platform_from_pr(github, 31)


def test_lifetime_and_exact_ownership_validation() -> None:
    doc = record()
    assert owned(doc) and expiry(doc) == NOW + timedelta(seconds=60)
    doc["metadata"]["labels"][KEY + "pr"] = "031"
    assert not owned(doc)
    with pytest.raises(ValueError):
        delete(FixtureAPI([]), doc)


def test_namespace_count_bound_and_create_errors() -> None:
    api = FixtureAPI([record(100 + i) for i in range(20)])
    with pytest.raises(RuntimeError, match="limit"):
        ensure(api, load_spec(SOURCE), 31, NOW)
    assert all(c[0] == "GET" for c in api.calls)
    for status in [403, 409, 500]:
        api = FixtureAPI([])
        api.create_status = status
        with pytest.raises(RuntimeError):
            ensure(api, load_spec(SOURCE), 31, NOW)


@pytest.mark.parametrize(
    "updated", ["2026-12-07T00:00:00Z", "2026-12-11T00:00:00Z", "bad", "2026-12-09T00:00:00"]
)
def test_scanner_stale_future_invalid_or_naive_fails(tmp_path: Any, updated: str) -> None:
    path = tmp_path / "metadata.json"
    path.write_text(json.dumps({"UpdatedAt": updated}))
    with pytest.raises(ValueError):
        database_fresh(path, NOW)


def test_scanner_missing_metadata_fails(tmp_path: Any) -> None:
    with pytest.raises(FileNotFoundError):
        database_fresh(tmp_path / "absent", NOW)


class FixtureResponse:
    status = 200

    def __init__(self, data: bytes) -> None:
        self.data = data

    def __enter__(self) -> FixtureResponse:
        return self

    def __exit__(self, *args: Any) -> None:
        pass

    def read(self, count: int) -> bytes:
        return self.data[:count]


class FixtureTransport:
    def __init__(self, status: int = 200, data: bytes = b'{"number":31}') -> None:
        self.status, self.data = status, data
        self.requests: list[Any] = []

    def open(self, request: Any, timeout: int) -> FixtureResponse:
        self.requests.append(request)
        assert timeout <= 15
        if self.status != 200:
            raise HTTPError(request.full_url, self.status, "fixture rejection", None, None)
        return FixtureResponse(self.data)


def test_github_transport_is_authenticated_fixed_origin_and_read_only() -> None:
    from pydantic import SecretStr

    github = GitHub(SecretStr("synthetic-fixture"))
    transport = FixtureTransport()
    github.opener = transport  # type: ignore[assignment]
    assert github.read("pulls/31")["number"] == 31
    request = transport.requests[0]
    assert request.full_url == f"https://api.github.com/repos/{REPOSITORY}/pulls/31"
    assert request.get_method() == "GET"
    assert request.get_header("Authorization") == "Bearer synthetic-fixture"
    assert "synthetic-fixture" not in repr(github.token)
    with pytest.raises(ValueError):
        github.read("https://attacker.invalid/")
    assert len(transport.requests) == 1
    with pytest.raises(ValueError):
        GitHub(SecretStr(""))


@pytest.mark.parametrize("status", [301, 401, 403, 404, 429, 500])
def test_github_errors_never_produce_a_spec(status: int) -> None:
    from pydantic import SecretStr

    github = GitHub(SecretStr("synthetic-fixture"))
    github.opener = FixtureTransport(status)  # type: ignore[assignment]
    with pytest.raises(HTTPError):
        platform_from_pr(github, 31)


def test_github_oversized_response_fails() -> None:
    from pydantic import SecretStr

    github = GitHub(SecretStr("synthetic-fixture"))
    github.opener = FixtureTransport(data=b"x" * 1048577)  # type: ignore[assignment]
    with pytest.raises(ValueError, match="too large"):
        platform_from_pr(github, 31)


@pytest.mark.parametrize("scenario", ["open", "closed", "schedule", "render-failure"])
def test_actions_event_routes_with_nonpublishing_fixtures(
    tmp_path: Any, monkeypatch: Any, scenario: str
) -> None:
    github = FixtureGitHub()
    api = FixtureAPI([] if scenario in {"open", "render-failure"} else [record()])
    event = tmp_path / "event.json"
    event.write_text('{"number":31}')
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv(
        "GITHUB_EVENT_NAME", "schedule" if scenario == "schedule" else "pull_request_target"
    )
    monkeypatch.setenv("GITHUB_TOKEN", "synthetic-fixture")
    monkeypatch.setattr(preview_action, "from_environment", lambda: api)
    monkeypatch.setattr(preview_action, "GitHub", lambda token: github)
    if scenario == "closed":
        github.pr["state"] = "closed"

    def render_fixture(*args: Any) -> str:
        assert all(call[0] == "GET" for call in api.calls)
        if scenario == "render-failure":
            raise RuntimeError("fixture policy rejection")
        return "validated-by-separate-real-render-acceptance"

    monkeypatch.setattr(preview_action, "render", render_fixture)
    if scenario == "render-failure":
        with pytest.raises(RuntimeError, match="policy rejection"):
            preview_action.main()
        assert all(call[0] == "GET" for call in api.calls)
    else:
        preview_action.main()
        assert api.calls[-1][0] == ("POST" if scenario == "open" else "DELETE")


def test_new_crd_schemas_reject_unknown_spec_fields() -> None:
    binary = ROOT / ".tools/bin" / ("kubeconform.exe" if os.name == "nt" else "kubeconform")
    fixtures = []
    for path in (ROOT / "deploy/idp").glob("*.yaml"):
        fixtures.extend(yaml.safe_load_all(path.read_text(encoding="utf-8")))
    fixtures.extend(
        d
        for d in yaml.safe_load_all(
            (ROOT / "tests/fixtures/idp/resources.yaml").read_text(encoding="utf-8")
        )
        if d["metadata"]["name"].startswith("good-")
    )
    fixtures.append(composite(load_spec(SOURCE), record()))
    for doc in fixtures:
        doc["spec"]["task07UnknownField"] = True
    result = subprocess.run(  # noqa: S603 - Fixed pinned native schema validator.
        [
            str(binary),
            "-strict",
            "-schema-location",
            "schemas/{{.ResourceKind}}{{.KindSuffix}}.json",
            "-",
        ],
        input=yaml.safe_dump_all(fixtures),
        text=True,
        capture_output=True,
        cwd=ROOT,
        check=False,
    )
    assert result.returncode == 1
    assert result.stdout.count("additional properties") == len(fixtures)
