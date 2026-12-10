"""Strict offline CRD schemas reject typos; desired state has no agent authority."""

import json
import os
import subprocess

import pytest
import yaml

from scripts.manifests import ROOT


@pytest.mark.parametrize(
    "file",
    [
        "gitops/rollout.json",
        "gitops/analysis.json",
        "gitops-operator/admission.yaml",
        "gitops-operator/argocd.yaml",
    ],
)
def test_crd_schema_rejects_unknown_fields(file: str) -> None:
    docs = list(yaml.safe_load_all((ROOT / "deploy" / file).read_text()))
    executable = str(
        ROOT / ".tools/bin" / ("kubeconform.exe" if os.name == "nt" else "kubeconform")
    )
    command = [
        executable,
        "-strict",
        "-schema-location",
        str(ROOT / "schemas/{{.ResourceKind}}{{.KindSuffix}}.json"),
        "-",
    ]
    for doc in docs:
        valid = subprocess.run(  # noqa: S603 - Pinned local validator, synthetic input.
            command, input=json.dumps(doc), text=True, capture_output=True, check=False
        )
        assert valid.returncode == 0, valid.stdout
        doc["spec"]["unrecognizedTask05Field"] = True
        invalid = subprocess.run(  # noqa: S603 - Pinned local validator, synthetic input.
            command, input=json.dumps(doc), text=True, capture_output=True, check=False
        )
        assert invalid.returncode != 0


def test_canary_steps_and_job_authority_are_bounded() -> None:
    rollout = json.loads((ROOT / "deploy/gitops/rollout.json").read_text())
    canary = rollout["spec"]["strategy"]["canary"]
    assert [s["setWeight"] for s in canary["steps"] if "setWeight" in s] == [5, 25, 100]
    assert sum("analysis" in s for s in canary["steps"]) == 3
    assert rollout["spec"]["progressDeadlineAbort"] is True
    job = json.loads((ROOT / "deploy/gitops/analysis.json").read_text())["spec"]["metrics"][0]
    assert job["failureLimit"] == 0 and job["consecutiveErrorLimit"] == 0
    spec = job["provider"]["job"]["spec"]
    assert spec["backoffLimit"] == 0 and spec["activeDeadlineSeconds"] == 45
    assert spec["template"]["spec"]["automountServiceAccountToken"] is False
    docs = list(yaml.safe_load_all((ROOT / "deploy/gitops-operator/namespace.yaml").read_text()))
    agent = next(d for d in docs if d["kind"] == "ServiceAccount")
    assert agent["metadata"]["name"] == "deployment-agent"
    assert agent["automountServiceAccountToken"] is False


def test_analysis_job_nested_fields_remain_strict() -> None:
    document = json.loads((ROOT / "deploy/gitops/analysis.json").read_text())
    pod = document["spec"]["metrics"][0]["provider"]["job"]["spec"]["template"]["spec"]
    pod["containers"][0]["commmand"] = ["should-not-pass"]
    executable = str(
        ROOT / ".tools/bin" / ("kubeconform.exe" if os.name == "nt" else "kubeconform")
    )
    result = subprocess.run(  # noqa: S603 - Fixed offline validator and typo fixture.
        [
            executable,
            "-strict",
            "-schema-location",
            str(ROOT / "schemas/{{.ResourceKind}}{{.KindSuffix}}.json"),
            "-",
        ],
        input=json.dumps(document),
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
