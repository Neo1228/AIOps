from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from test_experiment import InstantSender, _scenario
from test_preconditions import METRICS_URL, SSM_URL, InMemorySsmTarget, JournalCollector

from aiops_experiments.loadgen.adapters.jsonl import LOAD_FILE_NAME, JsonlRecordSink
from aiops_experiments.loadgen.application.generator import LoadGenerator
from aiops_experiments.loadgen.domain.workload import MessageMix
from aiops_experiments.runner.adapters.change_log import (
    CHANGE_LOG_FILE,
    ChangeLogFile,
    change_record,
    original_values,
    target_service_of,
)
from aiops_experiments.runner.adapters.cli import ground_truth_header, parse_args
from aiops_experiments.runner.adapters.configuration_changes import (
    STARTUP_ONLY_PARAMETERS,
    SsmParameterChangeInjector,
    SsmParameterDecoyChange,
    build_configuration_changes,
    check_configuration_changes,
)
from aiops_experiments.runner.adapters.ground_truth import GroundTruthFile
from aiops_experiments.runner.adapters.injectors import MechanismUnavailableError, build_injectors
from aiops_experiments.runner.adapters.preconditions import (
    DB_MAX_POOL_SIZE,
    PARAMETER_EFFECTS,
    SsmParameterPrecondition,
    SsmParameterStore,
)
from aiops_experiments.runner.application.experiment import (
    ExperimentOutcome,
    ExperimentRunner,
    ExperimentStatus,
    InjectionError,
)
from aiops_experiments.runner.domain.scenario import Decoy, Injection, Precondition, ScenarioError

CONTRACT = Path(__file__).resolve().parents[2] / "contracts/events/configuration-change.v1.schema.json"
LLM_TIMEOUT = "/aiops/target/llm-gateway/llm-provider-read-timeout"
TOOL_TIMEOUT = "/aiops/target/agent-orchestrator/tool-runtime-read-timeout"
CAUSE = Injection("config.parameter", {"name": DB_MAX_POOL_SIZE, "value": "2"})
HOLD_2 = Injection("db.connection-hold", {"connections": 2})
T0 = datetime(2026, 11, 29, 3, 0, tzinfo=UTC)


def _decoy(
    name: str = LLM_TIMEOUT, value: str = "11s", offset: float = 0.0, high: float | None = None
) -> Decoy:
    return Decoy("config.parameter", offset, offset if high is None else high, {"name": name, "value": value})


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


# --- 실행 전 검사 ---


@pytest.mark.parametrize(
    ("injections", "decoys", "message"),
    [
        ([CAUSE, CAUSE], [], "allows one injection"),
        ([Injection("config.parameter", {"name": DB_MAX_POOL_SIZE})], [], r"requires params \{name, value\}"),
        ([Injection("config.parameter", {"name": LLM_TIMEOUT, "value": "1s"})], [], "not applied at runtime"),
        ([Injection("config.parameter", {"name": DB_MAX_POOL_SIZE, "value": "0"})], [], "within 1..50"),
        (
            [Injection("db.connection-hold", {"connections": 3}), CAUSE],
            [],
            "exceed config.parameter pool size",
        ),
        ([CAUSE], [_decoy(DB_MAX_POOL_SIZE, "3")], "may affect the running target"),
        ([CAUSE], [_decoy(value="eleven")], "duration like 5s"),
        ([CAUSE], [_decoy(), _decoy(value="12s")], "set twice"),
        (
            [CAUSE],
            [Decoy("ssm.parameter", 0.0, 0.0, {"name": LLM_TIMEOUT, "value": "1s"})],
            "unknown decoy mechanism",
        ),
    ],
)
def test_check_configuration_changes_rejects_invalid_definitions(
    injections: list[Injection], decoys: list[Decoy], message: str
) -> None:
    with pytest.raises(MechanismUnavailableError, match=message):
        check_configuration_changes(injections, decoys)


def test_check_configuration_changes_rejects_parameter_also_set_by_precondition() -> None:
    precondition = Precondition("ssm.parameter", {"name": DB_MAX_POOL_SIZE, "value": "6"})

    with pytest.raises(MechanismUnavailableError, match="set twice"):
        check_configuration_changes([CAUSE], [], [precondition])
    check_configuration_changes([HOLD_2, CAUSE], [_decoy(), _decoy(TOOL_TIMEOUT, "6s")])


