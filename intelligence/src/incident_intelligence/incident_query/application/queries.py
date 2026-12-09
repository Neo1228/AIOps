"""Incident 조회 유스케이스: 목록, 상세 타임라인, 자동화 KPI (ADR-0069). 읽기 전용."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from incident_intelligence.incident_query.application.ports import (
    IncidentNotFoundError,
    IncidentReader,
    ScopeCatalog,
    ScopeNotFoundError,
)
from incident_intelligence.incident_query.domain.incident import (
    IncidentOutcome,
    IncidentRecord,
    TimelineEntry,
)
from incident_intelligence.monitoring.application.automation_kpi import AutomationKpi, compute

OPERATIONAL_SCHEMA = "public"
EXPERIMENT_SCHEMA = re.compile(r"^p[789]_")
TIMELINE_ALERT_LIMIT = 30
DEFAULT_INCIDENT_DAYS = 7
DEFAULT_KPI_DAYS = 30
MAX_LIMIT = 50

ReaderFactory = Callable[[str], AbstractContextManager[IncidentReader]]


@dataclass(frozen=True)
class IncidentView:
    record: IncidentRecord
    trace_id: str | None


@dataclass(frozen=True)
class IncidentPage:
    schema: str
    since: datetime
    total: int
    limit: int
    outcome_counts: dict[str, int]
    items: list[IncidentView]


@dataclass(frozen=True)
class IncidentDetail:
    schema: str
    view: IncidentView
    timeline: list[TimelineEntry]
    timeline_truncated: bool


@dataclass(frozen=True)
class KpiReport:
    schemas: list[str]
    since: datetime
    kpi: AutomationKpi


def resolve_since(since: datetime | None, days: int | None, default_days: int, now: datetime) -> datetime:
    """`since`와 `days`는 동시 지정 불가. 둘 다 없으면 최근 default_days일."""
    if since is not None and days is not None:
        raise ValueError("since와 days는 동시에 지정할 수 없다")
    if since is not None:
        return since if since.tzinfo is not None else since.replace(tzinfo=UTC)
    return now - timedelta(days=days if days is not None else default_days)


class IncidentQueries:
    def __init__(
        self,
        catalog: ScopeCatalog,
        open_reader: ReaderFactory,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._catalog = catalog
        self._open_reader = open_reader
        self._clock = clock

    def scopes(self):
        return self._catalog.scopes()

    def list_incidents(
        self,
        schema: str,
        since: datetime | None,
        days: int | None,
        outcome: IncidentOutcome | None,
        limit: int,
        primary_only: bool = False,
    ) -> IncidentPage:
        """primary_only: 진행 중 장애에 연결된(CORRELATED) 중복 Incident 제외. `outcome_counts`는 제외 전 기준."""
        self._require_scope(schema)
        start = resolve_since(since, days, DEFAULT_INCIDENT_DAYS, self._clock())
        limit = max(1, min(limit, MAX_LIMIT))
        with self._open_reader(schema) as reader:
            records = reader.records_since(start)
            counts = Counter(record.outcome.value for record in records)
            matching = [
                record
                for record in records
                if (outcome is None or record.outcome == outcome)
                and not (primary_only and record.outcome == IncidentOutcome.CORRELATED)
            ]
            page = matching[:limit]
            traces = reader.trace_ids([record.group_key for record in page])
        items = [IncidentView(record, traces.get(record.group_key)) for record in page]
        return IncidentPage(
            schema=schema,
            since=start,
            total=len(matching),
            limit=limit,
            outcome_counts=dict(counts),
            items=items,
        )

    def get_incident(self, schema: str, incident_id: UUID) -> IncidentDetail:
        self._require_scope(schema)
        with self._open_reader(schema) as reader:
            record = reader.find_record(incident_id)
            if record is None:
                raise IncidentNotFoundError(str(incident_id))
            trace = reader.trace_ids([record.group_key]).get(record.group_key)
            timeline, truncated = reader.timeline(record, TIMELINE_ALERT_LIMIT)
        return IncidentDetail(schema, IncidentView(record, trace), timeline, truncated)

    def automation_kpi(
        self, schemas: list[str], all_experiments: bool, since: datetime | None, days: int | None
    ) -> KpiReport:
        start = resolve_since(since, days, DEFAULT_KPI_DAYS, self._clock())
        known = [scope.schema for scope in self._catalog.scopes()]
        selected = list(dict.fromkeys(schemas))
        if all_experiments:
            selected.extend(name for name in known if EXPERIMENT_SCHEMA.match(name))
        selected = list(dict.fromkeys(selected)) or [OPERATIONAL_SCHEMA]
        for schema in selected:
            if schema not in known:
                raise ScopeNotFoundError(schema)
        rows = []
        for schema in selected:
            with self._open_reader(schema) as reader:
                rows.extend(reader.kpi_rows(start))
        return KpiReport(schemas=selected, since=start, kpi=compute(rows))

    def _require_scope(self, schema: str) -> None:
        if schema not in {scope.schema for scope in self._catalog.scopes()}:
            raise ScopeNotFoundError(schema)
