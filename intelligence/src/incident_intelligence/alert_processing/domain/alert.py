"""알림(Alert), 그룹 키, 그룹 작업 (P5-01, P5-03). 규칙 기반, LLM 미사용 (AGENTS.md R5).

| 항목 | 규칙 |
| --- | --- |
| 멱등 키 | `alert_key` = 발신 측 알림 ID. 같은 키 재수신 = 중복(무시) |
| 그룹 키 | a2 지문 해시 + 발생 시각(`occurred_at`)의 고정 시간 창 시작 (정답 미사용) |
| 분석 단위 | 그룹 1개. a7 판정은 분석 시점에 그룹 구성원 근거로 수행 (`group_judgment`) |
"""

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod, fingerprint
from incident_intelligence.ingestion.domain.event import Event

DEFAULT_GROUP_WINDOW = timedelta(minutes=5)
GROUP_HASH_LENGTH = 16


@dataclass(frozen=True)
class Alert:
    """수신 알림 1건. event = 알림 내용(원본 오류 Event, 근거 조회 키 event_id)."""

    alert_key: str
    event: Event
    first_sent_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.alert_key.strip():
            raise ValueError("alert_key 필수")
        if self.first_sent_at is not None and self.first_sent_at.tzinfo is None:
            raise ValueError("first_sent_at은 시간대 포함 시각")

    @property
    def occurred_at(self) -> datetime:
        return self.event.observed_at

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.event, FingerprintMethod.A2)


def window_start(moment: datetime, window: timedelta) -> datetime:
    seconds = window.total_seconds()
    if seconds <= 0:
        raise ValueError("시간 창은 0초 초과")
    epoch = moment.timestamp()
    return datetime.fromtimestamp(epoch - (epoch % seconds), UTC)


def group_key(alert: Alert, window: timedelta = DEFAULT_GROUP_WINDOW) -> str:
    """`<a2 지문 SHA-256 앞 16자>@<시간 창 시작 ISO>`. 창 경계의 같은 장애는 다른 그룹 (고정 창 한계)."""
    digest = hashlib.sha256(alert.fingerprint.encode()).hexdigest()[:GROUP_HASH_LENGTH]
    return f"{digest}@{window_start(alert.occurred_at, window).isoformat()}"


class IngestOutcome(StrEnum):
    ACCEPTED = "ACCEPTED"  # 저장·처리 접수
    DUPLICATE = "DUPLICATE"  # 같은 멱등 키 재수신, 무시
    REJECTED = "REJECTED"  # 적체 상한 초과 Backpressure (HTTP 429 대응), 발신 측 재시도


class AnalysisMode(StrEnum):
    SYNC = "SYNC"  # E1: 알림마다 수신 요청 안에서 분석
    QUEUE = "QUEUE"  # E2: 그룹 작업 Worker 분석


class AnalysisKind(StrEnum):
    FULL = "FULL"  # 그룹 전체 분석
    ATTACH = "ATTACH"  # 분석 완료 그룹의 후속 알림 반영 (전체 재분석 아님)


class JobStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    DONE = "DONE"
    DEAD = "DEAD"


@dataclass(frozen=True)
class GroupJob:
    """그룹 작업 1건. attempt = 현재 처리 단위 시도 번호(획득 시 증가), recovered = lease 만료 재획득."""

    group_key: str
    status: JobStatus
    alert_count: int
    judged_count: int
    attempt: int
    lease_owner: str | None = None
    lease_expires_at: datetime | None = None
    recovered: bool = False

    @property
    def backlog(self) -> int:
        return max(0, self.alert_count - self.judged_count)
