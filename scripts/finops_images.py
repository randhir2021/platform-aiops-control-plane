"""Trusted operator builds/scans; never invoked by an AI tool or scheduled job."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from scripts.gitops_local import import_image
from scripts.idp_images import database_fresh
from scripts.local import run
from scripts.manifests import ROOT

DIRECTORY = ROOT / ".cache/task08"
TAGS = {
    "operator": "docker.io/library/platform-aiops-finops:task08",
    "prometheus": "docker.io/library/platform-aiops-finops-prometheus:task08",
}


def scan(image: str, name: str) -> None:
    database_fresh(ROOT / ".cache/trivy/db/metadata.json", datetime.now(UTC))
    report = run(
        [
            "trivy",
            "image",
            "--image-src",
            "docker",
            "--cache-dir",
            str(ROOT / ".cache/trivy"),
            "--format",
            "json",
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
            image,
        ]
    )
    results = json.loads(report).get("Results", [])
    expected = "gobinary" if name == "prometheus" else "python-pkg"
    if not any(r.get("Type") == expected for r in results) or any(
        r.get("Vulnerabilities") for r in results
    ):
        raise RuntimeError("Incomplete scan or HIGH/CRITICAL image findings")
    (DIRECTORY / (name + "-scan.json")).write_text(report + "\n", encoding="utf-8")


def main() -> None:
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    locks = {}
    for name, tag in TAGS.items():
        filename = "finops" if name == "operator" else "finops-prometheus"
        run(
            [
                "docker",
                "build",
                "--platform",
                "linux/amd64",
                "-f",
                "containers/" + filename + ".Dockerfile",
                "--tag",
                tag,
                ".",
            ]
        )
        image_id = run(["docker", "image", "inspect", tag, "--format", "{{.Id}}"])
        scan(image_id, name)
        locks[name + "_docker_id"] = image_id
    locks["operator"] = import_image(TAGS["operator"])
    for filename, nested in (("worker.json", False), ("nightly-reaper.json", True)):
        path = ROOT / "deploy/finops" / filename
        document = json.loads(path.read_text(encoding="utf-8"))
        spec = document["spec"]
        if nested:
            spec = spec["jobTemplate"]["spec"]
        spec["template"]["spec"]["containers"][0]["image"] = locks["operator"]
        path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8", newline="\n")
    (ROOT / "scripts/finops-images.lock.json").write_text(
        json.dumps(locks, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print("Built and scanned both TASK-08 images; loaded only the operator into existing KinD")


if __name__ == "__main__":
    main()
