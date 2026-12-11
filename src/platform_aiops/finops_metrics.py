"""Read exactly scoped synthetic resource gauges through the local Prometheus API."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from platform_aiops.canary import NoRedirect
from platform_aiops.finops import FinOpsError, Point, Usage

LABELS = {"namespace": "platform-finops", "workload": "finops-demo", "container": "worker"}
SELECTOR = '{namespace="platform-finops",workload="finops-demo",container="worker"}'


class Prometheus:
    def __init__(self, port: int) -> None:
        if type(port) is not int or not 1024 <= port <= 65535:
            raise FinOpsError("invalid_loopback_metrics_port")
        self.origin = f"http://127.0.0.1:{port}"
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def _query(self, expression: str, now: int, *, ranged: bool = False) -> list[Any]:
        params = (
            {"query": expression, "end": str(now), "start": str(now - 3600), "step": "300"}
            if ranged
            else {"query": expression, "time": str(now)}
        )
        path = "/api/v1/query_range" if ranged else "/api/v1/query"
        try:
            with self.opener.open(
                self.origin + path + "?" + urlencode(params), timeout=5
            ) as response:  # noqa: S310 - Fixed numeric loopback and finite PromQL grammar.
                if response.status != 200:
                    raise FinOpsError("metrics_http_error")
                data = response.read(65537)
            if len(data) > 65536:
                raise FinOpsError("metrics_response_too_large")
            doc = json.loads(data)
            if doc["status"] != "success" or doc.get("warnings") or doc.get("infos"):
                raise FinOpsError("metrics_query_incomplete")
            if doc["data"]["resultType"] != ("matrix" if ranged else "vector"):
                raise FinOpsError("metrics_result_type")
            results = doc["data"]["result"]
            if len(results) != 1 or any(
                results[0]["metric"].get(k) != v for k, v in LABELS.items()
            ):
                raise FinOpsError("metrics_identity_or_cardinality")
            result: list[Any] = results[0]["values" if ranged else "value"]
            if not ranged and (len(result) != 2 or result[0] != now):
                raise FinOpsError("metrics_evaluation_time")
            return result
        except FinOpsError:
            raise
        except Exception:
            raise FinOpsError("metrics_transport_or_format") from None

    def collect(self, now: int) -> Usage:
        try:
            return self._collect(now)
        except FinOpsError:
            raise
        except Exception:
            raise FinOpsError("metrics_value_format") from None

    def _collect(self, now: int) -> Usage:
        cpu = "task08_cpu_millicores" + SELECTOR
        memory = "task08_memory_bytes" + SELECTOR
        cpu_p95 = self._query(f"quantile_over_time(0.95, {cpu}[1h])", now)
        memory_p95 = self._query(f"quantile_over_time(0.95, {memory}[1h])", now)
        memory_peak = self._query(f"max_over_time({memory}[1h])", now)
        cpu_source = self._query(f"timestamp({cpu})", now)
        memory_source = self._query(f"timestamp({memory})", now)
        cpu_values = self._query(cpu, now, ranged=True)
        memory_values = self._query(memory, now, ranged=True)
        for metric in (cpu, memory):
            count = self._query(f"count_over_time({metric}[1h])", now)
            if not 60 <= float(count[1]) <= 61:
                raise FinOpsError("incomplete_resource_window")
            sources = self._query(f"timestamp({metric})", now, ranged=True)
            if len(sources) != 13 or any(
                s[0] != now - 3600 + i * 300 or not 0 <= s[0] - float(s[1]) <= 90
                for i, s in enumerate(sources)
            ):
                raise FinOpsError("stale_resource_window")
        if len(cpu_values) != 13 or len(memory_values) != 13:
            raise FinOpsError("incomplete_resource_window")
        points = []
        for c, m in zip(cpu_values, memory_values, strict=True):
            if c[0] != m[0] or not float(c[0]).is_integer():
                raise FinOpsError("unaligned_resource_window")
            points.append(
                Point(timestamp=int(c[0]), cpu_millicores=float(c[1]), memory_bytes=float(m[1]))
            )
        return Usage(
            collected_at=now,
            source_timestamp=int(min(float(cpu_source[1]), float(memory_source[1]))),
            cpu_p95=float(cpu_p95[1]),
            memory_p95=float(memory_p95[1]),
            memory_peak=float(memory_peak[1]),
            points=tuple(points),
        )
