"""Validation must stop on failures and never silently skip missing tools."""

import hashlib
import io
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import bootstrap, check


def test_failed_command_stops_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = Mock(return_value=subprocess.CompletedProcess(args=[], returncode=9))
    monkeypatch.setattr(check.subprocess, "run", runner)
    assert check.run("lint") == 9
    assert runner.call_count == 1


def test_missing_tool_fails_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(check.subprocess, "run", Mock(side_effect=FileNotFoundError("opa")))
    assert check.run("security") == 127


def test_all_commands_must_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = Mock(return_value=subprocess.CompletedProcess(args=[], returncode=0))
    monkeypatch.setattr(check.subprocess, "run", runner)
    assert check.run("security") == 0
    assert runner.call_count == len(check.commands("security"))


def test_unknown_gate_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unknown gate"):
        check.commands("apply")


def test_image_gate_uses_the_local_image_and_does_not_hide_unfixed_findings() -> None:
    (command,) = check.commands("image")
    assert command[-1] == "platform-aiops-demo:task02"
    assert command[command.index("--image-src") + 1] == "docker"
    assert command[command.index("--severity") + 1] == "HIGH,CRITICAL"
    assert command[command.index("--exit-code") + 1] == "1"
    assert "--offline-scan" in command
    assert not {"--ignore-unfixed", "--ignorefile", "--skip-files"}.intersection(command)


def test_bootstrap_rejects_non_release_host() -> None:
    with pytest.raises(ValueError, match="official HTTPS"):
        bootstrap.verified_download("https://example.com/tool", "0" * 64)


def test_bootstrap_rejects_modified_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        bootstrap.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(b"modified")
    )
    with pytest.raises(ValueError, match="Checksum mismatch"):
        bootstrap.verified_download("https://github.com/vendor/tool", "0" * 64)


def test_bootstrap_accepts_verified_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    data = b"verified tool fixture"
    monkeypatch.setattr(bootstrap.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(data))
    assert (
        bootstrap.verified_download(
            "https://github.com/vendor/tool", hashlib.sha256(data).hexdigest()
        )
        == data
    )


def test_bootstrap_rejects_modified_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bootstrap, "ROOT", tmp_path)
    cache = tmp_path / ".tools" / "downloads" / ("0" * 64)
    cache.parent.mkdir(parents=True)
    cache.write_bytes(b"modified cache")
    with pytest.raises(ValueError, match="Cached archive checksum mismatch"):
        bootstrap.install_tool(("kubeconform", ["https://github.com/vendor/tool.zip", "0" * 64]))