def test_decoy_parameters_are_startup_only_and_include_cause_service() -> None:
    assert DB_MAX_POOL_SIZE not in STARTUP_ONLY_PARAMETERS
    assert {target_service_of(name) for name in STARTUP_ONLY_PARAMETERS} == {
        "chat-api",
        "agent-orchestrator",
        "llm-gateway",
        "usage-service",  # reservation-ttl: 원인 변경과 같은 서비스의 무관 변경
    }


def test_scenario_rejects_decoy_outside_baseline_to_inject_range() -> None:
    base = _scenario(HOLD_2)  # 단계 길이 0.2초

    with pytest.raises(ScenarioError, match="decoy offsets"):
        type(base)(**{**vars(base), "decoys": (_decoy(offset=0.0, high=0.2),)})
    with pytest.raises(ScenarioError, match="decoy offsets"):
        type(base)(**{**vars(base), "decoys": (_decoy(offset=-0.3),)})
    with pytest.raises(ScenarioError, match="offset_min_seconds must be <="):
        _decoy(offset=0.1, high=0.0)
    assert type(base)(**{**vars(base), "decoys": (_decoy(offset=-0.2),)}).decoy_offsets() == (-0.2,)


def test_decoy_offsets_are_seed_deterministic_within_range_and_vary_by_seed() -> None:
    base = _scenario(HOLD_2)
    ranged = (_decoy(offset=-0.2, high=0.19), _decoy(TOOL_TIMEOUT, "6s", -0.2, 0.19))
    scenario = type(base)(**{**vars(base), "decoys": ranged})

    offsets = {seed: scenario.with_overrides(seed=seed).decoy_offsets() for seed in range(20)}

    assert offsets[3] == scenario.with_overrides(seed=3).decoy_offsets()  # 같은 시드 = 같은 시각
    assert all(-0.2 <= value <= 0.2 for values in offsets.values() for value in values)
    assert len(set(offsets.values())) > 1
    assert any(a != b for a, b in offsets.values())  # 무관 변경마다 독립 난수열


# --- 변경 기록 ---


def test_change_log_records_contract_fields_without_cause_marker(tmp_path: Path) -> None:
    log = ChangeLogFile(tmp_path / "run" / CHANGE_LOG_FILE)
    assert log.path.read_text() == ""  # 실행 시작 시 빈 파일

    log.record(DB_MAX_POOL_SIZE, "10", "2", 7, T0)
    log.record(LLM_TIMEOUT, "10s", "11s", 0, T0)

    lines = [json.loads(line) for line in log.path.read_text().splitlines()]
    schema = json.loads(CONTRACT.read_text())
    assert [list(line) for line in lines] == [list(schema["properties"])] * 2
    assert all(set(schema["required"]) <= set(line) for line in lines)
    assert lines[0] == {
        "changed_at": "2026-11-29T03:00:00.000+00:00",
        "target_service": "usage-service",
        "kind": "ssm-parameter",
        "key": DB_MAX_POOL_SIZE,
        "previous_value": "10",
        "new_value": "2",
        "version": 7,
        "actor": "experiment-runner",
    }
    assert lines[1]["version"] is None and lines[1]["target_service"] == "llm-gateway"


def test_target_service_of_rejects_names_outside_path_rule() -> None:
    with pytest.raises(ValueError, match="outside"):
        change_record("/other/x", None, "1", 1, T0)


def _with_store(target: InMemorySsmTarget, log: ChangeLogFile, action):
    async def run():
        async with (
            httpx.AsyncClient(base_url=SSM_URL, transport=target.transport) as ssm,
            httpx.AsyncClient(transport=target.transport) as metrics,
        ):
            return await action(SsmParameterStore(ssm, log, now=lambda: T0), metrics)

    return asyncio.run(run())


def test_precondition_apply_and_restore_are_recorded_in_change_log(tmp_path: Path) -> None:
    target = InMemorySsmTarget("10")
    log = ChangeLogFile(tmp_path / CHANGE_LOG_FILE)

    async def action(store: SsmParameterStore, metrics: httpx.AsyncClient) -> None:
        effect = PARAMETER_EFFECTS[DB_MAX_POOL_SIZE]
        precondition = SsmParameterPrecondition(store, metrics, DB_MAX_POOL_SIZE, "6", METRICS_URL, effect)
        await precondition.apply()
        await precondition.restore()

    _with_store(target, log, action)

    lines = [json.loads(line) for line in log.path.read_text().splitlines()]
    assert [(line["previous_value"], line["new_value"]) for line in lines] == [("10", "6"), ("6", "10")]


