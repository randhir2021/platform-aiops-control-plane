"""Real local acceptance: signed artifacts, admission, Git reconciliation and canary abort."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import secrets
import shutil
import ssl
import subprocess
import tarfile
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

import yaml

from platform_aiops.canary import NoRedirect, Sample
from platform_aiops.deployment import DeploymentError
from platform_aiops.preflight import Preflight, verify_artifact
from scripts.gitops_local import DIRECTORY, NAMESPACE, TAGS, import_image
from scripts.local import NAME, kubectl, run
from scripts.manifests import ROOT


def snapshot() -> dict[str, Any]:
    deployments = json.loads(kubectl("-n", "platform-aiops", "get", "deployments", "-o", "json"))
    result = {}
    for doc in deployments["items"]:
        if doc.get("status", {}).get("readyReplicas") != doc["spec"]["replicas"]:
            raise RuntimeError("Existing demo workload is not ready")
        result[doc["metadata"]["name"]] = {
            "uid": doc["metadata"]["uid"],
            "generation": doc["metadata"]["generation"],
            "template": doc["spec"]["template"],
        }
    if len(result) != 7:
        raise RuntimeError("Expected the existing seven demo workloads")
    return result


def denials() -> list[str]:
    token = kubectl("-n", NAMESPACE, "create", "token", "deployment-agent", "--duration=10m")
    origin = kubectl("config", "view", "--minify", "-o", "jsonpath={.clusters[0].cluster.server}")
    if urlsplit(origin).hostname != "127.0.0.1" or urlsplit(origin).scheme != "https":
        raise RuntimeError("Expected local TLS API")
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
    opener = build_opener(
        ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context(cafile=str(public)))
    )
    passed = []
    for method, path in [
        ("POST", f"/api/v1/namespaces/{NAMESPACE}/pods?dryRun=All"),
        (
            "PATCH",
            f"/apis/argoproj.io/v1alpha1/namespaces/{NAMESPACE}/rollouts/delivery-demo?dryRun=All",
        ),
        (
            "PUT",
            f"/apis/argoproj.io/v1alpha1/namespaces/{NAMESPACE}/rollouts/delivery-demo?dryRun=All",
        ),
        ("DELETE", f"/api/v1/namespaces/{NAMESPACE}/services/delivery?dryRun=All"),
        ("GET", f"/api/v1/namespaces/{NAMESPACE}/secrets"),
        ("POST", f"/api/v1/namespaces/{NAMESPACE}/pods/absent/exec"),
        ("POST", f"/api/v1/namespaces/{NAMESPACE}/serviceaccounts/deployment-agent/token"),
        ("GET", "/api/v1/namespaces/platform-aiops/pods"),
    ]:
        request = Request(  # noqa: S310 - Fixed loopback TLS API and fixed denial probes.
            origin + path,
            method=method,
            data=b"{}" if method != "GET" else None,
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/merge-patch+json"
                if method == "PATCH"
                else "application/json",
            },
        )
        try:
            with opener.open(request, timeout=5):
                raise RuntimeError("Deployment agent unexpectedly authorized")
        except HTTPError as error:
            status = error.code
            error.close()
            if status != 403:
                raise RuntimeError("Expected actual RBAC 403") from None
        passed.append(method + " " + path)
    return passed


def admission(image: str) -> list[str]:
    rollout = json.loads((ROOT / "deploy/gitops/rollout.json").read_text())
    pod = {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": "task05-admission-probe", "namespace": NAMESPACE},
        "spec": rollout["spec"]["template"]["spec"],
    }
    pod["spec"]["containers"][0]["image"] = image
    kubectl("create", "--dry-run=server", "-f", "-", data=json.dumps(pod))
    executable = shutil.which("kubectl")
    if executable is None:
        raise RuntimeError("kubectl required")
    from scripts.local import KUBECONFIG

    passed = []
    for failure in ("unpinned", "privileged", "init-unpinned", "malformed-digest"):
        candidate = json.loads(json.dumps(pod))
        container = candidate["spec"]["containers"][0]
        if failure == "privileged":
            candidate["metadata"]["namespace"] = "platform-delivery-policy-test"
            container["securityContext"]["privileged"] = True
            container["securityContext"]["allowPrivilegeEscalation"] = True
        elif failure == "init-unpinned":
            initializer = {
                k: v for k, v in container.items() if k not in {"readinessProbe", "livenessProbe"}
            }
            candidate["spec"]["initContainers"] = [
                dict(initializer, name="init", image="python:latest")
            ]
        else:
            container["image"] = "python:latest" if failure == "unpinned" else "python@sha256:abc"
        result = subprocess.run(  # noqa: S603 - Operator-only API dry-run; no object created.
            [
                executable,
                "--kubeconfig",
                str(KUBECONFIG),
                "--context",
                f"kind-{NAME}",
                "create",
                "--dry-run=server",
                "-f",
                "-",
            ],
            input=json.dumps(candidate),
            text=True,
            capture_output=True,
            check=False,
        )
        if result.returncode == 0 or "task05-restricted-images" not in result.stderr:
            raise RuntimeError("Expected Kyverno admission denial: " + failure)
        passed.append(failure)
    return passed


def ephemeral_denial(revision: str) -> str:
    executable = shutil.which("kubectl")
    if executable is None:
        raise RuntimeError("kubectl required")
    from scripts.local import KUBECONFIG

    name = kubectl(
        "-n",
        NAMESPACE,
        "get",
        "pods",
        "-l",
        "app=delivery-demo,rollouts-pod-template-hash=" + revision,
        "-o",
        "jsonpath={.items[0].metadata.name}",
    )
    patch = {
        "spec": {
            "ephemeralContainers": [
                {
                    "name": "task05-ephemeral-probe",
                    "image": "python:latest",
                    "command": ["true"],
                    "securityContext": {
                        "allowPrivilegeEscalation": False,
                        "runAsNonRoot": True,
                        "capabilities": {"drop": ["ALL"]},
                        "seccompProfile": {"type": "RuntimeDefault"},
                    },
                }
            ]
        }
    }
    patch_file = DIRECTORY / "ephemeral-probe.json"
    patch_file.write_text(json.dumps(patch))
    result = subprocess.run(  # noqa: S603 - Server dry-run; does not attach an actual container.
        [
            executable,
            "--kubeconfig",
            str(KUBECONFIG),
            "--context",
            f"kind-{NAME}",
            "-n",
            NAMESPACE,
            "patch",
            "pod",
            name,
            "--subresource=ephemeralcontainers",
            "--type=merge",
            "--dry-run=server",
            "--patch-file=" + str(patch_file),
        ],
        input=json.dumps(patch),
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode == 0 or "task05-restricted-images" not in result.stderr:
        raise RuntimeError("Expected Kyverno ephemeral-container denial")
    return "ephemeral-unpinned"


def recovered_traffic(revision: str) -> int:
    executable = shutil.which("kubectl")
    if executable is None:
        raise RuntimeError("kubectl required")
    from scripts.local import KUBECONFIG

    process = subprocess.Popen(  # noqa: S603 - Operator-owned loopback observation only.
        [
            executable,
            "--kubeconfig",
            str(KUBECONFIG),
            "--context",
            f"kind-{NAME}",
            "-n",
            NAMESPACE,
            "port-forward",
            "--address",
            "127.0.0.1",
            "service/delivery",
            "18085:8080",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        deadline = time.monotonic() + 10
        passed = 0
        while passed < 10:
            if process.poll() is not None:
                raise RuntimeError("Owned observation port-forward failed")
            try:
                with opener.open("http://127.0.0.1:18085/pay", timeout=1) as response:  # noqa: S310
                    sample = Sample.model_validate_json(response.read(8193))
                    if response.status != 200 or sample.revision != revision:
                        raise RuntimeError("Traffic did not return to the stable revision")
                passed += 1
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Stable traffic check timed out") from None
                time.sleep(0.2)
        return passed
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=5)


def artifacts(images: dict[str, str]) -> dict[str, str]:
    """Sign exact OCI archive/manifest bindings, then invoke the real native preflight."""
    executable = str(ROOT / ".tools/bin" / ("cosign.exe" if os.name == "nt" else "cosign"))
    trivy = ROOT / ".tools/bin" / ("trivy.exe" if os.name == "nt" else "trivy")
    prefix = DIRECTORY / "acceptance"
    private = prefix.with_suffix(".key")
    public = prefix.with_suffix(".pub")
    env = os.environ.copy()
    env["COSIGN_PASSWORD"] = secrets.token_urlsafe(32)
    signing = DIRECTORY / "offline-signing.json"
    result = {}
    try:
        subprocess.run(  # noqa: S603 - Fixed local Cosign invocation.
            [executable, "generate-key-pair", "--output-key-prefix", str(prefix)],
            env=env,
            check=True,
        )  # noqa: S603
        subprocess.run([executable, "signing-config", "create", "--out", str(signing)], check=True)  # noqa: S603
        config = Preflight(
            cosign=Path(executable),
            trivy=trivy,
            cache=ROOT / ".cache/trivy",
            public_key=public,
            public_key_sha256=hashlib.sha256(public.read_bytes()).hexdigest(),
        )
        for name, image in images.items():
            archive = DIRECTORY / (name + ".tar")
            node_path = "/tmp/task05-acceptance.tar"  # noqa: S108 - Owned file inside local KinD.
            run(
                [
                    "docker",
                    "exec",
                    NAME + "-control-plane",
                    "ctr",
                    "-n",
                    "k8s.io",
                    "images",
                    "export",
                    "--skip-manifest-json",
                    "--platform",
                    "linux/amd64",
                    node_path,
                    image,
                ]
            )
            docker = shutil.which("docker")
            if docker is None:
                raise RuntimeError("Docker required")
            # Docker Desktop's archive endpoint cannot see this node's private /tmp mount.
            with archive.open("wb") as output:
                subprocess.run(  # noqa: S603 - Stream the owned OCI file without shell conversion.
                    [docker, "exec", NAME + "-control-plane", "cat", node_path],
                    stdout=output,
                    check=True,
                )
            run(["docker", "exec", NAME + "-control-plane", "rm", node_path])
            with archive.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            statement = DIRECTORY / (name + "-artifact.json")
            signature = DIRECTORY / (name + "-signature.json")
            statement.write_text(json.dumps(dict(image=image, archive_sha256=digest)))
            subprocess.run(  # noqa: S603 - Fixed local Cosign invocation.
                [
                    executable,
                    "sign-blob",
                    "--yes",
                    "--key",
                    str(private),
                    "--signing-config",
                    str(signing),
                    "--bundle",
                    str(signature),
                    str(statement),
                ],
                env=env,
                check=True,
            )  # noqa: S603
            result[name] = verify_artifact(config, image, archive, statement, signature)[
                "signature"
            ]
            broken = DIRECTORY / "invalid-signature.json"
            broken.write_text("{}")
            try:
                verify_artifact(config, image, archive, statement, broken)
            except DeploymentError as error:
                if str(error) != "signature_failed":
                    raise
            else:
                raise RuntimeError("Invalid signature accepted")
        return result
    finally:
        private.unlink(missing_ok=True)
        env.pop("COSIGN_PASSWORD", None)


def git_source(repo: Path, image: str, app_image: str) -> str:
    source = repo / "deploy/gitops"
    source.mkdir(parents=True, exist_ok=True)
    if not (repo / ".git").exists():
        run(["git", "-C", str(repo), "init", "-b", "main"])
        run(["git", "-C", str(repo), "config", "user.name", "Synthetic TASK05 operator"])
        run(["git", "-C", str(repo), "config", "user.email", "synthetic@example.test"])
    for path in (ROOT / "deploy/gitops").glob("*.json"):
        doc = json.loads(path.read_text())
        if doc["kind"] == "Rollout":
            doc["spec"]["template"]["spec"]["containers"][0]["image"] = image
        (source / path.name).write_text(json.dumps(doc, indent=2) + "\n")
    run(["git", "-C", str(repo), "add", "deploy/gitops"])
    run(
        [
            "git",
            "-C",
            str(repo),
            "commit",
            "--allow-empty",
            "-m",
            "Approve synthetic local release fixture",
        ]
    )
    run(["git", "-C", str(repo), "update-server-info"])
    revision = run(["git", "-C", str(repo), "rev-parse", "HEAD"])
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name in ("HEAD", "objects", "refs", "info"):
            archive.add(repo / ".git" / name, arcname="release.git/" + name)
        bare_config = b"[core]\nrepositoryformatversion = 0\nbare = true\n"
        info = tarfile.TarInfo("release.git/config")
        info.size = len(bare_config)
        archive.addfile(info, io.BytesIO(bare_config))
    configmap = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "task05-git-fixture", "namespace": "argocd"},
        "binaryData": {"repo.tar": base64.b64encode(buffer.getvalue()).decode()},
    }
    rollout = json.loads((ROOT / "deploy/gitops/rollout.json").read_text())
    pod = rollout["spec"]["template"]["spec"]
    container = pod["containers"][0]
    container.update(
        name="git-fixture",
        image=json.loads((ROOT / "gitops-runtime.lock.json").read_text())["argocd"],
        command=["git", "daemon"],
        args=[
            "--reuseaddr",
            "--base-path=/repo",
            "--export-all",
            "--listen=0.0.0.0",
            "--port=9418",
        ],
        ports=[{"containerPort": 9418}],
        env=[],
        volumeMounts=[
            {"name": "bundle", "mountPath": "/bundle", "readOnly": True},
            {"name": "repo", "mountPath": "/repo", "readOnly": True},
        ],
    )
    for probe in ("readinessProbe", "livenessProbe"):
        container[probe] = {"tcpSocket": {"port": 9418}, "periodSeconds": 2}
    pod["initContainers"] = [
        {
            "name": "unpack-fixture",
            "image": app_image,
            "command": ["python", "-c"],
            "args": [
                "import tarfile; tarfile.open('/bundle/repo.tar').extractall('/repo',filter='data')"
            ],
            "securityContext": container["securityContext"],
            "resources": container["resources"],
            "volumeMounts": [
                {"name": "bundle", "mountPath": "/bundle", "readOnly": True},
                {"name": "repo", "mountPath": "/repo"},
            ],
        }
    ]
    pod["securityContext"]["fsGroup"] = 65532
    pod["volumes"] = [
        {"name": "bundle", "configMap": {"name": "task05-git-fixture"}},
        {"name": "repo", "emptyDir": {"sizeLimit": "16Mi"}},
    ]
    deployment = {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": "task05-git-fixture", "namespace": "argocd"},
        "spec": {
            "replicas": 1,
            "selector": {"matchLabels": {"app": "task05-git-fixture"}},
            "template": {
                "metadata": {
                    "labels": {"app": "task05-git-fixture"},
                    "annotations": {"task05-revision": revision},
                },
                "spec": pod,
            },
        },
    }
    service = {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": deployment["metadata"],
        "spec": {
            "selector": {"app": "task05-git-fixture"},
            "ports": [{"port": 9418, "targetPort": 9418}],
        },
    }
    kubectl("apply", "-f", "-", data=yaml.safe_dump_all([configmap, deployment, service]))
    kubectl("-n", "argocd", "rollout", "status", "deployment/task05-git-fixture", "--timeout=90s")
    documents = list(yaml.safe_load_all((ROOT / "deploy/gitops-operator/argocd.yaml").read_text()))
    url = "git://task05-git-fixture.argocd.svc.cluster.local:9418/release.git"
    documents[0]["spec"]["sourceRepos"] = [url]
    documents[1]["spec"]["source"]["repoURL"] = url
    documents[1]["metadata"]["annotations"] = {"argocd.argoproj.io/refresh": "hard"}
    kubectl("apply", "-f", "-", data=yaml.safe_dump_all(documents))
    # The controller removes this hint; apply preserves deletion when desired text is unchanged.
    kubectl(
        "-n",
        "argocd",
        "annotate",
        "application/task05",
        "argocd.argoproj.io/refresh=hard",
        "--overwrite",
    )
    return revision


def wait_rollout(image: str, *, degraded: bool = False) -> dict[str, Any]:
    deadline = time.monotonic() + 600
    weights = set()
    while time.monotonic() < deadline:
        listing = json.loads(kubectl("-n", NAMESPACE, "get", "rollouts", "-o", "json"))
        if listing["items"]:
            doc = listing["items"][0]
            status = doc.get("status", {})
            weight = status.get("canary", {}).get("weights", {}).get("canary", {}).get("weight")
            if weight is not None:
                weights.add(weight)
            steps = doc["spec"]["strategy"]["canary"]["steps"]
            index = status.get("currentStepIndex", 0)
            for step in reversed(steps[: index + 1]):
                if "setWeight" in step:
                    weights.add(step["setWeight"])
                    break
            if doc["spec"]["template"]["spec"]["containers"][0]["image"] == image:
                phase = status.get("phase")
                if phase == ("Degraded" if degraded else "Healthy") and status.get(
                    "observedGeneration"
                ) == str(doc["metadata"]["generation"]):
                    return {"weights": sorted(weights), "status": status}
        time.sleep(1)
    raise RuntimeError("Real Argo CD/Rollouts acceptance timed out; inspect local controller state")


def main() -> None:
    before = snapshot()
    images = json.loads((ROOT / "gitops-runtime.lock.json").read_text())
    fixture_images = {"baseline": images["application"]}
    for target in ("healthy", "degraded"):
        tag = "docker.io/library/platform-aiops-demo:task05-" + target
        run(
            [
                "docker",
                "build",
                "--provenance=false",
                "--platform",
                "linux/amd64",
                "-f",
                "containers/canary-fixture.Dockerfile",
                "--build-arg",
                "APPLICATION_IMAGE=" + TAGS["application"],
                "--target",
                target,
                "-t",
                tag,
                ".",
            ]
        )
        fixture_images[target] = import_image(tag)
    verification = artifacts(fixture_images)
    denied = denials()
    policy = admission(images["application"])
    repo = DIRECTORY / "git-source"
    revisions = [git_source(repo, fixture_images["baseline"], images["application"])]
    baseline = wait_rollout(fixture_images["baseline"])
    policy.append(ephemeral_denial(baseline["status"]["stableRS"]))
    revisions.append(git_source(repo, fixture_images["healthy"], images["application"]))
    healthy = wait_rollout(fixture_images["healthy"])
    if not {5, 25, 100}.issubset(healthy["weights"]):
        raise RuntimeError("Did not observe all canary weights")
    stable = healthy["status"]["stableRS"]
    revisions.append(git_source(repo, fixture_images["degraded"], images["application"]))
    degraded = wait_rollout(fixture_images["degraded"], degraded=True)
    if not degraded["status"].get("abort") or degraded["status"]["stableRS"] != stable:
        raise RuntimeError("Controller did not abort to the preceding stable revision")
    deadline = time.monotonic() + 60
    while True:
        sets = json.loads(
            kubectl("-n", NAMESPACE, "get", "replicasets", "-l", "app=delivery-demo", "-o", "json")
        )["items"]
        counts = {
            s["metadata"]["labels"]["rollouts-pod-template-hash"]: s["spec"]["replicas"]
            for s in sets
        }
        if counts.get(stable) == 20 and counts.get(degraded["status"]["currentPodHash"]) == 0:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError("Aborted canary did not restore stable capacity")
        time.sleep(1)
    recovered = recovered_traffic(stable)
    revisions.append(git_source(repo, fixture_images["healthy"], images["application"]))
    rollback = wait_rollout(fixture_images["healthy"])
    if snapshot() != before:
        raise RuntimeError("Existing demo workload state changed")
    report = {
        "native_preflight": verification,
        "rbac_403": denied,
        "admission_denials": policy,
        "local_git_revisions": revisions,
        "baseline": baseline,
        "healthy": healthy,
        "degraded": degraded,
        "replicas_after_abort": counts,
        "stable_http_200_after_abort": recovered,
        "rollback": rollback,
        "preserved_workloads": sorted(before),
        "github": "nonpublishing deterministic transport fixtures in pytest; no real PR",
        "publication": "held",
    }
    (DIRECTORY / "acceptance.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {"acceptance": "passed", "github": "not_published", "existing_workloads": "preserved"}
        )
    )


if __name__ == "__main__":
    main()
