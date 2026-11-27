"""단계별 실험 실행: baseline → inject → hold → remove → recover.

- 부하는 전체 단계에 걸쳐 열린 루프로 실행, 단계 i = 관측 구간 w{i+1}
- 단계 경계마다 관측 스냅숏, 주입·해제·확인 사건은 정답 기록 한정 (AGENTS.md R4)
- 주입 해제 보장: 주입 시도 시점부터 정리 대상 등록, `finally`에서 미해제 주입 해제·확인.
  SIGINT·SIGTERM은 실행 작업 취소로 변환 → 같은 `finally` 경로. 강제 종료(SIGKILL)는 주입 TTL 만료로 해제 (R6)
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
from aiops_experiments.loadgen.domain.schedule import window_id
from aiops_experiments.runner.domain.scenario import Phase, PhaseName, Scenario

HANDLED_SIGNALS = (signal.SIGINT, signal.SIGTERM)


class InjectionError(RuntimeError):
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

    async def run(self) -> ExperimentOutcome:
        task = asyncio.current_task()
        assert task is not None
        received: list[str] = []
        installed = self._install_signal_handlers(task, received)
        status, error = ExperimentStatus.FAILED, None
        start = self._clock.monotonic() + self._lead_seconds
        started_at = self._clock.utc_now()
        load_task: asyncio.Task[None] | None = None
        try:
            await sleep_until(self._clock, start)
            started_at = self._clock.utc_now()
            self._truth.update(started_at=started_at.isoformat(timespec="milliseconds"))
            load_task = asyncio.create_task(self._load.run(start))
            for index, phase in enumerate(self._scenario.phases):
                await sleep_until(self._clock, start + self._scenario.phase_start_seconds(phase.name))
                await self._enter_phase(index, phase)
            await sleep_until(self._clock, start + self._load.schedule.duration_seconds)
            await self._snapshot(len(self._scenario.phases))
            self._truth.record("load_drain_started")
            await load_task
            status = ExperimentStatus.COMPLETED
        except asyncio.CancelledError:
            task.uncancel()
            status, error = ExperimentStatus.CANCELLED, f"cancelled by {','.join(received) or 'caller'}"
        except Exception as exc:  # 실행 실패도 정리 경로 진입
            error = f"{type(exc).__name__}: {exc}"
        finally:
            self._accepting_signals = False  # 정리 중 신호의 정리 작업 취소 방지
            if error:
                self._truth.record("run_aborted", status=status.value, error=error)
            cleanup_verified = await self._cleanup()
            if load_task is not None and not load_task.done():
                load_task.cancel()
                await asyncio.gather(load_task, return_exceptions=True)
            ended_at = self._clock.utc_now()
            observation = await self._finalize_collectors(started_at, ended_at)
            self._remove_signal_handlers(installed)
            self._truth.update(
                status=status.value,
                error=error,
                ended_at=ended_at.isoformat(timespec="milliseconds"),
                cleanup_verified=cleanup_verified,
                load_payload_counts={w: dict(c) for w, c in self._load.payload_counts.items()},
                load_record_count=self._load.record_count,
                observation=observation,
            )
        return ExperimentOutcome(status, started_at, ended_at, cleanup_verified, error)

    async def _enter_phase(self, index: int, phase: Phase) -> None:
        await self._snapshot(index)
        self._truth.record("phase_started", phase=phase.name.value, window=window_id(index))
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
                for injector in self._attempted:
                    await injector.remove()
                    state = await injector.verify_removed()
                    self._removed.add(id(injector))
                    self._truth.record("injection_removed", mechanism=injector.mechanism, state=state)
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

    async def _remove_with_retry(self, injector: Injector) -> bool:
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
            self._truth.record("cleanup_removed", mechanism=injector.mechanism, attempt=attempt, state=state)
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
