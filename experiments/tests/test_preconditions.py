from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from test_experiment import InstantSender, _scenario

from aiops_experiments.loadgen.adapters.jsonl import LOAD_FILE_NAME, JsonlRecordSink
from aiops_experiments.loadgen.application.generator import LoadGenerator
from aiops_experiments.loadgen.domain.workload import MessageMix
from aiops_experiments.runner.adapters import cli
from aiops_experiments.runner.adapters.cli import ground_truth_header
from aiops_experiments.runner.adapters.ground_truth import GroundTruthFile
from aiops_experiments.runner.adapters.injectors import MechanismUnavailableError, build_injectors
from aiops_experiments.runner.adapters.preconditions import (
    DB_MAX_POOL_SIZE,
    PARAMETER_EFFECTS,
    SsmParameterPrecondition,
    SsmParameterStore,
    build_preconditions,
    check_preconditions,
)
from aiops_experiments.runner.application.experiment import (
    ExperimentOutcome,
    ExperimentRunner,
    ExperimentStatus,
    PreconditionError,
)
from aiops_experiments.runner.domain.scenario import Injection, Precondition

SSM_URL = "http://ssm.test"
METRICS_URL = "http://usage.test/actuator/prometheus"
POOL_6 = Precondition("ssm.parameter", {"name": DB_MAX_POOL_SIZE, "value": "6"})


class InMemorySsmTarget:
    """SSM Parameter Store(AWS JSON 1.1)와 usage-service 지표 테스트 대역.

    지표 `hikaricp_connections_max` = 파라미터 값(대상 반영 모사). `reflect=False`면 지표 값 고정(미반영).
    """

    def __init__(self, value: str | None = "10", reflect: bool = True) -> None:
        self.parameters: dict[str, str] = {} if value is None else {DB_MAX_POOL_SIZE: value}
        self.reflect = reflect
        self.applied_pool = float(value) if value is not None else 10.0
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.transport = httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "usage.test":
            if self.reflect and DB_MAX_POOL_SIZE in self.parameters:
                self.applied_pool = float(self.parameters[DB_MAX_POOL_SIZE])
            body = f'hikaricp_connections_max{{application="usage-service",pool="usage-db"}} {self.applied_pool}\n'
            return httpx.Response(200, text=body)
        action = request.headers["X-Amz-Target"].removeprefix("AmazonSSM.")
        assert request.headers["Content-Type"] == "application/x-amz-json-1.1"
        payload = json.loads(request.content)
        self.calls.append((action, payload))
        if action == "GetParameter":
            if payload["Name"] not in self.parameters:
                return httpx.Response(400, json={"__type": "ParameterNotFound", "message": "not found"})
            return httpx.Response(200, json={"Parameter": {"Value": self.parameters[payload["Name"]]}})
        if action == "PutParameter":
            assert payload["Overwrite"] is True and payload["Type"] == "String"
            self.parameters[payload["Name"]] = payload["Value"]
            return httpx.Response(200, json={"Version": len(self.calls)})
        return httpx.Response(400, json={"__type": "InvalidAction"})


def _with_precondition(target: InMemorySsmTarget, action, timeout: float = 0.2):
    async def run():
        async with (
            httpx.AsyncClient(base_url=SSM_URL, transport=target.transport) as ssm,
            httpx.AsyncClient(transport=target.transport) as metrics,
        ):
            precondition = SsmParameterPrecondition(
                SsmParameterStore(ssm),
                metrics,
                DB_MAX_POOL_SIZE,
                "6",
                METRICS_URL,
                PARAMETER_EFFECTS[DB_MAX_POOL_SIZE],
                verify_timeout_seconds=timeout,
                poll_seconds=0.01,
            )
            return await action(precondition)

    return asyncio.run(run())


def test_apply_records_original_and_restore_puts_it_back() -> None:
    target = InMemorySsmTarget("10")

    async def action(precondition: SsmParameterPrecondition) -> tuple[Any, ...]:
        applied = await precondition.apply()
        verified = await precondition.verify_applied()
        restored = await precondition.restore()
        restore_verified = await precondition.verify_restored()
        return applied, verified, restored, restore_verified

    applied, verified, restored, restore_verified = _with_precondition(target, action)

    assert applied["original_value"] == "10" and applied["value"] == "6"
    assert verified["values"] == [6.0]
    assert restored["value"] == "10" and restore_verified["values"] == [10.0]
    assert [a for a, _ in target.calls] == ["GetParameter", "PutParameter", "PutParameter"]
    assert target.parameters[DB_MAX_POOL_SIZE] == "10"


