"""Run actual Crossplane composition functions, strict schemas and Kyverno offline."""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from scripts.idp import composite, load_spec, namespace
from scripts.local import run, validate
from scripts.manifests import ROOT

DIRECTORY = ROOT / ".cache/task07"


def render(source: bytes, pr: int, reservation: dict[str, Any] | None = None) -> str:
    spec = load_spec(source)
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    xr = composite(spec, reservation or namespace(spec, pr, datetime.now(UTC)))
    path = DIRECTORY / "xr.yaml"
    path.write_text(yaml.safe_dump(xr), encoding="utf-8")
    images = json.loads((ROOT / "scripts/idp-images.lock.json").read_text(encoding="utf-8"))
    if "DOCKER_HOST" not in os.environ:
        os.environ["DOCKER_HOST"] = run(
            ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"]
        )
    result = run(
        [
            "crossplane",
            "composition",
            "render",
            str(path),
            "deploy/idp/composition.yaml",
            "deploy/idp/functions.yaml",
            "--xrd=deploy/idp/xrd.yaml",
            "--include-full-xr",
            "--crossplane-image=" + images["renderer"],
            "--timeout=60s",
        ]
    )
    docs = list(yaml.safe_load_all(result))
    expected = {"ServiceStack", "Deployment", "Service", "Instance", "ReplicationGroup"}
    if len(docs) != 5 or {d["kind"] for d in docs} != expected:
        raise RuntimeError("Incomplete Crossplane output")
    validate(result)
    output = DIRECTORY / "rendered.yaml"
    output.write_text(result + "\n", encoding="utf-8")
    # apply exits nonzero on policy errors as well as failed validations.
    run(["kyverno", "apply", "deploy/idp/guardrails.yaml", "--resource", str(output)])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, default=ROOT / "platform.yaml")
    parser.add_argument("--pr", type=int, default=700001)
    args = parser.parse_args()
    render(args.spec.read_bytes(), args.pr)
    print("Actual Crossplane render, strict schemas and Kyverno validation passed; no cloud apply")
