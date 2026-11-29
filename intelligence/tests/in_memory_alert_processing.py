"""테스트 대역 (naming-reference §9): 알림·그룹 작업 큐·그룹 분석 저장소의 메모리 구현.

transaction = 상태 사본 복원 방식 롤백. 제약은 PostgreSQL V0009와 같은 의미만 (멱등 키, 그룹·지문 Incident 1건,
알림 판정 1건, E2 그룹 전체 분석 1건).
"""

import copy
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import UUID

from incident_intelligence.alert_processing.domain.alert import (
    Alert,
    AnalysisKind,
    AnalysisMode,
    GroupJob,
    IngestOutcome,
    JobStatus,
)
from incident_intelligence.alert_processing.domain.analysis import AlertIncident, AlertJudgment, GroupAnalysis
from incident_intelligence.alert_processing.domain.group_judgment import GroupMember


class IntegrityViolation(Exception):
    pass


@dataclass
class StoredAlert:
    alert: Alert
    group_key: str
    received_at: datetime


@dataclass
class StoredJob:
    job: GroupJob
    available_at: datetime


class InMemoryAlertRepository:
    def __init__(self) -> None:
        self.alerts: dict[str, StoredAlert] = {}
        self.jobs: dict[str, StoredJob] = {}
        self.analyses: list[GroupAnalysis] = []
        self.incidents: dict[UUID, AlertIncident] = {}
        self.judgments: dict[str, AlertJudgment] = {}
        self.dead_letters: list[tuple[str, int, str, bool]] = []

    @contextmanager
    def transaction(self) -> Iterator[None]:
        state = copy.deepcopy(self.__dict__)
        try:
            yield
        except BaseException:
            self.__dict__.update(state)
            raise

    def add_alert(self, alert: Alert, group_key: str, received_at: datetime) -> bool:
        if alert.alert_key in self.alerts:
            return False
        self.alerts[alert.alert_key] = StoredAlert(alert, group_key, received_at)
        return True

    def enqueue(
        self, alert: Alert, group_key: str, received_at: datetime, available_at: datetime
    ) -> IngestOutcome:
        if not self.add_alert(alert, group_key, received_at):
            return IngestOutcome.DUPLICATE
        stored = self.jobs.get(group_key)
        if stored is None:
            self.jobs[group_key] = StoredJob(GroupJob(group_key, JobStatus.PENDING, 1, 0, 0), available_at)
            return IngestOutcome.ACCEPTED
        job = stored.job
        reopened = job.status is JobStatus.DONE
        stored.job = replace(
            job, alert_count=job.alert_count + 1, status=JobStatus.PENDING if reopened else job.status
        )
        if reopened:
            stored.available_at = available_at
        return IngestOutcome.ACCEPTED

    def backlog(self) -> int:
        return sum(
            stored.job.backlog
            for stored in self.jobs.values()
            if stored.job.status in (JobStatus.PENDING, JobStatus.RUNNING)
        )

    def claim(self, owner: str, now: datetime, ttl: timedelta) -> GroupJob | None:
        candidates = [
            stored
            for stored in self.jobs.values()
            if (stored.job.status is JobStatus.PENDING and stored.available_at <= now)
            or (
                stored.job.status is JobStatus.RUNNING
                and stored.job.lease_expires_at is not None
                and stored.job.lease_expires_at <= now
            )
        ]
        if not candidates:
            return None
        stored = min(candidates, key=lambda item: item.available_at)
        recovered = stored.job.status is JobStatus.RUNNING
        stored.job = replace(
            stored.job,
            status=JobStatus.RUNNING,
            attempt=stored.job.attempt + 1,
            lease_owner=owner,
            lease_expires_at=now + ttl,
            recovered=recovered,
        )
        return stored.job

    def complete_job(self, group_key: str, owner: str, judged_count: int, now: datetime) -> bool:
        stored = self.jobs.get(group_key)
        if stored is None or not self._owns(stored.job, owner, now):
            return False
        status = JobStatus.PENDING if stored.job.alert_count > judged_count else JobStatus.DONE
        stored.job = replace(
            stored.job,
            status=status,
            judged_count=judged_count,
            attempt=0,
            lease_owner=None,
            lease_expires_at=None,
            recovered=False,
        )
        stored.available_at = now
        return True

    def fail(self, group_key: str, owner: str, error: str, now: datetime, retry_at: datetime | None) -> bool:
        stored = self.jobs.get(group_key)
        if stored is None or stored.job.status is not JobStatus.RUNNING or stored.job.lease_owner != owner:
            return False
        status = JobStatus.PENDING if retry_at else JobStatus.DEAD
        stored.job = replace(stored.job, status=status, lease_owner=None, lease_expires_at=None)
        if retry_at:
            stored.available_at = retry_at
        else:
            self.dead_letters.append((group_key, stored.job.attempt, error, False))
        return True

    def reprocess_dead_letters(self, now: datetime) -> list[str]:
        keys = sorted({key for key, _, _, done in self.dead_letters if not done})
        self.dead_letters = [(key, attempt, error, True) for key, attempt, error, _ in self.dead_letters]
        reopened = []
        for key in keys:
            stored = self.jobs[key]
            if stored.job.status is JobStatus.DEAD:
                stored.job = replace(stored.job, status=JobStatus.PENDING, attempt=0)
                stored.available_at = now
                reopened.append(key)
        return reopened

    def list_members(self, group_key: str) -> list[GroupMember]:
        return [
            GroupMember(stored.alert.alert_key, stored.alert.event)
            for stored in self.alerts.values()
            if stored.group_key == group_key
        ]

    def judged_alert_keys(self, group_key: str) -> set[str]:
        return {key for key in self.judgments if self.alerts[key].group_key == group_key}

    def has_full_analysis(self, group_key: str) -> bool:
        return any(
            analysis.group_key == group_key
            and analysis.mode is AnalysisMode.QUEUE
            and analysis.kind is AnalysisKind.FULL
            for analysis in self.analyses
        )

    def group_incidents(self, group_key: str) -> dict[str, UUID]:
        return {
            incident.fingerprint: incident.incident_id
            for incident in self.incidents.values()
            if incident.group_key == group_key
        }

    def find_past_incident(self, fingerprint: str, group_key: str) -> UUID | None:
        past = [
            incident
            for incident in self.incidents.values()
            if incident.fingerprint == fingerprint and incident.group_key != group_key
        ]
        return max(past, key=lambda incident: incident.detected_at).incident_id if past else None

    def add_analysis(self, analysis: GroupAnalysis) -> None:
        if analysis.mode is AnalysisMode.QUEUE and analysis.kind is AnalysisKind.FULL:
            if self.has_full_analysis(analysis.group_key):
                raise IntegrityViolation(f"E2 전체 분석 중복: {analysis.group_key}")
        self.analyses.append(analysis)

    def add_incident(self, incident: AlertIncident) -> UUID:
        existing = self.group_incidents(incident.group_key).get(incident.fingerprint)
        if existing is not None:
            return existing
        self.incidents[incident.incident_id] = incident
        return incident.incident_id

    def add_judgments(self, judgments: Sequence[AlertJudgment], keep_existing: bool) -> int:
        added = 0
        for judgment in judgments:
            if judgment.alert_key in self.judgments:
                if keep_existing:
                    continue
                raise IntegrityViolation(f"판정 중복: {judgment.alert_key}")
            self.judgments[judgment.alert_key] = judgment
            added += 1
        return added

    @staticmethod
    def _owns(job: GroupJob, owner: str, now: datetime) -> bool:
        return (
            job.status is JobStatus.RUNNING
            and job.lease_owner == owner
            and job.lease_expires_at is not None
            and job.lease_expires_at > now
        )
