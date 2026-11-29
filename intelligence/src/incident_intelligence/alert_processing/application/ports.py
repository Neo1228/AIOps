"""alert_processing 포트: 알림·분석 저장소(E1·E2 공용), 그룹 작업 큐(E2)."""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID

from incident_intelligence.alert_processing.domain.alert import Alert, GroupJob, IngestOutcome
from incident_intelligence.alert_processing.domain.analysis import AlertIncident, AlertJudgment, GroupAnalysis
from incident_intelligence.alert_processing.domain.group_judgment import GroupMember


class LeaseLostError(Exception):
    """분석 완료 시점에 lease 상실 (만료 후 다른 Worker 재획득). 분석 트랜잭션 전체 롤백."""


class AlertStore(Protocol):
    def transaction(self) -> AbstractContextManager[object]: ...

    def add_alert(self, alert: Alert, group_key: str, received_at: datetime) -> bool:
        """알림 저장(E1). 같은 멱등 키 존재 시 False (기존 행 유지)."""
        ...

    def list_members(self, group_key: str) -> list[GroupMember]: ...

    def judged_alert_keys(self, group_key: str) -> set[str]: ...

    def has_full_analysis(self, group_key: str) -> bool:
        """E2 그룹 전체 분석(QUEUE·FULL) 기록 존재."""
        ...

    def group_incidents(self, group_key: str) -> dict[str, UUID]:
        """a7 지문 → 이 그룹의 Incident ID."""
        ...

    def find_past_incident(self, fingerprint: str, group_key: str) -> UUID | None:
        """다른 그룹의 같은 a7 지문 Incident 중 가장 최근 감지 1건."""
        ...

    def add_analysis(self, analysis: GroupAnalysis) -> None: ...

    def add_incident(self, incident: AlertIncident) -> UUID:
        """새 Incident 저장. 같은 그룹·지문 Incident가 이미 있으면(동시 E1 분석) 그 ID."""
        ...

    def add_judgments(self, judgments: Sequence[AlertJudgment], keep_existing: bool) -> int:
        """keep_existing True(E1): 기존 판정 유지·무시. False(E2): 중복 시 오류(무결성 위반)."""
        ...

    def complete_job(self, group_key: str, owner: str, judged_count: int, now: datetime) -> bool:
        """RUNNING·lease 소유·미만료 조건부 완료. 분석 중 도착 알림(alert_count > judged_count) 있으면 PENDING."""
        ...


class AlertQueue(Protocol):
    def enqueue(
        self, alert: Alert, group_key: str, received_at: datetime, available_at: datetime
    ) -> IngestOutcome:
        """알림 저장 + 그룹 작업 등록 (한 트랜잭션). 같은 멱등 키 재수신 = DUPLICATE (작업 미변경)."""
        ...

    def backlog(self) -> int:
        """미처리 적체 = PENDING·RUNNING 작업의 (alert_count - judged_count) 합."""
        ...

    def claim(self, owner: str, now: datetime, ttl: timedelta) -> GroupJob | None:
        """PENDING(available_at 도래) 또는 lease 만료 RUNNING 1건 획득 (`FOR UPDATE SKIP LOCKED`)."""
        ...

    def fail(self, group_key: str, owner: str, error: str, now: datetime, retry_at: datetime | None) -> bool:
        """시도 실패 기록. retry_at None = DEAD + DLQ 행. lease 소유 아니면 False."""
        ...

    def reprocess_dead_letters(self, now: datetime) -> list[str]:
        """미재처리 DLQ 그룹 작업 → PENDING(attempt 0). 재투입 그룹 키 목록."""
        ...
