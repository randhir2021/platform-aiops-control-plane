"""Fail closed on absent runtimes, unsafe targets, bad digests, and partial cleanup."""

from __future__ import annotations

import base64
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
import yaml

from scripts import local, manifests


@pytest.fixture
def state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(local, "STATE", tmp_path)
    monkeypatch.setattr(local, "OWNER", tmp_path / "owned")
    monkeypatch.setattr(local, "KUBECONFIG", tmp_path / "kubeconfig")
    return tmp_path


def test_absent_runtime_stops_before_mutation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local.shutil, "which", lambda name: None)
    runner = Mock()
    monkeypatch.setattr(local, "run", runner)
    with pytest.raises(RuntimeError, match="docker"):
        local.up()
    runner.assert_not_called()


def test_image_findings_stop_preparation_before_cluster_creation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = Mock(return_value="")
    monkeypatch.setattr(local, "run", runner)
    gate = Mock(return_value=1)
    monkeypatch.setattr(local.check, "run", gate)
    with pytest.raises(RuntimeError, match="vulnerability gate"):
        local.prepare()
    gate.assert_called_once_with("image")
    assert not any("create" in call.args[0] for call in runner.call_args_list)


def test_dockerfile_base_matches_the_locked_schema_and_preparation_image() -> None:
    base = manifests.image_lock()["python"].removeprefix("library/")
    assert (manifests.ROOT / "Dockerfile").read_text().splitlines()[0] == "FROM " + base


