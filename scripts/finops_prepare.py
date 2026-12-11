"""Prepare only pinned TASK-08 schemas; no controller or cloud installation."""

from __future__ import annotations

import argparse
import hashlib
import json
from copy import deepcopy
from typing import Any

import yaml

from scripts.idp_prepare import download
from scripts.manifests import ROOT

CACHE = ROOT / ".cache/task08/upstream"


def prepare(*, schemas: bool = False) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    locks = json.loads((ROOT / "scripts/finops.lock.json").read_text(encoding="utf-8"))
    metadata = json.loads((ROOT / "schemas/deployment-apps-v1.json").read_text(encoding="utf-8"))[
        "properties"
    ]["metadata"]

    def strict(node: Any) -> None:
        if isinstance(node, dict):
            if "properties" in node and "additionalProperties" not in node:
                node["additionalProperties"] = False
            for value in node.values():
                strict(value)
        elif isinstance(node, list):
            for value in node:
                strict(value)

    for name, entry in locks.items():
        crd = name in {"karpenter", "keda"}
        path = CACHE / (name + ".yaml") if crd else ROOT / "schemas" / (name + ".json")
        if not path.exists():
            path.write_bytes(download(entry["url"], entry["sha256"]))
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError("TASK-08 upstream checksum mismatch")
        if not schemas or not crd:
            continue
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        spec = doc["spec"]
        v = next(v for v in spec["versions"] if v["storage"])
        schema = deepcopy(v["schema"]["openAPIV3Schema"])
        schema["properties"]["metadata"] = deepcopy(metadata)
        schema["properties"]["apiVersion"] = {
            "type": "string",
            "enum": [spec["group"] + "/" + v["name"]],
        }
        schema["properties"]["kind"] = {"type": "string", "enum": [spec["names"]["kind"]]}
        strict(schema)
        filename = f"{spec['names']['kind'].lower()}-{spec['group'].split('.')[0]}-{v['name']}.json"
        (ROOT / "schemas" / filename).write_text(
            json.dumps(schema, indent=2) + "\n", encoding="utf-8", newline="\n"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schemas", action="store_true")
    args = parser.parse_args()
    prepare(schemas=args.schemas)
    print("Verified TASK-08 upstream inputs")
