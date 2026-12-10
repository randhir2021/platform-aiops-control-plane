"""Cache and scan only the two immutable trusted local rendering images."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scripts.local import run
from scripts.manifests import ROOT


def database_fresh(path: Path, now: datetime) -> str:
    updated: str = json.loads(path.read_text(encoding="utf-8"))["UpdatedAt"]
    timestamp = datetime.fromisoformat(updated.replace("Z", "+00:00"))
    if timestamp.tzinfo != UTC or not timedelta(0) <= now - timestamp <= timedelta(hours=48):
        raise ValueError("Scanner database is stale or future-dated")
    return updated


def main() -> None:
    print("Scanner DB:", database_fresh(ROOT / ".cache/trivy/db/metadata.json", datetime.now(UTC)))
    images = json.loads((ROOT / "scripts/idp-images.lock.json").read_text(encoding="utf-8"))
    directory = ROOT / ".cache/task07"
    directory.mkdir(parents=True, exist_ok=True)
    for name in ("function", "renderer"):
        image = images[name]
        run(["docker", "pull", "--platform", "linux/amd64", image])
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
        parsed = json.loads(report)
        results = parsed.get("Results", [])
        if not any(r.get("Type") == "gobinary" for r in results):
            raise RuntimeError("Expected Go executable scan results")
        if any(r.get("Vulnerabilities") for r in results):
            raise RuntimeError("Image findings must fail the gate")
        (directory / (name + "-scan.json")).write_text(report + "\n", encoding="utf-8")
        print(name + ": zero HIGH/CRITICAL findings; exact reference " + image)


if __name__ == "__main__":
    main()
