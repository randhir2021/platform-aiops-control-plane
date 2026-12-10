"""Bound OCI digest validation, scanner freshness and fail-closed native failure paths."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest

from platform_aiops.deployment import DeploymentError
from platform_aiops.preflight import Preflight, database_fresh, validate_oci, verify_artifact


def config(directory: Path) -> Preflight:
    public = directory / "public.pub"
    public.write_bytes(b"synthetic public key fixture")
    return Preflight(
        cosign=directory / "absent-cosign",
        trivy=directory / "absent-trivy",
        cache=directory,
        public_key=public,
        public_key_sha256=hashlib.sha256(public.read_bytes()).hexdigest(),
    )


def metadata(directory: Path, age: int = 1) -> None:
    db = directory / "db"
    db.mkdir(exist_ok=True)
    stamp = (datetime.now(UTC) - timedelta(hours=age)).isoformat()
    (db / "metadata.json").write_text(
        json.dumps(dict(Version=2, UpdatedAt=stamp, DownloadedAt=stamp))
    )


@pytest.mark.parametrize("age", [-1, 49])
def test_stale_or_future_database_is_not_usable(tmp_path: Path, age: int) -> None:
    cfg = config(tmp_path)
    metadata(tmp_path, age)
    with pytest.raises(DeploymentError, match="scanner_stale"):
        database_fresh(cfg, datetime.now(UTC))


def test_missing_and_fresh_database(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    with pytest.raises(DeploymentError, match="scanner_stale"):
        database_fresh(cfg, datetime.now(UTC))
    metadata(tmp_path)
    assert database_fresh(cfg, datetime.now(UTC))


def archive(path: Path, tamper: bool = False) -> str:
    contents: dict[str, bytes] = {}

    def descriptor(raw: bytes, media: str) -> dict[str, object]:
        digest = hashlib.sha256(raw).hexdigest()
        contents["blobs/sha256/" + digest] = raw
        return dict(digest="sha256:" + digest, size=len(raw), mediaType=media)

    layer = descriptor(b"synthetic filesystem layer", "application/vnd.oci.image.layer.v1.tar")
    cfg = descriptor(b"{}", "application/vnd.oci.image.config.v1+json")
    manifest = descriptor(
        json.dumps(dict(schemaVersion=2, config=cfg, layers=[layer])).encode(),
        "application/vnd.oci.image.manifest.v1+json",
    )
    contents["index.json"] = json.dumps(dict(schemaVersion=2, manifests=[manifest])).encode()
    if tamper:
        contents["blobs/sha256/" + str(layer["digest"])[7:]] = b"tampered bytes same length"
    with tarfile.open(path, "w") as bundle:
        for name, data in contents.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            bundle.addfile(info, io.BytesIO(data))
    return "docker.io/library/platform-aiops-demo@" + str(manifest["digest"])


def test_valid_oci_and_wrong_manifest_or_tampered_layers(tmp_path: Path) -> None:
    path = tmp_path / "image.tar"
    image = archive(path)
    validate_oci(path, image)
    with pytest.raises(DeploymentError, match="digest_mismatch"):
        validate_oci(path, image[:-64] + "f" * 64)
    archive(path, tamper=True)
    with pytest.raises(DeploymentError):
        validate_oci(path, image)


@pytest.mark.parametrize(
    "name,link",
    [("manifest.json", False), ("../escape", False), ("blobs/sha256/" + "e" * 64, True)],
)
def test_oci_rejects_scanner_routing_override_paths_and_links(
    tmp_path: Path, name: str, link: bool
) -> None:
    path = tmp_path / "image.tar"
    image = archive(path)
    with tarfile.open(path, "a") as bundle:
        info = tarfile.TarInfo(name)
        if link:
            info.type = tarfile.SYMTYPE
            info.linkname = "../escape"
        bundle.addfile(info)
    with pytest.raises(DeploymentError, match="invalid_artifact"):
        validate_oci(path, image)


@pytest.mark.parametrize(
    "failure", ["missing", "key", "digest", "signature", "scanner", "empty-scan"]
)
def test_preflight_failure_never_returns_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    cfg = config(tmp_path)
    metadata(tmp_path)
    image = archive(tmp_path / "image.tar")
    raw = (tmp_path / "image.tar").read_bytes()
    (tmp_path / "artifact.json").write_text(
        json.dumps(dict(image=image, archive_sha256=hashlib.sha256(raw).hexdigest()))
    )
    (tmp_path / "signature.json").write_text("{}")
    if failure == "key":
        cfg.public_key.write_bytes(b"wrong key")
    if failure == "digest":
        (tmp_path / "image.tar").write_bytes(b"substituted")
    if failure in {"signature", "scanner", "empty-scan"}:
        results = (
            [Mock(returncode=1, stdout=b"")]
            if failure == "signature"
            else [
                Mock(returncode=0, stdout=b""),
                Mock(
                    returncode=1 if failure == "scanner" else 0,
                    stdout=b'{"SchemaVersion":2,"Results":[]}',
                ),
            ]
        )
        monkeypatch.setattr("platform_aiops.preflight.subprocess.run", Mock(side_effect=results))
    with pytest.raises(DeploymentError):
        verify_artifact(
            cfg,
            image,
            tmp_path / "image.tar",
            tmp_path / "artifact.json",
            tmp_path / "signature.json",
        )
