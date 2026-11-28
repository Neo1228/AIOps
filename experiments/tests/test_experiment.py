from __future__ import annotations

import asyncio
import json
import os
import re
import signal
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from conftest import FaultAdminServer

from aiops_experiments.loadgen.adapters.jsonl import LOAD_FILE_NAME, JsonlRecordSink
from aiops_experiments.loadgen.application.generator import LoadGenerator
from aiops_experiments.loadgen.domain.record import SendResult
from aiops_experiments.loadgen.domain.workload import MessageMix, MessagePayload
from aiops_experiments.runner.adapters.ground_truth import GroundTruthFile
from aiops_experiments.runner.adapters.injectors import build_injectors
from aiops_experiments.runner.adapters.observation import ManifestCollector
from aiops_experiments.runner.application.experiment import (
    ExperimentOutcome,
    ExperimentRunner,
    ExperimentStatus,
)
from aiops_experiments.runner.domain.scenario import (
    ExpectedRootCause,
    Injection,
    LoadProfile,
    Phase,
    PhaseName,
    Scenario,
)

PHASE_SECONDS = 0.2
WINDOW_SECONDS = 0.1
HOLD_BOUNDARY = 5  # 0.5초: hold(0.4~0.6초) 도중
GROUND_TRUTH_TERMS = re.compile(
    r"S0[36]|\b(baseline|inject|hold|remove|recover)\b|provider\.latency|db\.connection-hold|admin/faults"
)
PROVIDER_LATENCY = Injection("provider.latency", {"latency_ms": 15000})
CONNECTION_HOLD = Injection("db.connection-hold", {"connections": 10})


def _scenario(injection: Injection = PROVIDER_LATENCY) -> Scenario:
    return Scenario(
        scenario_id="S06",
        title="provider slow",
        phases=tuple(Phase(name, PHASE_SECONDS) for name in PhaseName),
        injections=(injection,),
        load=LoadProfile(rps=20.0, seed=3, window_seconds=WINDOW_SECONDS),
        expected_root_cause=ExpectedRootCause("llm-provider", "slow upstream"),
    )


class InstantSender:
    async def send(self, payload: MessagePayload) -> SendResult:
        return SendResult(201, None, "req")


class FailingSender:
    """n번째 송신부터 예외. 부하 작업 실패 경로 확인용."""

    def __init__(self, fail_from: int) -> None:
        self.fail_from = fail_from
        self.calls = 0

    async def send(self, payload: MessagePayload) -> SendResult:
        self.calls += 1
        if self.calls >= self.fail_from:
            raise RuntimeError("sender broke")
        return SendResult(201, None, "req")


class BoundaryFileCollector:
    """경계마다 중립 파일 기록. on_boundary로 특정 경계에서 예외·신호 발생."""

    def __init__(self, run_dir: Path, on_boundary: Mapping[int, Any] | None = None) -> None:
        self.run_dir = run_dir
        self.on_boundary = dict(on_boundary or {})
        self.boundaries: list[int] = []

    async def snapshot(self, boundary: int) -> None:
        self.boundaries.append(boundary)
        (self.run_dir / f"b{boundary}.txt").write_text("up 1\n")
        action = self.on_boundary.get(boundary)
        if action is not None:
            action()

    async def finalize(self, started_at: datetime, ended_at: datetime) -> Mapping[str, Any]:
        return {"boundaries": len(self.boundaries)}


def _run(
    tmp_path: Path,
    server: FaultAdminServer,
    on_boundary: Mapping[int, Any] | None = None,
    sender: Any = None,
    injection: Injection = PROVIDER_LATENCY,
) -> tuple[ExperimentOutcome, Path, dict[str, Any], BoundaryFileCollector]:
    """`server`가 provider·usage-service 관리 API를 함께 대신함 (경로는 `server.paths` 기록)."""
    scenario = _scenario(injection)
    run_dir = tmp_path / "runs" / "r-20261127-0001"
    run_dir.mkdir(parents=True)
    truth = GroundTruthFile(tmp_path / "ground-truth" / "r-20261127-0001.json", {"scenario_id": "S06"})
    collector = BoundaryFileCollector(run_dir, on_boundary)

    async def run() -> ExperimentOutcome:
        mix = MessageMix(scenario.load.seed)
        async with httpx.AsyncClient(base_url=server.url) as client:
            with JsonlRecordSink(run_dir / LOAD_FILE_NAME) as sink:
                generator = LoadGenerator(scenario.load_schedule(), mix, sender or InstantSender(), sink)
                runner = ExperimentRunner(
                    scenario,
                    generator,
                    build_injectors(scenario.injections, mix, provider_admin=client, usage_admin=client),
                    [collector, ManifestCollector(run_dir, "r-20261127-0001", generator, 3, "http://chat")],
                    truth,
                    lead_seconds=0.0,
                    cleanup_retry_seconds=0.01,
                )
                return await runner.run()

    outcome = asyncio.run(run())
    return outcome, run_dir, json.loads(truth.path.read_text()), collector


