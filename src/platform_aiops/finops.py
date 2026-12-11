"""Advisory resource sizing from bounded telemetry; no cluster-write capability."""

from __future__ import annotations

import math
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

Positive = Annotated[float, Field(ge=0, le=1e15, allow_inf_nan=False)]
MIB = 1024 * 1024


class FinOpsError(ValueError):
    """Closed failure: no recommendation or lifecycle write is authorized."""


class Point(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    timestamp: int
    cpu_millicores: Positive
    memory_bytes: Positive


class Usage(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    collected_at: int
    source_timestamp: int
    cpu_p95: Positive
    memory_p95: Positive
    memory_peak: Positive
    points: Annotated[tuple[Point, ...], Field(min_length=13, max_length=13)]


class PDBState(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    collected_at: int
    generation: Annotated[int, Field(ge=1)]
    observed_generation: Annotated[int, Field(ge=1)]
    replicas: Annotated[int, Field(ge=1, le=100)]
    healthy: Annotated[int, Field(ge=0, le=100)]
    desired_healthy: Annotated[int, Field(ge=0, le=100)]
    disruptions_allowed: Annotated[int, Field(ge=0, le=100)]
    selector: dict[str, str]
    min_available: int | str | None = None
    max_unavailable: int | str | None = None

    @model_validator(mode="after")
    def one_budget(self) -> PDBState:
        if (self.min_available is None) == (self.max_unavailable is None):
            raise FinOpsError("exactly_one_disruption_budget_required")
        return self


class SizingPolicy(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    current_cpu_millicores: Annotated[int, Field(ge=25, le=4000)] = 500
    current_memory_mib: Annotated[int, Field(ge=64, le=8192)] = 512
    min_replicas: Annotated[int, Field(ge=2, le=10)] = 2
    recent_oom: bool = False


class Recommendation(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    cpu_millicores: int
    memory_mib: int
    min_replicas: int
    cpu_forecast_millicores: float
    memory_forecast_bytes: float
    disruption_floor: int
    advisory_only: bool = True


def budget_value(value: int | str, replicas: int) -> int:
    if type(value) is int:
        if not 0 <= value <= replicas:
            raise FinOpsError("invalid_disruption_budget")
        return value
    if not isinstance(value, str) or not value.endswith("%"):
        raise FinOpsError("invalid_disruption_budget")
    number = value[:-1]
    if not number.isascii() or not number.isdecimal() or str(int(number)) != number:
        raise FinOpsError("invalid_disruption_percentage")
    percentage = int(number)
    if not 0 <= percentage <= 100:
        raise FinOpsError("invalid_disruption_percentage")
    # Kubernetes rounds UP for both minAvailable and maxUnavailable percentages.
    return math.ceil(replicas * percentage / 100)


def pdb_floor(state: PDBState, now: int, target_replicas: int) -> int:
    if not 0 <= now - state.collected_at <= 60:
        raise FinOpsError("stale_disruption_snapshot")
    if state.selector != {"app": "finops-demo"}:
        raise FinOpsError("unscoped_disruption_selector")
    if state.observed_generation != state.generation:
        raise FinOpsError("unobserved_disruption_generation")
    if state.min_available is not None:
        floor = budget_value(state.min_available, state.replicas)
    elif state.max_unavailable is not None:
        floor = state.replicas - budget_value(state.max_unavailable, state.replicas)
    else:
        raise FinOpsError("missing_disruption_budget")
    if floor < 1 or target_replicas < floor:
        raise FinOpsError("unsafe_replica_floor")
    if (
        state.healthy != state.replicas
        or state.desired_healthy != floor
        or not 1 <= state.disruptions_allowed <= state.healthy - floor
    ):
        raise FinOpsError("disruption_budget_exhausted")
    return floor


def forecast(values: list[float], p95: float) -> float:
    """A conservative 15-minute linear projection from 13 five-minute points."""
    mean_x = 6.0
    mean_y = sum(values) / len(values)
    slope = sum((i - mean_x) * (v - mean_y) for i, v in enumerate(values)) / 182
    prediction = mean_y + slope * (15 - mean_x)
    return max(p95, max(values), prediction)


def recommend(usage: Usage, pdb: PDBState, policy: SizingPolicy, now: int) -> Recommendation:
    if not 0 <= now - usage.collected_at <= 30 or not 0 <= now - usage.source_timestamp <= 90:
        raise FinOpsError("stale_resource_metrics")
    timestamps = [p.timestamp for p in usage.points]
    if timestamps != list(range(usage.collected_at - 3600, usage.collected_at + 1, 300)):
        raise FinOpsError("incomplete_resource_window")
    cpu = [p.cpu_millicores for p in usage.points]
    memory = [p.memory_bytes for p in usage.points]
    if not min(cpu) <= usage.cpu_p95 <= max(cpu) or not min(memory) <= usage.memory_p95 <= max(
        memory
    ):
        raise FinOpsError("inconsistent_resource_quantiles")
    floor = pdb_floor(pdb, now, policy.min_replicas)
    cpu_forecast = forecast(cpu, usage.cpu_p95)
    if usage.memory_peak < max(usage.memory_p95, *memory):
        raise FinOpsError("inconsistent_memory_peak")
    memory_forecast = max(usage.memory_peak, forecast(memory, usage.memory_p95))
    cpu_request = (
        math.ceil(max(25, cpu_forecast * 1.25, policy.current_cpu_millicores * 0.8) / 25) * 25
    )
    memory_request = (
        math.ceil(max(64, memory_forecast / MIB * 1.3, policy.current_memory_mib * 0.8) / 16) * 16
    )
    if policy.recent_oom:
        cpu_request = max(cpu_request, policy.current_cpu_millicores)
        memory_request = max(memory_request, policy.current_memory_mib)
    if (
        cpu_request > policy.current_cpu_millicores * 1.5
        or memory_request > policy.current_memory_mib * 1.5
    ):
        raise FinOpsError("capacity_increase_requires_manual_review")
    return Recommendation(
        cpu_millicores=cpu_request,
        memory_mib=memory_request,
        min_replicas=policy.min_replicas,
        cpu_forecast_millicores=cpu_forecast,
        memory_forecast_bytes=memory_forecast,
        disruption_floor=floor,
    )
