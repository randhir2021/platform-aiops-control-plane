"""Install checksum-pinned native validators for x86-64 Linux or Windows."""

from __future__ import annotations

import hashlib
import io
import json
import os
import platform
import subprocess
import tarfile
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / ".tools" / "bin"


def verified_download(url: str, expected: str) -> bytes:
    """Reject modified downloads before extracting or executing them."""
    if not url.startswith("https://github.com/"):
        raise ValueError("Tool downloads must use the official HTTPS GitHub release URL")
    with urllib.request.urlopen(url, timeout=120) as response:  # noqa: S310
        data: bytes = response.read()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Checksum mismatch: {url}")
    return data


def binary_contents(data: bytes, url: str, name: str) -> bytes:
    """Read only the named executable; never extract arbitrary archive paths."""
    if url.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            member = next(item for item in archive.namelist() if Path(item).name == name)
            return archive.read(member)
    if url.endswith(".tar.gz"):
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            tar_member = next(
                item
                for item in archive.getmembers()
                if item.isfile() and Path(item.name).name == name
            )
            stream = archive.extractfile(tar_member)
            if stream is None:
                raise ValueError(f"Missing executable: {name}")
            return stream.read()
    return data


def install_tool(entry: tuple[str, list[str]]) -> None:
    """Cache verified archives and install one executable at a fixed path."""
    tool, (url, digest) = entry
    name = tool + (".exe" if platform.system() == "Windows" else "")
    destination = BIN / name
    if not url.endswith((".zip", ".tar.gz")) and destination.exists():
        if hashlib.sha256(destination.read_bytes()).hexdigest() == digest:
            print(f"Verified existing {tool}", flush=True)
            return
    cache = ROOT / ".tools" / "downloads" / digest
    if cache.exists():
        data = cache.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Cached archive checksum mismatch: {tool}")
    else:
        print(f"Downloading {tool}", flush=True)
        data = verified_download(url, digest)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(data)
    destination.write_bytes(binary_contents(data, url, name))
    destination.chmod(0o755)
    print(f"Installed and verified {tool}", flush=True)


def main() -> None:
    """Install tools, then cache vulnerability and misconfiguration data online."""
    system = platform.system().lower()
    if system not in {"linux", "windows"} or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise RuntimeError("Bootstrap supports x86-64 Linux and Windows only")
    manifest: dict[str, dict[str, list[str]]] = json.loads(
        (ROOT / "scripts" / "tools.lock.json").read_text()
    )
    BIN.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(install_tool, manifest[system].items()))
    env = os.environ.copy()
    env["TRIVY_CACHE_DIR"] = str(ROOT / ".cache" / "trivy")
    env["TRIVY_DISABLE_TELEMETRY"] = "true"
    trivy = str(BIN / ("trivy.exe" if system == "windows" else "trivy"))
    subprocess.run([trivy, "image", "--download-db-only"], env=env, check=True)  # noqa: S603
    # A configuration scan prepares the checks bundle; findings are enforced by the gate.
    subprocess.run([trivy, "config", str(ROOT / "deploy")], env=env, check=True)  # noqa: S603
    print("Validators and offline scanner data ready.")


if __name__ == "__main__":
    main()
