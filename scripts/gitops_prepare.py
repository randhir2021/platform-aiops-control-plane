"""Trusted operator preparation: fetch only checksum-locked upstream installation inputs."""

from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from typing import Any

import yaml

from scripts.manifests import ROOT

CACHE = ROOT / ".cache/task05/upstream"


def upstream(name: str) -> list[dict[str, Any]]:
    lock = json.loads((ROOT / "scripts/gitops.lock.json").read_text())[name]
    path = CACHE / (name + ".yaml")
    if hashlib.sha256(path.read_bytes()).hexdigest() != lock["sha256"]:
        raise RuntimeError("Upstream checksum mismatch")
    return [doc for doc in yaml.load_all(path.read_text(), Loader=yaml.CSafeLoader) if doc]


def prepare() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    locks = json.loads((ROOT / "scripts/gitops.lock.json").read_text())
    for name, entry in locks.items():
        path = CACHE / (name + ".yaml")
        if not path.exists():
            if not entry["url"].startswith(
                ("https://github.com/", "https://raw.githubusercontent.com/")
            ):
                raise RuntimeError("Unexpected upstream origin")
            with urllib.request.urlopen(entry["url"], timeout=60) as response:  # noqa: S310
                data = response.read(33_554_433)
            if len(data) > 33_554_432 or hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise RuntimeError("Upstream checksum mismatch")
            path.write_bytes(data)
        upstream(name)


def schemas() -> None:
    """Convert pinned structural CRDs to strict standalone offline schemas."""
    from copy import deepcopy

    metadata = json.loads((ROOT / "schemas/deployment-apps-v1.json").read_text())["properties"][
        "metadata"
    ]

    def strict(node: Any) -> None:
        if isinstance(node, dict):
            if "properties" in node and "additionalProperties" not in node:
                node["additionalProperties"] = False
            for value in node.values():
                strict(value)
        elif isinstance(node, list):
            for value in node:
                strict(value)

    wanted = {"Rollout", "AnalysisTemplate", "Application", "AppProject", "ValidatingPolicy"}
    for name in ("rollouts", "argocd", "kyverno"):
        for doc in upstream(name):
            if (
                doc["kind"] != "CustomResourceDefinition"
                or doc["spec"]["names"]["kind"] not in wanted
            ):
                continue
            spec = doc["spec"]
            if spec["names"]["kind"] == "ValidatingPolicy":
                version = next(v for v in spec["versions"] if v["name"] == "v1")
            else:
                version = next(v for v in spec["versions"] if v.get("storage"))
            schema = deepcopy(version["schema"]["openAPIV3Schema"])
            schema["properties"]["metadata"] = deepcopy(metadata)
            schema["properties"]["apiVersion"] = {
                "type": "string",
                "enum": [spec["group"] + "/" + version["name"]],
            }
            schema["properties"]["kind"] = {"type": "string", "enum": [spec["names"]["kind"]]}
            strict(schema)
            path = (
                ROOT
                / "schemas"
                / (
                    spec["names"]["kind"].lower()
                    + "-"
                    + spec["group"].split(".")[0]
                    + "-"
                    + version["name"]
                    + ".json"
                )
            )
            path.write_text(json.dumps(schema, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schemas", action="store_true")
    args = parser.parse_args()
    prepare()
    if args.schemas:
        schemas()
    print("Checksum-verified local GitOps inputs ready")


if __name__ == "__main__":
    main()
