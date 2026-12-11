"""Sizing arithmetic and disruption safety regressions using explicit telemetry."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from platform_aiops.finops import (
    MIB,
    FinOpsError,
    PDBState,
    Point,
    SizingPolicy,
    Usage,
    budget_value,
    pdb_floor,
    recommend,
)
from platform_aiops.finops_metrics import LABELS, Prometheus

NOW = 1807660800


def usage(**changes: Any) -> Usage:
    data = {
        "collected_at": NOW,
        "source_timestamp": NOW,
        "cpu_p95": 214.1,
        "memory_p95": 313.05 * MIB,
        "memory_peak": 316.0 * MIB,
        "points": tuple(
            Point(
                timestamp=NOW - 3600 + i * 300,
                cpu_millicores=100.0 + 10 * i,
                memory_bytes=(256.0 + 5 * i) * MIB,
            )
            for i in range(13)
        ),
    }
    return Usage(**(data | changes))


def pdb(**changes: Any) -> PDBState:
    return PDBState(
        **(
            {
                "collected_at": NOW,
                "generation": 1,
                "observed_generation": 1,
                "replicas": 2,
                "healthy": 2,
                "desired_healthy": 1,
                "disruptions_allowed": 1,
                "selector": {"app": "finops-demo"},
                "min_available": 1,
            }
            | changes
        )
    )


def test_forecast_and_conservative_step_limits() -> None:
    result = recommend(usage(), pdb(), SizingPolicy(), NOW)
    assert result.cpu_forecast_millicores == 250
    assert result.memory_forecast_bytes == 331 * MIB
    assert (result.cpu_millicores, result.memory_mib) == (400, 432)
    assert result.advisory_only and result.min_replicas == 2 and result.disruption_floor == 1


def test_oom_prevents_downsizing() -> None:
    result = recommend(usage(), pdb(), SizingPolicy(recent_oom=True), NOW)
    assert (result.cpu_millicores, result.memory_mib) == (500, 512)


def test_memory_peak_prevents_hiding_between_sample_spikes() -> None:
    result = recommend(usage(memory_peak=550.0 * MIB), pdb(), SizingPolicy(), NOW)
    assert result.memory_mib == 720


def test_oversized_increase_requires_manual_review() -> None:
    with pytest.raises(FinOpsError, match="manual_review"):
        recommend(usage(memory_peak=900.0 * MIB), pdb(), SizingPolicy(), NOW)


@pytest.mark.parametrize(
    "change",
    [
        {"source_timestamp": NOW - 91},
        {"source_timestamp": NOW + 1},
        {"collected_at": NOW - 31},
        {"cpu_p95": 1000.0},
        {"memory_peak": 1.0},
        {"points": usage().points[1:] + (usage().points[-1],)},
    ],
)
def test_invalid_telemetry_fails_closed(change: dict[str, Any]) -> None:
    with pytest.raises(FinOpsError):
        recommend(usage(**change), pdb(), SizingPolicy(), NOW)


@pytest.mark.parametrize(
    "change",
    [
        {"collected_at": NOW - 61},
        {"collected_at": NOW + 1},
        {"observed_generation": 2},
        {"selector": {}},
        {"selector": {"app": "other"}},
        {"healthy": 1},
        {"desired_healthy": 0},
        {"disruptions_allowed": 0},
        {"disruptions_allowed": 2},
        {"min_available": 0, "desired_healthy": 0},
        {"min_available": 2, "desired_healthy": 2},
    ],
)
def test_pdb_failures_block_proposals(change: dict[str, Any]) -> None:
    with pytest.raises(FinOpsError):
        pdb_floor(pdb(**change), NOW, 2)


def test_percentage_budgets_round_up_like_kubernetes() -> None:
    assert budget_value("50%", 3) == 2
    assert (
        pdb_floor(
            pdb(
                replicas=3, healthy=3, min_available=None, max_unavailable="30%", desired_healthy=2
            ),
            NOW,
            2,
        )
        == 2
    )
    with pytest.raises(FinOpsError, match="unsafe_replica_floor"):
        pdb_floor(pdb(replicas=1, healthy=1, min_available=None, max_unavailable="30%"), NOW, 2)
    with pytest.raises(FinOpsError, match="unsafe_replica_floor"):
        pdb_floor(pdb(replicas=4, healthy=4, min_available=3), NOW, 2)


@pytest.mark.parametrize("value", ["01%", "-1%", "101%", "１%", "1", True, -1, 3])
def test_invalid_budgets(value: Any) -> None:
    with pytest.raises(FinOpsError):
        budget_value(value, 2)


class Response:
    status = 200

    def __init__(self, document: dict[str, Any]) -> None:
        self.document = document

    def __enter__(self) -> Response:
        return self

    def __exit__(self, *args: Any) -> None:
        pass

    def read(self, limit: int) -> bytes:
        return json.dumps(self.document).encode()[:limit]


@pytest.mark.parametrize("fault", ["missing", "foreign", "warning", "nan", "time", "bad_json"])
def test_prometheus_response_failures(monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    doc: dict[str, Any] = {
        "status": "success",
        "data": {"resultType": "vector", "result": [{"metric": dict(LABELS), "value": [NOW, "1"]}]},
    }
    if fault == "missing":
        doc["data"]["result"] = []
    if fault == "foreign":
        doc["data"]["result"][0]["metric"]["namespace"] = "production"
    if fault == "warning":
        doc["warnings"] = ["partial response"]
    if fault == "nan":
        doc["data"]["result"][0]["value"][1] = "NaN"
    if fault == "time":
        doc["data"]["result"][0]["value"][0] -= 1
    if fault == "bad_json":
        doc = {}
    client = Prometheus(19090)
    monkeypatch.setattr(client.opener, "open", lambda *args, **kwargs: Response(doc))
    with pytest.raises(FinOpsError):
        client.collect(NOW)


@pytest.mark.parametrize("port", [0, 443, 65536, True, "19090"])
def test_metrics_origin_is_fixed_loopback(port: Any) -> None:
    with pytest.raises(FinOpsError):
        Prometheus(port)


@pytest.mark.parametrize("fault", [None, "nan", "gap", "stale_source", "sparse_window"])
def test_metric_window_and_value_validation(
    monkeypatch: pytest.MonkeyPatch, fault: str | None
) -> None:
    client = Prometheus(19090)

    def respond(url: str, **kwargs: Any) -> Response:
        parsed = urlsplit(url)
        assert parsed.hostname == "127.0.0.1"
        expression = parse_qs(parsed.query)["query"][0]
        ranged = parsed.path.endswith("query_range")
        memory = "memory_bytes" in expression
        points = usage().points
        if ranged:
            values = [
                [
                    p.timestamp,
                    str(
                        p.timestamp
                        if expression.startswith("timestamp(")
                        else p.memory_bytes
                        if memory
                        else p.cpu_millicores
                    ),
                ]
                for p in points
            ]
            if fault == "gap":
                values.pop(3)
            if fault == "stale_source" and expression.startswith("timestamp("):
                values[3][1] = str(float(values[3][1]) - 91)
            result = {"metric": LABELS, "values": values}
        else:
            value: float = NOW
            if expression.startswith("quantile"):
                value = usage().memory_p95 if memory else usage().cpu_p95
            if expression.startswith("max_over"):
                value = usage().memory_peak
            if expression.startswith("count_over"):
                value = 59 if fault == "sparse_window" else 60
            result = {"metric": LABELS, "value": [NOW, "NaN" if fault == "nan" else str(value)]}
        return Response(
            {
                "status": "success",
                "data": {"resultType": "matrix" if ranged else "vector", "result": [result]},
            }
        )

    monkeypatch.setattr(client.opener, "open", respond)
    if fault is None:
        assert client.collect(NOW) == usage()
    else:
        with pytest.raises(FinOpsError):
            client.collect(NOW)
