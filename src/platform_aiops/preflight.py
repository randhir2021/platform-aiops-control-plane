"""Offline local-key Cosign verification and a fresh native Trivy scan of bound OCI bytes."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from datetime import UTC, datetime
from itertools import islice
from pathlib import Path
from typing import Any

from pydantic import Field

from platform_aiops.deployment import DIGEST, DeploymentError
from platform_aiops.llm import FrozenModel
from platform_aiops.triage import decode_json


class Artifact(FrozenModel):
    image: str = Field(pattern=DIGEST)
    archive_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Preflight(FrozenModel):
    cosign: Path
    trivy: Path
    cache: Path
    public_key: Path
    public_key_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    max_db_age_hours: int = Field(default=48, ge=1, le=48)


def database_fresh(config: Preflight, now: datetime) -> str:
    try:
        metadata = decode_json((config.cache / "db/metadata.json").read_bytes())
        updated = datetime.fromisoformat(metadata["UpdatedAt"].replace("Z", "+00:00"))
        downloaded = datetime.fromisoformat(metadata["DownloadedAt"].replace("Z", "+00:00"))
        if (
            metadata["Version"] != 2
            or not 0 <= (now - updated).total_seconds() <= config.max_db_age_hours * 3600
            or not 0 <= (now - downloaded).total_seconds() <= config.max_db_age_hours * 3600
        ):
            raise ValueError
        return updated.isoformat()
    except (OSError, KeyError, TypeError, ValueError):
        raise DeploymentError("scanner_stale") from None


def validate_oci(archive: Path, image: str) -> None:
    """Verify the selected manifest and every referenced config/layer; never extract paths."""
    with tarfile.open(archive, "r:") as bundle:
        members = list(islice(bundle, 513))
        names = [m.name for m in members]
        if len(members) > 512 or len(names) != len(set(names)):
            raise DeploymentError("invalid_artifact")
        if any(
            not m.isdir()
            and (
                not m.isfile()
                or not re.fullmatch(r"(?:index\.json|oci-layout|blobs/sha256/[a-f0-9]{64})", m.name)
            )
            for m in members
        ):
            raise DeploymentError("invalid_artifact")
        if any(m.isdir() and m.name not in {"blobs", "blobs/sha256"} for m in members):
            raise DeploymentError("invalid_artifact")

        def blob(descriptor: dict[str, Any], depth: int = 0) -> None:
            if depth > 4:
                raise DeploymentError("invalid_artifact")
            digest = descriptor["digest"]
            if not isinstance(digest, str) or len(digest) != 71 or not digest.startswith("sha256:"):
                raise DeploymentError("invalid_artifact")
            member = bundle.getmember("blobs/sha256/" + digest[7:])
            if (
                not member.isfile()
                or member.size != descriptor["size"]
                or member.size > 268_435_456
            ):
                raise DeploymentError("invalid_artifact")
            stream = bundle.extractfile(member)
            if stream is None:
                raise DeploymentError("invalid_artifact")
            with stream:
                checksum = hashlib.sha256()
                while chunk := stream.read(1_048_576):
                    checksum.update(chunk)
                if checksum.hexdigest() != digest[7:]:
                    raise DeploymentError("digest_mismatch")
            media = descriptor["mediaType"]
            if media.endswith(
                ("manifest.v1+json", "manifest.v2+json", "index.v1+json", ".list.v2+json")
            ):
                stream = bundle.extractfile(member)
                if stream is None or member.size > 1_048_576:
                    raise DeploymentError("invalid_artifact")
                with stream:
                    document = decode_json(stream.read())
                if "manifests" in document:
                    if len(document["manifests"]) != 1:
                        raise DeploymentError("invalid_artifact")
                    for child in document["manifests"]:
                        blob(child, depth + 1)
                else:
                    blob(document["config"], depth + 1)
                    for layer in document["layers"]:
                        blob(layer, depth + 1)

        index = bundle.extractfile("index.json")
        if index is None:
            raise DeploymentError("invalid_artifact")
        with index:
            manifests = decode_json(index.read(65_537))["manifests"]
        selected = [d for d in manifests if d["digest"] == image.split("@")[1]]
        if len(manifests) != 1 or len(selected) != 1:
            raise DeploymentError("digest_mismatch")
        blob(selected[0])


def verify_artifact(
    config: Preflight, image: str, archive: Path, statement: Path, signature: Path
) -> dict[str, str]:
    """Host paths/configuration are trusted. Snapshot inputs before any external verifier runs."""
    try:
        updated = database_fresh(config, datetime.now(UTC))
        if hashlib.sha256(config.public_key.read_bytes()).hexdigest() != config.public_key_sha256:
            raise DeploymentError("untrusted_key")
        if archive.stat().st_size > 536_870_912 or statement.stat().st_size > 4096:
            raise DeploymentError("response_limit")
        if signature.stat().st_size > 65_536:
            raise DeploymentError("response_limit")
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for source, name in (
                (archive, "image.tar"),
                (statement, "artifact.json"),
                (signature, "signature.json"),
                (config.public_key, "public.pub"),
            ):
                shutil.copyfile(source, directory / name)
            if (
                hashlib.sha256((directory / "public.pub").read_bytes()).hexdigest()
                != config.public_key_sha256
            ):
                raise DeploymentError("untrusted_key")
            artifact = Artifact.model_validate(
                decode_json((directory / "artifact.json").read_bytes())
            )
            if artifact.image != image:
                raise DeploymentError("digest_mismatch")
            with (directory / "image.tar").open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != artifact.archive_sha256:
                    raise DeploymentError("digest_mismatch")
            env = {key: os.environ[key] for key in ("PATH", "SystemRoot") if key in os.environ}
            env.update(TRIVY_CACHE_DIR=str(config.cache), TRIVY_DISABLE_TELEMETRY="true")
            env.update(TMP=str(directory), TEMP=str(directory), TMPDIR=str(directory))
            commands = [
                [
                    str(config.cosign),
                    "verify-blob",
                    "--key",
                    str(directory / "public.pub"),
                    "--bundle",
                    str(directory / "signature.json"),
                    "--insecure-ignore-tlog=true",
                    str(directory / "artifact.json"),
                ],
                [
                    str(config.trivy),
                    "image",
                    "--input",
                    "oci",  # The OCI reader treats a Windows drive colon as a layout tag.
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
                    "--format",
                    "json",
                ],
            ]
            for index, command in enumerate(commands):
                if index == 1:
                    validate_oci(directory / "image.tar", image)
                    # Trivy accepts an OCI layout directory, not an OCI tar on Windows.
                    layout = directory / "oci"
                    layout.mkdir()
                    with tarfile.open(directory / "image.tar", "r:") as bundle:
                        for member in bundle.getmembers():
                            if not member.isfile():
                                continue
                            target = layout / member.name  # Names/types already strictly validated.
                            target.parent.mkdir(parents=True, exist_ok=True)
                            member_stream = bundle.extractfile(member)
                            if member_stream is None:
                                raise DeploymentError("invalid_artifact")
                            with member_stream, target.open("wb") as output:
                                shutil.copyfileobj(member_stream, output)
                result = subprocess.run(  # noqa: S603 - Fixed native tools and arguments, no shell.
                    command,
                    cwd=directory,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=120,
                    check=False,
                )
                if result.returncode:
                    raise DeploymentError("signature_failed" if index == 0 else "scan_failed")
                if index == 1:
                    report = decode_json(result.stdout)
                    results = report["Results"]
                    if (
                        report["SchemaVersion"] != 2
                        or not results
                        or not any(r.get("Class") == "os-pkgs" for r in results)
                        or any(r.get("Vulnerabilities") for r in results)
                    ):
                        raise DeploymentError("scan_failed")
            database_fresh(config, datetime.now(UTC))
            return {"image": image, "database_updated": updated, "signature": "verified-local-key"}
    except DeploymentError:
        raise
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RecursionError,
        tarfile.TarError,
        subprocess.TimeoutExpired,
    ):
        raise DeploymentError("preflight_unavailable") from None
