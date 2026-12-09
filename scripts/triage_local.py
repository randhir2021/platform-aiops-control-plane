"""Operator-only local RBAC setup. Never imported by the MCP server or RCA library."""

from __future__ import annotations

import base64
import json
import os
from urllib.parse import urlsplit

from pydantic import SecretStr

from platform_aiops.triage import Cluster
from scripts.local import STATE, kubectl
from scripts.manifests import ROOT


def provision() -> Cluster:
    # Explicit project kubeconfig/context in kubectl; never the user's current context.
    kubectl("apply", "-f", str(ROOT / "deploy" / "triage" / "rbac.yaml"))
    server = kubectl("config", "view", "--minify", "-o", "jsonpath={.clusters[0].cluster.server}")
    url = urlsplit(server)
    if url.scheme != "https" or url.hostname != "127.0.0.1" or not url.port:
        raise RuntimeError("Expected the owned loopback KinD API")
    certificate = kubectl(
        "config",
        "view",
        "--minify",
        "--raw",
        "-o",
        "jsonpath={.clusters[0].cluster.certificate-authority-data}",
    )
    directory = STATE / "task04"
    directory.mkdir(parents=True, exist_ok=True)
    ca_file = directory / "ca.crt"
    ca_file.write_bytes(base64.b64decode(certificate, validate=True))
    token = kubectl("-n", "platform-aiops", "create", "token", "triage", "--duration=10m")
    return Cluster(
        port=url.port,
        ca_file=ca_file,
        token=SecretStr(token),
        opa=ROOT / ".tools" / "bin" / "opa.exe"
        if os.name == "nt"
        else ROOT / ".tools" / "bin" / "opa",
        policy=ROOT / "policies" / "rbac.rego",
    )


def main() -> None:
    provision()
    print(json.dumps({"rbac": "configured", "credential": "not_persisted"}))


if __name__ == "__main__":
    main()
