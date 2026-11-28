"""단계별 실험 실행: baseline → inject → hold → remove → recover.

- 부하는 전체 단계에 걸쳐 열린 루프로 실행. 관측 구간은 단계와 무관한 고정 길이
- 관측 스냅숏은 구간 경계(고정 주기)마다, 주입·해제·확인 사건과 단계 시각은 정답 기록 한정 (AGENTS.md R4)
- 부하 작업 실패 시 즉시 중단(단계 진행 중 부하 없는 관측 방지)
- 주입 해제 보장: 주입 시도 시점부터 정리 대상 등록, `finally`에서 단계 진행 중단 후 미해제 주입 해제·확인.
  SIGINT·SIGTERM은 실행 작업 취소로 변환 → 같은 `finally` 경로. 강제 종료(SIGKILL)는 주입 TTL 만료로 해제 (R6)
- 사전 조건: baseline 전 적용·반영 확인(실패 시 단계 진행 없이 중단), 관측 수집 종료 후 원래 값 복원·확인.
  적용 시도 시점부터 복원 대상 등록. 복원을 관측 수집 뒤에 두는 이유: 복원 흔적(설정 변경 로그)의 관측 구간 혼입 방지
- 무관 변경(decoy): 단계 진행과 별도 작업으로 inject 시작 + offset에 적용(단계 동작 대기와 무관한 예정 시각),
  관측 수집 종료 후 사전 조건보다 먼저 복원(적용 역순). 적용 실패는 실행 실패(정리 경로)
"""

from __future__ import annotations

import asyncio
import signal
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol

from aiops_experiments.loadgen.application.generator import Clock, LoadGenerator, SystemClock, sleep_until
from aiops_experiments.runner.domain.scenario import Phase, PhaseName, Scenario

_PHASE_ACTION, _SNAPSHOT_ACTION = 0, 1  # 같은 시각이면 단계 동작 먼저(주입 시각 지연 방지)

HANDLED_SIGNALS = (signal.SIGINT, signal.SIGTERM)


class InjectionError(RuntimeError):
    pass


class PreconditionError(RuntimeError):
    pass


class Injector(Protocol):
    mechanism: str

    async def apply(self, ttl_seconds: int) -> Mapping[str, Any]: ...

    async def verify_active(self) -> Mapping[str, Any]:
        """주입 유지 확인. 비활성이면 InjectionError."""
        ...

    async def remove(self) -> None: ...

    async def verify_removed(self) -> Mapping[str, Any]:
        """해제 확인. 활성이면 InjectionError."""
        ...


class Precondition(Protocol):
    mechanism: str

    async def apply(self) -> Mapping[str, Any]:
        """설정 변경. 반환값에 원래 값 포함(정답 기록). 실패 시 PreconditionError."""
        ...

    async def verify_applied(self) -> Mapping[str, Any]:
        """대상 반영 확인. 미반영이면 PreconditionError."""
        ...

    async def restore(self) -> Mapping[str, Any]: ...

    async def verify_restored(self) -> Mapping[str, Any]:
        """원래 값 반영 확인. 미반영이면 PreconditionError."""
        ...


class DecoyChange(Protocol):
    """무관 변경. offset_seconds = inject 단계 시작 기준 적용 시각. 실패 시 InjectionError."""

    mechanism: str
    offset_seconds: float

    async def apply(self) -> Mapping[str, Any]: ...

    async def verify_applied(self) -> Mapping[str, Any]: ...

    async def restore(self) -> Mapping[str, Any]: ...

    async def verify_restored(self) -> Mapping[str, Any]: ...


class ObservationCollector(Protocol):
    async def snapshot(self, boundary: int) -> None:
        """단계 경계 스냅숏. boundary 0 = 첫 단계 시작, len(phases) = 마지막 단계 종료."""
        ...

    async def finalize(self, started_at: datetime, ended_at: datetime) -> Mapping[str, Any]:
        """실행 종료 후 수집. 반환값은 정답 쪽 기록."""
        ...


class GroundTruthRecorder(Protocol):
    def record(self, event: str, **detail: Any) -> None: ...

    def update(self, **fields: Any) -> None: ...


