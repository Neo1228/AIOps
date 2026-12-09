"""incident_query 포트: 읽기 전용 분석 DB 조회."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from incident_intelligence.incident_query.domain.incident import IncidentRecord, TimelineEntry
from incident_intelligence.monitoring.application.automation_kpi import IncidentKpiRow


@dataclass(frozen=True)
class Scope:
    schema: str
    incidents: int

    @property
    def operational(self) -> bool:
        return self.schema == "public"


class ScopeNotFoundError(LookupError):
    """요청한 스키마에 Incident·조치 테이블이 없다."""


class IncidentNotFoundError(LookupError):
    pass


class IncidentReader(Protocol):
    """한 스키마에 묶인 읽기 전용 조회. 쓰기 메서드 없음."""

    def records_since(self, since: datetime) -> list[IncidentRecord]:
        """감지 시각 ≥ since인 Incident. 최신순."""
        ...

    def find_record(self, incident_id: UUID) -> IncidentRecord | None: ...

    def trace_ids(self, group_keys: list[str]) -> dict[str, str]:
        """그룹 키별 근거 trace 하나(가장 이른 알림의 TRACE 근거, 없으면 Event trace). trace 없는 그룹은 키 제외."""
        ...

    def timeline(self, record: IncidentRecord, alert_limit: int) -> tuple[list[TimelineEntry], bool]:
        """알림·분류 결정·조치 전이를 시각 오름차순으로. 알림이 상한을 넘으면 두 번째 값 True."""
        ...

    def kpi_rows(self, since: datetime) -> list[IncidentKpiRow]: ...


class ScopeCatalog(Protocol):
    def scopes(self) -> list[Scope]: ...
