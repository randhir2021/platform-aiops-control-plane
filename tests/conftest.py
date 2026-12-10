"""Synthetic restricted-client configuration; never reads saved cluster credentials."""

import os
from pathlib import Path

import pytest
from pydantic import SecretStr

from platform_aiops.triage import Cluster
from scripts.manifests import ROOT


@pytest.fixture
def cluster() -> Cluster:
    return Cluster(
        port=6443,
        ca_file=Path("absent.crt"),
        token=SecretStr("synthetic-only"),
        opa=ROOT / ".tools/bin" / ("opa.exe" if os.name == "nt" else "opa"),
        policy=ROOT / "policies/rbac.rego",
    )
