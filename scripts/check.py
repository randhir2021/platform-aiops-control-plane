"""Run the same fail-closed validation commands on Windows and Linux."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def commands(gate: str) -> list[list[str]]:
    """Return explicit commands; missing tools or scanner data must fail the gate."""
    python = sys.executable
    match gate:
        case "lint":
            return [
                [python, "-m", "ruff", "check", "."],
                [python, "-m", "ruff", "format", "--check", "."],
                [python, "-m", "mypy"],
                [python, "-m", "yamllint", "."],
                [
                    python,
                    "-m",
                    "yamllint",
                    *[
                        str(path.relative_to(ROOT))
                        for path in sorted((ROOT / "deploy/local").glob("*.conf"))
                    ],
                ],
                ["opa", "fmt", "--fail", "--list", "policies/"],
            ]
        case "security":
            return [
                ["gitleaks", "dir", "--redact", "--no-banner", "."],
                ["gitleaks", "git", "--redact", "--no-banner", "--log-opts=--all", "."],
                ["opa", "test", "policies/", "--verbose"],
                ["kyverno", "test", "tests/fixtures/idp", "--require-tests"],
                [python, "-m", "scripts.manifests", "--schema-fixture"],
                [python, "-m", "scripts.eval_local", "--schema-fixture"],
                [
                    "kubeconform",
                    "-strict",
                    "-summary",
                    "-kubernetes-version",
                    "1.35.0",
                    "-schema-location",
                    "schemas/{{.ResourceKind}}{{.KindSuffix}}.json",
                    "deploy/",
                    ".cache/local-stack.yaml",
                    ".cache/eval-pods.yaml",
                ],
                [
                    "trivy",
                    "config",
                    "--severity",
                    "HIGH,CRITICAL",
                    "--exit-code",
                    "1",
                    "--skip-check-update",
                    "--skip-version-check",
                    ".cache/local-stack.yaml",
                ],
                [
                    "trivy",
                    "config",
                    "--severity",
                    "HIGH,CRITICAL",
                    "--exit-code",
                    "1",
                    "--skip-check-update",
                    "--skip-version-check",
                    ".cache/eval-pods.yaml",
                ],
                [
                    "trivy",
                    "fs",
                    "--scanners",
                    "vuln,misconfig",
                    "--file-patterns",
                    r"pip:requirements-(dev|finops)\.txt$",
                    "--severity",
                    "HIGH,CRITICAL",
                    "--exit-code",
                    "1",
                    "--offline-scan",
                    "--skip-db-update",
                    "--skip-java-db-update",
                    "--skip-version-check",
                    "--skip-check-update",
                    "--skip-dirs",
                    ".venv,.tools,.git,.cache",
                    ".",
                ],
            ]
        case "test":
            return [[python, "-m", "pytest", "--cov", "--cov-report=term-missing"]]
        case "image":
            return [
                [
                    "trivy",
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
                    "platform-aiops-demo:task02",
                ]
            ]
        case _:
            raise ValueError(f"Unknown gate: {gate}")


def run(gate: str) -> int:
    """Stop at the first failed command, preserving its exit status."""
    env = os.environ.copy()
    env["PATH"] = str(ROOT / ".tools" / "bin") + os.pathsep + env.get("PATH", "")
    env["TRIVY_CACHE_DIR"] = str(ROOT / ".cache" / "trivy")
    env["TRIVY_DISABLE_TELEMETRY"] = "true"
    for command in commands(gate):
        # Windows CreateProcess does not resolve executables against the child PATH.
        command[0] = shutil.which(command[0], path=env["PATH"]) or command[0]
        print("+ " + " ".join(command), flush=True)
        try:
            result = subprocess.run(command, cwd=ROOT, env=env, check=False)  # noqa: S603
        except FileNotFoundError as error:
            print(f"Required tool unavailable: {error}. Run the bootstrap first.", file=sys.stderr)
            return 127
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gate", choices=("lint", "security", "test", "image"))
    raise SystemExit(run(parser.parse_args().gate))