# --- 원인 변경 주입 ---


def test_cause_injector_changes_verifies_after_propagation_and_restores(tmp_path: Path) -> None:
    target = InMemorySsmTarget("10")
    log = ChangeLogFile(tmp_path / CHANGE_LOG_FILE)
    clock = FakeClock()

    async def action(store: SsmParameterStore, metrics: httpx.AsyncClient) -> list[Any]:
        effect = PARAMETER_EFFECTS[DB_MAX_POOL_SIZE]
        injector = SsmParameterChangeInjector(
            store,
            metrics,
            DB_MAX_POOL_SIZE,
            "2",
            METRICS_URL,
            effect,
            propagation_seconds=15,
            monotonic=clock,
        )
        applied = await injector.apply(120)
        pending = await injector.verify_active()
        clock.now = 30
        active = await injector.verify_active()
        await injector.remove()
        removed_pending = await injector.verify_removed()
        clock.now = 60
        removed = await injector.verify_removed()
        return [applied, pending, active, removed_pending, removed]

    applied, pending, active, removed_pending, removed = _with_store(target, log, action)

    assert applied["original_value"] == "10" and applied["value"] == "2"
    assert applied["changed_at"] == "2026-11-29T03:00:00.000+00:00" and applied["version"] > 0
    assert pending["metric"] == "pending" and active["metric"] == {"hikaricp_connections_max": [2.0]}
    assert removed_pending["metric"] == "pending" and removed["metric"] == {
        "hikaricp_connections_max": [10.0]
    }
    assert target.parameters[DB_MAX_POOL_SIZE] == "10"
    lines = [json.loads(line) for line in log.path.read_text().splitlines()]
    assert [(line["previous_value"], line["new_value"]) for line in lines] == [("10", "2"), ("2", "10")]
    assert lines[0]["version"] == applied["version"]


def test_cause_injector_fails_when_target_does_not_reflect_value(tmp_path: Path) -> None:
    target = InMemorySsmTarget("10", reflect=False)
    clock = FakeClock()

    async def action(store: SsmParameterStore, metrics: httpx.AsyncClient) -> None:
        effect = PARAMETER_EFFECTS[DB_MAX_POOL_SIZE]
        injector = SsmParameterChangeInjector(
            store,
            metrics,
            DB_MAX_POOL_SIZE,
            "2",
            METRICS_URL,
            effect,
            propagation_seconds=15,
            monotonic=clock,
        )
        await injector.apply(120)
        clock.now = 30
        await injector.verify_active()

    with pytest.raises(InjectionError, match="hikaricp_connections_max"):
        _with_store(target, ChangeLogFile(tmp_path / CHANGE_LOG_FILE), action)


def test_cause_injector_missing_parameter_raises_injection_error_and_remove_changes_nothing(
    tmp_path: Path,
) -> None:
    target = InMemorySsmTarget(None)

    async def action(store: SsmParameterStore, metrics: httpx.AsyncClient) -> Mapping[str, Any]:
        effect = PARAMETER_EFFECTS[DB_MAX_POOL_SIZE]
        injector = SsmParameterChangeInjector(store, metrics, DB_MAX_POOL_SIZE, "2", METRICS_URL, effect)
        with pytest.raises(InjectionError, match="not found"):
            await injector.apply(120)
        await injector.remove()
        return await injector.verify_removed()

    state = _with_store(target, ChangeLogFile(tmp_path / CHANGE_LOG_FILE), action)

    assert state == {"name": DB_MAX_POOL_SIZE, "skipped": "not changed"}
    assert [action for action, _ in target.calls] == ["GetParameter"]


