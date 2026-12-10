"""Trusted namespace lifecycle only; never used by triage/deployment agents."""

from __future__ import annotations

import json
import os
import ssl
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

from pydantic import SecretStr

from platform_aiops.canary import NoRedirect
from scripts.idp import KEY, OWNER, PREFIX, Platform, expiry, namespace, owned, pr_number


class API(Protocol):
    def request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> tuple[int, dict[str, Any]]: ...


class LocalAPI:
    def __init__(self, port: int, ca: Path, token: SecretStr) -> None:
        if type(port) is not int or not 1024 <= port <= 65535 or not token.get_secret_value():
            raise ValueError("Expected local API and injected short-lived identity")
        self.origin = f"https://127.0.0.1:{port}"
        self.token = token
        self.opener = build_opener(
            ProxyHandler({}),
            NoRedirect(),
            HTTPSHandler(context=ssl.create_default_context(cafile=str(ca))),
        )

    def request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> tuple[int, dict[str, Any]]:
        if method not in {"GET", "POST", "DELETE"} or not path.startswith("/api/v1/namespaces"):
            raise ValueError("Unsupported lifecycle operation")
        request = Request(  # noqa: S310 - Fixed numeric loopback TLS origin; no redirects/proxy.
            self.origin + path,
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Authorization": "Bearer " + self.token.get_secret_value(),
                "Content-Type": "application/json",
            },
        )
        try:
            with self.opener.open(request, timeout=10) as response:
                status, data = response.status, response.read(1048577)
        except HTTPError as error:
            status = error.code
            error.close()
            if status in {404, 409}:
                return status, {}
            raise RuntimeError(f"Lifecycle API rejected operation: HTTP {status}") from None
        if len(data) > 1048576:
            raise RuntimeError("Lifecycle API response too large")
        result: dict[str, Any] = json.loads(data)
        return status, result


def from_environment() -> LocalAPI:
    # A rotating projected identity is injected by the operator; never read ambient kubeconfig.
    with Path(os.environ["TASK07_TOKEN_FILE"]).open("rb") as stream:
        token = stream.read(16385).decode("utf-8").strip()
    if len(token) > 16384:
        raise ValueError("Invalid projected identity")
    return LocalAPI(
        int(os.environ["TASK07_API_PORT"]),
        Path(os.environ["TASK07_CA_FILE"]),
        SecretStr(token),
    )


def get(api: API, pr: int) -> dict[str, Any] | None:
    status, doc = api.request("GET", "/api/v1/namespaces/" + PREFIX + str(pr_number(pr)))
    if status == 404:
        return None
    if status != 200 or not owned(doc):
        raise RuntimeError("Namespace lookup failed or ownership changed")
    return doc


def ensure(api: API, spec: Platform, pr: int, now: datetime) -> dict[str, Any]:
    existing = get(api, pr)
    if existing is not None:
        if existing["metadata"].get("deletionTimestamp") or expiry(existing) <= now:
            raise RuntimeError("Preview expired or terminating; TTL cannot be extended")
        return existing
    if len(inventory(api)) >= 20:
        raise RuntimeError("Preview namespace limit reached")
    wanted = namespace(spec, pr, now)
    status, doc = api.request("POST", "/api/v1/namespaces", wanted)
    if status == 409:
        # A concurrent create must still meet ownership, expiry and termination checks.
        return ensure_existing(api, pr, now)
    if status != 201 or not owned(doc) or expiry(doc) != expiry(wanted):
        raise RuntimeError("Preview creation failed")
    return doc


def ensure_existing(api: API, pr: int, now: datetime) -> dict[str, Any]:
    doc = get(api, pr)
    if doc is None or doc["metadata"].get("deletionTimestamp") or expiry(doc) <= now:
        raise RuntimeError("Conflicting preview creation")
    return doc


def delete(api: API, doc: dict[str, Any]) -> str:
    expiry(doc)  # Malformed ownership/lifetime never authorizes deletion.
    m = doc["metadata"]
    if m.get("deletionTimestamp"):
        return "pending"
    if not m.get("uid") or not m.get("resourceVersion"):
        raise ValueError("Missing deletion preconditions")
    body = {
        "apiVersion": "v1",
        "kind": "DeleteOptions",
        "preconditions": {"uid": m["uid"], "resourceVersion": m["resourceVersion"]},
    }
    status, _ = api.request("DELETE", "/api/v1/namespaces/" + m["name"], body)
    if status == 404:
        return "absent"
    if status not in {200, 202}:
        raise RuntimeError("Deletion conflicted; re-read before retrying")
    # Kubernetes deletion is asynchronous. Never claim finalizers/cloud cleanup completed.
    return "requested"


def reap(api: API, now: datetime) -> dict[str, str]:
    candidates = inventory(api)
    # Validate the entire inventory first; malformed metadata must not cause partial cleanup.
    expired = [d for d in candidates if expiry(d) <= now]
    for d in expired:
        if not d["metadata"].get("uid") or not d["metadata"].get("resourceVersion"):
            raise ValueError("Missing deletion preconditions")
    return {d["metadata"]["name"]: delete(api, d) for d in expired}


def inventory(api: API) -> list[dict[str, Any]]:
    status, listing = api.request(
        "GET",
        "/api/v1/namespaces?limit=100&labelSelector="
        + KEY.replace("/", "%2F")
        + "owner%3D"
        + OWNER,
    )
    if (
        status != 200
        or listing.get("metadata", {}).get("continue")
        or len(listing.get("items", [])) > 100
    ):
        raise RuntimeError("Incomplete namespace inventory")
    candidates: list[dict[str, Any]] = listing["items"]
    for d in candidates:
        expiry(d)
    return candidates


if __name__ == "__main__":
    from datetime import UTC

    print(json.dumps(reap(from_environment(), datetime.now(UTC))))
