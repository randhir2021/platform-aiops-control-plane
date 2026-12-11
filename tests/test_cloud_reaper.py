"""Local SDK transport fixtures: no AWS account is contacted or modified."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from botocore.stub import Stubber
from pydantic import ValidationError

from platform_aiops.cloud_reaper import (
    TAGS,
    AWSCloud,
    Grant,
    Inventory,
    ReaperPolicy,
    Stack,
    execute,
    plan,
)
from platform_aiops.finops import FinOpsError

NOW = 1807660800
ARN = "arn:aws:cloudformation:ap-south-1:111122223333:stack/task08-preview-demo/" + (
    "11111111-2222-3333-4444-555555555555"
)
EXPIRY = datetime.fromtimestamp(NOW - 60, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def policy(**changes: Any) -> ReaperPolicy:
    return ReaperPolicy(
        **(
            {
                "region": "ap-south-1",
                "account": "111122223333",
                "grants": (Grant(arn=ARN, expires_at=EXPIRY),),
            }
            | changes
        )
    )


def stack(**changes: Any) -> Stack:
    return Stack(
        **(
            {
                "arn": ARN,
                "created_at": NOW - 3600,
                "updated_at": NOW - 3600,
                "status": "CREATE_COMPLETE",
                "termination_protection": False,
                "tags": TAGS | {"ExpiresAt": EXPIRY},
            }
            | changes
        )
    )


def inventory(**changes: Any) -> Inventory:
    return Inventory(**({"collected_at": NOW, "stacks": (stack(),)} | changes))


def sdk(monkeypatch: pytest.MonkeyPatch, permitted: ReaperPolicy | None = None) -> AWSCloud:
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(key, "synthetic-task08-transport-fixture")
    return AWSCloud(permitted or policy())


def response(s: Stack | None = None) -> dict[str, Any]:
    s = s or stack()
    return {
        "Stacks": [
            {
                "StackId": s.arn,
                "StackName": "task08-preview-demo",
                "CreationTime": datetime.fromtimestamp(s.created_at, UTC),
                "LastUpdatedTime": datetime.fromtimestamp(s.updated_at, UTC),
                "StackStatus": s.status,
                "EnableTerminationProtection": s.termination_protection,
                "Tags": [{"Key": k, "Value": v} for k, v in s.tags.items()],
            }
        ]
    }


def test_dry_run_never_calls_delete(monkeypatch: pytest.MonkeyPatch) -> None:
    cloud = sdk(monkeypatch)
    with Stubber(cloud.client) as transport:
        transport.add_response("describe_stacks", response(), {"StackName": ARN})
        result = plan(policy(), cloud.inventory(policy(), NOW), NOW)
        assert result.dry_run and result.candidates == (ARN,)
        transport.assert_no_pending_responses()


def test_reviewed_execution_exact_arn_and_idempotency(monkeypatch: pytest.MonkeyPatch) -> None:
    permitted = policy(allow_execute=True)
    cloud = sdk(monkeypatch, permitted)
    approved = plan(permitted, inventory(), NOW)
    with Stubber(cloud.client) as transport:
        transport.add_response("describe_stacks", response(), {"StackName": ARN})
        transport.add_response(
            "delete_stack",
            {},
            {"StackName": ARN, "ClientRequestToken": "task08-" + approved.digest},
        )
        assert execute(cloud, permitted, approved, NOW) == {ARN: "delete_requested_not_confirmed"}
        transport.assert_no_pending_responses()


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"tags": TAGS}, "ownership_or_reviewed_expiry_mismatch"),
        ({"tags": TAGS | {"ExpiresAt": EXPIRY, "Protected": "true"}}, "ownership"),
        ({"termination_protection": True}, "termination_protected"),
        ({"status": "UPDATE_IN_PROGRESS"}, "unsafe_stack_state"),
        ({"created_at": NOW - 90000, "updated_at": NOW - 90000}, "invalid_stack_lifetime"),
        ({"updated_at": NOW + 1}, "invalid_stack_lifetime"),
    ],
)
def test_ineligible_stacks_are_preserved(change: dict[str, Any], reason: str) -> None:
    result = plan(policy(), inventory(stacks=(stack(**change),)), NOW)
    assert result.candidates == () and reason in result.decisions[ARN]


def test_unexpired_stack_is_preserved() -> None:
    assert not plan(policy(), inventory(collected_at=NOW - 120), NOW - 120).candidates


@pytest.mark.parametrize("collected", [NOW - 301, NOW + 1])
def test_stale_inventory_rejected(collected: int) -> None:
    with pytest.raises(FinOpsError, match="stale_stack_inventory"):
        plan(policy(), inventory(collected_at=collected), NOW)


def test_duplicate_or_foreign_inventory_rejected() -> None:
    for stacks in [(stack(), stack()), (stack(arn=ARN.replace("demo/", "other/")),)]:
        with pytest.raises(FinOpsError, match="incomplete_or_foreign"):
            plan(policy(), inventory(stacks=stacks), NOW)


@pytest.mark.parametrize("field,value", [("account", "999999999999"), ("region", "us-east-1")])
def test_identity_scope_rejected(field: str, value: str) -> None:
    with pytest.raises(ValidationError):
        policy(**{field: value})


def test_default_and_stale_execution_denied_before_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cloud = sdk(monkeypatch)
    with Stubber(cloud.client):
        with pytest.raises(FinOpsError, match="not_authorized"):
            execute(cloud, policy(), plan(policy(), inventory(), NOW), NOW)
        p = policy(allow_execute=True)
        with pytest.raises(FinOpsError, match="not_authorized"):
            execute(cloud, p, plan(p, inventory(), NOW), NOW + 301)


def test_changed_stack_blocks_all_deletes(monkeypatch: pytest.MonkeyPatch) -> None:
    p = policy(allow_execute=True)
    cloud = sdk(monkeypatch, p)
    with Stubber(cloud.client) as transport:
        transport.add_response(
            "describe_stacks", response(stack(updated_at=NOW - 1)), {"StackName": ARN}
        )
        with pytest.raises(FinOpsError, match="approved_plan_changed"):
            execute(cloud, p, plan(p, inventory(), NOW), NOW)
        transport.assert_no_pending_responses()


def test_cloud_errors_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    p = policy(allow_execute=True)
    cloud = sdk(monkeypatch, p)
    with Stubber(cloud.client) as transport:
        transport.add_client_error(
            "describe_stacks", "AccessDenied", expected_params={"StackName": ARN}
        )
        with pytest.raises(FinOpsError, match="cloud_inventory_failed"):
            cloud.inventory(p, NOW)
        transport.add_client_error("delete_stack", "AccessDenied")
        with pytest.raises(FinOpsError, match="cloud_delete_failed"):
            cloud.delete(ARN, "task08-" + "0" * 64)


def test_adapter_rejects_foreign_scope_and_default_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    cloud = sdk(monkeypatch)
    with Stubber(cloud.client):
        with pytest.raises(FinOpsError, match="invalid_stack_identity"):
            cloud.delete(ARN, "task08-" + "0" * 64)
        with pytest.raises(FinOpsError, match="cloud_policy_changed"):
            cloud.inventory(policy(allow_execute=True), NOW)
    cloud = sdk(monkeypatch, policy(allow_execute=True))
    with Stubber(cloud.client):
        with pytest.raises(FinOpsError, match="invalid_stack_identity"):
            cloud.delete(ARN.replace("demo/", "foreign/"), "task08-" + "0" * 64)


def test_sdk_ignores_endpoint_and_profile_overrides(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AWS_ENDPOINT_URL", "https://untrusted.invalid")
    monkeypatch.setenv("AWS_PROFILE", "nonexistent-profile")
    for key in ("AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE", "AWS_DATA_PATH", "AWS_CA_BUNDLE"):
        monkeypatch.setenv(key, str(tmp_path / "must-not-read"))
    cloud = sdk(monkeypatch)
    assert cloud.client.meta.endpoint_url == "https://cloudformation.ap-south-1.amazonaws.com"
    assert cloud.client.meta.config.retries["total_max_attempts"] == 1
    assert cloud.client.meta.config.proxies == {}


def test_fresh_identical_inventory_preserves_plan_idempotency() -> None:
    first = plan(policy(), inventory(), NOW)
    second = plan(policy(), inventory(collected_at=NOW + 30), NOW + 30)
    assert first.digest == second.digest and first.candidates == second.candidates


@pytest.mark.parametrize("fault", ["pagination", "foreign", "duplicate_tag", "missing_protection"])
def test_malformed_sdk_inventory_fails_closed(monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    cloud = sdk(monkeypatch)
    doc = response()
    if fault == "pagination":
        doc["NextToken"] = "not-complete"
    elif fault == "foreign":
        doc["Stacks"][0]["StackId"] = ARN.replace("demo/", "foreign/")
    elif fault == "duplicate_tag":
        doc["Stacks"][0]["Tags"].append(doc["Stacks"][0]["Tags"][0])
    else:
        del doc["Stacks"][0]["EnableTerminationProtection"]
    with Stubber(cloud.client) as transport:
        transport.add_response("describe_stacks", doc, {"StackName": ARN})
        with pytest.raises(FinOpsError):
            cloud.inventory(policy(), NOW)


def test_temporary_identity_is_mandatory(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(FinOpsError, match="temporary_cloud_identity_required"):
        AWSCloud(policy())


def test_cli_default_is_offline_dry_run(tmp_path: Path) -> None:
    from time import time

    delta = int(time()) - NOW
    p = policy()
    # Expiry is anchored to a fixed reviewed grant; shift only the synthetic fixture clock.
    expiry = datetime.fromtimestamp(NOW + delta - 60, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    p = policy(grants=(Grant(arn=ARN, expires_at=expiry),))
    inv = inventory(
        collected_at=NOW + delta,
        stacks=(
            stack(
                created_at=NOW + delta - 3600,
                updated_at=NOW + delta - 3600,
                tags=TAGS | {"ExpiresAt": expiry},
            ),
        ),
    )
    for name, model in [("policy", p), ("inventory", inv)]:
        (tmp_path / (name + ".json")).write_text(model.model_dump_json(), encoding="utf-8")
    args = [
        sys.executable,
        "-m",
        "platform_aiops.cloud_reaper",
        "--policy",
        str(tmp_path / "policy.json"),
        "--inventory",
        str(tmp_path / "inventory.json"),
    ]
    result = subprocess.run(args, capture_output=True, text=True, check=True)  # noqa: S603
    assert json.loads(result.stdout)["candidates"] == [ARN]
    result = subprocess.run(args + ["--execute"], capture_output=True, text=True)  # noqa: S603
    assert result.returncode == 1 and "not_authorized" in result.stderr