def test_verify_applied_raises_when_target_does_not_reflect_value() -> None:
    target = InMemorySsmTarget("10", reflect=False)

    async def action(precondition: SsmParameterPrecondition) -> None:
        await precondition.apply()
        with pytest.raises(PreconditionError, match="hikaricp_connections_max not 6"):
            await precondition.verify_applied()

    _with_precondition(target, action, timeout=0.05)


def test_apply_refuses_when_parameter_missing_and_restore_changes_nothing() -> None:
    target = InMemorySsmTarget(None)

    async def action(precondition: SsmParameterPrecondition) -> Mapping[str, Any]:
        with pytest.raises(PreconditionError, match="not found"):
            await precondition.apply()
        await precondition.restore()
        return await precondition.verify_restored()

    assert _with_precondition(target, action)["skipped"] == "not changed"
    assert [a for a, _ in target.calls] == ["GetParameter"]


@pytest.mark.parametrize(
    ("precondition", "message"),
    [
        (Precondition("config.parameter", {"name": DB_MAX_POOL_SIZE, "value": "6"}), "unknown precondition"),
        (Precondition("ssm.parameter", {"name": DB_MAX_POOL_SIZE}), "requires params"),
        (Precondition("ssm.parameter", {"name": "/aiops/target/x", "value": "1"}), "no verification metric"),
        (Precondition("ssm.parameter", {"name": DB_MAX_POOL_SIZE, "value": "0"}), "1..50"),
        (Precondition("ssm.parameter", {"name": DB_MAX_POOL_SIZE, "value": "51"}), "1..50"),
        (Precondition("ssm.parameter", {"name": DB_MAX_POOL_SIZE, "value": True}), "1..50"),
    ],
)
def test_check_preconditions_rejects_invalid_definitions(precondition: Precondition, message: str) -> None:
    with pytest.raises(MechanismUnavailableError, match=message):
        check_preconditions([precondition], [])


def test_check_preconditions_rejects_hold_larger_than_pool_and_duplicates() -> None:
    with pytest.raises(MechanismUnavailableError, match="exceed pool size"):
        check_preconditions([POOL_6], [Injection("db.connection-hold", {"connections": 7})])
    with pytest.raises(MechanismUnavailableError, match="set twice"):
        check_preconditions([POOL_6, POOL_6], [])
    check_preconditions([POOL_6], [Injection("db.connection-hold", {"connections": 6})])


class RecordingPrecondition:
    """적용·복원 호출 순서 기록. `fail_verify`면 반영 확인 실패."""

    mechanism = "ssm.parameter"

    def __init__(self, journal: list[str], fail_verify: bool = False) -> None:
        self.journal = journal
        self.fail_verify = fail_verify

    async def apply(self) -> Mapping[str, Any]:
        self.journal.append("apply")
        return {"name": DB_MAX_POOL_SIZE, "value": "6", "original_value": "10"}

    async def verify_applied(self) -> Mapping[str, Any]:
        self.journal.append("verify_applied")
        if self.fail_verify:
            raise PreconditionError("not reflected")
        return {"values": [6.0]}

    async def restore(self) -> Mapping[str, Any]:
        self.journal.append("restore")
        return {"value": "10"}

    async def verify_restored(self) -> Mapping[str, Any]:
        self.journal.append("verify_restored")
        return {"values": [10.0]}


class JournalCollector:
    def __init__(self, journal: list[str]) -> None:
        self.journal = journal

    async def snapshot(self, boundary: int) -> None:
        self.journal.append(f"snapshot{boundary}")

    async def finalize(self, started_at: datetime, ended_at: datetime) -> Mapping[str, Any]:
        self.journal.append("finalize")
        return {}


def _run_with(
    tmp_path: Path, precondition: RecordingPrecondition
) -> tuple[ExperimentOutcome, dict[str, Any]]:
    scenario = _scenario(Injection("request.invalid-payload", {"ratio": 0.5}))
    truth = GroundTruthFile(tmp_path / "truth.json", {"scenario_id": "S01"})

    async def run() -> ExperimentOutcome:
        mix = MessageMix(scenario.load.seed)
        async with httpx.AsyncClient() as unused:  # 부하 측 메커니즘: 관리 API 미사용
            with JsonlRecordSink(tmp_path / LOAD_FILE_NAME) as sink:
                generator = LoadGenerator(scenario.load_schedule(), mix, InstantSender(), sink)
                injectors = build_injectors(
                    scenario.injections, mix, provider_admin=unused, usage_admin=unused
                )
                runner = ExperimentRunner(
                    scenario,
                    generator,
                    injectors,
                    [JournalCollector(precondition.journal)],
                    truth,
                    lead_seconds=0.0,
                    cleanup_retry_seconds=0.01,
                    preconditions=[precondition],
                )
                return await runner.run()

    outcome = asyncio.run(run())
    return outcome, json.loads(truth.path.read_text())


