"""Operator-only checksum-locked IDP tooling and offline schema preparation."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import urllib.request
from copy import deepcopy
from typing import Any

import yaml

from scripts.bootstrap import BIN, binary_contents
from scripts.manifests import ROOT

CACHE = ROOT / ".cache/task07/upstream"


def download(url: str, digest: str) -> bytes:
    if not url.startswith(
        (
            "https://cli.crossplane.io/stable/v2.5.0/",
            "https://github.com/",
            "https://raw.githubusercontent.com/",
        )
    ):
        raise ValueError("Unexpected upstream origin")
    with urllib.request.urlopen(url, timeout=120) as response:  # noqa: S310
        data: bytes = response.read(134217729)
    if len(data) > 134217728 or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Upstream checksum mismatch")
    return data


def prepare() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    BIN.mkdir(parents=True, exist_ok=True)
    system = platform.system().lower()
    tools = json.loads((ROOT / "scripts/idp-tools.lock.json").read_text(encoding="utf-8"))[system]
    for name, (url, digest) in tools.items():
        cache = CACHE / digest
        if not cache.exists():
            cache.write_bytes(download(url, digest))
        data = cache.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Cached tool checksum mismatch")
        executable = name + (".exe" if system == "windows" else "")
        target = BIN / executable
        target.write_bytes(binary_contents(data, url, executable))
        target.chmod(0o755)
    locks = json.loads((ROOT / "scripts/idp.lock.json").read_text(encoding="utf-8"))
    for name, entry in locks.items():
        cache = CACHE / (name + ".yaml")
        if not cache.exists():
            cache.write_bytes(download(entry["url"], entry["sha256"]))
        if hashlib.sha256(cache.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError("Cached CRD checksum mismatch")


def schemas() -> None:
    metadata = json.loads((ROOT / "schemas/deployment-apps-v1.json").read_text(encoding="utf-8"))[
        "properties"
    ]["metadata"]

    def strict(node: Any) -> None:
        if isinstance(node, dict):
            if "properties" in node and "additionalProperties" not in node:
                node["additionalProperties"] = False
            for v in node.values():
                strict(v)
        elif isinstance(node, list):
            for v in node:
                strict(v)

    locks = json.loads((ROOT / "scripts/idp.lock.json").read_text(encoding="utf-8"))
    for name, entry in locks.items():
        path = CACHE / (name + ".yaml")
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError("Cached CRD checksum mismatch")
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        spec = doc["spec"]
        for v in spec["versions"]:
            if v["name"] != (
                "v2" if name == "xrd" else "v1beta1" if name in {"rds", "cache"} else "v1"
            ):
                continue
            schema = deepcopy(v["schema"]["openAPIV3Schema"])
            schema["properties"]["metadata"] = deepcopy(metadata)
            schema["properties"]["apiVersion"] = {
                "type": "string",
                "enum": [spec["group"] + "/" + v["name"]],
            }
            schema["properties"]["kind"] = {"type": "string", "enum": [spec["names"]["kind"]]}
            strict(schema)
            name = f"{spec['names']['kind'].lower()}-{spec['group'].split('.')[0]}-{v['name']}.json"
            (ROOT / "schemas" / name).write_text(
                json.dumps(schema, indent=2) + "\n", encoding="utf-8"
            )

    xrd = yaml.safe_load((ROOT / "deploy/idp/xrd.yaml").read_text(encoding="utf-8"))
    schema = deepcopy(xrd["spec"]["versions"][0]["schema"]["openAPIV3Schema"])
    schema["properties"].update(
        {
            "apiVersion": {"enum": ["platform.aiops.dev/v1alpha1"]},
            "kind": {"enum": ["ServiceStack"]},
            "metadata": deepcopy(metadata),
        }
    )
    string = {"type": "string"}
    reference = {"type": "object", "required": ["name"], "properties": {"name": string}}
    schema["properties"]["spec"]["properties"]["crossplane"] = {
        "type": "object",
        "properties": {
            "compositionRef": reference,
            "resourceRefs": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["apiVersion", "kind", "name"],
                    "properties": {k: string for k in ["apiVersion", "kind", "name"]},
                },
            },
        },
    }
    schema["properties"]["status"] = {
        "type": "object",
        "properties": {
            "conditions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        k: string
                        for k in ["lastTransitionTime", "reason", "status", "type", "message"]
                    },
                },
            }
        },
    }
    strict(schema)
    (ROOT / "schemas/servicestack-platform-v1alpha1.json").write_text(
        json.dumps(schema, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schemas", action="store_true")
    args = parser.parse_args()
    prepare()
    if args.schemas:
        schemas()
    print("Checksum-verified IDP tools and inputs ready")
