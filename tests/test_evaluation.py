"""Fixture-based safety/rubric regressions; make eval separately proves live behavior."""

import asyncio
import json
import os
import subprocess
import threading
import time
from contextlib import nullcontext
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest
from pydantic import ValidationError

from platform_aiops import rca, triage
from platform_aiops.eval_demo import server
from platform_aiops.evaluation import CASES, MARKERS, Cause, Trial, markdown, score
from platform_aiops.llm import Gateway
from platform_aiops.rca import Analysis, Report
from platform_aiops.triage import Cluster, Evidence
from scripts import eval_local as runner
from scripts.manifests import ROOT

IMAGE = "docker.io/library/platform-aiops-demo@sha256:" + "a" * 64
RUN = "a" * 32
NAME = "eval-a" + "b" * 12
UID = "11111111-1111-1111-1111-111111111111"


def report(case: Cause) -> Report:
    text = '{"duration_ms":800.123}' if case == "latency_spike" else MARKERS[case][0]
    return Report(
        outcome="hypothesis",
        reason="model_assessment",
        analysis=Analysis(
            outcome="hypothesis",
            hypothesis="Observed symptom",
            cause=case,
            evidence_ids=["e1"],
            uncertainty="Synthetic only",
        ),
        evidence={
            "e1": Evidence(
                source="k8s://local/api/v1/namespaces/platform-aiops/pods/p/log",
                records=[{"text": text}],
                truncated=False,
            )
        },
        prompt_tokens=100,
        output_tokens=30,
    )


@pytest.mark.parametrize("case", CASES)
def test_rubric_requires_correct_uncached_cited_observation(case: Cause) -> None:
    result = report(case)
    assert score(case, result)
    assert not score(case, result.model_copy(update={"cached": True}))
    assert not score(case, result.model_copy(update={"evidence": {}}))
    assert result.analysis
    for change in (
        {"cause": "unknown"},
        {"evidence_ids": []},
        {"evidence_ids": ["e1", "e1"]},
        {"evidence_ids": ["invented"]},
    ):
        assert not score(
            case, result.model_copy(update={"analysis": result.analysis.model_copy(update=change)})
        )
    assert not score(
        case,
        result.model_copy(
            update={
                "evidence": {
                    "e1": Evidence(
                        source="k8s://local/api/v1/namespaces/platform-aiops/pods/p/log",
                        records=[{"text": "healthy"}],
                        truncated=False,
                    )
                }
            }
        ),
    )


@pytest.mark.parametrize(
    "text",
    [
        '{"duration_ms":true}',
        '{"duration_ms":12}',
        "duration_ms 800",
        "[]",
        '{"duration_ms":"800"}',
    ],
)
def test_latency_requires_a_measured_numeric_duration(text: str) -> None:
    result = report("latency_spike")
    result = result.model_copy(
        update={
            "evidence": {
                "e1": Evidence(
                    source="k8s://local/api/v1/namespaces/platform-aiops/pods/p/log",
                    records=[{"text": text}],
                    truncated=False,
                )
            }
        }
    )
    assert not score("latency_spike", result)


def test_scorecard_counts_missing_and_failed_trials_and_unknown_tokens() -> None:
    trials = [Trial(case=case, repetition=1, correct=True, cleanup=True) for case in CASES]
    assert "Acceptance: **PASS**" in markdown(trials, 1, RUN)
    assert "Acceptance: **FAIL**" in markdown(trials, 1, RUN, integrity=False)
    assert "5/10 (50.0%)" in markdown(trials, 2, RUN)
    assert "Acceptance: **FAIL**" in markdown(trials[:-1], 1, RUN)
    assert "unknown" in markdown(trials, 1, RUN)
    trials[-1] = trials[-1].model_copy(update={"cleanup": False})
    assert "Acceptance: **FAIL**" in markdown(trials, 1, RUN)
    # Duplicate successes must not replace a missing planned case.
    assert "Acceptance: **FAIL**" in markdown([trials[0]] * 5, 1, RUN)


@pytest.mark.parametrize("case", (*CASES, "healthy"))
def test_all_fault_pods_use_strict_offline_schema_and_reject_typos(case: str) -> None:
    document = runner.pod(NAME, RUN, IMAGE, case)
    executable = ROOT / ".tools/bin" / ("kubeconform.exe" if os.name == "nt" else "kubeconform")
    command = [
        str(executable),
        "-strict",
        "-schema-location",
        str(ROOT / "schemas/{{.ResourceKind}}{{.KindSuffix}}.json"),
        "-",
    ]

    def validate() -> int:
        return subprocess.run(  # noqa: S603 - Pinned offline validator, generated Pod.
            command, input=json.dumps(document), text=True, capture_output=True, check=False
        ).returncode  # noqa: S603

    assert validate() == 0
    assert document["spec"]["automountServiceAccountToken"] is False
    assert document["spec"]["containers"][0]["imagePullPolicy"] == "Never"
    assert "EVAL_MODE" not in json.dumps(document["metadata"])
    document["spec"]["containers"][0]["commmand"] = ["typo"]
    assert validate() != 0


