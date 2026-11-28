"""실험 1회 실행 (`make exp-run SCENARIO=...`).

종료 코드: 0 완료, 1 실행 실패, 2 시나리오 거부·사전 조건 적용 실패, 3 주입 해제·사전 조건·무관 변경 복원 미확인, 130 신호 중단.
변경 기록: 실행기의 모든 SSM 변경(사전 조건, 설정 변경 주입, 무관 변경, 각 복원)을 `<run>/changes.jsonl`에 기록.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any

import httpx

from aiops_experiments.loadgen.adapters.chat_api import (
    CONNECTION_LIMITS,
    DEFAULT_AGENT_ID,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_WORKSPACE_ID,
    LOW_QUOTA_WORKSPACE_ID,
    ChatApiMessageSender,
)
from aiops_experiments.loadgen.adapters.jsonl import LOAD_FILE_NAME, JsonlRecordSink
from aiops_experiments.loadgen.application.generator import LoadGenerator
from aiops_experiments.loadgen.domain.workload import MessageMix
from aiops_experiments.run_id import allocate_run_dir
from aiops_experiments.runner.adapters.change_log import CHANGE_LOG_FILE, ChangeLogFile
from aiops_experiments.runner.adapters.configuration_changes import (
    build_configuration_changes,
    check_configuration_changes,
)
from aiops_experiments.runner.adapters.ground_truth import GroundTruthFile
from aiops_experiments.runner.adapters.injectors import (
    MechanismUnavailableError,
    build_injectors,
    check_mechanisms,
    uses_low_quota_workspace,
)
from aiops_experiments.runner.adapters.observation import (
    PROMETHEUS_TARGETS,
    ComposeLogCollector,
    ManifestCollector,
    PrometheusSnapshotCollector,
    RunTraceCollector,
)
from aiops_experiments.runner.adapters.preconditions import (
    DEFAULT_SSM_ENDPOINT,
    VERIFY_TIMEOUT_SECONDS,
    SsmParameterStore,
    build_preconditions,
    check_preconditions,
)
from aiops_experiments.runner.adapters.scenario_toml import load_scenario
from aiops_experiments.runner.application.experiment import (
    ExperimentOutcome,
    ExperimentRunner,
    ExperimentStatus,
    ObservationCollector,
)
from aiops_experiments.runner.domain.scenario import Scenario, ScenarioError

EXIT_CODES = {ExperimentStatus.COMPLETED: 0, ExperimentStatus.FAILED: 1, ExperimentStatus.CANCELLED: 130}
EXIT_SCENARIO_REJECTED = 2
EXIT_CLEANUP_UNVERIFIED = 3
# usage-service 커넥션 점유 PUT은 사용 중 커넥션 반환 대기 포함 (상한: Hikari connection-timeout 30s, ADR-0012)
USAGE_ADMIN_TIMEOUT = httpx.Timeout(5.0, read=35.0)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="aiops_experiments.runner", description="단계별 장애 실험 실행")
    parser.add_argument("--scenario", type=Path, required=True)
    parser.add_argument("--phase-seconds", type=float, help="모든 단계 길이 일괄 변경(확인 실행용)")
    parser.add_argument("--rps", type=float, help="시나리오 RPS 변경")
    parser.add_argument(
        "--seed", type=int, help="부하 시드 변경(메시지 선택·무관 변경 시각). 반복 실행별 변화용"
    )
    parser.add_argument("--chat-api-url", default="http://127.0.0.1:8080")
    parser.add_argument("--llm-provider-url", default="http://127.0.0.1:8090")
    parser.add_argument("--usage-service-url", default="http://127.0.0.1:8083")
    parser.add_argument("--workspace-id", default=DEFAULT_WORKSPACE_ID)
    parser.add_argument("--agent-id", default=DEFAULT_AGENT_ID)
    parser.add_argument("--runs-dir", type=Path, default=Path("experiments/runs"))
    parser.add_argument("--ground-truth-dir", type=Path, default=Path("evaluation/ground-truth"))
    parser.add_argument("--compose-file", type=Path, default=Path("infra/compose.yaml"))
    parser.add_argument("--no-container-logs", action="store_true", help="컨테이너 로그 수집 생략")
    parser.add_argument(
        "--traces-dir", type=Path, default=Path("infra/otel/output"), help="Collector trace 출력"
    )
    parser.add_argument("--no-traces", action="store_true", help="실행별 trace 추출 생략")
    parser.add_argument("--ssm-endpoint-url", default=DEFAULT_SSM_ENDPOINT, help="사전 조건 SSM(Floci) 주소")
    parser.add_argument(
        "--precondition-timeout",
        type=float,
        default=VERIFY_TIMEOUT_SECONDS,
        help="사전 조건 반영 확인 대기(초)",
    )
    return parser.parse_args(argv)


def ground_truth_header(
    scenario: Scenario, scenario_path: Path, run_id: str, run_dir: Path
) -> dict[str, Any]:
    """정답 파일 초기 내용: 시나리오, 주입 조건, 부하(응답 대기 상한 포함), 단계 계획 시각, 구간별 겹치는 단계.

    `load.client_timeout_seconds`: 부하 생성기 응답 대기 상한. 평가기 정답 구간 유예의 근거 (docs/guides/evaluation.md §2)
    """
    return {
        "run_id": run_id,
        "scenario_id": scenario.scenario_id,
        "title": scenario.title,
        "scenario_file": str(scenario_path),
        "expected_root_cause": vars(scenario.expected_root_cause),
        "injections": [
            {
                "mechanism": i.mechanism,
                "params": dict(i.params),
                "ttl_seconds": scenario.injection_ttl_seconds(),
            }
            for i in scenario.injections
        ],
        "preconditions": [
            {"mechanism": p.mechanism, "params": dict(p.params)} for p in scenario.preconditions
        ],
        "decoys": [
            {
                "mechanism": d.mechanism,
                "offset_min_seconds": d.offset_min_seconds,
                "offset_max_seconds": d.offset_max_seconds,
                "offset_seconds": offset,
                "params": dict(d.params),
            }
            for d, offset in zip(scenario.decoys, scenario.decoy_offsets(), strict=True)
        ],
        "load": {**vars(scenario.load), "client_timeout_seconds": DEFAULT_TIMEOUT_SECONDS},
        "phases": [
            {
                "phase": phase.name.value,
                "start_offset_seconds": scenario.phase_start_seconds(phase.name),
                "duration_seconds": phase.duration_seconds,
            }
            for phase in scenario.phases
        ],
        "window_phases": scenario.window_phases(),
        "observation_dir": str(run_dir),
        "status": "running",
    }


async def execute(
    args: argparse.Namespace, scenario: Scenario, scenario_path: Path
) -> tuple[str, ExperimentOutcome]:
    run_id, run_dir = allocate_run_dir(args.runs_dir)
    truth = GroundTruthFile(
        args.ground_truth_dir / f"{run_id}.json",
        ground_truth_header(scenario, scenario_path, run_id, run_dir),
    )
    print(f"run_id={run_id} observation={run_dir} ground_truth={truth.path}", flush=True)
    try:
        return run_id, await _run_experiment(args, scenario, run_id, run_dir, truth)
    except BaseException as exc:  # 실행기 진입 전 실패(대화 생성 등). 주입 전 단계라 해제 대상 없음
        truth.update(status=ExperimentStatus.FAILED.value, error=f"setup: {exc!r}")
        raise


async def _run_experiment(
    args: argparse.Namespace, scenario: Scenario, run_id: str, run_dir: Path, truth: GroundTruthFile
) -> ExperimentOutcome:
    timeout = httpx.Timeout(DEFAULT_TIMEOUT_SECONDS)
    async with (
        httpx.AsyncClient(base_url=args.chat_api_url, timeout=timeout, limits=CONNECTION_LIMITS) as chat,
        httpx.AsyncClient(base_url=args.llm_provider_url, timeout=httpx.Timeout(5.0)) as provider,
        httpx.AsyncClient(base_url=args.usage_service_url, timeout=USAGE_ADMIN_TIMEOUT) as usage,
        httpx.AsyncClient(timeout=httpx.Timeout(5.0)) as metrics,
        httpx.AsyncClient(base_url=args.ssm_endpoint_url, timeout=httpx.Timeout(5.0)) as ssm,
    ):
        low_quota = LOW_QUOTA_WORKSPACE_ID if uses_low_quota_workspace(scenario.injections) else None
        sender = await ChatApiMessageSender.prepare(
            chat, args.workspace_id, args.agent_id, low_quota_workspace_id=low_quota
        )
        mix = MessageMix(scenario.load.seed, scenario.load.invalid_ratio)
        with JsonlRecordSink(run_dir / LOAD_FILE_NAME) as sink:
            generator = LoadGenerator(scenario.load_schedule(), mix, sender, sink)
            collectors: list[ObservationCollector] = [PrometheusSnapshotCollector(metrics, run_dir)]
            if not args.no_container_logs:
                collectors.append(ComposeLogCollector(args.compose_file, run_dir))
            if not args.no_traces:
                collectors.append(RunTraceCollector(args.traces_dir, run_dir))
            collectors.append(
                ManifestCollector(run_dir, run_id, generator, scenario.load.seed, args.chat_api_url)
            )
            injectors = build_injectors(scenario.injections, mix, provider_admin=provider, usage_admin=usage)
            metrics_urls = {
                **PROMETHEUS_TARGETS,
                "usage-service": f"{args.usage_service_url}/actuator/prometheus",
            }
            store = SsmParameterStore(ssm, ChangeLogFile(run_dir / CHANGE_LOG_FILE))
            preconditions = build_preconditions(
                scenario.preconditions,
                scenario.injections,
                ssm=ssm,
                metrics=metrics,
                metrics_urls=metrics_urls,
                verify_timeout_seconds=args.precondition_timeout,
                store=store,
            )
            changes, decoys = build_configuration_changes(
                scenario.injections,
                scenario.decoys,
                offsets=scenario.decoy_offsets(),
                store=store,
                metrics=metrics,
                metrics_urls=metrics_urls,
                preconditions=scenario.preconditions,
            )
            runner = ExperimentRunner(
                scenario,
                generator,
                [*injectors, *changes],  # 설정 변경은 관리 API 주입 뒤 (점유 요청 시점의 풀 크기 = 변경 전)
                collectors,
                truth,
                preconditions=preconditions,
                decoys=decoys,
            )
            return await runner.run()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        scenario = load_scenario(args.scenario).with_overrides(args.phase_seconds, args.rps, args.seed)
        check_mechanisms(scenario.injections)
        check_preconditions(scenario.preconditions, scenario.injections)
        check_configuration_changes(scenario.injections, scenario.decoys, scenario.preconditions)
    except (ScenarioError, MechanismUnavailableError, OSError) as exc:
        print(f"scenario rejected: {exc}", file=sys.stderr)
        return EXIT_SCENARIO_REJECTED
    try:
        run_id, outcome = asyncio.run(execute(args, scenario, args.scenario))
    except KeyboardInterrupt:
        print("interrupted before injection", file=sys.stderr)
        return EXIT_CODES[ExperimentStatus.CANCELLED]
    except Exception as exc:
        print(f"setup failed: {exc!r}", file=sys.stderr)
        return EXIT_CODES[ExperimentStatus.FAILED]
    print(f"run_id={run_id} status={outcome.status} cleanup_verified={outcome.cleanup_verified}")
    if outcome.error:
        print(f"error: {outcome.error}", file=sys.stderr)
    if not outcome.cleanup_verified:
        print(
            "injection removal NOT verified; check GET /admin/faults[/db-connection-hold] (TTL expiry pending)",
            file=sys.stderr,
        )
        return EXIT_CLEANUP_UNVERIFIED
    if not outcome.preconditions_restored:
        print("precondition restore NOT verified; check SSM parameters and target metrics", file=sys.stderr)
        return EXIT_CLEANUP_UNVERIFIED
    if not outcome.decoys_restored:
        print(
            "decoy restore NOT verified; check SSM parameters (changes.jsonl previous_value)", file=sys.stderr
        )
        return EXIT_CLEANUP_UNVERIFIED
    if outcome.precondition_failed:
        return EXIT_SCENARIO_REJECTED
    return EXIT_CODES[outcome.status]
