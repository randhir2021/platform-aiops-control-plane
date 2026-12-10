"""Every golden signal and absent/stale/wrong-revision evidence fails closed."""

import threading
import time
from typing import Any
from urllib.request import build_opener

import pytest
from pydantic import ValidationError

from platform_aiops.canary import Signals, analyze, measure
from platform_aiops.canary_demo import server


def healthy() -> dict[str, Any]:
    return dict(
        revision="abcdef123",
        observed_at=100.0,
        window_seconds=2.0,
        requests=20,
        errors=0,
        p95_seconds=0.1,
        saturation=0.2,
    )


def test_healthy_and_inclusive_thresholds() -> None:
    assert analyze(Signals(**healthy()), "abcdef123", 105.0) == "healthy"
    data = healthy() | dict(requests=100, errors=1, p95_seconds=0.5, saturation=0.8)
    assert analyze(Signals(**data), "abcdef123", 100.0) == "healthy"


@pytest.mark.parametrize(
    "change",
    [
        {"requests": 19},
        {"requests": 0},
        {"errors": 1},
        {"errors": 21},
        {"p95_seconds": 0.501},
        {"saturation": 0.801},
        {"window_seconds": 5.0},
        {"observed_at": 94.99},
        {"observed_at": 100.1},
        {"revision": "different"},
    ],
)
def test_each_signal_denies_promotion(change: dict[str, Any]) -> None:
    assert analyze(Signals(**(healthy() | change)), "abcdef123", 100.0) == "degraded"


@pytest.mark.parametrize(
    "change",
    [
        {"observed_at": float("nan")},
        {"p95_seconds": float("inf")},
        {"saturation": -1.0},
        {"requests": "20"},
        {"command": "promote"},
    ],
)
def test_invalid_and_nonfinite_evidence(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Signals(**(healthy() | change))


def test_missing_signals_and_invalid_revision_fail_without_promotion() -> None:
    started = time.monotonic()
    assert measure("http://attacker.test") == "degraded"
    assert time.monotonic() - started < 1


@pytest.mark.parametrize(
    "degraded,revision,expected",
    [
        (False, "abcdef123", "healthy"),
        (True, "abcdef123", "degraded"),
        (False, "different", "degraded"),
    ],
)
def test_analyzer_measures_real_http_responses(
    monkeypatch: pytest.MonkeyPatch,
    degraded: bool,
    revision: str,
    expected: str,
) -> None:
    instance = server(revision, degraded, port=0)
    worker = threading.Thread(target=instance.serve_forever)
    worker.start()
    underlying = build_opener()

    class FixtureRoute:
        def open(self, url: str, *, timeout: int) -> Any:
            assert url == "http://delivery-canary.platform-delivery.svc.cluster.local:8080/pay"
            return underlying.open(f"http://127.0.0.1:{instance.server_port}/pay", timeout=timeout)  # noqa: S310

    monkeypatch.setattr("platform_aiops.canary.build_opener", lambda *args: FixtureRoute())
    try:
        assert measure("abcdef123") == expected
    finally:
        instance.shutdown()
        instance.server_close()
        worker.join(timeout=2)
