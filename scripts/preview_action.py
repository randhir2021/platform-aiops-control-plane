"""Protected-base GitHub Actions entry point; PR files are bounded data, never code."""

from __future__ import annotations

import base64
import json
import os
import re
import ssl
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

from pydantic import SecretStr

from platform_aiops.canary import NoRedirect
from scripts.idp import REPOSITORY, load_spec, namespace, pr_number
from scripts.idp_render import render
from scripts.preview import delete, ensure, from_environment, get, reap


class GitHub:
    def __init__(self, token: SecretStr) -> None:
        if not token.get_secret_value():
            raise ValueError("GitHub authentication required")
        self.token = token
        self.opener = build_opener(
            ProxyHandler({}), NoRedirect(), HTTPSHandler(context=ssl.create_default_context())
        )

    def read(self, path: str) -> dict[str, Any]:
        if not re.fullmatch(
            r"pulls/[1-9][0-9]{0,8}|contents/platform.yaml\?ref=[a-f0-9]{40}", path
        ):
            raise ValueError("Unsupported GitHub read")
        request = Request(  # noqa: S310 - Fixed GitHub origin/repository/path grammar.
            f"https://api.github.com/repos/{REPOSITORY}/{path}",
            headers={
                "Authorization": "Bearer " + self.token.get_secret_value(),
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with self.opener.open(request, timeout=15) as response:
            if response.status != 200:
                raise RuntimeError("GitHub read failed")
            data = response.read(1048577)
        if len(data) > 1048576:
            raise ValueError("GitHub response too large")
        result: dict[str, Any] = json.loads(data)
        return result


def platform_from_pr(github: GitHub, pr: int) -> tuple[str, bytes | None]:
    doc = github.read("pulls/" + str(pr_number(pr)))
    if (
        doc["number"] != pr
        or doc["base"]["repo"]["full_name"] != REPOSITORY
        or doc["head"]["repo"]["full_name"] != REPOSITORY
    ):
        raise ValueError("Foreign pull request")
    if doc["author_association"] not in {"OWNER", "MEMBER", "COLLABORATOR"}:
        raise ValueError("Untrusted pull request author")
    if doc["state"] == "closed":
        return "closed", None
    if doc["state"] != "open" or "task07-preview" not in {x["name"] for x in doc["labels"]}:
        raise ValueError("Explicit preview label required")
    sha = doc["head"]["sha"]
    if not isinstance(sha, str) or re.fullmatch(r"[a-f0-9]{40}", sha) is None:
        raise ValueError("Invalid immutable PR head")
    content = github.read("contents/platform.yaml?ref=" + sha)
    if (
        content["type"] != "file"
        or content["path"] != "platform.yaml"
        or content["encoding"] != "base64"
        or not 0 < content["size"] <= 32768
    ):
        raise ValueError("Unsupported platform file")
    source = base64.b64decode("".join(content["content"].split()), validate=True)
    if len(source) != content["size"]:
        raise ValueError("Platform file size mismatch")
    load_spec(source)
    return "open", source


def main() -> None:
    api = from_environment()
    now = datetime.now(UTC)
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    event_name = os.environ["GITHUB_EVENT_NAME"]
    if event_name == "schedule":
        result: Any = reap(api, now)
    elif event_name in {"pull_request_target", "workflow_dispatch"}:
        pr = pr_number(
            event["number"] if event_name == "pull_request_target" else int(event["inputs"]["pr"])
        )
        state, source = platform_from_pr(GitHub(SecretStr(os.environ["GITHUB_TOKEN"])), pr)
        if state == "closed":
            existing = get(api, pr)
            result = delete(api, existing) if existing is not None else "absent"
        else:
            if source is None:
                raise RuntimeError("Missing platform specification")
            spec = load_spec(source)
            reservation = get(api, pr) or namespace(spec, pr, now)
            render(source, pr, reservation)  # Policy/schema failure must precede creation.
            result = ensure(api, spec, pr, now)["metadata"]["name"]
    else:
        raise ValueError("Unsupported lifecycle event")
    print(json.dumps({"preview_lifecycle": result, "cloud_provisioned": False}))


if __name__ == "__main__":
    main()