def _events(truth: dict[str, Any]) -> list[str]:
    return [event["event"] for event in truth["events"]]


def test_run_executes_phases_and_removes_injection(tmp_path: Path, fault_admin: FaultAdminServer) -> None:
    outcome, run_dir, truth, collector = _run(tmp_path, fault_admin)

    assert outcome.status is ExperimentStatus.COMPLETED and outcome.cleanup_verified
    assert collector.boundaries == list(range(11))
    put = fault_admin.requests[0]
    assert put == ("PUT", {"latency_ms": 15000, "ttl_seconds": 31})
    assert fault_admin.methods().count("DELETE") == 1 and not fault_admin.active()
    assert [e["phase"] for e in truth["events"] if e["event"] == "phase_started"] == [
        p.value for p in PhaseName
    ]
    assert _events(truth).index("injection_applied") < _events(truth).index("injection_removed")
    windows = [json.loads(line)["window"] for line in (run_dir / LOAD_FILE_NAME).read_text().splitlines()]
    assert set(windows) == {f"w{i}" for i in range(1, 11)}
    assert truth["status"] == "completed" and truth["load_record_count"] == len(windows)


def test_observation_files_exclude_ground_truth_terms(tmp_path: Path, fault_admin: FaultAdminServer) -> None:
    _, run_dir, truth, _ = _run(tmp_path, fault_admin)

    observation_files = [path for path in run_dir.rglob("*") if path.is_file()]
    assert {path.name for path in observation_files} >= {LOAD_FILE_NAME, "run.json", "b0.txt"}
    for path in observation_files:
        assert not GROUND_TRUTH_TERMS.search(path.read_text()), path
    assert GROUND_TRUTH_TERMS.search(json.dumps(truth))
    assert any("injection_applied" in line for line in truth["runner_log"])
    windows = json.loads((run_dir / "run.json").read_text())["windows"]
    durations = {
        round((datetime.fromisoformat(w["end"]) - datetime.fromisoformat(w["start"])).total_seconds(), 3)
        for w in windows
    }
    assert len(windows) == 10 and durations == {WINDOW_SECONDS}


def test_run_aborts_and_removes_injection_when_load_fails(
    tmp_path: Path, fault_admin: FaultAdminServer
) -> None:
    outcome, _, truth, collector = _run(tmp_path, fault_admin, sender=FailingSender(fail_from=8))

    assert outcome.status is ExperimentStatus.FAILED and "sender broke" in (outcome.error or "")
    assert outcome.cleanup_verified and not fault_admin.active()
    assert collector.boundaries[-1] < 10
    assert truth["status"] == "failed"


def test_run_removes_injection_when_runner_fails_during_hold(
    tmp_path: Path, fault_admin: FaultAdminServer
) -> None:
    def fail() -> None:
        raise RuntimeError("collector broke")

    outcome, _, truth, _ = _run(tmp_path, fault_admin, {HOLD_BOUNDARY: fail})

    assert outcome.status is ExperimentStatus.FAILED and "collector broke" in (outcome.error or "")
    assert outcome.cleanup_verified
    assert fault_admin.methods()[-2:] == ["DELETE", "GET"] and not fault_admin.active()
    assert "cleanup_removed" in _events(truth) and truth["status"] == "failed"


def test_run_removes_injection_when_terminated_by_signal(
    tmp_path: Path, fault_admin: FaultAdminServer
) -> None:
    outcome, _, truth, collector = _run(
        tmp_path, fault_admin, {HOLD_BOUNDARY: lambda: os.kill(os.getpid(), signal.SIGTERM)}
    )

    assert outcome.status is ExperimentStatus.CANCELLED and "SIGTERM" in (outcome.error or "")
    assert outcome.cleanup_verified and not fault_admin.active()
    assert "DELETE" in fault_admin.methods()
    assert collector.boundaries == list(range(HOLD_BOUNDARY + 1))
    assert truth["status"] == "cancelled"
    assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL


