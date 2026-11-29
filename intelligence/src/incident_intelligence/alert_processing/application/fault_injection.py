"""Worker 측 장애 주입 (P5-04). 분석 저장 직후·완료(커밋) 직전 지점 (`AnalyzeGroup.before_commit`).

| 장애 | 동작 | 검증 대상 |
| --- | --- | --- |
| 강제 종료 | N번째 분석의 커밋 직전 `os._exit(137)` (미커밋 트랜잭션 → 연결 종료로 롤백) | lease 만료 복구, 유실·중복 분석 0 |
| DB 저장 실패 | (그룹 키, 시도) 결정적 추첨 비율만큼 DB 측 오류 발생 (`fail_write`, 예: statement timeout) | 롤백·재시도, 중복 행 0, 시도 상한 → DLQ |

해제 = 프로세스 종료 (상태 잔존 없음). 추첨은 seed·그룹 키·분석 종류·시도 번호의 해시 → 같은 설정 재실행 시 같은 결과.
"""

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass

from incident_intelligence.alert_processing.domain.analysis import GroupAnalysis

KILL_EXIT_CODE = 137


@dataclass(frozen=True)
class WorkerFaultProfile:
    kill_on_analysis: int | None = None
    write_failure_rate: float = 0.0
    seed: int = 0

    def __post_init__(self) -> None:
        if self.kill_on_analysis is not None and self.kill_on_analysis < 1:
            raise ValueError("kill_on_analysis는 1 이상")
        if not 0.0 <= self.write_failure_rate <= 1.0:
            raise ValueError("write_failure_rate는 0~1")


def draw(seed: int, key: str, attempt: int) -> float:
    digest = hashlib.sha256(f"{seed}:{key}:{attempt}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


class WorkerFaultInjector:
    """before_commit 훅. fail_write = 현재 트랜잭션에 DB 측 오류를 일으키는 저장소 함수."""

    def __init__(
        self,
        profile: WorkerFaultProfile,
        fail_write: Callable[[], None],
        on_kill: Callable[[GroupAnalysis], None] = lambda analysis: None,
        exit_process: Callable[[int], object] = os._exit,
    ) -> None:
        self._profile = profile
        self._fail_write = fail_write
        self._on_kill = on_kill
        self._exit = exit_process
        self._analyses = 0
        self.write_failures = 0

    def __call__(self, analysis: GroupAnalysis) -> None:
        self._analyses += 1
        if self._profile.kill_on_analysis == self._analyses:
            self._on_kill(analysis)
            self._exit(KILL_EXIT_CODE)
        if (
            draw(self._profile.seed, f"{analysis.group_key}/{analysis.kind}", analysis.attempt)
            < self._profile.write_failure_rate
        ):
            self.write_failures += 1
            self._fail_write()
