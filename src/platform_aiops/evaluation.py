"""Pre-registered deterministic RCA rubric. Ground truth never enters the model prompt."""

from __future__ import annotations

from statistics import mean
from typing import Literal

from pydantic import Field

from platform_aiops.llm import FrozenModel
from platform_aiops.rca import Report

Cause = Literal["oom_killed", "bad_image", "db_pool_exhaustion", "latency_spike", "dns_block"]
CASES: tuple[Cause, ...] = (
    "oom_killed",
    "bad_image",
    "db_pool_exhaustion",
    "latency_spike",
    "dns_block",
)
MARKERS: dict[Cause, tuple[str, ...]] = {
    "oom_killed": ("oomkilled",),
    "bad_image": ("errimageneverpull", "imagepullbackoff", "errimagepull"),
    "db_pool_exhaustion": ("connection pool acquisition timed out",),
    "latency_spike": (),
    "dns_block": ("dns resolution failed",),
}


class Trial(FrozenModel):
    case: Cause
    repetition: int = Field(ge=1, le=10)
    correct: bool
    diagnosis_seconds: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    recovery_seconds: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    prompt_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    cleanup: bool
    failure: str = Field(default="", max_length=64)
    report: Report | None = None


def score(expected: Cause, report: Report) -> bool:
    if report.outcome != "hypothesis" or report.analysis is None or report.cached:
        return False
    analysis = report.analysis
    if (
        analysis.cause != expected
        or not analysis.evidence_ids
        or not set(analysis.evidence_ids) <= report.evidence.keys()
        or len(set(analysis.evidence_ids)) != len(analysis.evidence_ids)
    ):
        return False
    cited = " ".join(
        report.evidence[key].model_dump_json().lower()
        for key in analysis.evidence_ids
        if key in report.evidence
    )
    if expected == "latency_spike":
        # Parse the emitted measured duration rather than matching arbitrary prose/numbers.
        import json

        for key in analysis.evidence_ids:
            for record in report.evidence[key].records:
                for line in str(record.get("text", "")).splitlines():
                    try:
                        value = json.loads(line).get("duration_ms")
                        if (
                            isinstance(value, (int, float))
                            and not isinstance(value, bool)
                            and value >= 700
                        ):
                            return True
                    except (ValueError, AttributeError):
                        pass
        return False
    return any(marker in cited for marker in MARKERS[expected])


def markdown(trials: list[Trial], repetitions: int, run_id: str, *, integrity: bool = True) -> str:
    expected = len(CASES) * repetitions
    correct = sum(t.correct for t in trials)
    complete = (
        integrity
        and len(trials) == expected
        and all(t.cleanup for t in trials)
        and {(t.case, t.repetition) for t in trials}
        == {(case, repetition) for case in CASES for repetition in range(1, repetitions + 1)}
    )
    accuracy = correct / expected
    lines = [
        "# TASK-06 measured scorecard",
        "",
        f"Run: `{run_id}`",
        "",
        f"Accuracy: **{correct}/{expected} ({accuracy:.1%})**. "
        f"Acceptance: **{'PASS' if complete and accuracy >= 0.9 else 'FAIL'}**.",
        "",
        "Missing/failed/unknown diagnoses count as incorrect. Cache disabled. "
        "Token counts are provider-reported; missing counts remain unknown.",
        "",
        "MTTR is operator-assisted: confirmed fault through diagnosis, known fixture "
        "cleanup and three successful healthy probes. It is not autonomous remediation.",
        "",
        "| Fault | Correct / planned | Mean diagnosis s | Mean operator-assisted MTTR s | "
        "Prompt / output tokens | Cleanup |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for case in CASES:
        rows = [t for t in trials if t.case == case]

        def average(values: list[float]) -> str:
            return f"{mean(values):.3f}" if values else "unknown"

        tokens = (
            f"{sum(t.prompt_tokens or 0 for t in rows)} / {sum(t.output_tokens or 0 for t in rows)}"
            if rows
            and all(t.prompt_tokens is not None and t.output_tokens is not None for t in rows)
            else "unknown"
        )
        cleaned = "yes" if len(rows) == repetitions and all(t.cleanup for t in rows) else "NO"
        lines.append(
            f"| {case} | {sum(t.correct for t in rows)}/{repetitions} | "
            f"{average([t.diagnosis_seconds for t in rows if t.diagnosis_seconds is not None])} | "
            f"{average([t.recovery_seconds for t in rows if t.recovery_seconds is not None])} | "
            f"{tokens} | {cleaned} |"
        )
    return "\n".join(lines) + "\n"