def test_run_removes_injection_when_apply_fails(tmp_path: Path, fault_admin: FaultAdminServer) -> None:
    fault_admin.fail_put = True

    outcome, _, truth, _ = _run(tmp_path, fault_admin)

    assert outcome.status is ExperimentStatus.FAILED
    assert fault_admin.methods()[:2] == ["PUT", "DELETE"] and outcome.cleanup_verified
    assert "injection_applied" not in _events(truth)


def test_run_reports_unverified_cleanup_when_fault_stays_active(
    tmp_path: Path, fault_admin: FaultAdminServer
) -> None:
    fault_admin.ignore_delete = True

    outcome, _, truth, _ = _run(tmp_path, fault_admin)

    assert outcome.status is ExperimentStatus.FAILED and not outcome.cleanup_verified
    assert "cleanup_unverified" in _events(truth) and truth["cleanup_verified"] is False


def test_run_holds_connections_for_injection_window_and_releases(
    tmp_path: Path, connection_hold_admin: FaultAdminServer
) -> None:
    outcome, run_dir, truth, _ = _run(tmp_path, connection_hold_admin, injection=CONNECTION_HOLD)

    assert outcome.status is ExperimentStatus.COMPLETED and outcome.cleanup_verified
    assert connection_hold_admin.requests[0] == ("PUT", {"connections": 10, "ttl_seconds": 31})
    assert set(connection_hold_admin.paths) == {"/admin/faults/db-connection-hold"}
    assert connection_hold_admin.methods().count("DELETE") == 1 and not connection_hold_admin.active()
    assert _events(truth).index("injection_applied") < _events(truth).index("injection_removed")
    for path in (p for p in run_dir.rglob("*") if p.is_file()):
        assert not GROUND_TRUTH_TERMS.search(path.read_text()), path


def test_run_releases_connections_when_runner_fails_during_hold(
    tmp_path: Path, connection_hold_admin: FaultAdminServer
) -> None:
    def fail() -> None:
        raise RuntimeError("collector broke")

    outcome, _, truth, _ = _run(
        tmp_path, connection_hold_admin, {HOLD_BOUNDARY: fail}, injection=CONNECTION_HOLD
    )

    assert outcome.status is ExperimentStatus.FAILED and outcome.cleanup_verified
    assert connection_hold_admin.methods()[-2:] == ["DELETE", "GET"] and not connection_hold_admin.active()
    assert "cleanup_removed" in _events(truth)


def test_run_releases_connections_when_terminated_by_signal(
    tmp_path: Path, connection_hold_admin: FaultAdminServer
) -> None:
    outcome, _, truth, _ = _run(
        tmp_path,
        connection_hold_admin,
        {HOLD_BOUNDARY: lambda: os.kill(os.getpid(), signal.SIGTERM)},
        injection=CONNECTION_HOLD,
    )

    assert outcome.status is ExperimentStatus.CANCELLED and outcome.cleanup_verified
    assert "DELETE" in connection_hold_admin.methods() and not connection_hold_admin.active()
    assert truth["status"] == "cancelled"


def test_run_releases_connections_when_hold_request_fails(
    tmp_path: Path, connection_hold_admin: FaultAdminServer
) -> None:
    connection_hold_admin.fail_put = True

    outcome, _, truth, _ = _run(tmp_path, connection_hold_admin, injection=CONNECTION_HOLD)

    assert outcome.status is ExperimentStatus.FAILED and outcome.cleanup_verified
    assert connection_hold_admin.methods()[:2] == ["PUT", "DELETE"]
    assert "injection_applied" not in _events(truth)


def test_run_completes_when_remove_phase_delete_fails_once(
    tmp_path: Path, fault_admin: FaultAdminServer
) -> None:
    fault_admin.failing_deletes = 1

    outcome, _, truth, _ = _run(tmp_path, fault_admin)

    assert outcome.status is ExperimentStatus.COMPLETED and outcome.cleanup_verified
    assert "cleanup_attempt_failed" in _events(truth) and "injection_removed" in _events(truth)
