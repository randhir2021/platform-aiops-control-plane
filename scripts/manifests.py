"""Render the real resource shapes offline or with the imported application digest."""

from __future__ import annotations

import argparse
import base64
import json
import re
import secrets
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "deploy" / "local"
NAMESPACE = "platform-aiops"
TEMP_MOUNT = "/tmp"  # noqa: S108 - Private per-pod emptyDir; never a shared host directory.


def grafana_secret() -> dict[str, Any]:
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": "grafana-admin", "namespace": NAMESPACE},
        "type": "Opaque",
        "data": {"password": base64.b64encode(secrets.token_urlsafe(32).encode()).decode()},
    }


def image_lock() -> dict[str, str]:
    images: dict[str, str] = json.loads((ROOT / "images.lock.json").read_text())
    for image in images.values():
        require_digest(image)
    return images


def require_digest(image: str) -> None:
    if not re.fullmatch(r"[\w./:-]+@sha256:[a-f0-9]{64}", image):
        raise ValueError("A complete SHA-256 image digest is required")


def metadata(name: str) -> dict[str, Any]:
    return {"name": name, "namespace": NAMESPACE, "labels": {"app": name}}


def workload(
    name: str, image: str, ports: dict[str, int], readiness: str, memory: str
) -> dict[str, Any]:
    require_digest(image)
    port = next(iter(ports.values()))
    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": metadata(name),
        "spec": {
            "replicas": 1,
            "selector": {"matchLabels": {"app": name}},
            "template": {
                "metadata": {"labels": {"app": name}},
                "spec": {
                    "automountServiceAccountToken": False,
                    "securityContext": {
                        "runAsNonRoot": True,
                        "runAsUser": 65532,
                        "runAsGroup": 65532,
                        "fsGroup": 65532,
                        "seccompProfile": {"type": "RuntimeDefault"},
                    },
                    "containers": [
                        {
                            "name": name,
                            "image": image,
                            "imagePullPolicy": "IfNotPresent",
                            "securityContext": {
                                "allowPrivilegeEscalation": False,
                                "readOnlyRootFilesystem": True,
                                "capabilities": {"drop": ["ALL"]},
                            },
                            "ports": [
                                {"name": key, "containerPort": value}
                                for key, value in ports.items()
                            ],
                            "resources": {
                                "requests": {"cpu": "50m", "memory": "64Mi"},
                                "limits": {"cpu": "500m", "memory": memory},
                            },
                            "readinessProbe": {
                                "httpGet": {"path": readiness, "port": port},
                                "periodSeconds": 2,
                            },
                            "livenessProbe": {
                                "httpGet": {"path": readiness, "port": port},
                                "periodSeconds": 10,
                                "failureThreshold": 6,
                            },
                            "startupProbe": {
                                "httpGet": {"path": readiness, "port": port},
                                "periodSeconds": 2,
                                "failureThreshold": 60,
                            },
                            "volumeMounts": [{"name": "tmp", "mountPath": TEMP_MOUNT}],
                        }
                    ],
                    "volumes": [{"name": "tmp", "emptyDir": {"sizeLimit": "64Mi"}}],
                },
            },
        },
    }


def resources(app_image: str) -> list[dict[str, Any]]:
    """The schema fixture substitutes only an image; every resource field is shared."""
    images = image_lock()
    result = [yaml.safe_load((ROOT / "deploy" / "namespace.yaml").read_text())]
    specs = {
        "gateway": (app_image, {"http": 8080}, "/healthz", "128Mi"),
        "order": (app_image, {"http": 8080}, "/healthz", "128Mi"),
        "payment": (app_image, {"http": 8080}, "/healthz", "128Mi"),
        "collector": (images["collector"], {"health": 13133, "otlp": 4318}, "/", "256Mi"),
        "tempo": (images["tempo"], {"http": 3200, "otlp": 4318}, "/ready", "512Mi"),
        "loki": (images["loki"], {"http": 3100}, "/ready", "512Mi"),
        "grafana": (images["grafana"], {"http": 3000}, "/api/health", "256Mi"),
    }
    for name, (image, ports, readiness, memory) in specs.items():
        deployment = workload(name, image, ports, readiness, memory)
        pod = deployment["spec"]["template"]["spec"]
        container = pod["containers"][0]
        if name in {"gateway", "order", "payment"}:
            environment = {
                "SERVICE_NAME": name,
                "DEMO_FAULTS_ENABLED": "true",
                "OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector:4318",
                "OTEL_BSP_SCHEDULE_DELAY": "500",
                "OTEL_BLRP_SCHEDULE_DELAY": "500",
            }
            if name != "payment":
                target = "order" if name == "gateway" else "payment"
                environment["DOWNSTREAM_URL"] = f"http://{target}:8080"
            container["env"] = [{"name": key, "value": value} for key, value in environment.items()]
        else:
            config_name = "datasources" if name == "grafana" else name
            destination = "/etc/config/config.yaml"
            if name == "grafana":
                destination = "/etc/grafana/provisioning/datasources/local.yaml"
            result.append(
                {
                    "apiVersion": "v1",
                    "kind": "ConfigMap",
                    "metadata": metadata(name),
                    "data": {"config.yaml": (LOCAL / f"{config_name}.conf").read_text()},
                }
            )
            pod["volumes"].extend(
                [
                    {"name": "config", "configMap": {"name": name}},
                    {"name": "data", "emptyDir": {"sizeLimit": "1Gi"}},
                ]
            )
            container["volumeMounts"].extend(
                [
                    {
                        "name": "config",
                        "mountPath": destination,
                        "subPath": "config.yaml",
                        "readOnly": True,
                    },
                    {
                        "name": "data",
                        "mountPath": "/var/lib/grafana" if name == "grafana" else "/data",
                    },
                ]
            )
            if name == "grafana":
                container["env"] = [
                    {"name": "GF_SECURITY_ADMIN_USER", "value": "demo-admin"},
                    {
                        "name": "GF_SECURITY_ADMIN_PASSWORD",
                        "valueFrom": {"secretKeyRef": {"name": "grafana-admin", "key": "password"}},
                    },
                    {"name": "GF_USERS_ALLOW_SIGN_UP", "value": "false"},
                    {"name": "GF_ANALYTICS_REPORTING_ENABLED", "value": "false"},
                    {"name": "GF_ANALYTICS_CHECK_FOR_UPDATES", "value": "false"},
                    {"name": "GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES", "value": "false"},
                ]
            else:
                flag = "--config=" if name == "collector" else "-config.file="
                container["args"] = [flag + destination]
        result.extend(
            [
                deployment,
                {
                    "apiVersion": "v1",
                    "kind": "Service",
                    "metadata": metadata(name),
                    "spec": {
                        "type": "ClusterIP",
                        "selector": {"app": name},
                        "ports": [
                            {"name": key, "port": value, "targetPort": key}
                            for key, value in ports.items()
                        ],
                    },
                },
            ]
        )
    return result


def write_manifests(destination: Path, app_image: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    # This file is for offline schema/scanner checks only, never applied to a cluster.
    destination.write_text(
        yaml.safe_dump_all([*resources(app_image), grafana_secret()], sort_keys=False)
    )
    destination.chmod(0o600)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image")
    parser.add_argument("--schema-fixture", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / ".cache" / "local-stack.yaml")
    args = parser.parse_args()
    if bool(args.image) == args.schema_fixture:
        parser.error("Supply exactly one of --image or --schema-fixture")
    write_manifests(args.output, image_lock()["python"] if args.schema_fixture else args.image)
