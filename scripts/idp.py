"""Deterministic platform contract. No credentials, remote fetches or cluster writes."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from scripts.manifests import ROOT

PREFIX = "task07-pr-"
OWNER = "platform-aiops-task07"
REPOSITORY = "randhir2021/platform-aiops-control-plane"
KEY = "platform.aiops.dev/"


class Platform(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    apiVersion: Literal["platform.aiops.dev/v1alpha1"]
    kind: Literal["Platform"]
    name: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{1,30}$")]
    owner: Literal["platform-team"]
    ttlSeconds: Annotated[int, Field(ge=5, le=86400)]
    image: Annotated[
        str, Field(pattern=r"^docker.io/library/platform-aiops-demo@sha256:[a-f0-9]{64}$")
    ]


def load_spec(data: bytes) -> Platform:
    if len(data) > 32768:
        raise ValueError("Platform specification too large")
    text = data.decode("utf-8")
    if any(isinstance(t, yaml.AliasToken) for t in yaml.scan(text)):
        raise ValueError("YAML aliases are forbidden")
    node = yaml.compose(text)
    if not isinstance(node, yaml.MappingNode):
        raise ValueError("Expected one platform mapping")
    keys = [k.value for k, _ in node.value]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate platform keys")
    spec = Platform.model_validate(yaml.safe_load(text))
    approved = json.loads((ROOT / "deploy/gitops/rollout.json").read_text(encoding="utf-8"))
    if spec.image != approved["spec"]["template"]["spec"]["containers"][0]["image"]:
        raise ValueError("Image is not the reviewed demo artifact")
    return spec


def pr_number(value: int) -> int:
    if type(value) is not int or not 1 <= value <= 999999999:
        raise ValueError("Invalid pull request number")
    return value


def namespace(spec: Platform, pr: int, now: datetime) -> dict[str, Any]:
    pr_number(pr)
    if now.tzinfo != UTC:
        raise ValueError("UTC timestamp required")
    return {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {
            "name": PREFIX + str(pr),
            "labels": {
                KEY + "owner": OWNER,
                KEY + "repository": "platform-aiops-control-plane",
                KEY + "pr": str(pr),
                "pod-security.kubernetes.io/enforce": "restricted",
                "pod-security.kubernetes.io/enforce-version": "v1.35",
            },
            "annotations": {
                KEY + "expires": (now + timedelta(seconds=spec.ttlSeconds)).isoformat(),
                KEY + "created": now.isoformat(),
            },
        },
    }


def owned(doc: dict[str, Any]) -> bool:
    try:
        m = doc["metadata"]
        labels = m["labels"]
        pr = pr_number(int(labels[KEY + "pr"]))
        return (
            str(m["name"]) == PREFIX + str(pr)
            and str(labels[KEY + "pr"]) == str(pr)
            and str(labels[KEY + "owner"]) == OWNER
            and str(labels[KEY + "repository"]) == "platform-aiops-control-plane"
        )
    except (KeyError, TypeError, ValueError):
        return False


def expiry(doc: dict[str, Any]) -> datetime:
    if not owned(doc):
        raise ValueError("Foreign namespace")
    annotations = doc["metadata"]["annotations"]
    created = datetime.fromisoformat(annotations[KEY + "created"])
    expires = datetime.fromisoformat(annotations[KEY + "expires"])
    if (
        created.tzinfo != UTC
        or expires.tzinfo != UTC
        or not 5 <= (expires - created).total_seconds() <= 86400
    ):
        raise ValueError("Invalid namespace lifetime")
    return expires


def composite(spec: Platform, ns: dict[str, Any]) -> dict[str, Any]:
    expiration = expiry(ns)
    return {
        "apiVersion": "platform.aiops.dev/v1alpha1",
        "kind": "ServiceStack",
        "metadata": {"name": spec.name, "namespace": ns["metadata"]["name"]},
        "spec": {
            "crossplane": {"compositionRef": {"name": "task07-service-stack"}},
            "image": spec.image,
            "tags": {
                "owner": spec.owner,
                "repository": REPOSITORY,
                "pr": ns["metadata"]["labels"][KEY + "pr"],
                "expires": expiration.isoformat(),
            },
        },
    }
