"""Operator-only, owned disposable Pods; real MCP/Ollama evaluation and deterministic cleanup."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import uuid
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

import yaml
from pydantic import Field

from platform_aiops.canary import NoRedirect
from platform_aiops.evaluation import CASES, Cause, Trial, markdown, score
from platform_aiops.llm import FrozenModel, Gateway, Policy, Provider, TenantPolicy
from platform_aiops.rca import Incident, Report
from platform_aiops.rca import run as diagnose
from platform_aiops.triage import Cluster
from scripts.check import commands
from scripts.gitops_local import import_image
from scripts.gitops_smoke import snapshot
from scripts.local import KUBECONFIG, NAME, STATE, kubectl, run
from scripts.manifests import ROOT, image_lock, require_digest, workload
from scripts.triage_local import provision

DIRECTORY = STATE / "task06"
TAG = "docker.io/library/platform-aiops-demo:task06"
MODEL = "qwen2.5:3b"
MODEL_DIGEST = "357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b"
LOCK = DIRECTORY / "evaluation.lock"
ACTIVE = DIRECTORY / "active.json"


def pod(name: str, run_id: str, image: str, case: str = "healthy") -> dict[str, Any]:
    if case not in {*CASES, "healthy"}:
        raise ValueError("Unknown fault")
    require_digest(image)
    template = workload("payment", image, {"http": 8080}, "/healthz", "48Mi")["spec"]["template"]
    spec = template["spec"]
    spec.update(restartPolicy="Always", terminationGracePeriodSeconds=1)
    container = spec["containers"][0]
    container.update(
        command=["python", "-m", "platform_aiops.eval_demo"],
        imagePullPolicy="Never",
        env=[{"name": "EVAL_MODE", "value": "healthy" if case == "bad_image" else case}],
        resources={
            "requests": {"cpu": "10m", "memory": "16Mi"},
            "limits": {"cpu": "250m", "memory": "48Mi"},
        },
    )
    container["readinessProbe"]["periodSeconds"] = 1
    container["startupProbe"]["failureThreshold"] = 30
    if case == "bad_image":
        container["image"] = "docker.io/library/platform-aiops-demo@sha256:" + "0" * 64
        container["imagePullPolicy"] = "Never"
    if case == "dns_block":
        spec.update(
            dnsPolicy="None",
            dnsConfig={
                "nameservers": ["127.0.0.2"],
                "options": [{"name": "timeout", "value": "1"}, {"name": "attempts", "value": "1"}],
            },
        )
    return {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": name, "namespace": "platform-aiops", "labels": {"task06-run": run_id}},
        "spec": spec,
    }


def prepare() -> None:
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    run(["docker", "build", "--provenance=false", "--platform", "linux/amd64", "-t", TAG, "."])
    command = commands("image")[0]
    executable = shutil.which(command[0])
    if executable is None:
        raise RuntimeError("Pinned scanner unavailable")
    command[0], command[-1] = executable, TAG
    command += ["--format", "json"]
    env = os.environ.copy()
    env.update(TRIVY_CACHE_DIR=str(ROOT / ".cache/trivy"), TRIVY_DISABLE_TELEMETRY="true")
    with (DIRECTORY / "image-scan.json").open("w") as output:
        subprocess.run(command, stdout=output, env=env, check=True)  # noqa: S603
    image = import_image(TAG)
    (ROOT / "eval-runtime.lock.json").write_text(
        json.dumps({"image": image, "model": MODEL, "model_digest": MODEL_DIGEST}, indent=2) + "\n"
    )


def existing(name: str) -> dict[str, Any] | None:
    text = kubectl("-n", "platform-aiops", "get", "pod", name, "--ignore-not-found", "-o", "json")
    return json.loads(text) if text else None


class Ownership(FrozenModel):
    name: str = Field(pattern=r"^eval-a[a-f0-9]{12}$")
    run_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    uid: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")


@contextmanager
def exclusive() -> Iterator[None]:
    """OS releases the lock after a crash; recovery cannot race a live evaluator."""
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    with LOCK.open("a+b") as handle:
        handle.write(b"0")
        handle.flush()
        handle.seek(0)
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            handle.seek(0)
            if sys.platform == "win32":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def cleanup() -> None:
    if not ACTIVE.exists():
        return
    state = Ownership.model_validate_json(ACTIVE.read_text())
    current = existing(state.name)
    if current:
        metadata = current["metadata"]
        if (state.uid is not None and metadata["uid"] != state.uid) or metadata.get(
            "labels", {}
        ).get("task06-run") != state.run_id:
            raise RuntimeError("Ownership changed; refusing cleanup")
        kubectl("-n", "platform-aiops", "delete", "pod", state.name, "--wait=true", "--timeout=45s")
    if existing(state.name) is not None:
        raise RuntimeError("Owned Pod still exists")
    ACTIVE.unlink()


def create(image: str, case: str, run_id: str) -> str:
    state = Ownership(name="eval-a" + uuid.uuid4().hex[:12], run_id=run_id)
    manifest = pod(state.name, run_id, image, case)
    if ACTIVE.exists() or existing(state.name) is not None:
        raise RuntimeError("Refusing to adopt an existing fault target")
    # Persist intent before the API call so a crash/timeout still has a bounded cleanup target.
    ACTIVE.write_text(state.model_dump_json())
    result = json.loads(kubectl("create", "-f", "-", "-o", "json", data=json.dumps(manifest)))
    state = Ownership(name=state.name, run_id=run_id, uid=result["metadata"]["uid"])
    temporary = ACTIVE.with_suffix(".tmp")
    temporary.write_text(state.model_dump_json())
    temporary.replace(ACTIVE)
    return state.name


@contextmanager
def forward(name: str) -> Iterator[None]:
    # Refuse an occupied endpoint before sending even a probe to another local application.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 18086))
    executable = shutil.which("kubectl")
    if executable is None:
        raise RuntimeError("kubectl required")
    process = subprocess.Popen(  # noqa: S603 - Fixed operator observation, never model instructions.
        [
            executable,
            "--kubeconfig",
            str(KUBECONFIG),
            "--context",
            "kind-" + NAME,
            "-n",
            "platform-aiops",
            "port-forward",
            "--address",
            "127.0.0.1",
            "pod/" + name,
            "18086:8080",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 10
        while True:
            if process.poll() is not None:
                raise RuntimeError("Owned port-forward failed")
            try:
                if request("/healthz")[0] == 200:
                    break
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise RuntimeError("Owned port-forward timed out")
            time.sleep(0.2)
        yield
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=5)


def request(path: str = "/checkout") -> tuple[int, float]:
    if path not in {"/checkout", "/healthz"}:
        raise ValueError("Unknown route")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    started = time.monotonic()
    try:
        response = opener.open("http://127.0.0.1:18086" + path, timeout=5)  # noqa: S310
    except HTTPError as error:
        response = error
    with response:
        response.read(1024)
        return response.status, time.monotonic() - started


def wait_fault(name: str, case: Cause) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        current = existing(name)
        statuses = current.get("status", {}).get("containerStatuses", []) if current else []
        if case == "bad_image" and any(
            c.get("state", {}).get("waiting", {}).get("reason") == "ErrImageNeverPull"
            for c in statuses
        ):
            return
        if case == "oom_killed" and any(
            c.get("lastState", {}).get("terminated", {}).get("reason") == "OOMKilled"
            for c in statuses
        ):
            return
        time.sleep(0.5)
    raise RuntimeError("Fault was not actually observed")


def healthy(image: str, run_id: str) -> None:
    name = create(image, "healthy", run_id)
    try:
        kubectl(
            "-n", "platform-aiops", "wait", "--for=condition=Ready", "pod/" + name, "--timeout=60s"
        )
        with forward(name):
            for _ in range(3):
                status, elapsed = request()
                if status != 200 or elapsed >= 0.5:
                    raise RuntimeError("Healthy baseline not restored")
    finally:
        cleanup()


@contextmanager
def ollama() -> Iterator[None]:
    opener = build_opener(ProxyHandler({}), NoRedirect())
    process = None

    def ready() -> bool:
        try:
            with opener.open("http://127.0.0.1:11434/api/tags", timeout=2) as response:  # noqa: S310
                models = json.load(response)["models"]
            if not any(m.get("name") == MODEL and m.get("digest") == MODEL_DIGEST for m in models):
                raise RuntimeError("Expected the exact cached local model")
            return True
        except OSError:
            return False

    try:
        if not ready():
            runtime = ROOT / ".cache/ollama/runtime/ollama.exe"
            archive = ROOT / ".cache/ollama/runtime.zip"
            if os.name != "nt":
                raise RuntimeError(
                    "Start the existing loopback Ollama with the pinned cached model"
                )
            with archive.open("rb") as stream:
                if (
                    hashlib.file_digest(stream, "sha256").hexdigest()
                    != "fa72024c5efea1161a595d09838e045f2a100feb8ab0c01f4d5b3c9d92c64130"
                ):
                    raise RuntimeError("Ollama archive checksum mismatch")
            with zipfile.ZipFile(archive) as zipped:
                expected = hashlib.sha256(zipped.read("ollama.exe")).hexdigest()
            if hashlib.sha256(runtime.read_bytes()).hexdigest() != expected:
                raise RuntimeError("Ollama executable checksum mismatch")
            env = {
                key: os.environ[key]
                for key in ("SystemRoot", "PATH", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA")
                if key in os.environ
            }
            env.update(
                OLLAMA_HOST="127.0.0.1:11434",
                OLLAMA_MODELS=str(ROOT / ".cache/ollama/models"),
                OLLAMA_NO_CLOUD="1",
                OLLAMA_DEBUG="false",
                OLLAMA_NUM_PARALLEL="1",
            )
            with (DIRECTORY / "ollama.log").open("w") as output:
                process = subprocess.Popen(  # noqa: S603 - Checksum-verified fixed local executable.
                    [str(runtime), "serve"], env=env, stdout=output, stderr=output
                )
            deadline = time.monotonic() + 30
            while not ready():
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("Owned Ollama failed to start")
                time.sleep(0.25)
        yield
    finally:
        if process is not None:
            process.terminate()
            process.wait(timeout=10)


def task05_snapshot() -> dict[str, Any]:
    result = {}
    for namespace, kind, name in (
        ("argocd", "application", "task05"),
        ("platform-delivery", "rollout", "delivery-demo"),
    ):
        doc = json.loads(kubectl("-n", namespace, "get", kind, name, "-o", "json"))
        result[kind] = {"uid": doc["metadata"]["uid"], "spec": doc["spec"]}
        if kind == "application" and (
            doc["status"]["health"]["status"] != "Healthy"
            or doc["status"]["sync"]["status"] != "Synced"
        ):
            raise RuntimeError("Existing Argo application is not healthy and synced")
    return result


def trial(
    image: str, case: Cause, repetition: int, run_id: str, config: Cluster, gateway: Gateway
) -> Trial:
    report: Report | None = None
    failure = ""
    started: float | None = None
    diagnosis_seconds, recovered, cleanup_ok = None, None, False
    try:
        healthy(image, run_id)
        name = create(image, case, run_id)
        if case == "bad_image":
            wait_fault(name, case)
        else:
            kubectl(
                "-n",
                "platform-aiops",
                "wait",
                "--for=condition=Ready",
                "pod/" + name,
                "--timeout=60s",
            )
            with forward(name):
                try:
                    status, elapsed = request()
                except OSError:
                    if case != "oom_killed":
                        raise
                else:
                    if case in {"db_pool_exhaustion", "dns_block"} and status != 503:
                        raise RuntimeError("Fault response not observed")
                    if case == "latency_spike" and elapsed < 0.7:
                        raise RuntimeError("Latency fault not observed")
            if case == "oom_killed":
                wait_fault(name, case)
        started = time.monotonic()
        report = diagnose(config, gateway, "eval", Incident(service="payment", pod_name=name))
        diagnosis_seconds = time.monotonic() - started
        if report.outcome != "hypothesis":
            failure = report.reason
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
        failure = "trial_failed"
    finally:
        try:
            cleanup()
            healthy(image, run_id)
            recovered = time.monotonic() - started if started is not None else None
            cleanup_ok = not ACTIVE.exists()
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
            failure = "recovery_failed"
    return Trial(
        case=case,
        repetition=repetition,
        correct=score(case, report) if report and not failure and cleanup_ok else False,
        diagnosis_seconds=diagnosis_seconds,
        recovery_seconds=recovered,
        cleanup=cleanup_ok,
        failure=failure,
        report=report,
        prompt_tokens=report.prompt_tokens if report else None,
        output_tokens=report.output_tokens if report else None,
    )


def benchmark(repetitions: int) -> bool:
    with exclusive():
        return benchmark_owned(repetitions)


def benchmark_owned(repetitions: int) -> bool:
    trials: list[Trial] = []
    run_id = uuid.uuid4().hex
    directory = DIRECTORY / run_id
    directory.mkdir()
    owns_run = False
    metadata: dict[str, Any] = {
        "run_id": run_id,
        "started_utc": datetime.now(UTC).isoformat(),
        "repetitions": repetitions,
        "source_head": run(["git", "rev-parse", "HEAD"]),
        "dirty": bool(run(["git", "status", "--porcelain"])),
        "code_sha256": {
            str(path.relative_to(ROOT)): hashlib.sha256(path.read_text().encode()).hexdigest()
            for path in (
                Path(__file__).resolve(),
                *sorted((ROOT / "src/platform_aiops").glob("*.py")),
            )
        },
    }

    def save() -> None:
        (directory / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
        (directory / "results.json").write_text(
            json.dumps([t.model_dump() for t in trials], indent=2) + "\n"
        )
        (directory / "scorecard.md").write_text(
            markdown(trials, repetitions, run_id, integrity=metadata.get("preserved") is True)
        )

    try:
        if ACTIVE.exists():
            raise RuntimeError("Unclean previous evaluation; run make eval-cleanup")
        owns_run = True
        before, argo_before = snapshot(), task05_snapshot()
        lock = json.loads((ROOT / "eval-runtime.lock.json").read_text())
        image = lock["image"]
        require_digest(image)
        if not image.startswith("docker.io/library/platform-aiops-demo@sha256:"):
            raise RuntimeError("Expected the fixed local fixture repository")
        if lock["model_digest"] != MODEL_DIGEST or lock["model"] != MODEL:
            raise RuntimeError("Model lock mismatch")
        metadata.update(lock)
        gateway = Gateway(
            Policy(
                providers=(
                    Provider(
                        name="local",
                        kind="ollama",
                        endpoint="http://127.0.0.1:11434",
                        model=MODEL,
                        timeout_seconds=30.0,
                    ),
                ),
                tenants=(
                    TenantPolicy(
                        tenant="eval", providers=("local",), max_calls=50, max_units=1_000_000
                    ),
                ),
                max_calls=50,
                max_units=1_000_000,
                cache_entries=0,
            )
        )
        with ollama():
            for repetition in range(1, repetitions + 1):
                # Refresh the same read-only identity between bounded five-case batches.
                config = provision()
                for case in CASES:
                    result = trial(image, case, repetition, run_id, config, gateway)
                    trials.append(result)
                    save()
                    print(
                        json.dumps(
                            {
                                "case": case,
                                "repetition": repetition,
                                "correct": result.correct,
                                "cleanup": result.cleanup,
                                "failure": result.failure,
                            }
                        ),
                        flush=True,
                    )
                    if not result.cleanup:
                        raise RuntimeError("Recovery failed; stopping before another fault")
        metadata["preserved"] = snapshot() == before and task05_snapshot() == argo_before
        if not metadata["preserved"]:
            raise RuntimeError("Original workloads or Argo desired state changed")
        return (
            len(trials) == 5 * repetitions and sum(t.correct for t in trials) / len(trials) >= 0.9
        )
    finally:
        try:
            if owns_run:
                cleanup()
        finally:
            save()
            print(
                json.dumps({"scorecard": str(directory / "scorecard.md")}),
                flush=True,
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--cleanup", action="store_true")
    parser.add_argument("--schema-fixture", action="store_true")
    parser.add_argument("--repetitions", type=int, choices=range(1, 11), default=2)
    args = parser.parse_args()
    if args.schema_fixture:
        (ROOT / ".cache/eval-pods.yaml").write_text(
            yaml.safe_dump_all(
                [
                    pod("eval-afixture00000", "fixture", image_lock()["python"], case)
                    for case in (*CASES, "healthy")
                ]
            )
        )
    elif args.prepare:
        with exclusive():
            prepare()
    elif args.cleanup:
        with exclusive():
            cleanup()
    else:
        raise SystemExit(0 if benchmark(args.repetitions) else 1)


if __name__ == "__main__":
    main()