def test_decoy_change_applies_and_restores_parameter_value(tmp_path: Path) -> None:
    target = InMemorySsmTarget("10")
    target.parameters[LLM_TIMEOUT] = "10s"
    log = ChangeLogFile(tmp_path / CHANGE_LOG_FILE)

    async def action(store: SsmParameterStore, metrics: httpx.AsyncClient) -> list[Any]:
        decoy = SsmParameterDecoyChange(store, LLM_TIMEOUT, "11s", 0.5)
        applied = await decoy.apply()
        verified = await decoy.verify_applied()
        restored = await decoy.restore()
        return [applied, verified, restored, await decoy.verify_restored()]

    applied, verified, restored, restore_verified = _with_store(target, log, action)

    assert applied["original_value"] == "10s" and verified == {"name": LLM_TIMEOUT, "value": "11s"}
    assert restored["value"] == "10s" and restore_verified["value"] == "10s"
    assert target.parameters[LLM_TIMEOUT] == "10s"
    assert len(log.path.read_text().splitlines()) == 2


def test_build_configuration_changes_returns_cause_injector_and_decoys(tmp_path: Path) -> None:
    async def run() -> tuple[list[Any], list[Any]]:
        async with httpx.AsyncClient() as client:
            store = SsmParameterStore(client)
            return build_configuration_changes(
                [HOLD_2, CAUSE],
                [_decoy(offset=-1.0, high=1.0), _decoy(TOOL_TIMEOUT, "6s", 0.5)],
                offsets=[0.3, 0.5],
                store=store,
                metrics=client,
                metrics_urls={"usage-service": METRICS_URL},
            )

    causes, decoys = asyncio.run(run())

    assert [type(c).__name__ for c in causes] == ["SsmParameterChangeInjector"]
    assert [d.offset_seconds for d in decoys] == [0.3, 0.5]


# --- 실행기 무관 변경 ---


class RecordingDecoy:
    mechanism = "config.parameter"

    def __init__(self, journal: list[str], offset_seconds: float, fail_apply: bool = False) -> None:
        self.journal = journal
        self.offset_seconds = offset_seconds
        self.fail_apply = fail_apply

    async def apply(self) -> Mapping[str, Any]:
        self.journal.append(f"decoy_apply{self.offset_seconds}")
        if self.fail_apply:
            raise InjectionError("put failed")
        return {"name": LLM_TIMEOUT, "value": "11s", "original_value": "10s", "version": 3}

    async def verify_applied(self) -> Mapping[str, Any]:
        return {"value": "11s"}

    async def restore(self) -> Mapping[str, Any]:
        self.journal.append(f"decoy_restore{self.offset_seconds}")
        return {"value": "10s"}

    async def verify_restored(self) -> Mapping[str, Any]:
        return {"value": "10s"}


def _run_with_decoys(
    tmp_path: Path, decoys: list[RecordingDecoy]
) -> tuple[ExperimentOutcome, dict[str, Any]]:
    scenario = _scenario(Injection("request.invalid-payload", {"ratio": 0.5}))
    truth = GroundTruthFile(tmp_path / "truth.json", {"scenario_id": "S10"})
    journal = decoys[0].journal

    async def run() -> ExperimentOutcome:
        mix = MessageMix(scenario.load.seed)
        async with httpx.AsyncClient() as unused:
            with JsonlRecordSink(tmp_path / LOAD_FILE_NAME) as sink:
                generator = LoadGenerator(scenario.load_schedule(), mix, InstantSender(), sink)
                runner = ExperimentRunner(
                    scenario,
                    generator,
                    build_injectors(scenario.injections, mix, provider_admin=unused, usage_admin=unused),
                    [JournalCollector(journal)],
                    truth,
                    lead_seconds=0.0,
                    cleanup_retry_seconds=0.01,
                    decoys=decoys,
                )
                return await runner.run()

    return asyncio.run(run()), json.loads(truth.path.read_text())


def test_runner_applies_decoys_at_offsets_from_inject_and_restores_after_finalize(tmp_path: Path) -> None:
    journal: list[str] = []

    outcome, truth = _run_with_decoys(tmp_path, [RecordingDecoy(journal, 0.1), RecordingDecoy(journal, -0.1)])

    assert outcome.status is ExperimentStatus.COMPLETED and outcome.decoys_restored
    events = truth["events"]
    names = [event["event"] for event in events]
    inject = next(e for e in events if e["event"] == "phase_started" and e["phase"] == "inject")
    applied = [e for e in events if e["event"] == "decoy_applied"]
    assert [e["offset_seconds"] for e in applied] == [-0.1, 0.1]  # 예정 시각 순
    assert applied[0]["at"] <= inject["at"] <= applied[1]["at"]
    assert names.index("decoy_restored") > names.index("load_drain_started")
    assert journal.index("finalize") < journal.index("decoy_restore0.1") < journal.index("decoy_restore-0.1")
    assert [d["offset_seconds"] for d in truth["decoys_applied"]] == [-0.1, 0.1]
    assert truth["decoys_restored"] is True