@pytest.fixture
def state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    active = tmp_path / "active.json"
    monkeypatch.setattr(runner, "ACTIVE", active)
    active.write_text(runner.Ownership(name=NAME, run_id=RUN, uid=UID).model_dump_json())
    return active


def test_cleanup_requires_exact_owner_and_uid(state: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    current = {"metadata": {"uid": UID, "labels": {"task06-run": RUN}}}
    api = Mock()
    monkeypatch.setattr(runner, "kubectl", api)
    for change in ({"uid": "foreign"}, {"labels": {"task06-run": "foreign"}}):
        monkeypatch.setattr(
            runner, "existing", Mock(return_value={"metadata": {**current["metadata"], **change}})
        )
        with pytest.raises(RuntimeError, match="Ownership changed"):
            runner.cleanup()
        api.assert_not_called()
    monkeypatch.setattr(runner, "existing", Mock(side_effect=[current, None]))
    runner.cleanup()
    assert not state.exists()
    assert api.call_args.args == (
        "-n",
        "platform-aiops",
        "delete",
        "pod",
        NAME,
        "--wait=true",
        "--timeout=45s",
    )


def test_creation_persists_intent_before_api_failure(
    state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state.unlink()
    monkeypatch.setattr(runner, "existing", Mock(return_value=None))

    def fail(*args: str, **kwargs: str) -> None:
        saved = runner.Ownership.model_validate_json(state.read_text())
        assert saved.uid is None and saved.run_id == RUN
        raise OSError("API response lost")

    monkeypatch.setattr(runner, "kubectl", fail)
    with pytest.raises(OSError):
        runner.create(IMAGE, "oom_killed", RUN)
    assert state.exists()
    runner.cleanup()
    assert not state.exists()


@pytest.mark.parametrize("name", ["payment", "../payment", NAME + "?x", "eval-a" + "X" * 12])
def test_malformed_cleanup_record_cannot_select_arbitrary_resource(
    name: str, state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state.write_text(json.dumps({"name": name, "run_id": RUN, "uid": UID}))
    api = Mock()
    monkeypatch.setattr(runner, "existing", api)
    with pytest.raises(ValidationError):
        runner.cleanup()
    api.assert_not_called()


def test_active_evaluator_prevents_concurrent_run_and_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "DIRECTORY", tmp_path)
    monkeypatch.setattr(runner, "LOCK", tmp_path / "lock")
    with runner.exclusive():
        with pytest.raises(OSError):
            with runner.exclusive():
                pytest.fail("Concurrent evaluation acquired the lock")
    with runner.exclusive():
        pass


@pytest.mark.parametrize("error", [OSError(), RuntimeError(), ValueError(), KeyboardInterrupt()])
def test_trial_recovers_even_when_model_or_client_fails(
    error: BaseException, cluster: Cluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "ACTIVE", tmp_path / "absent.json")
    healthy, cleanup = Mock(), Mock()
    monkeypatch.setattr(runner, "healthy", healthy)
    monkeypatch.setattr(runner, "cleanup", cleanup)
    monkeypatch.setattr(runner, "create", Mock(return_value=NAME))
    monkeypatch.setattr(runner, "wait_fault", Mock())
    monkeypatch.setattr(runner, "diagnose", Mock(side_effect=error))
    if isinstance(error, KeyboardInterrupt):
        with pytest.raises(KeyboardInterrupt):
            runner.trial(IMAGE, "bad_image", 1, RUN, cluster, Mock(spec=Gateway))
    else:
        result = runner.trial(IMAGE, "bad_image", 1, RUN, cluster, Mock(spec=Gateway))
        assert not result.correct and result.failure == "trial_failed"
    assert healthy.call_count == 2
    cleanup.assert_called_once()


def test_targeted_collection_filters_other_pods_and_preserves_status(
    cluster: Cluster,
) -> None:
    async def read(tool: str, **args: object) -> Evidence:
        records = [{"name": NAME, "containers": [{"name": "payment", "ready": True}]}]
        if tool == "list_events":
            records = [
                {"object": "foreign", "message": "do not include"},
                {"object": NAME, "message": "observed"},
            ]
        if tool == "get_pod_logs":
            assert args["name"] == NAME and args["container"] == "payment"
            records = [{"text": "bounded log"}]
        return Evidence(
            source="k8s://local/api/v1/namespaces/platform-aiops/pods",
            records=records,
            truncated=False,
        )

    child = Mock(returncode=0, stdin=Mock())
    child.stdin.drain = AsyncMock()
    child.communicate = AsyncMock()
    child.wait = AsyncMock()
    with (
        patch.object(rca.asyncio, "create_subprocess_exec", AsyncMock(return_value=child)),
        patch.object(
            rca.Client, "request", AsyncMock(return_value={"protocolVersion": rca.VERSION})
        ),
        patch.object(rca.Client, "read", side_effect=read),
    ):
        result = asyncio.run(rca.collect(cluster, rca.Incident(service="payment", pod_name=NAME)))
    assert len(result) == 3 and result["e2"].records == [{"object": NAME, "message": "observed"}]
    projected = triage.project(
        "pods",
        {
            "metadata": {"name": NAME, "namespace": "platform-aiops"},
            "spec": {"env": [{"value": "never exposed"}]},
            "status": {
                "containerStatuses": [
                    {
                        "name": "payment",
                        "state": {"waiting": {"reason": "CrashLoopBackOff"}},
                        "lastState": {
                            "terminated": {"reason": "OOMKilled", "message": "never exposed"}
                        },
                    }
                ]
            },
        },
    )
    container = projected["containers"][0]
    assert container["terminated_reason"] == "OOMKilled"
    assert container["waiting_reason"] == "CrashLoopBackOff"
    assert "never exposed" not in json.dumps(projected)


def test_case_truth_and_fixture_configuration_never_enter_prompt() -> None:
    gateway = Mock(complete=Mock(side_effect=ValueError()))
    rca.analyze(
        gateway,
        "eval",
        rca.Incident(service="payment", pod_name=NAME),
        report("latency_spike").evidence,
    )
    text = gateway.complete.call_args.args[1].text
    assert "cause" in json.loads(gateway.complete.call_args.args[1].response_schema)["required"]
    assert gateway.complete.call_args.args[1].response_schema in text
    assert all(case in text for case in CASES)
    assert "expected" not in text and "EVAL_MODE" not in text and "task06-run" not in text


@pytest.mark.parametrize(
    "mode,status", [("healthy", 200), ("db_pool_exhaustion", 503), ("latency_spike", 200)]
)
def test_real_fixture_requests_exhaust_pool_and_measure_delay(
    mode: str, status: int, capsys: pytest.CaptureFixture[str]
) -> None:
    instance = server(mode, "127.0.0.1", 0)
    worker = threading.Thread(target=instance.serve_forever)
    worker.start()
    connection = HTTPConnection("127.0.0.1", instance.server_port, timeout=3)
    try:
        started = time.monotonic()
        connection.request("GET", "/checkout")
        response = connection.getresponse()
        assert response.status == status
        response.read()
        if mode == "latency_spike":
            assert time.monotonic() - started >= 0.7
    finally:
        connection.close()
        instance.shutdown()
        worker.join(timeout=3)
        instance.server_close()
    emitted = json.loads(capsys.readouterr().out)
    assert emitted["status"] == status
    if mode == "db_pool_exhaustion":
        assert "connection pool acquisition timed out" in emitted["message"]
    if mode == "latency_spike":
        assert emitted["duration_ms"] >= 700 and "latency" in emitted["message"]


def test_suite_stops_after_recovery_failure_and_exports_failure(
    tmp_path: Path, cluster: Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "DIRECTORY", tmp_path)
    monkeypatch.setattr(runner, "ROOT", ROOT)
    monkeypatch.setattr(runner, "ACTIVE", tmp_path / "absent.json")
    monkeypatch.setattr(runner, "snapshot", Mock(return_value={}))
    monkeypatch.setattr(runner, "task05_snapshot", Mock(return_value={}))
    monkeypatch.setattr(runner, "provision", Mock(return_value=cluster))
    monkeypatch.setattr(runner, "run", Mock(return_value="local-test"))
    monkeypatch.setattr(runner, "ollama", nullcontext)
    cleanup = Mock()
    monkeypatch.setattr(runner, "cleanup", cleanup)
    trial = Mock(
        return_value=Trial(
            case="oom_killed", repetition=1, correct=False, cleanup=False, failure="recovery_failed"
        )
    )
    monkeypatch.setattr(runner, "trial", trial)
    with pytest.raises(RuntimeError, match="Recovery failed"):
        runner.benchmark_owned(2)
    assert trial.call_count == 1 and cleanup.call_count == 1
    scorecards = list(tmp_path.glob("*/scorecard.md"))
    assert len(scorecards) == 1 and "Acceptance: **FAIL**" in scorecards[0].read_text()


def test_stale_ownership_requires_explicit_recovery(
    state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "DIRECTORY", tmp_path)
    monkeypatch.setattr(runner, "run", Mock(return_value="local-test"))
    cleanup = Mock()
    monkeypatch.setattr(runner, "cleanup", cleanup)
    with pytest.raises(RuntimeError, match="Unclean previous"):
        runner.benchmark_owned(2)
    cleanup.assert_not_called()
    assert state.exists()


def test_foreign_loopback_listener_receives_no_probe_or_fault() -> None:
    listener = Mock()
    listener.__enter__ = Mock(return_value=Mock(bind=Mock(side_effect=OSError("occupied"))))
    listener.__exit__ = Mock(return_value=False)
    with (
        patch.object(runner.socket, "socket", return_value=listener),
        patch.object(runner.subprocess, "Popen") as process,
        patch.object(runner, "request") as request,
    ):
        with pytest.raises(OSError):
            with runner.forward(NAME):
                pytest.fail("Foreign listener accepted")
        process.assert_not_called()
        request.assert_not_called()
