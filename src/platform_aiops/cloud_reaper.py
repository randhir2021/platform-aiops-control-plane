"""Dry-run-first CloudFormation lifecycle; only a trusted operator can opt into deletion."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from platform_aiops.finops import FinOpsError

TAGS = {
    "ManagedBy": "platform-aiops-task08",
    "Repository": "randhir2021/platform-aiops-control-plane",
    "Environment": "preview",
    "Protected": "false",
}
ARN = (
    r"^arn:aws:cloudformation:ap-south-1:[0-9]{12}:stack/task08-preview-[a-z0-9-]{1,40}/"
    r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$"
)


class Frozen(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")


class Grant(Frozen):
    arn: Annotated[str, Field(pattern=ARN)]
    expires_at: str

    @model_validator(mode="after")
    def canonical_expiry(self) -> Grant:
        if utc_timestamp(self.expires_at) <= 0:
            raise FinOpsError("invalid_stack_expiry")
        return self


class ReaperPolicy(Frozen):
    region: Literal["ap-south-1"]
    account: Annotated[str, Field(pattern=r"^[0-9]{12}$")]
    grants: Annotated[tuple[Grant, ...], Field(min_length=1, max_length=20)]
    allow_execute: bool = False

    @model_validator(mode="after")
    def scoped_grants(self) -> ReaperPolicy:
        if len({g.arn for g in self.grants}) != len(self.grants) or any(
            g.arn.split(":")[4] != self.account for g in self.grants
        ):
            raise FinOpsError("invalid_stack_allowlist")
        return self


class Stack(Frozen):
    arn: Annotated[str, Field(pattern=ARN)]
    created_at: int
    updated_at: int
    status: str
    termination_protection: bool
    tags: dict[str, str]


class Inventory(Frozen):
    collected_at: int
    stacks: Annotated[tuple[Stack, ...], Field(min_length=1, max_length=20)]


class ReapPlan(Frozen):
    generated_at: int
    digest: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    candidates: tuple[str, ...]
    decisions: dict[str, str]
    dry_run: bool = True


def utc_timestamp(value: str) -> int:
    try:
        timestamp = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        raise FinOpsError("invalid_stack_expiry") from None
    if timestamp.strftime("%Y-%m-%dT%H:%M:%SZ") != value:
        raise FinOpsError("invalid_stack_expiry")
    return int(timestamp.timestamp())


def plan(policy: ReaperPolicy, inventory: Inventory, now: int) -> ReapPlan:
    if not 0 <= now - inventory.collected_at <= 300:
        raise FinOpsError("stale_stack_inventory")
    allowed = {g.arn: g for g in policy.grants}
    stacks = {s.arn: s for s in inventory.stacks}
    if len(stacks) != len(inventory.stacks) or stacks.keys() != allowed.keys():
        raise FinOpsError("incomplete_or_foreign_stack_inventory")
    decisions = {}
    candidates = []
    for arn, s in sorted(stacks.items()):
        expiry = utc_timestamp(allowed[arn].expires_at)
        if (
            any(s.tags.get(k) != v for k, v in TAGS.items())
            or s.tags.get("ExpiresAt") != allowed[arn].expires_at
        ):
            reason = "ownership_or_reviewed_expiry_mismatch"
        elif s.termination_protection:
            reason = "termination_protected"
        elif s.status not in {"CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_ROLLBACK_COMPLETE"}:
            reason = "unsafe_stack_state"
        elif (
            not 0 < s.created_at <= s.updated_at <= now or not 300 <= expiry - s.created_at <= 86400
        ):
            reason = "invalid_stack_lifetime"
        elif expiry > now:
            reason = "not_expired"
        else:
            reason = "eligible_expired"
            candidates.append(arn)
        decisions[arn] = reason
    payload = {
        "policy": policy.model_dump(mode="json"),
        "stacks": [s.model_dump(mode="json") for _, s in sorted(stacks.items())],
        "candidates": candidates,
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return ReapPlan(
        generated_at=now, digest=digest, candidates=tuple(candidates), decisions=decisions
    )


class Cloud(Protocol):
    def inventory(self, policy: ReaperPolicy, now: int) -> Inventory: ...
    def delete(self, arn: str, token: str) -> None: ...


def execute(cloud: Cloud, policy: ReaperPolicy, approved: ReapPlan, now: int) -> dict[str, str]:
    if (
        not policy.allow_execute
        or not 0 <= now - approved.generated_at <= 300
        or not approved.dry_run
    ):
        raise FinOpsError("cloud_execution_not_authorized")
    fresh = plan(policy, cloud.inventory(policy, now), now)
    if (
        fresh.digest != approved.digest
        or fresh.candidates != approved.candidates
        or fresh.decisions != approved.decisions
    ):
        raise FinOpsError("approved_plan_changed")
    result = {}
    for arn in fresh.candidates:
        cloud.delete(arn, "task08-" + approved.digest)
        result[arn] = "delete_requested_not_confirmed"
    return result


class AWSCloud:
    """Fixed regional SDK endpoint; explicit temporary credentials; no profile/IMDS fallback."""

    def __init__(self, policy: ReaperPolicy) -> None:
        import boto3  # type: ignore[import-untyped]  # Optional operator extra, not the agent image.
        from botocore.config import Config  # type: ignore[import-untyped]
        from botocore.session import Session  # type: ignore[import-untyped]

        credentials = [
            os.environ.get(k, "")
            for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN")
        ]
        if not all(credentials):
            raise FinOpsError("temporary_cloud_identity_required")
        self.policy = policy
        logging.getLogger("botocore").setLevel(logging.WARNING)
        # Disable ambient profiles/config/model paths, including the shared default session.
        session = Session(
            session_vars={
                "profile": (None, None, None, None),
                "config_file": (None, None, os.devnull, None),
                "credentials_file": (None, None, os.devnull, None),
                "data_path": (None, None, None, None),
            }
        )
        self.client = boto3.Session(botocore_session=session).client(
            "cloudformation",
            region_name=policy.region,
            endpoint_url=f"https://cloudformation.{policy.region}.amazonaws.com",
            verify=True,
            aws_access_key_id=credentials[0],
            aws_secret_access_key=credentials[1],
            aws_session_token=credentials[2],
            config=Config(
                connect_timeout=3,
                read_timeout=5,
                retries={"max_attempts": 0},
                proxies={},
                ignore_configured_endpoint_urls=True,
            ),
        )

    def inventory(self, policy: ReaperPolicy, now: int) -> Inventory:
        if policy != self.policy:
            raise FinOpsError("cloud_policy_changed")
        stacks = []
        try:
            for g in policy.grants:
                doc = self.client.describe_stacks(StackName=g.arn)
                if doc.get("NextToken") or len(doc["Stacks"]) != 1:
                    raise FinOpsError("incomplete_stack_response")
                s = doc["Stacks"][0]
                tags = s.get("Tags", [])
                if len({t["Key"] for t in tags}) != len(tags) or s["StackId"] != g.arn:
                    raise FinOpsError("foreign_stack_response")
                stacks.append(
                    Stack(
                        arn=s["StackId"],
                        created_at=int(s["CreationTime"].timestamp()),
                        updated_at=int(s.get("LastUpdatedTime", s["CreationTime"]).timestamp()),
                        status=s["StackStatus"],
                        termination_protection=s["EnableTerminationProtection"],
                        tags={t["Key"]: t["Value"] for t in tags},
                    )
                )
        except FinOpsError:
            raise
        except Exception:
            raise FinOpsError("cloud_inventory_failed") from None
        return Inventory(collected_at=now, stacks=tuple(stacks))

    def delete(self, arn: str, token: str) -> None:
        if (
            re.fullmatch(ARN, arn) is None
            or arn not in {g.arn for g in self.policy.grants}
            or not self.policy.allow_execute
            or re.fullmatch(r"task08-[a-f0-9]{64}", token) is None
        ):
            raise FinOpsError("invalid_stack_identity")
        try:
            self.client.delete_stack(StackName=arn, ClientRequestToken=token)
        except Exception:
            raise FinOpsError("cloud_delete_failed") from None


def read_model(path: Path, model: type[Frozen]) -> Any:
    data = path.read_bytes()
    if len(data) > 65536:
        raise FinOpsError("reaper_input_too_large")
    return model.model_validate_json(data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--inventory", type=Path)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--approved-plan", type=Path)
    args = parser.parse_args()
    try:
        policy: ReaperPolicy = read_model(args.policy, ReaperPolicy)
        now = int(time.time())
        if args.execute:
            if (
                not args.live
                or args.inventory is not None
                or args.approved_plan is None
                or not policy.allow_execute
            ):
                raise FinOpsError("cloud_execution_not_authorized")
            approved: ReapPlan = read_model(args.approved_plan, ReapPlan)
            result: Any = execute(AWSCloud(policy), policy, approved, now)
        else:
            if args.live == (args.inventory is not None):
                raise FinOpsError("choose_one_inventory_source")
            inventory = (
                AWSCloud(policy).inventory(policy, now)
                if args.live
                else read_model(args.inventory, Inventory)
            )
            result = plan(policy, inventory, now).model_dump(mode="json")
        print(json.dumps(result, sort_keys=True))
    except FinOpsError as error:
        parser.exit(1, json.dumps({"error": str(error)}) + "\n")
    except Exception:
        parser.exit(1, '{"error":"invalid_reaper_input_or_sdk_unavailable"}\n')


if __name__ == "__main__":
    main()