class ExperimentStatus(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class ExperimentOutcome:
    status: ExperimentStatus
    started_at: datetime
    ended_at: datetime
    cleanup_verified: bool
    error: str | None = None
    precondition_failed: bool = False
    preconditions_restored: bool = True
    decoys_restored: bool = True


class ExperimentRunner:
    def __init__(
        self,
        scenario: Scenario,
        load_generator: LoadGenerator,
        injectors: Sequence[Injector],
        collectors: Sequence[ObservationCollector],
        ground_truth: GroundTruthRecorder,
        clock: Clock | None = None,
        lead_seconds: float = 0.5,
        cleanup_attempts: int = 3,
        cleanup_retry_seconds: float = 1.0,
        preconditions: Sequence[Precondition] = (),
        decoys: Sequence[DecoyChange] = (),
    ) -> None:
        self._scenario = scenario
        self._load = load_generator
        self._injectors = tuple(injectors)
        self._collectors = tuple(collectors)
        self._truth = ground_truth
        self._clock = clock or SystemClock()
        self._lead_seconds = lead_seconds
        self._cleanup_attempts = cleanup_attempts
        self._cleanup_retry_seconds = cleanup_retry_seconds
        self._attempted: list[Injector] = []
        self._removed: set[int] = set()
        self._accepting_signals = True
        self._preconditions = tuple(preconditions)
        self._applied_preconditions: list[Precondition] = []
        self._decoys = tuple(sorted(decoys, key=lambda decoy: decoy.offset_seconds))
        self._applied_decoys: list[DecoyChange] = []

    async def run(self) -> ExperimentOutcome:
        task = asyncio.current_task()
        assert task is not None
        received: list[str] = []
        installed = self._install_signal_handlers(task, received)
        status, error, precondition_failed = ExperimentStatus.FAILED, None, False
        started_at = self._clock.utc_now()
        load_task: asyncio.Task[None] | None = None
        timeline_task: asyncio.Task[None] | None = None
        decoy_task: asyncio.Task[None] | None = None
        try:
            await self._apply_preconditions()
            start = self._clock.monotonic() + self._lead_seconds
            await sleep_until(self._clock, start)
            started_at = self._clock.utc_now()
            self._truth.update(started_at=started_at.isoformat(timespec="milliseconds"))
            load_task = asyncio.create_task(self._load.run(start))
            timeline_task = asyncio.create_task(self._run_timeline(start))
            children = {load_task, timeline_task}
            if self._decoys:
                decoy_task = asyncio.create_task(self._run_decoys(start))
                children.add(decoy_task)
            await asyncio.wait(children, return_when=asyncio.FIRST_EXCEPTION)
            for child in (timeline_task, decoy_task, load_task):
                if child is None:
                    continue
                if child.done() and (failure := child.exception()) is not None:
                    raise failure
            status = ExperimentStatus.COMPLETED
        except asyncio.CancelledError:
            task.uncancel()
            status, error = ExperimentStatus.CANCELLED, f"cancelled by {','.join(received) or 'caller'}"
        except PreconditionError as exc:  # 단계 진행 전 중단, 복원은 finally
            error, precondition_failed = f"{type(exc).__name__}: {exc}", True
        except Exception as exc:  # 실행 실패도 정리 경로 진입
            error = f"{type(exc).__name__}: {exc}"
        finally:
            self._accepting_signals = False  # 정리 중 신호의 정리 작업 취소 방지
            for stage in (timeline_task, decoy_task):
                if stage is not None and not stage.done():
                    stage.cancel()  # 정리 뒤 주입·변경 재적용 방지: 단계 진행 먼저 중단
                    await asyncio.gather(stage, return_exceptions=True)
            if error:
                self._truth.record("run_aborted", status=status.value, error=error)
            cleanup_verified = await self._cleanup()
            if load_task is not None:
                if not load_task.done():
                    load_task.cancel()
                await asyncio.gather(load_task, return_exceptions=True)
            ended_at = self._clock.utc_now()
            observation = await self._finalize_collectors(started_at, ended_at)
            decoys_restored = await self._restore_all(self._applied_decoys, "decoy")
            preconditions_restored = await self._restore_all(self._applied_preconditions, "precondition")
            self._remove_signal_handlers(installed)
            self._truth.update(
                status=status.value,
                error=error,
                ended_at=ended_at.isoformat(timespec="milliseconds"),
                cleanup_verified=cleanup_verified,
                preconditions_restored=preconditions_restored,
                decoys_restored=decoys_restored,
                load_payload_counts={w: dict(c) for w, c in self._load.payload_counts.items()},
                load_record_count=self._load.record_count,
                observation=observation,
            )
        return ExperimentOutcome(
            status,
            started_at,
            ended_at,
            cleanup_verified,
            error,
            precondition_failed,
            preconditions_restored,
            decoys_restored,
        )

    async def _apply_preconditions(self) -> None:
        records: list[dict[str, Any]] = []
        for precondition in self._preconditions:
            self._applied_preconditions.append(precondition)  # 요청 실패여도 변경 가능 → 복원 대상
            applied = dict(await precondition.apply())
            self._truth.record("precondition_applied", mechanism=precondition.mechanism, response=applied)
            records.append({"mechanism": precondition.mechanism, **applied})
            self._truth.update(preconditions_applied=records)  # 원래 값 포함, 복원 근거
            state = await precondition.verify_applied()
            self._truth.record("precondition_verified", mechanism=precondition.mechanism, state=state)

    async def _run_decoys(self, start: float) -> None:
        inject_offset = self._scenario.phase_start_seconds(PhaseName.INJECT)
        records: list[dict[str, Any]] = []
        for decoy in self._decoys:
            await sleep_until(self._clock, start + inject_offset + decoy.offset_seconds)
            self._applied_decoys.append(decoy)  # 요청 실패여도 변경 가능 → 복원 대상
            applied = dict(await decoy.apply())
            self._truth.record(
                "decoy_applied",
                mechanism=decoy.mechanism,
                offset_seconds=decoy.offset_seconds,
                response=applied,
            )
            records.append({"mechanism": decoy.mechanism, "offset_seconds": decoy.offset_seconds, **applied})
            self._truth.update(decoys_applied=records)  # 원래 값 포함, 복원 근거
            state = await decoy.verify_applied()
            self._truth.record("decoy_verified", mechanism=decoy.mechanism, state=state)

    async def _restore_all(self, applied: Sequence[Precondition | DecoyChange], kind: str) -> bool:
        restored = True
        for change in reversed(applied):
            restored = await self._restore_with_retry(change, kind) and restored
        return restored

    async def _restore_with_retry(self, change: Precondition | DecoyChange, kind: str) -> bool:
        """kind: 정답 기록 사건 접두(`precondition`, `decoy`)."""
        for attempt in range(1, self._cleanup_attempts + 1):
            try:
                response = await change.restore()
                state = await change.verify_restored()
            except Exception as exc:
                self._truth.record(
                    f"{kind}_restore_failed",
                    mechanism=change.mechanism,
                    attempt=attempt,
                    error=repr(exc),
                )
                if attempt < self._cleanup_attempts:
                    await asyncio.sleep(self._cleanup_retry_seconds)
                continue
            self._truth.record(
                f"{kind}_restored",
                mechanism=change.mechanism,
                attempt=attempt,
                response=response,
                state=state,
            )
            return True
        self._truth.record(
            f"{kind}_restore_unverified",
            mechanism=change.mechanism,
            note=f"target keeps the {kind} value; restore manually before the next run",
        )
        return False

    async def _run_timeline(self, start: float) -> None:
        schedule = self._load.schedule
        boundaries = [window.start_seconds for window in schedule.windows] + [schedule.duration_seconds]
        actions: list[tuple[float, int, int]] = [
            (self._scenario.phase_start_seconds(phase.name), _PHASE_ACTION, index)
            for index, phase in enumerate(self._scenario.phases)
        ]
        actions += [(offset, _SNAPSHOT_ACTION, boundary) for boundary, offset in enumerate(boundaries)]
        for offset, action, index in sorted(actions):
            await sleep_until(self._clock, start + offset)
            if action == _PHASE_ACTION:
                await self._enter_phase(self._scenario.phases[index], offset)
            else:
                await self._snapshot(index)
        self._truth.record("load_drain_started")

    async def _enter_phase(self, phase: Phase, offset: float) -> None:
        window = self._load.schedule.window_at(offset).window_id
        self._truth.record("phase_started", phase=phase.name.value, offset_seconds=offset, window=window)
        match phase.name:
            case PhaseName.INJECT:
                ttl = self._scenario.injection_ttl_seconds()
                for injector in self._injectors:
                    self._attempted.append(injector)  # 요청 실패여도 부분 적용 가능 → 정리 대상
                    response = await injector.apply(ttl)
                    self._truth.record(
                        "injection_applied", mechanism=injector.mechanism, ttl_seconds=ttl, response=response
                    )
                await self._verify_active("injection_active_verified")
            case PhaseName.HOLD:
                await self._verify_active("injection_active_verified")
            case PhaseName.REMOVE:
                # 해제 요청도 재시도: 지연 주입 중 대상 관리 API 응답 지연(ReadTimeout)으로 실행 중단 방지 (r-20261128-02be)
                for injector in self._attempted:
                    if not await self._remove_with_retry(injector, removed_event="injection_removed"):
                        raise InjectionError(f"{injector.mechanism}: removal not verified in remove phase")
            case PhaseName.RECOVER:
                for injector in self._attempted:
                    state = await injector.verify_removed()
                    self._truth.record(
                        "injection_absence_verified", mechanism=injector.mechanism, state=state
                    )

    async def _verify_active(self, event: str) -> None:
        for injector in self._attempted:
            state = await injector.verify_active()
            self._truth.record(event, mechanism=injector.mechanism, state=state)

    async def _snapshot(self, boundary: int) -> None:
        for collector in self._collectors:
            await collector.snapshot(boundary)

    async def _cleanup(self) -> bool:
        verified = True
        for injector in self._attempted:
            if id(injector) in self._removed:
                continue
            verified = await self._remove_with_retry(injector) and verified
        return verified

    async def _remove_with_retry(self, injector: Injector, removed_event: str = "cleanup_removed") -> bool:
        for attempt in range(1, self._cleanup_attempts + 1):
            try:
                await injector.remove()
                state = await injector.verify_removed()
            except Exception as exc:
                self._truth.record(
                    "cleanup_attempt_failed", mechanism=injector.mechanism, attempt=attempt, error=repr(exc)
                )
                if attempt < self._cleanup_attempts:
                    await asyncio.sleep(self._cleanup_retry_seconds)
                continue
            self._removed.add(id(injector))
            self._truth.record(removed_event, mechanism=injector.mechanism, attempt=attempt, state=state)
            return True
        self._truth.record(
            "cleanup_unverified",
            mechanism=injector.mechanism,
            note="injection may stay active until its TTL expires",
        )
        return False

    async def _finalize_collectors(self, started_at: datetime, ended_at: datetime) -> dict[str, Any]:
        results: dict[str, Any] = {}
        for collector in self._collectors:
            name = type(collector).__name__
            try:
                results[name] = dict(await collector.finalize(started_at, ended_at))
            except Exception as exc:
                results[name] = {"error": repr(exc)}
        return results

    def _install_signal_handlers(self, task: asyncio.Task[Any], received: list[str]) -> list[signal.Signals]:
        loop = asyncio.get_running_loop()

        def on_signal(sig: signal.Signals) -> None:
            if not received and self._accepting_signals:
                task.cancel()  # 첫 신호만 취소로 변환, 이후 신호 무시
            received.append(sig.name)

        installed = []
        for sig in HANDLED_SIGNALS:
            try:
                loop.add_signal_handler(sig, on_signal, sig)
            except (NotImplementedError, RuntimeError):
                continue
            installed.append(sig)
        return installed

    def _remove_signal_handlers(self, installed: list[signal.Signals]) -> None:
        loop = asyncio.get_running_loop()
        for sig in installed:
            loop.remove_signal_handler(sig)
