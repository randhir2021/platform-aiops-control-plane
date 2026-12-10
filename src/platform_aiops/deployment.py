"""Authenticated host callers propose one bounded GitOps change; no Kubernetes client."""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import re
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import Field, SecretStr

from platform_aiops.llm import FrozenModel
from platform_aiops.triage import decode_json

REPOSITORY = "randhir2021/platform-aiops-control-plane"
PATH = "deploy/gitops/rollout.json"
DIGEST = r"^docker.io/library/platform-aiops-demo@sha256:[a-f0-9]{64}$"
SHA = r"^[a-f0-9]{40}$"


class DeploymentError(Exception):
    """Only closed codes cross this boundary; never HTTP bodies or credential values."""


class Intent(FrozenModel):
    action: Literal["release", "rollback"]
    image: str = Field(pattern=DIGEST)
    current_image: str = Field(pattern=DIGEST)
    base_sha: str = Field(pattern=SHA)


class Authority(FrozenModel):
    # Construct only after host authentication, never from model/request JSON.
    subject: str = Field(pattern=r"^[a-z][a-z0-9-]{0,31}$")
    actions: tuple[Literal["release", "rollback"], ...]
    images: tuple[str, ...]


@dataclass(frozen=True)
class Response:
    status: int
    body: Any
    paginated: bool = False


Transport = Callable[[str, str, dict[str, Any] | None], Response]


class GitHubTransport:
    """Fixed TLS origin, no redirects/proxies; injection is for trusted host fixtures only."""

    def __init__(self, token: SecretStr) -> None:
        value = token.get_secret_value()
        if not 1 <= len(value) <= 512 or any(ord(c) < 33 or ord(c) > 126 for c in value):
            raise DeploymentError("invalid_credential")
        self._token = token

    def __call__(self, method: str, path: str, data: dict[str, Any] | None) -> Response:
        connection = http.client.HTTPSConnection(
            "api.github.com", timeout=5, context=ssl.create_default_context()
        )
        try:
            connection.request(
                method,
                path,
                body=json.dumps(data).encode() if data is not None else None,
                headers={
                    "Authorization": "Bearer " + self._token.get_secret_value(),
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                    "Content-Type": "application/json",
                    "User-Agent": "platform-aiops-task05",
                },
            )
            response = connection.getresponse()
            raw = response.read(262_145)
            if (
                len(raw) > 262_144
                or response.getheader("Content-Encoding", "identity") != "identity"
            ):
                raise DeploymentError("response_limit")
            return Response(response.status, decode_json(raw), bool(response.getheader("Link")))
        except (OSError, ValueError, http.client.HTTPException, RecursionError):
            raise DeploymentError("github_unavailable") from None
        finally:
            connection.close()


class Proposal(FrozenModel):
    number: int = Field(gt=0)
    branch: str
    base_sha: str = Field(pattern=SHA)
    image: str = Field(pattern=DIGEST)


