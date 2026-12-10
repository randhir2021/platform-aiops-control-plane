"""Trusted operator lifecycle, separate from the agent. Preserve the existing demo namespace."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from typing import Any

import yaml

from scripts.gitops_prepare import upstream
from scripts.local import NAME, STATE, kubectl, run
from scripts.manifests import ROOT, require_digest

DIRECTORY = STATE / "task05"
NAMESPACE = "platform-delivery"
TAGS = {
    "application": "docker.io/library/platform-aiops-demo:task05",
    "argocd": "docker.io/library/platform-aiops-argocd:task05",
    "redis": "docker.io/library/platform-aiops-redis:task05",
    "kyverno": "docker.io/library/platform-aiops-kyverno:task05",
    "kyvernopre": "docker.io/library/platform-aiops-kyvernopre:task05",
}


def import_image(tag: str) -> str:
    run(["kind", "load", "docker-image", tag, "--name", NAME])
    listing = run(
        ["docker", "exec", NAME + "-control-plane", "ctr", "-n", "k8s.io", "images", "ls"]
    )
    row = next(line.split() for line in listing.splitlines() if line.split()[0] == tag)
    image = tag.rsplit(":", 1)[0] + "@" + row[2]
    require_digest(image)
    run(
        [
            "docker",
            "exec",
            NAME + "-control-plane",
            "ctr",
            "-n",
            "k8s.io",
            "images",
            "tag",
            "--force",
            tag,
            image,
        ]
    )
    run(["docker", "exec", NAME + "-control-plane", "crictl", "inspecti", image])
    return image


def build() -> None:
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    trivy = shutil.which("trivy")
    if trivy is None:
        raise RuntimeError("Pinned Trivy unavailable")
    env = os.environ.copy()
    env.update(TRIVY_CACHE_DIR=str(ROOT / ".cache/trivy"), TRIVY_DISABLE_TELEMETRY="true")
    specifications = [
        ("containers/argocd.Dockerfile", "argocd", ""),
        ("containers/redis.Dockerfile", "redis", ""),
        ("containers/kyverno.Dockerfile", "kyverno", "admission"),
        ("containers/kyverno.Dockerfile", "kyvernopre", "init"),
        ("Dockerfile", "application", ""),
    ]
    images: dict[str, str] = {}
    for file, key, target in specifications:
        command = [
            "docker",
            "build",
            "--provenance=false",
            "--platform",
            "linux/amd64",
            "-f",
            file,
            "-t",
            TAGS[key],
        ]
        run([*command, *(["--target", target] if target else []), "."])
        # No source/OS inventory removal, finding waiver, ignore-unfixed or scanner bypass.
        with (DIRECTORY / (key + "-scan.json")).open("w") as output:
            subprocess.run(  # noqa: S603 - Fixed operator-only tools/arguments.
                [
                    trivy,
                    "image",
                    "--image-src",
                    "docker",
                    "--scanners",
                    "vuln",
                    "--severity",
                    "HIGH,CRITICAL",
                    "--exit-code",
                    "1",
                    "--offline-scan",
                    "--skip-db-update",
                    "--skip-java-db-update",
                    "--skip-version-check",
                    "--skip-check-update",
                    "--format",
                    "json",
                    TAGS[key],
                ],
                stdout=output,
                env=env,
                check=True,
            )
        images[key] = import_image(TAGS[key])
    locked = json.loads((ROOT / "gitops-images.lock.json").read_text())
    images["rollouts"] = locked["quay.io/argoproj/argo-rollouts:latest"]
    # The unchanged official Rollouts image also passes the native gate before installation.
    with (DIRECTORY / "rollouts-scan.json").open("w") as output:
        subprocess.run(  # noqa: S603
            [
                trivy,
                "image",
                "--image-src",
                "docker",
                "--scanners",
                "vuln",
                "--severity",
                "HIGH,CRITICAL",
                "--exit-code",
                "1",
                "--offline-scan",
                "--skip-db-update",
                "--skip-java-db-update",
                "--skip-version-check",
                "--skip-check-update",
                "--format",
                "json",
                images["rollouts"],
            ],
            stdout=output,
            env=env,
            check=True,
        )
    (ROOT / "gitops-runtime.lock.json").write_text(json.dumps(images, indent=2) + "\n")
    for name in ("rollout", "analysis"):
        path = ROOT / "deploy/gitops" / (name + ".json")
        doc = json.loads(path.read_text())
        if name == "rollout":
            pod = doc["spec"]["template"]["spec"]
        else:
            pod = doc["spec"]["metrics"][0]["provider"]["job"]["spec"]["template"]["spec"]
        pod["containers"][0]["image"] = images["application"]
        path.write_text(json.dumps(doc, indent=2) + "\n")


def manifests() -> list[dict[str, Any]]:
    images = json.loads((ROOT / "gitops-runtime.lock.json").read_text())
    result: list[dict[str, Any]] = []
    for product in ("rollouts", "argocd", "kyverno"):
        namespace = NAMESPACE if product == "rollouts" else product
        for doc in upstream(product):
            kind, name = doc["kind"], doc["metadata"]["name"]
            labels = doc["metadata"].get("labels", {})
            doc["metadata"]["labels"] = {
                k: v
                for k, v in labels.items()
                if not k.startswith("rbac.authorization.k8s.io/aggregate-to-")
            }
            if product == "argocd" and (
                "applicationset" in name or kind in {"ClusterRole", "ClusterRoleBinding"}
            ):
                continue
            if product == "kyverno" and any(
                part in name
                for part in ("background-controller", "cleanup-controller", "reports-controller")
            ):
                continue
            if product == "rollouts":
                if "aggregate-to-" in name:
                    continue
                if kind in {"ClusterRole", "ClusterRoleBinding"}:
                    kind = doc["kind"] = kind.removeprefix("Cluster")
                    if kind == "RoleBinding":
                        doc["roleRef"]["kind"] = "Role"
                        for subject in doc["subjects"]:
                            subject["namespace"] = NAMESPACE
                    else:
                        # No cloud/service-mesh or cross-namespace authority; ingress reads only.
                        allowed = {
                            "rollouts",
                            "rollouts/status",
                            "rollouts/finalizers",
                            "analysisruns",
                            "analysisruns/finalizers",
                            "experiments",
                            "experiments/finalizers",
                            "analysistemplates",
                            "replicasets",
                            "services",
                            "leases",
                            "configmaps",
                            "pods",
                            "events",
                            "jobs",
                            "ingresses",
                        }
                        for rule in doc["rules"]:
                            rule["resources"] = [r for r in rule["resources"] if r in allowed]
                        doc["rules"] = [r for r in doc["rules"] if r["resources"]]
                        for rule in doc["rules"]:
                            if rule["resources"] == ["ingresses"]:
                                rule["verbs"] = ["get", "list", "watch"]
                        # Rollouts initializes a field-selected notification-secret informer.
                        doc["rules"].append(
                            {
                                "apiGroups": [""],
                                "resources": ["secrets"],
                                "resourceNames": ["argo-rollouts-notification-secret"],
                                "verbs": ["get", "list", "watch"],
                            }
                        )
            if kind not in {
                "CustomResourceDefinition",
                "ClusterRole",
                "ClusterRoleBinding",
                "Namespace",
                "ValidatingWebhookConfiguration",
                "MutatingWebhookConfiguration",
            }:
                doc["metadata"]["namespace"] = namespace
            if kind in {"Deployment", "StatefulSet"}:
                pod = doc["spec"]["template"]["spec"]
                for container in [*pod.get("containers", []), *pod.get("initContainers", [])]:
                    source = container["image"]
                    key = "kyvernopre" if "kyvernopre" in source else product
                    if "redis" in source:
                        key = "redis"
                    container["image"] = images[key]
                    container["imagePullPolicy"] = "IfNotPresent"
                    container["resources"] = {
                        "requests": {"cpu": "25m", "memory": "64Mi"},
                        "limits": {"cpu": "1", "memory": "512Mi"},
                    }
                    if product == "rollouts":
                        container["args"] = [
                            "--namespaced",
                            "--namespace=" + NAMESPACE,
                            "--loglevel=warn",
                        ]
                    if product == "kyverno" and container["name"] == "kyverno":
                        container["args"] = [
                            a
                            for a in container["args"]
                            if not a.startswith(
                                (
                                    "--admissionReports=",
                                    "--enableReporting=",
                                    "--generateValidatingAdmissionPolicy=",
                                    "--registryCredentialHelpers=",
                                )
                            )
                        ]
                        container["args"] += [
                            "--admissionReports=false",
                            "--enableReporting=",
                            "--generateValidatingAdmissionPolicy=false",
                            "--registryCredentialHelpers=",
                        ]
            if product == "argocd" and name == "argocd-cm":
                doc["data"] = {
                    "resource.respectRBAC": "normal",
                    "timeout.reconciliation": "10s",
                    "timeout.reconciliation.jitter": "0s",
                }
            result.append(doc)
    return result


def install() -> None:
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    # Refuse to take ownership of a pre-existing operator installation.
    if not (DIRECTORY / "owned").exists():
        existing = json.loads(kubectl("get", "namespaces", "-o", "json"))
        if {d["metadata"]["name"] for d in existing["items"]} & {"argocd", "kyverno", NAMESPACE}:
            raise RuntimeError(
                "Existing TASK-05 namespace without ownership marker; inspect manually"
            )
        (DIRECTORY / "owned").write_text("task05-local\n")
    kubectl("apply", "-f", "deploy/gitops-operator/namespace.yaml")
    for namespace in ("argocd", "kyverno"):
        kubectl(
            "apply",
            "-f",
            "-",
            data=json.dumps(
                {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": namespace}}
            ),
        )
    docs = manifests()
    for kind in ("crd", "controllers"):
        selected = [d for d in docs if (d["kind"] == "CustomResourceDefinition") == (kind == "crd")]
        kubectl(
            "apply",
            "--server-side",
            "--field-manager=task05-operator",
            "-f",
            "-",
            data=yaml.safe_dump_all(selected),
        )
        if kind == "crd":
            kubectl(
                "wait",
                "--for=condition=Established",
                "--timeout=120s",
                *["crd/" + d["metadata"]["name"] for d in selected],
            )
    # Argo CD may read caches but writes only reviewed supported kinds in this namespace.
    verbs = ["get", "list", "watch"]
    rules = [
        {
            "apiGroups": [""],
            "resources": ["pods", "events", "endpoints", "configmaps"],
            "verbs": verbs,
        },
        {"apiGroups": ["apps"], "resources": ["replicasets"], "verbs": verbs},
        {"apiGroups": ["batch"], "resources": ["jobs"], "verbs": verbs},
        {"apiGroups": ["argoproj.io"], "resources": ["analysisruns"], "verbs": verbs},
        {
            "apiGroups": ["argoproj.io"],
            "resources": ["rollouts", "analysistemplates"],
            "verbs": verbs + ["create", "patch", "update"],
        },
        {
            "apiGroups": [""],
            "resources": ["services"],
            "verbs": verbs + ["create", "patch", "update"],
        },
    ]
    role = {
        "apiVersion": "rbac.authorization.k8s.io/v1",
        "kind": "Role",
        "metadata": {"name": "task05-argocd", "namespace": NAMESPACE},
        "rules": rules,
    }
    binding = {
        "apiVersion": role["apiVersion"],
        "kind": "RoleBinding",
        "metadata": role["metadata"],
        "roleRef": {
            "apiGroup": "rbac.authorization.k8s.io",
            "kind": "Role",
            "name": "task05-argocd",
        },
        "subjects": [
            {
                "kind": "ServiceAccount",
                "name": "argocd-application-controller",
                "namespace": "argocd",
            }
        ],
    }
    cluster = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {
            "name": "task05-local-cluster",
            "namespace": "argocd",
            "labels": {"argocd.argoproj.io/secret-type": "cluster"},
        },
        "stringData": {
            "name": "in-cluster",
            "server": "https://kubernetes.default.svc",
            "namespaces": NAMESPACE,
            "clusterResources": "false",
            "config": "{}",
        },
    }
    kubectl("apply", "-f", "-", data=yaml.safe_dump_all([role, binding, cluster]))
    for namespace, resource in (
        (NAMESPACE, "deployment/argo-rollouts"),
        ("argocd", "deployment/argocd-repo-server"),
        ("argocd", "deployment/argocd-redis"),
        ("argocd", "statefulset/argocd-application-controller"),
        ("kyverno", "deployment/kyverno-admission-controller"),
    ):
        kubectl("-n", namespace, "rollout", "status", resource, "--timeout=180s")
    kubectl("apply", "-f", "deploy/gitops-operator/admission.yaml")
    kubectl(
        "wait",
        "--for=jsonpath={.status.conditionStatus.ready}=true",
        "validatingpolicies.policies.kyverno.io/task05-restricted-images",
        "--timeout=90s",
    )
    print("Local controllers and admission policy ready")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    if parser.parse_args().build:
        build()
    else:
        install()
