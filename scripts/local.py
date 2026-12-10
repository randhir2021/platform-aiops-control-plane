"""Own one disposable local KinD cluster; never use the operator's current context."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from typing import Any

import yaml

from scripts import check
from scripts.manifests import ROOT, grafana_secret, image_lock, require_digest, resources

NAME = "platform-aiops-task02"
STATE = ROOT / ".cache" / "local"
KUBECONFIG = STATE / "kubeconfig"
OWNER = STATE / "owned"
APP_TAG = "docker.io/library/platform-aiops-demo:task02"


def run(command: list[str], *, data: str | None = None) -> str:
    env = os.environ.copy()
    env["PATH"] = str(ROOT / ".tools/bin") + os.pathsep + env.get("PATH", "")
    executable = shutil.which(command[0], path=env["PATH"]) or command[0]
    result = subprocess.run(  # noqa: S603
        [executable, *command[1:]],
        cwd=ROOT,
        env=env,
        input=data,
        text=True,
        encoding="utf-8",
        stdout=subprocess.PIPE,
        check=True,
    )
    return result.stdout.strip()


def kubectl(*args: str, data: str | None = None) -> str:
    return run(
        ["kubectl", "--kubeconfig", str(KUBECONFIG), "--context", f"kind-{NAME}", *args], data=data
    )


def preflight() -> None:
    for tool in ("docker", "kind", "kubectl", "kubeconform", "trivy"):
        if shutil.which(tool) is None:
            raise RuntimeError(f"Required local tool unavailable: {tool}; see docs/local-stack.md")
    if run(["docker", "info", "--format", "{{.OSType}}"]) != "linux":
        raise RuntimeError("Docker must be running with Linux containers")
    if not run(["kind", "version"]).startswith("kind v0.31.0 "):
        raise RuntimeError("Use the checksum-pinned KinD v0.31.0 from scripts/bootstrap.py")
    version: dict[str, Any] = json.loads(run(["kubectl", "version", "--client", "-o", "json"]))
    if version["clientVersion"]["minor"].rstrip("+") not in {"34", "35", "36"}:
        raise RuntimeError("kubectl must be within one minor of Kubernetes 1.35")


def prepare() -> None:
    # A fresh node pulls telemetry images by their real registry digests during startup.
    # Docker archives do not reliably preserve registry index digests across image stores.
    for key in ("python", "node"):
        image = image_lock()[key]
        try:
            run(["docker", "image", "inspect", image])
        except subprocess.CalledProcessError:
            run(["docker", "pull", "--platform", "linux/amd64", image])
    run(["docker", "build", "--platform", "linux/amd64", "--tag", APP_TAG, "."])
    if check.run("image"):
        raise RuntimeError("Application image failed the HIGH/CRITICAL vulnerability gate")


def imported_image() -> str:
    """Use the manifest digest, never Docker's different image configuration ID."""
    listing = run(
        ["docker", "exec", NAME + "-control-plane", "ctr", "-n", "k8s.io", "images", "ls"]
    )
    for line in listing.splitlines():
        fields = line.split()
        if len(fields) >= 3 and fields[0] == APP_TAG:
            image = APP_TAG.split(":")[0] + "@" + fields[2]
            require_digest(image)
            # KinD can import only the tag; CRI needs the matching named digest alias too.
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
                    APP_TAG,
                    image,
                ]
            )
            run(["docker", "exec", NAME + "-control-plane", "crictl", "inspecti", image])
            return image
    raise RuntimeError("Imported application manifest digest was not found")


def validate(data: str) -> None:
    run(
        [
            "kubeconform",
            "-strict",
            "-summary",
            "-kubernetes-version",
            "1.35.0",
            "-schema-location",
            "schemas/{{.ResourceKind}}{{.KindSuffix}}.json",
            "-",
        ],
        data=data,
    )