def test_down_refuses_unowned_cluster(state: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runner = Mock(return_value=local.NAME)
    monkeypatch.setattr(local, "run", runner)
    with pytest.raises(RuntimeError, match="ownership"):
        local.down()
    assert runner.call_args_list == [((["kind", "get", "clusters"],),)]


def test_down_removes_only_project_cluster_and_is_idempotent(
    state: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    local.OWNER.write_text(local.NAME)
    local.KUBECONFIG.write_text("sensitive")
    cache = state / "retained-image-cache"
    cache.write_text("cache")
    runner = Mock(
        side_effect=[
            local.NAME + "\nother-project",
            "",
            "other-project",
            "other-project",
            "other-project",
        ]
    )
    monkeypatch.setattr(local, "run", runner)
    local.down()
    local.down()
    assert not local.OWNER.exists()
    assert not local.KUBECONFIG.exists()
    assert cache.exists()
    deletes = [call.args[0] for call in runner.call_args_list if "delete" in call.args[0]]
    assert deletes == [["kind", "delete", "cluster", "--name", local.NAME]]


def test_down_does_not_claim_success_when_cluster_remains(
    state: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    local.OWNER.touch()
    monkeypatch.setattr(local, "run", Mock(return_value=local.NAME))
    with pytest.raises(RuntimeError, match="still exists"):
        local.down()
    assert local.OWNER.exists()


def test_failed_boot_attempts_cleanup_and_preserves_error(
    state: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(local, "preflight", Mock())
    monkeypatch.setattr(local, "prepare", Mock())
    monkeypatch.setattr(local, "run", Mock(side_effect=["", RuntimeError("boot failed")]))
    cleanup = Mock()
    monkeypatch.setattr(local, "down", cleanup)
    with pytest.raises(RuntimeError, match="boot failed"):
        local.up()
    cleanup.assert_called_once()


def test_existing_cluster_is_never_recreated(
    state: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(local, "preflight", Mock())
    runner = Mock(return_value=local.NAME)
    monkeypatch.setattr(local, "run", runner)
    with pytest.raises(RuntimeError, match="already exists"):
        local.up()
    assert runner.call_count == 1
    assert not local.OWNER.exists()


@pytest.mark.parametrize("boot_seconds", [250, 301])
def test_timing_keeps_preparation_separate_and_enforces_the_limit(
    state: Path,
    monkeypatch: pytest.MonkeyPatch,
    boot_seconds: int,
) -> None:
    monkeypatch.setattr(local, "preflight", Mock())
    monkeypatch.setattr(local, "prepare", Mock())
    monkeypatch.setattr(
        local.time, "monotonic", Mock(side_effect=[0, 100, 100 + boot_seconds, 100 + boot_seconds])
    )

    def runtime(command: list[str], **kwargs: Any) -> str:
        if command[:3] == ["kind", "create", "cluster"]:
            local.KUBECONFIG.touch()
        if command[:2] == ["docker", "info"]:
            return '{"version":"test-runtime","cpus":4,"memory_bytes":8000000000}'
        if command[:2] == ["kubectl", "version"]:
            return "{}"
        return ""

    monkeypatch.setattr(local, "run", runtime)
    monkeypatch.setattr(
        local, "imported_image", Mock(return_value=manifests.image_lock()["python"])
    )
    monkeypatch.setattr(local, "validate", Mock())
    monkeypatch.setattr(local, "kubectl", Mock())
    cleanup = Mock()
    monkeypatch.setattr(local, "down", cleanup)
    if boot_seconds >= 300:
        with pytest.raises(RuntimeError, match="exceeded"):
            local.up()
        cleanup.assert_called_once()
    else:
        local.up()
        cleanup.assert_not_called()
    evidence = local.json.loads((state / "startup.json").read_text())
    assert evidence["preparation_seconds"] == 100
    assert evidence["startup_through_telemetry_seconds"] == boot_seconds
    assert evidence["total_seconds"] == 100 + boot_seconds
    assert evidence["under_five_minutes"] is (boot_seconds < 300)


def test_import_uses_manifest_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    digest = "sha256:" + "a" * 64
    runner = Mock(side_effect=[f"{local.APP_TAG} media-type {digest} 1MiB", "", "{}"])
    monkeypatch.setattr(local, "run", runner)
    assert local.imported_image() == "docker.io/library/platform-aiops-demo@" + digest
    image = "docker.io/library/platform-aiops-demo@" + digest
    assert runner.call_args_list[1].args[0] == [
        "docker",
        "exec",
        local.NAME + "-control-plane",
        "ctr",
        "-n",
        "k8s.io",
        "images",
        "tag",
        local.APP_TAG,
        image,
    ]
    assert runner.call_args_list[2].args[0][-2:] == ["inspecti", image]
    monkeypatch.setattr(local, "run", Mock(return_value="unrelated-image type sha256:abc"))
    with pytest.raises(RuntimeError, match="not found"):
        local.imported_image()


def test_import_fails_if_cri_cannot_resolve_the_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    digest = "sha256:" + "a" * 64
    monkeypatch.setattr(
        local,
        "run",
        Mock(
            side_effect=[
                f"{local.APP_TAG} media-type {digest} 1MiB",
                "",
                subprocess.CalledProcessError(1, ["crictl", "inspecti"]),
            ]
        ),
    )
    with pytest.raises(subprocess.CalledProcessError):
        local.imported_image()


@pytest.mark.parametrize("image", ["demo:latest", "demo@sha256:abc", "demo@sha256:" + "z" * 64])
def test_renderer_rejects_unpinned_images(image: str) -> None:
    with pytest.raises(ValueError, match="digest"):
        manifests.resources(image)


def test_credentials_are_generated_per_boot() -> None:
    first = manifests.grafana_secret()
    second = manifests.grafana_secret()
    assert first["data"] != second["data"]
    assert len(base64.b64decode(first["data"]["password"])) >= 32


def test_all_workloads_enforce_restricted_security_and_ephemeral_storage() -> None:
    resources = manifests.resources(manifests.image_lock()["python"])
    deployments = [item for item in resources if item["kind"] == "Deployment"]
    assert len(deployments) == 7
    for deployment in deployments:
        pod = deployment["spec"]["template"]["spec"]
        assert pod["automountServiceAccountToken"] is False
        assert pod["securityContext"]["runAsNonRoot"] is True
        assert pod["securityContext"]["runAsUser"] > 0
        assert pod["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
        assert all(set(volume) <= {"name", "emptyDir", "configMap"} for volume in pod["volumes"])
        for container in pod["containers"]:
            manifests.require_digest(container["image"])
            assert container["securityContext"] == {
                "allowPrivilegeEscalation": False,
                "readOnlyRootFilesystem": True,
                "capabilities": {"drop": ["ALL"]},
            }
            assert set(container["resources"]) == {"requests", "limits"}
            assert all(set(value) == {"cpu", "memory"} for value in container["resources"].values())
    assert all(
        item["spec"]["type"] == "ClusterIP" for item in resources if item["kind"] == "Service"
    )


def test_strict_schema_rejects_unknown_resource_fields() -> None:
    resources = manifests.resources(manifests.image_lock()["python"])
    deployment = next(item for item in resources if item["kind"] == "Deployment")
    deployment["spec"]["template"]["spec"]["containers"][0]["unexpectedField"] = True
    binary = (
        manifests.ROOT
        / ".tools"
        / "bin"
        / ("kubeconform.exe" if local.os.name == "nt" else "kubeconform")
    )
    result = subprocess.run(  # noqa: S603
        [
            str(binary),
            "-strict",
            "-schema-location",
            "schemas/{{.ResourceKind}}{{.KindSuffix}}.json",
            "-",
        ],
        input=yaml.safe_dump(deployment),
        text=True,
        capture_output=True,
        cwd=manifests.ROOT,
        check=False,
    )
    assert result.returncode != 0
    assert "unexpectedField" in result.stdout


def test_embedded_configs_parse_and_tail_sampling_has_error_and_latency_policies() -> None:
    configs: dict[str, Any] = {
        file.stem: yaml.safe_load(file.read_text()) for file in manifests.LOCAL.glob("*.conf")
    }
    tail = configs["collector"]["processors"]["tail_sampling"]
    assert tail["decision_wait"] == "10s"
    assert {policy["type"] for policy in tail["policies"]} == {
        "status_code",
        "latency",
        "probabilistic",
    }
    traces = configs["collector"]["service"]["pipelines"]["traces"]
    assert traces["processors"].index("memory_limiter") < traces["processors"].index(
        "tail_sampling"
    )
