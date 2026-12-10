"""Real local namespace admission, RBAC, UID-precondition and TTL acceptance."""

from __future__ import annotations

import base64
import json
import secrets
import time
from copy import deepcopy
from datetime import UTC, datetime
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request

from pydantic import SecretStr

from scripts.eval_local import task05_snapshot
from scripts.gitops_smoke import snapshot
from scripts.idp import KEY, load_spec, namespace
from scripts.idp_render import DIRECTORY, render
from scripts.local import kubectl, validate
from scripts.manifests import ROOT
from scripts.preview import LocalAPI, delete, ensure, get, reap


def provision() -> LocalAPI:
    for path in sorted((ROOT / "deploy/idp-operator").glob("*.yaml")):
        validate(path.read_text(encoding="utf-8"))
    # Install the admission boundary before giving its identity any permission.
    kubectl("apply", "-f", "deploy/idp-operator/admission.yaml")
    kubectl("apply", "-f", "deploy/idp-operator/rbac.yaml")
    policy = json.loads(
        kubectl("get", "validatingadmissionpolicy", "task07-preview-boundary", "-o", "json")
    )
    if policy.get("status", {}).get("typeChecking", {}).get("expressionWarnings"):
        raise RuntimeError("Admission policy has type warnings")
    origin = urlsplit(
        kubectl("config", "view", "--minify", "-o", "jsonpath={.clusters[0].cluster.server}")
    )
    if origin.scheme != "https" or origin.hostname != "127.0.0.1" or origin.port is None:
        raise ValueError("Expected existing owned KinD API")
    ca = kubectl(
        "config",
        "view",
        "--minify",
        "--raw",
        "-o",
        "jsonpath={.clusters[0].cluster.certificate-authority-data}",
    )
    public = DIRECTORY / "ca.crt"
    public.write_bytes(base64.b64decode(ca, validate=True))
    token = kubectl(
        "-n", "platform-preview-system", "create", "token", "preview-lifecycle", "--duration=10m"
    )
    api = LocalAPI(origin.port, public, SecretStr(token))
    # Admission configuration propagates asynchronously; prove enforcement before real writes.
    probe = namespace(load_spec((ROOT / "platform.yaml").read_bytes()), 700001, datetime.now(UTC))
    probe["metadata"]["name"] = "task07-readiness-probe"
    for _ in range(30):
        try:
            denied(api, "POST", "/api/v1/namespaces?dryRun=All", probe)
            return api
        except RuntimeError:
            time.sleep(0.5)
    raise RuntimeError("Namespace admission boundary did not become ready")


def denied(api: LocalAPI, method: str, path: str, body: dict[str, object]) -> None:
    request = Request(  # noqa: S310 - Fixed loopback origin and explicit dry-run denial probes.
        api.origin + path,
        method=method,
        data=json.dumps(body).encode(),
        headers={
            "Authorization": "Bearer " + api.token.get_secret_value(),
            "Content-Type": "application/json",
        },
    )
    try:
        with api.opener.open(request, timeout=10):
            raise RuntimeError("Expected real authorization/admission denial")
    except HTTPError as error:
        status = error.code
        error.close()
        if status != 403:
            raise RuntimeError(f"Expected 403, received {status}") from None


def wait_absent(api: LocalAPI, pr: int) -> None:
    for _ in range(60):
        if get(api, pr) is None:
            return
        time.sleep(0.5)
    raise RuntimeError("Namespace still terminating; finalizers were not removed")


def main() -> None:
    before, argo = snapshot(), task05_snapshot()
    source = (ROOT / "platform.yaml").read_bytes()
    render(source, 700001)
    api = provision()
    spec = load_spec(source)
    pr = 70000000 + secrets.randbelow(1000000)
    active_pr = pr + 1000000
    if get(api, pr) is not None or get(api, active_pr) is not None:
        raise RuntimeError("Smoke namespace collision")
    created = []
    passed = []
    try:
        test = namespace(spec, pr, datetime.now(UTC))
        foreign = deepcopy(test)
        foreign["metadata"]["name"] = "task07-foreign-denial"
        denied(api, "POST", "/api/v1/namespaces?dryRun=All", foreign)
        foreign = deepcopy(test)
        foreign["metadata"]["labels"][KEY + "owner"] = "foreign"
        denied(api, "POST", "/api/v1/namespaces?dryRun=All", foreign)
        foreign = deepcopy(test)
        foreign["metadata"]["annotations"][KEY + "expires"] = "2099-01-01T00:00:00Z"
        denied(api, "POST", "/api/v1/namespaces?dryRun=All", foreign)
        denied(
            api,
            "DELETE",
            "/api/v1/namespaces/platform-aiops?dryRun=All",
            {"apiVersion": "v1", "kind": "DeleteOptions"},
        )
        denied(api, "POST", "/api/v1/namespaces/platform-aiops/pods?dryRun=All", {})
        denied(api, "GET", "/api/v1/namespaces/platform-aiops/secrets", {})
        denied(api, "PATCH", "/api/v1/namespaces/platform-aiops?dryRun=All", {})
        passed.append("seven real admission/RBAC 403 denials")
        expiring = ensure(api, spec.model_copy(update={"ttlSeconds": 5}), pr, datetime.now(UTC))
        created.append(expiring)
        active = ensure(
            api, spec.model_copy(update={"ttlSeconds": 60}), active_pr, datetime.now(UTC)
        )
        created.append(active)
        (DIRECTORY / "smoke-ownership.json").write_text(
            json.dumps(created, indent=2), encoding="utf-8"
        )
        again = ensure(api, spec, active_pr, datetime.now(UTC))
        if (
            again["metadata"]["uid"] != active["metadata"]["uid"]
            or again["metadata"]["annotations"] != active["metadata"]["annotations"]
        ):
            raise RuntimeError("Idempotency extended lifetime or replaced namespace")
        changed = deepcopy(expiring)
        changed["metadata"]["uid"] = "00000000-0000-0000-0000-000000000000"
        try:
            delete(api, changed)
        except RuntimeError:
            passed.append("real wrong-UID deletion conflict")
        else:
            raise RuntimeError("Wrong UID unexpectedly deleted namespace")
        time.sleep(6)
        result = reap(api, datetime.now(UTC))
        if expiring["metadata"]["name"] not in result or active["metadata"]["name"] in result:
            raise RuntimeError("TTL reaper did not distinguish active/expired namespaces")
        wait_absent(api, pr)
        if get(api, active_pr) is None:
            raise RuntimeError("Active preview disappeared")
        passed.extend(
            [
                "idempotent create without TTL extension",
                "expired namespace actually removed; active preserved",
            ]
        )
    finally:
        for doc in created:
            number = int(doc["metadata"]["labels"][KEY + "pr"])
            current = get(api, number)
            if current is not None:
                if current["metadata"]["uid"] != doc["metadata"]["uid"]:
                    raise RuntimeError("Cleanup UID changed")
                delete(api, current)
                wait_absent(api, number)
        if snapshot() != before or task05_snapshot() != argo:
            raise RuntimeError("Existing demo/GitOps resources changed")
    passed.append("original seven deployments and Argo desired state preserved")
    report = {
        "passed": passed,
        "cloud_provisioned": False,
        "github_actions_executed": False,
        "remaining_smoke_namespaces": 0,
    }
    (DIRECTORY / "acceptance.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report))


if __name__ == "__main__":
    main()