def down() -> None:
    clusters = run(["kind", "get", "clusters"]).splitlines()
    if NAME in clusters:
        if not OWNER.exists():
            raise RuntimeError(
                "Refusing to delete a cluster without this checkout's ownership marker"
            )
        run(["kind", "delete", "cluster", "--name", NAME])
    if NAME in run(["kind", "get", "clusters"]).splitlines():
        raise RuntimeError("Cleanup failed: the project cluster still exists")
    KUBECONFIG.unlink(missing_ok=True)
    OWNER.unlink(missing_ok=True)
    print("Project cluster and credentials removed; shared Docker image caches retained.")


def up() -> None:
    started = time.monotonic()
    preflight()
    if NAME in run(["kind", "get", "clusters"]).splitlines():
        raise RuntimeError(
            "Project cluster already exists; run make down-local before a measured start"
        )
    STATE.mkdir(parents=True, exist_ok=True)
    os.chmod(STATE, 0o700)
    for file in ("startup.json", "telemetry.json", "grafana.json", "failure.json"):
        (STATE / file).unlink(missing_ok=True)
    prepare()
    prepared = time.monotonic()
    OWNER.write_text(NAME)
    phase = "cluster-create"
    try:
        run(
            [
                "kind",
                "create",
                "cluster",
                "--name",
                NAME,
                "--image",
                image_lock()["node"],
                "--config",
                "deploy/local/kind.conf",
                "--kubeconfig",
                str(KUBECONFIG),
                "--wait",
                "120s",
            ]
        )
        os.chmod(KUBECONFIG, 0o600)
        phase = "image-import"
        run(["kind", "load", "docker-image", "--name", NAME, APP_TAG])
        app_image = imported_image()
        manifest = yaml.safe_dump_all([*resources(app_image), grafana_secret()], sort_keys=False)
        validate(manifest)
        phase = "manifest-apply"
        kubectl("apply", "-f", "-", data=manifest)
        phase = "readiness"
        kubectl(
            "-n",
            "platform-aiops",
            "wait",
            "--for=condition=Available",
            "deployment",
            "--all",
            "--timeout=120s",
        )
        phase = "telemetry"
        run([sys.executable, "-m", "scripts.smoke"])
        elapsed = time.monotonic() - prepared
        evidence = {
            "observed_at": datetime.now(UTC).isoformat(),
            "docker": json.loads(
                run(
                    [
                        "docker",
                        "info",
                        "--format",
                        '{"version":"{{.ServerVersion}}","cpus":{{.NCPU}},'
                        '"memory_bytes":{{.MemTotal}},"driver":"{{.Driver}}"}',
                    ]
                )
            ),
            "kind": run(["kind", "version"]),
            "kubectl": json.loads(run(["kubectl", "version", "--client", "-o", "json"])),
            "preparation_seconds": round(prepared - started, 3),
            "startup_through_telemetry_seconds": round(elapsed, 3),
            "total_seconds": round(time.monotonic() - started, 3),
            "under_five_minutes": elapsed < 300,
            "app_image": app_image,
            "images": image_lock(),
        }
        (STATE / "startup.json").write_text(json.dumps(evidence, indent=2) + "\n")
        print(json.dumps(evidence, indent=2))
        phase = "timing"
        if elapsed >= 300:
            raise RuntimeError("Measured startup exceeded five minutes; evidence saved")
    except BaseException as original:
        (STATE / "failure.json").write_text(
            json.dumps(
                {
                    "observed_at": datetime.now(UTC).isoformat(),
                    "phase": phase,
                    "error": str(original),
                },
                indent=2,
            )
            + "\n"
        )
        # Preserve the original error even when the runtime also prevents cleanup.
        try:
            down()
        except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
            print(f"Cleanup needs make down-local: {error}", file=sys.stderr)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("up", "down", "prepare", "preflight"))
    action = parser.parse_args().action
    os.environ["PATH"] = str(ROOT / ".tools" / "bin") + os.pathsep + os.environ.get("PATH", "")
    try:
        if action == "down":
            down()
        elif action == "up":
            up()
        else:
            preflight()
            if action == "prepare":
                prepare()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