class GitOpsAgent:
    def __init__(self, transport: Transport) -> None:
        self.transport = transport

    def request(self, method: str, path: str, data: dict[str, Any] | None = None) -> Any:
        response = self.transport(method, f"/repos/{REPOSITORY}/" + path, data)
        if response.status not in {200, 201} or response.paginated:
            raise DeploymentError("github_rejected")
        return response.body

    def propose(
        self, authority: Authority, intent: Intent, verify: Callable[[str], None]
    ) -> Proposal:
        """verify must be the trusted native preflight, not a caller-controlled success flag."""
        if intent.action not in authority.actions or intent.image not in authority.images:
            raise DeploymentError("denied")
        if intent.image == intent.current_image:
            raise DeploymentError("no_change")
        try:
            return self._propose(intent, verify)
        except (KeyError, TypeError, ValueError, IndexError, RecursionError):
            raise DeploymentError("invalid_repository_state") from None

    def _propose(self, intent: Intent, verify: Callable[[str], None]) -> Proposal:
        base = self.request("GET", "git/ref/heads/main")["object"]["sha"]
        if base != intent.base_sha:
            raise DeploymentError("stale_base")
        source = self.request("GET", f"contents/{PATH}?ref={base}")
        raw = base64.b64decode(source["content"].replace("\n", ""), validate=True)
        if len(raw) > 32_768:
            raise DeploymentError("response_limit")
        document = decode_json(raw)
        containers = document["spec"]["template"]["spec"]["containers"]
        if (
            document["kind"] != "Rollout"
            or document["metadata"]["name"] != "delivery-demo"
            or document["metadata"]["namespace"] != "platform-delivery"
            or len(containers) != 1
            or containers[0]["name"] != "canary"
            or containers[0]["image"] != intent.current_image
        ):
            raise DeploymentError("unexpected_workload")
        verify(intent.image)  # Includes rollback: old artifacts can become vulnerable.
        containers[0]["image"] = intent.image
        content = (json.dumps(document, indent=2) + "\n").encode()
        key = hashlib.sha256(intent.model_dump_json().encode()).hexdigest()[:24]
        branch = "aiops/task05-" + key
        prs = self.request("GET", "pulls?state=open&per_page=100")
        if not isinstance(prs, list):
            raise DeploymentError("invalid_repository_state")
        managed = [pr for pr in prs if pr["head"]["ref"].startswith("aiops/task05-")]
        if len(managed) > 1 or (managed and managed[0]["head"]["ref"] != branch):
            raise DeploymentError("proposal_in_progress")
        ref = self.transport("GET", f"/repos/{REPOSITORY}/git/ref/heads/{branch}", None)
        if ref.status == 404:
            if managed:
                raise DeploymentError("branch_conflict")
            self.request("POST", "git/refs", {"ref": "refs/heads/" + branch, "sha": base})
            ref = Response(200, {"object": {"sha": base}})
        if ref.status != 200 or ref.paginated:
            raise DeploymentError("github_rejected")
        tip = ref.body["object"]["sha"]
        if not isinstance(tip, str) or not re.fullmatch(SHA, tip):
            raise DeploymentError("invalid_repository_state")
        if tip == base:
            if managed:
                raise DeploymentError("branch_conflict")
            result = self.request(
                "PUT",
                f"contents/{PATH}",
                {
                    "message": f"Propose TASK-05 {intent.action}",
                    "branch": branch,
                    "sha": source["sha"],
                    "content": base64.b64encode(content).decode(),
                },
            )
            tip = result["commit"]["sha"]
            if not isinstance(tip, str) or not re.fullmatch(SHA, tip):
                raise DeploymentError("invalid_repository_state")
        # Detect concurrent edits, stale retries, extra files and branch hijacking before a PR.
        comparison = self.request("GET", f"compare/{base}...{tip}")
        files = comparison["files"]
        if (
            comparison["ahead_by"] != 1
            or comparison["behind_by"] != 0
            or len(files) != 1
            or files[0]["filename"] != PATH
            or files[0]["status"] != "modified"
        ):
            raise DeploymentError("branch_conflict")
        actual = self.request("GET", f"contents/{PATH}?ref={tip}")
        if base64.b64decode(actual["content"].replace("\n", ""), validate=True) != content:
            raise DeploymentError("branch_conflict")
        if self.request("GET", "git/ref/heads/main")["object"]["sha"] != base:
            raise DeploymentError("stale_base")
        if managed:
            pr = managed[0]
        else:
            pr = self.request(
                "POST",
                "pulls",
                {
                    "title": f"TASK-05: {intent.action} delivery-demo",
                    "head": branch,
                    "base": "main",
                    "draft": True,
                    "body": (
                        "Verified local artifact; one digest change. Human review and CI required. "
                        "Do not merge before the coordinator's review-age/publication gates."
                    ),
                },
            )
        if (
            pr["base"]["ref"] != "main"
            or pr["base"]["sha"] != base
            or pr["head"]["sha"] != tip
            or pr["head"]["repo"]["full_name"] != REPOSITORY
            or pr["head"]["ref"] != branch
        ):
            raise DeploymentError("branch_conflict")
        return Proposal(number=pr["number"], branch=branch, base_sha=base, image=intent.image)
