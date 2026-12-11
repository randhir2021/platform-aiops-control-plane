"""Offline contract checks for cloud-only plans and tokenless local workloads."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

from scripts.manifests import ROOT, require_digest


@pytest.mark.parametrize("name", ["nodepool", "scaledobject", "pdb", "nightly-reaper"])
def test_new_schemas_reject_unknown_fields(name: str) -> None:
    directory = "finops-plans" if name in {"nodepool", "scaledobject"} else "finops"
    document = json.loads((ROOT / "deploy" / directory / (name + ".json")).read_bytes())
    document["spec"]["unreviewedUnknownSetting"] = True
    binary = ROOT / ".tools/bin" / ("kubeconform.exe" if os.name == "nt" else "kubeconform")
    result = subprocess.run(  # noqa: S603 - Fixed pinned offline validator.
        [
            str(binary),
            "-strict",
            "-schema-location",
            "schemas/{{.ResourceKind}}{{.KindSuffix}}.json",
            "-",
        ],
        input=yaml.safe_dump(document),
        text=True,
        capture_output=True,
        cwd=ROOT,
        check=False,
    )
    assert result.returncode == 1 and "additional properties" in result.stdout


def load(path: str) -> dict:
    return json.loads((ROOT / path).read_bytes())


def test_autoscaling_minimums_preserve_pdb_and_cloud_plans_are_paused() -> None:
    deployment = load("deploy/finops/worker.json")["spec"]
    pdb = load("deploy/finops/pdb.json")["spec"]
    scaled = load("deploy/finops-plans/scaledobject.json")
    nodepool = load("deploy/finops-plans/nodepool.json")["spec"]
    assert deployment["replicas"] == scaled["spec"]["minReplicaCount"] == 2
    assert pdb["minAvailable"] == 1
    assert pdb["selector"] == deployment["selector"]
    assert deployment["strategy"]["rollingUpdate"]["maxUnavailable"] == 0
    assert scaled["metadata"]["annotations"]["autoscaling.keda.sh/paused"] == "true"
    assert nodepool["disruption"]["budgets"] == [{"nodes": "0"}]
    assert nodepool["template"]["spec"]["expireAfter"] == "Never"
    assert scaled["spec"]["fallback"]["replicas"] >= scaled["spec"]["minReplicaCount"]


def test_cronjob_is_suspended_dry_run_and_has_no_cluster_identity_or_aws_secrets() -> None:
    cron = load("deploy/finops/nightly-reaper.json")["spec"]
    assert cron["suspend"] is True and cron["concurrencyPolicy"] == "Forbid"
    assert cron["timeZone"] == "Asia/Kolkata"
    pod = cron["jobTemplate"]["spec"]["template"]["spec"]
    assert pod["automountServiceAccountToken"] is False
    c = pod["containers"][0]
    assert "--execute" not in c["args"] and "env" not in c and "envFrom" not in c
    require_digest(c["image"])
    assert c["securityContext"]["capabilities"]["drop"] == ["ALL"]
    assert c["securityContext"]["readOnlyRootFilesystem"]
    assert pod["serviceAccountName"] == "finops"
    policy = json.loads(load("deploy/finops/reaper-policy.json")["data"]["policy.json"])
    assert policy["allow_execute"] is False


@pytest.mark.parametrize("path", list((ROOT / "policies/aws").rglob("policy.json")))
def test_iam_has_exact_stack_and_ownership_conditions(path: Path) -> None:
    doc = json.loads(path.read_bytes())
    assert "*" not in json.dumps(doc) and "?" not in json.dumps(doc)
    statement = doc["Statement"][0]
    assert set(statement["Action"]) <= {
        "cloudformation:DescribeStacks",
        "cloudformation:DeleteStack",
    }
    assert all(":stack/task08-preview-" in r for r in statement["Resource"])
    conditions = statement["Condition"]["StringEquals"]
    assert conditions["aws:ResourceTag/Protected"] == "false"
    assert conditions["aws:ResourceTag/ExpiresAt"]
    assert conditions["aws:ResourceTag/ManagedBy"] == "platform-aiops-task08"