def test_runner_fails_and_restores_attempted_decoy_when_apply_fails(tmp_path: Path) -> None:
    journal: list[str] = []

    outcome, truth = _run_with_decoys(tmp_path, [RecordingDecoy(journal, 0.0, fail_apply=True)])

    assert outcome.status is ExperimentStatus.FAILED and not outcome.precondition_failed
    assert "put failed" in (outcome.error or "")
    assert journal[-1] == "decoy_restore0.0" and outcome.decoys_restored
    assert outcome.cleanup_verified and "decoys_applied" not in truth


def test_ground_truth_header_records_decoys(tmp_path: Path) -> None:
    base = _scenario(HOLD_2)
    decoys = (_decoy(offset=-0.1, high=0.1),)
    scenario = type(base)(**{**vars(base), "injections": (HOLD_2, CAUSE), "decoys": decoys})

    header = ground_truth_header(scenario, Path("S10.toml"), "r-20261129-0001", tmp_path)

    json.dumps(header)
    assert header["decoys"] == [
        {
            "mechanism": "config.parameter",
            "offset_min_seconds": -0.1,
            "offset_max_seconds": 0.1,
            "offset_seconds": scenario.decoy_offsets()[0],
            "params": {"name": LLM_TIMEOUT, "value": "11s"},
        }
    ]
    assert -0.1 <= header["decoys"][0]["offset_seconds"] <= 0.1
    assert header["injections"][1]["params"] == {"name": DB_MAX_POOL_SIZE, "value": "2"}


# --- SSM 복원 독립 확인 (run_batch.sh) ---


def _restore_check_tool():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "ssm_restore_check", Path(__file__).resolve().parents[1] / "tools/ssm_restore_check.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_original_values_take_first_previous_value_per_key() -> None:
    records = [
        change_record(DB_MAX_POOL_SIZE, "10", "2", 5, T0),
        change_record(LLM_TIMEOUT, "10s", "11s", 2, T0),
        change_record(DB_MAX_POOL_SIZE, "2", "10", 6, T0),
    ]

    assert original_values(records) == {DB_MAX_POOL_SIZE: "10", LLM_TIMEOUT: "10s"}


def test_ssm_restore_check_exits_3_when_parameter_differs_from_pre_run_value(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    tool = _restore_check_tool()
    log = ChangeLogFile(tmp_path / "r-1" / CHANGE_LOG_FILE)
    log.record(DB_MAX_POOL_SIZE, "10", "2", 5, T0)
    log.record(LLM_TIMEOUT, "10s", "11s", 2, T0)
    current = {DB_MAX_POOL_SIZE: "10", LLM_TIMEOUT: "11s"}

    async def fake_current(endpoint: str, names: list[str]) -> dict[str, str | None]:
        return {name: current[name] for name in names}

    monkeypatch.setattr(tool, "current_values", fake_current)

    assert tool.main(["--runs-dir", str(tmp_path), "r-1"]) == 3
    assert f"{LLM_TIMEOUT}\t10s\t11s\tchanged" in capsys.readouterr().out
    current[LLM_TIMEOUT] = "10s"
    assert tool.main(["--runs-dir", str(tmp_path), "r-1"]) == 0
    assert tool.main(["--runs-dir", str(tmp_path), "r-without-log"]) == 0


def test_seed_override_changes_load_seed_and_decoy_offsets() -> None:
    base = _scenario(HOLD_2)
    scenario = type(base)(**{**vars(base), "decoys": (_decoy(offset=-0.2, high=0.19),)})

    args = parse_args(["--scenario", "S10.toml", "--seed", "7"])
    overridden = scenario.with_overrides(seed=args.seed)

    assert args.seed == 7 and overridden.load.seed == 7
    assert scenario.with_overrides(seed=None).load.seed == scenario.load.seed