def test_runner_applies_before_baseline_and_restores_after_finalize(tmp_path: Path) -> None:
    journal: list[str] = []

    outcome, truth = _run_with(tmp_path, RecordingPrecondition(journal))

    assert outcome.status is ExperimentStatus.COMPLETED and outcome.preconditions_restored
    assert not outcome.precondition_failed
    assert journal[:3] == ["apply", "verify_applied", "snapshot0"]
    assert journal[-3:] == ["finalize", "restore", "verify_restored"]
    events = [e["event"] for e in truth["events"]]
    assert events.index("precondition_verified") < events.index("phase_started")
    assert events[-1] == "precondition_restored"
    assert truth["preconditions_applied"] == [
        {"mechanism": "ssm.parameter", "name": DB_MAX_POOL_SIZE, "value": "6", "original_value": "10"}
    ]
    assert truth["preconditions_restored"] is True


def test_runner_stops_before_phases_and_restores_when_precondition_not_reflected(tmp_path: Path) -> None:
    journal: list[str] = []

    outcome, truth = _run_with(tmp_path, RecordingPrecondition(journal, fail_verify=True))

    assert outcome.status is ExperimentStatus.FAILED and outcome.precondition_failed
    assert outcome.preconditions_restored
    assert journal == ["apply", "verify_applied", "finalize", "restore", "verify_restored"]
    events = [e["event"] for e in truth["events"]]
    assert "phase_started" not in events and "started_at" not in truth
    assert "PreconditionError" in truth["error"]


def test_build_preconditions_wires_ssm_and_metric_check() -> None:
    target = InMemorySsmTarget("10")

    async def run() -> list[str]:
        async with (
            httpx.AsyncClient(base_url=SSM_URL, transport=target.transport) as ssm,
            httpx.AsyncClient(transport=target.transport) as metrics,
        ):
            (built,) = build_preconditions(
                [POOL_6], [], ssm=ssm, metrics=metrics, metrics_urls={"usage-service": METRICS_URL}
            )
            await built.apply()
            await built.verify_applied()
            await built.restore()
            await built.verify_restored()
            return [a for a, _ in target.calls]

    assert asyncio.run(run()) == ["GetParameter", "PutParameter", "PutParameter"]


def test_ground_truth_header_records_preconditions(tmp_path: Path) -> None:
    scenario = replace(_scenario(), preconditions=(POOL_6,))

    header = ground_truth_header(scenario, tmp_path / "s.toml", "r-20261128-0001", tmp_path)

    assert header["preconditions"] == [
        {"mechanism": "ssm.parameter", "params": {"name": DB_MAX_POOL_SIZE, "value": "6"}}
    ]


POOL6_SCENARIO = (
    Path(__file__).resolve().parents[2] / "evaluation/scenarios/S03-db-connection-pool-exhaustion-pool6.toml"
)


def _outcome(status: ExperimentStatus, **fields: Any) -> ExperimentOutcome:
    now = datetime(2026, 11, 28)
    return ExperimentOutcome(status, now, now, cleanup_verified=True, **fields)


@pytest.mark.parametrize(
    ("outcome", "exit_code"),
    [
        (_outcome(ExperimentStatus.COMPLETED), 0),
        (_outcome(ExperimentStatus.FAILED, error="PreconditionError: x", precondition_failed=True), 2),
        (_outcome(ExperimentStatus.COMPLETED, preconditions_restored=False), 3),
        (_outcome(ExperimentStatus.FAILED, precondition_failed=True, preconditions_restored=False), 3),
    ],
    ids=["completed", "apply-failed", "restore-unverified", "apply-failed-and-restore-unverified"],
)
def test_main_maps_precondition_outcome_to_exit_code(
    monkeypatch: pytest.MonkeyPatch, outcome: ExperimentOutcome, exit_code: int
) -> None:
    async def fixed_execute(args: Any, scenario: Any, path: Path) -> tuple[str, ExperimentOutcome]:
        assert scenario.preconditions  # 사전 조건 검사 통과 후 실행 단계 진입
        return "r-20261128-0001", outcome

    monkeypatch.setattr(cli, "execute", fixed_execute)

    assert cli.main(["--scenario", str(POOL6_SCENARIO)]) == exit_code


def test_main_rejects_scenario_with_invalid_precondition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unexpected_execute(*args: Any) -> None:
        raise AssertionError("rejected scenario must not run")

    monkeypatch.setattr(cli, "execute", unexpected_execute)
    text = POOL6_SCENARIO.read_text(encoding="utf-8").replace('value = "6"', 'value = "0"')
    path = tmp_path / "S03-invalid-pool.toml"
    path.write_text(text, encoding="utf-8")

    assert cli.main(["--scenario", str(path)]) == 2
