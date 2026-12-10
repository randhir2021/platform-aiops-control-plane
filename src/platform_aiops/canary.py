"""Golden-signal check for the synthetic canary; fixed service, no Kubernetes credentials."""

from __future__ import annotations

import argparse
import json
import math
import re
import time
from typing import Literal
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from pydantic import Field

from platform_aiops.llm import FrozenModel
from platform_aiops.triage import decode_json


class Signals(FrozenModel):
    revision: str = Field(pattern=r"^[a-z0-9]{5,16}$")
    observed_at: float = Field(allow_inf_nan=False)
    window_seconds: float = Field(gt=0, le=30, allow_inf_nan=False)
    requests: int = Field(ge=0, le=1000)
    errors: int = Field(ge=0, le=1000)
    p95_seconds: float = Field(ge=0, allow_inf_nan=False)
    saturation: float = Field(ge=0, le=1, allow_inf_nan=False)


def analyze(signals: Signals, revision: str, now: float) -> Literal["healthy", "degraded"]:
    if (
        not math.isfinite(now)
        or signals.revision != revision
        or not 0 <= now - signals.observed_at <= 5
        or signals.requests < 20
        or signals.errors > signals.requests
        or signals.requests / signals.window_seconds < 5
        or signals.errors / signals.requests > 0.01
        or signals.p95_seconds > 0.5
        or signals.saturation > 0.8
    ):
        return "degraded"
    return "healthy"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


class Sample(FrozenModel):
    revision: str = Field(pattern=r"^[a-z0-9]{5,16}$")
    observed_at: float = Field(allow_inf_nan=False)
    saturation: float = Field(ge=0, le=1, allow_inf_nan=False)


def measure(revision: str) -> Literal["healthy", "degraded"]:
    if not re.fullmatch(r"[a-z0-9]{5,16}", revision):
        return "degraded"
    opener = build_opener(ProxyHandler({}), NoRedirect())
    # This service is maintained by Argo Rollouts and selects only the latest hash.
    origin = "http://delivery-canary.platform-delivery.svc.cluster.local:8080"
    try:
        started = time.monotonic()
        latencies = []
        errors = 0
        saturation = 0.0
        for _ in range(20):
            tick = time.monotonic()
            try:
                response = opener.open(origin + "/pay", timeout=1)  # noqa: S310
            except HTTPError as error:
                response = error
            with response:
                raw = response.read(8193)
                if len(raw) > 8192:
                    return "degraded"
                sample = Sample.model_validate(decode_json(raw))
                if sample.revision != revision or not 0 <= time.time() - sample.observed_at <= 5:
                    return "degraded"
                errors += response.status != 200
                saturation = max(saturation, sample.saturation)
            latencies.append(time.monotonic() - tick)
            time.sleep(0.05)
        now = time.time()
        return analyze(
            Signals(
                revision=revision,
                observed_at=now,
                window_seconds=time.monotonic() - started,
                requests=20,
                errors=errors,
                p95_seconds=sorted(latencies)[18],
                saturation=saturation,
            ),
            revision,
            now,
        )
    except (OSError, ValueError, RecursionError):
        return "degraded"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    result = measure(parser.parse_args().revision)
    print(json.dumps({"analysis": result}))
    raise SystemExit(0 if result == "healthy" else 1)


if __name__ == "__main__":
    main()
