"""Real local-only Prometheus, PDB and offline reaper Job acceptance; no AWS calls."""

from __future__ import annotations

import json
import re
import secrets
import shutil
import subprocess
import time
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from platform_aiops.cloud_reaper import TAGS, Grant, Inventory, ReaperPolicy, Stack, plan
from platform_aiops.finops import FinOpsError, PDBState, SizingPolicy, recommend
from platform_aiops.finops_metrics import Prometheus
from scripts.eval_local import task05_snapshot
from scripts.finops_images import DIRECTORY, scan
from scripts.gitops_smoke import snapshot
from scripts.local import KUBECONFIG, NAME, kubectl, run, validate
from scripts.manifests import ROOT

NAMESPACE = "platform-finops"
LABEL = {"platform.aiops.io/owner": "task08-finops"}


def get(kind: str, name: str) -> dict[str, Any]:
    value: dict[str, Any] = json.loads(kubectl("-n", NAMESPACE, "get", kind, name, "-o", "json"))
    return value


def write(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")


def provision() -> None:
    namespace = json.loads(
        kubectl("get", "namespace", NAMESPACE, "--ignore-not-found", "-o", "json") or "null"
    )
    marker = DIRECTORY / "namespace-uid"
    if namespace is not None and (
        not marker.exists()
        or namespace["metadata"]["uid"] != marker.read_text(encoding="utf-8")
        or any(namespace["metadata"].get("labels", {}).get(k) != v for k, v in LABEL.items())
    ):
        raise RuntimeError("Refusing existing namespace without matching checkout ownership")
    resources = sorted((ROOT / "deploy/finops").glob("*.json"))
    for path in resources:
        validate(path.read_text(encoding="utf-8"))
    # Fail on individual foreign resource names even inside an owned namespace.
    for path in resources:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc["kind"] == "Namespace":
            continue
        existing = (
            json.loads(
                kubectl(
                    "-n",
                    NAMESPACE,
                    "get",
                    doc["kind"],
                    doc["metadata"]["name"],
                    "--ignore-not-found",
                    "-o",
                    "json",
                )
                or "null"
            )
            if namespace
            else None
        )
        if existing and any(
            existing["metadata"].get("labels", {}).get(k) != v for k, v in LABEL.items()
        ):
            raise RuntimeError("Foreign TASK-08 resource name collision")
    if namespace is None:
        ns = json.loads(kubectl("create", "-f", "deploy/finops/namespace.json", "-o", "json"))
        marker.write_text(ns["metadata"]["uid"], encoding="utf-8")
    for path in resources:
        if path.name != "namespace.json":
            kubectl("apply", "-f", str(path))
    kubectl("-n", NAMESPACE, "rollout", "status", "deployment/finops-demo", "--timeout=120s")
    if not get("cronjob", "finops-nightly-reaper")["spec"]["suspend"]:
        raise RuntimeError("Nightly schedule unexpectedly active")
    identity = f"system:serviceaccount:{NAMESPACE}:finops"
    for verb, resource in (("patch", "deployments"), ("delete", "pods"), ("get", "secrets")):
        try:
            kubectl("auth", "can-i", verb, resource, "-n", NAMESPACE, "--as", identity)
        except subprocess.CalledProcessError as error:
            if error.returncode != 1 or error.output.strip() != "no":
                raise
        else:
            raise RuntimeError("Tokenless FinOps identity unexpectedly authorized")


def pdb_state(now: int) -> PDBState:
    p, d = get("pdb", "finops-demo"), get("deployment", "finops-demo")
    spec, status = p["spec"], p.get("status", {})
    if spec["selector"].get("matchExpressions"):
        raise RuntimeError("Unexpected PDB selector expression")
    return PDBState(
        collected_at=now,
        generation=p["metadata"]["generation"],
        observed_generation=status.get("observedGeneration", 0),
        replicas=d["spec"]["replicas"],
        healthy=status.get("currentHealthy", 0),
        desired_healthy=status.get("desiredHealthy", 0),
        disruptions_allowed=status.get("disruptionsAllowed", 0),
        selector=spec["selector"].get("matchLabels", {}),
        min_available=spec.get("minAvailable"),
        max_unavailable=spec.get("maxUnavailable"),
    )


def wait_budget(value: int) -> None:
    for _ in range(60):
        p = get("pdb", "finops-demo")
        if (
            p.get("status", {}).get("observedGeneration") == p["metadata"]["generation"]
            and p.get("status", {}).get("disruptionsAllowed") == value
        ):
            return
        time.sleep(0.5)
    raise RuntimeError("PDB status did not converge")


def raw(method: str, path: str, body: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    tool = shutil.which("kubectl", path=str(ROOT / ".tools/bin"))
    if tool is None:
        raise RuntimeError("Pinned kubectl unavailable")
    return subprocess.run(  # noqa: S603 - Fixed local API and trusted operator acceptance.
        [
            tool,
            "--kubeconfig",
            str(KUBECONFIG),
            "--context",
            "kind-" + NAME,
            method,
            "--raw",
            path,
            "-f",
            "-",
        ],
        input=json.dumps(body),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def budget_acceptance(usage: Any) -> None:
    p = get("pdb", "finops-demo")
    pods = json.loads(
        kubectl("-n", NAMESPACE, "get", "pods", "-l", "app=finops-demo", "-o", "json")
    )["items"]
    before = sorted(x["metadata"]["uid"] for x in pods)
    uid = p["metadata"]["uid"]

    def patch(value: int) -> None:
        current = get("pdb", "finops-demo")
        if current["metadata"]["uid"] != uid:
            raise RuntimeError("Owned PDB identity changed; refusing patch")
        kubectl(
            "-n",
            NAMESPACE,
            "patch",
            "pdb",
            "finops-demo",
            "--type=json",
            "-p",
            json.dumps(
                [
                    {"op": "test", "path": "/metadata/uid", "value": uid},
                    {
                        "op": "test",
                        "path": "/metadata/resourceVersion",
                        "value": current["metadata"]["resourceVersion"],
                    },
                    {"op": "replace", "path": "/spec/minAvailable", "value": value},
                ]
            ),
        )

    try:
        patch(2)
        wait_budget(0)
        try:
            current_time = int(time.time())
            recommend(usage, pdb_state(current_time), SizingPolicy(), current_time)
        except FinOpsError as error:
            if str(error) != "disruption_budget_exhausted":
                raise
        else:
            raise RuntimeError("Exhausted PDB allowed sizing")
        pod = pods[0]["metadata"]
        eviction = {
            "apiVersion": "policy/v1",
            "kind": "Eviction",
            "metadata": {"name": pod["name"], "namespace": NAMESPACE},
            "deleteOptions": {"preconditions": {"uid": pod["uid"]}},
        }
        result = raw(
            "create",
            f"/api/v1/namespaces/{NAMESPACE}/pods/{pod['name']}/eviction?dryRun=All",
            eviction,
        )
        if result.returncode == 0 or "TooManyRequests" not in result.stderr:
            raise RuntimeError("Expected real PDB eviction rejection (429)")
    finally:
        patch(p["spec"]["minAvailable"])
        wait_budget(1)
    after = json.loads(
        kubectl("-n", NAMESPACE, "get", "pods", "-l", "app=finops-demo", "-o", "json")
    )["items"]
    if sorted(x["metadata"]["uid"] for x in after) != before:
        raise RuntimeError("Dry-run eviction changed worker pods")


def prometheus_acceptance(image: str) -> dict[str, Any]:
    directory = DIRECTORY / ("metrics-" + secrets.token_hex(6))
    directory.mkdir(parents=True)
    (directory / "data").mkdir()
    now = int(time.time())
    labels = '{namespace="platform-finops",workload="finops-demo",container="worker"}'
    lines = ["# TYPE task08_cpu_millicores gauge", "# TYPE task08_memory_bytes gauge"]
    for metric in ("task08_cpu_millicores", "task08_memory_bytes"):
        for i in range(61):
            timestamp = now - 3600 + i * 60
            value = 100 + 2 * i if metric.endswith("millicores") else (256 + i) * 1048576
            lines.append(f"{metric}{labels} {value} {timestamp}")
    (directory / "input.om").write_text(
        "\n".join(lines) + "\n# EOF\n", encoding="utf-8", newline="\n"
    )
    (directory / "prometheus.yml").write_text(
        "global:\n  scrape_interval: 1m\nscrape_configs: []\n", encoding="utf-8", newline="\n"
    )
    common = [
        "--pull=never",
        "--network=none",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=64m",  # noqa: S108 - Private per-container tmpfs.
        "--mount",
        f"type=bind,source={directory},target=/fixture",
    ]
    run(
        [
            "docker",
            "run",
            "--rm",
            *common,
            "--entrypoint",
            "/bin/promtool",
            image,
            "tsdb",
            "create-blocks-from",
            "openmetrics",
            "/fixture/input.om",
            "/fixture/data",
        ]
    )
    # Server needs only loopback-published HTTP; it has no scrape/remote-write targets.
    common.remove("--network=none")
    container = run(
        [
            "docker",
            "run",
            "-d",
            *common,
            "--label",
            "platform.aiops.io.owner=task08-finops",
            "-p",
            "127.0.0.1::9090",
            image,
            "--config.file=/fixture/prometheus.yml",
            "--storage.tsdb.path=/fixture/data",
            "--storage.tsdb.retention.time=2h",
        ]
    )
    if re.fullmatch(r"[a-f0-9]{64}", container) is None:
        raise RuntimeError("Invalid owned container ID")
    try:
        port = int(run(["docker", "port", container, "9090/tcp"]).split(":")[-1])
        client = Prometheus(port)
        last_error = "not_ready"
        for _ in range(40):
            try:
                usage = client.collect(now)
                break
            except FinOpsError as error:
                last_error = str(error)
                time.sleep(0.5)
        else:
            raise RuntimeError("Real Prometheus queries failed: " + last_error)
        write(directory / "usage.json", usage.model_dump(mode="json"))
        wait_budget(1)
        current_time = int(time.time())
        pdb = pdb_state(current_time)
        result = recommend(usage, pdb, SizingPolicy(), current_time)
        if (result.cpu_millicores, result.memory_mib) != (400, 432):
            raise RuntimeError("Real PromQL recommendation disagrees with expected arithmetic")
        write(DIRECTORY / "pdb.json", pdb.model_dump(mode="json"))
        write(DIRECTORY / "recommendation.json", result.model_dump(mode="json"))
        budget_acceptance(usage)
        try:
            recommend(usage, pdb, SizingPolicy(), now + 91)
        except FinOpsError:
            pass
        else:
            raise RuntimeError("Stale telemetry allowed proposal")
        return result.model_dump(mode="json")
    finally:
        run(["docker", "stop", "--time", "5", container])
        run(["docker", "rm", container])


def cleanup(doc: dict[str, Any]) -> None:
    m = doc["metadata"]
    if any(m.get("labels", {}).get(k) != v for k, v in LABEL.items()):
        raise RuntimeError("Foreign cleanup target")
    group = "/apis/batch/v1" if doc["kind"] == "Job" else "/api/v1"
    resource = "jobs" if doc["kind"] == "Job" else "configmaps"
    result = raw(
        "delete",
        f"{group}/namespaces/{NAMESPACE}/{resource}/{m['name']}",
        {
            "apiVersion": "v1",
            "kind": "DeleteOptions",
            "propagationPolicy": "Foreground",
            "preconditions": {"uid": m["uid"], "resourceVersion": m["resourceVersion"]},
        },
    )
    if result.returncode:
        raise RuntimeError("Owned fixture cleanup conflicted; re-read before retrying")
    for _ in range(60):
        current = json.loads(
            kubectl("-n", NAMESPACE, "get", resource, m["name"], "--ignore-not-found", "-o", "json")
            or "null"
        )
        if current is None:
            return
        if current["metadata"]["uid"] != m["uid"]:
            raise RuntimeError("Cleanup identity replaced; refusing further writes")
        time.sleep(0.5)
    raise RuntimeError("Fixture deletion still pending; finalizers were not changed")


def reaper_acceptance() -> None:
    now = int(time.time())
    expiry = datetime.fromtimestamp(now - 60, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    p = ReaperPolicy.model_validate_json((ROOT / "examples/finops/reaper-policy.json").read_bytes())
    grant = Grant(arn=p.grants[0].arn, expires_at=expiry)
    p = ReaperPolicy(region=p.region, account=p.account, grants=(grant,))
    inv = Inventory(
        collected_at=now,
        stacks=(
            Stack(
                arn=grant.arn,
                created_at=now - 3600,
                updated_at=now - 3600,
                status="CREATE_COMPLETE",
                termination_protection=False,
                tags=TAGS | {"ExpiresAt": expiry},
            ),
        ),
    )
    name = "task08-smoke-" + secrets.token_hex(5)
    metadata = {"name": name, "namespace": NAMESPACE, "labels": LABEL}
    config = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": metadata,
        "data": {"policy.json": p.model_dump_json(), "inventory.json": inv.model_dump_json()},
    }
    job = {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": metadata,
        "spec": deepcopy(get("cronjob", "finops-nightly-reaper")["spec"]["jobTemplate"]["spec"]),
    }
    pod = job["spec"]["template"]["spec"]
    pod["containers"][0]["args"] = [
        "--policy",
        "/policy/policy.json",
        "--inventory",
        "/policy/inventory.json",
    ]
    pod["volumes"][-1]["configMap"]["name"] = name
    validate(json.dumps(config))
    validate(json.dumps(job))
    created = []
    try:
        for doc in (config, job):
            created.append(
                json.loads(kubectl("create", "-f", "-", "-o", "json", data=json.dumps(doc)))
            )
        kubectl("-n", NAMESPACE, "wait", "--for=condition=complete", "job/" + name, "--timeout=90s")
        actual = json.loads(kubectl("-n", NAMESPACE, "logs", "job/" + name))
        expected = plan(p, inv, now)
        if (
            not actual["dry_run"]
            or actual["digest"] != expected.digest
            or actual["candidates"] != list(expected.candidates)
        ):
            raise RuntimeError("Real reaper Job dry-run result mismatch")
        write(DIRECTORY / "reaper-job.json", actual)
    finally:
        for doc in reversed(created):
            current = get(doc["kind"], name)
            if current["metadata"]["uid"] != doc["metadata"]["uid"]:
                raise RuntimeError("Fixture identity changed; refusing cleanup")
            cleanup(current)


def main() -> None:
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    before, argo = snapshot(), task05_snapshot()
    locks = json.loads((ROOT / "scripts/finops-images.lock.json").read_text(encoding="utf-8"))
    for name in ("operator", "prometheus"):
        scan(locks[name + "_docker_id"], name)
    provision()
    recommendation = prometheus_acceptance(locks["prometheus_docker_id"])
    reaper_acceptance()
    if snapshot() != before or task05_snapshot() != argo:
        raise RuntimeError("Existing demo/GitOps state changed")
    write(
        DIRECTORY / "acceptance.json",
        {
            "passed": [
                "real_promql",
                "predictive_sizing",
                "pdb_exhaustion",
                "real_429_dry_run_eviction",
                "stale_metrics_denied",
                "offline_reaper_job",
                "tokenless_identity_denials",
                "original_seven_and_argo_preserved",
            ],
            "recommendation": recommendation,
            "cloud_calls": 0,
            "karpenter_keda_installed": False,
        },
    )
    print("TASK-08 local acceptance passed; zero cloud calls; CronJob remains suspended")


if __name__ == "__main__":
    main()
